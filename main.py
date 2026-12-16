import MetaTrader5 as mt5
import pandas as pd
import numpy as np
import math
import time
import logging
from datetime import datetime

# --- TAREA 6.3: CONFIGURACIÓN DE LOGGING INSTITUCIONAL ---
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler("bot_execution.log", encoding='utf-8'),
        logging.StreamHandler()
    ]
)

# --- TAREA 6.4: FILTROS DE HORARIO OPERATIVO (ROLLOVER Y FIN DE SEMANA) ---
def horario_permitido():
    """
    Bloquea fines de semana y la ventana de Rollover (16:00 a 18:00 hora local)
    donde desaparece la liquidez y se dispara el spread.
    """
    ahora = datetime.now()
    if ahora.weekday() >= 5:  # 5 = Sábado, 6 = Domingo
        return False
    if 16 <= ahora.hour <= 18:
        return False
    return True

# --- CONEXIÓN BLINDADA AL BROKER (EVITA ERRORES -10003 Y -6) ---
def conectar_metatrader(login_id, password, server):
    logging.info("Iniciando MetaTrader 5 exclusivo del Bot...")
    mt5.shutdown()
    time.sleep(1)

    # RUTA EXACTA al segundo MetaTrader 5 (Así jamás toca el MT5 donde él opera en Real)
    RUTA_MT5_BOT = r"C:\Program Files\MetaTrader 5\terminal64.exe"

    if not mt5.initialize(path=RUTA_MT5_BOT):
        logging.error(f"Error al inicializar MT5: {mt5.last_error()}")
        return False

    # CANDADO DE SEGURIDAD: Si la cuenta abierta NO es la Demo del bot, fuerza el cambio a la Demo
    cuenta_actual = mt5.account_info()
    if cuenta_actual is not None and cuenta_actual.login == login_id:
        logging.info(f"✅ Sesión Demo ({login_id}) verificada correctamente.")
        return True

    if mt5.login(login=login_id, password=password, server=server):
        logging.info(f"✅ Conexión exitosa a la cuenta Demo {login_id}.")
        return True
    else:
        logging.error(f"❌ Error de login: {mt5.last_error()}")
        mt5.shutdown()
        return False

def verificar_simbolo(symbol):
    symbol_info = mt5.symbol_info(symbol)
    if symbol_info is None:
        logging.error(f"❌ El símbolo '{symbol}' no existe en el broker.")
        return False
    if not symbol_info.visible:
        if not mt5.symbol_select(symbol, True):
            logging.error(f"❌ No se pudo añadir '{symbol}' al Market Watch.")
            return False
    return True

def obtener_datos_historicos(symbol, timeframe, numero_velas):
    return mt5.copy_rates_from_pos(symbol, timeframe, 0, numero_velas)

# --- MOTOR MATEMÁTICO: ARQUITECTURA CAMALEÓN 3 (FUSIÓN TOTAL H1) ---
def procesar_datos(datos_crudos, ratio_rr=2.0, mult_atr_sl=2.0,
                   hora_inicio_col=1, hora_fin_col=11, desfase_servidor_horas=8):
    df = pd.DataFrame(datos_crudos)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    df = df.drop(columns=['real_volume', 'spread'], errors='ignore')

    # Conversión de Hora del Servidor (GMT+3) a Hora Local Colombia (UTC-5)
    df['hora_colombia'] = (df['time'] - pd.Timedelta(hours=desfase_servidor_horas)).dt.hour
    en_horario_1am_11am = (df['hora_colombia'] >= hora_inicio_col) & (df['hora_colombia'] <= hora_fin_col)

    # 1. Indicadores Base: ATR(14), SMA(20) del ATR, EMAs (21, 89, 300) y RSI(14)
    high_low = df['high'] - df['low']
    high_close = (df['high'] - df['close'].shift(1)).abs()
    low_close = (df['low'] - df['close'].shift(1)).abs()
    rango_verdadero = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)

    df['atr_14'] = rango_verdadero.ewm(alpha=1/14, adjust=False).mean()
    df['atr_sma_20'] = df['atr_14'].rolling(window=20).mean()
    volatilidad_activa = df['atr_14'] > df['atr_sma_20']

    df['ema_21'] = df['close'].ewm(span=21, adjust=False).mean()
    df['ema_89'] = df['close'].ewm(span=89, adjust=False).mean()
    df['ema_300'] = df['close'].ewm(span=300, adjust=False).mean()

    delta = df['close'].diff()
    ganancia = delta.clip(lower=0)
    perdida = -1 * delta.clip(upper=0)
    media_ganancia = ganancia.ewm(alpha=1/14, adjust=False).mean()
    media_perdida = perdida.ewm(alpha=1/14, adjust=False).mean()
    rs = media_ganancia / media_perdida.replace(0, 0.0001)
    df['rsi_14'] = 100 - (100 / (1 + rs))

    # 2. Estructura de Motor 2 (Opción 2A Refinada: Pullback + EMA 300)
    df['tendencia_alcista_300'] = df['close'] > df['ema_300']
    df['tendencia_bajista_300'] = df['close'] < df['ema_300']

    df['vela_bajista'] = (df['close'] < df['close'].shift(1)).astype(int)
    df['vela_alcista'] = (df['close'] > df['close'].shift(1)).astype(int)

    df['pullback_long'] = (df['vela_bajista'].rolling(window=2).sum() == 2) & df['tendencia_alcista_300']
    df['pullback_short'] = (df['vela_alcista'].rolling(window=2).sum() == 2) & df['tendencia_bajista_300']

    df['resistencia_pullback'] = df['high'].shift(1).rolling(window=3).max()
    df['soporte_pullback'] = df['low'].shift(1).rolling(window=3).min()

    df['cuerpo_vela'] = (df['close'] - df['open']).abs()
    df['rango_vela'] = (df['high'] - df['low']).replace(0, 0.0001)

    dist_sl_long_est = (df['close'] - df['soporte_pullback']).abs()
    dist_sl_short_est = (df['resistencia_pullback'] - df['close']).abs()
    sl_sano_long = (dist_sl_long_est >= 0.5 * df['atr_14']) & (dist_sl_long_est <= 3.0 * df['atr_14'])
    sl_sano_short = (dist_sl_short_est >= 0.5 * df['atr_14']) & (dist_sl_short_est <= 3.0 * df['atr_14'])

    op2a_long = (df['close'] > df['resistencia_pullback']) & \
                (df['cuerpo_vela'] > 0.5 * df['rango_vela']) & \
                (df['pullback_long'].shift(1) | df['pullback_long'].shift(2)) & \
                (df['soporte_pullback'] > df['ema_300']) & sl_sano_long

    op2a_short = (df['close'] < df['soporte_pullback']) & \
                 (df['cuerpo_vela'] > 0.5 * df['rango_vela']) & \
                 (df['pullback_short'].shift(1) | df['pullback_short'].shift(2)) & \
                 (df['resistencia_pullback'] < df['ema_300']) & sl_sano_short

    # 3. Estructura de Motor 1 (Opción 1B/1A con Escudo EMA 300)
    video_base_long = (df['ema_21'] > df['ema_89']) & (df['rsi_14'] > 55) & (df['rsi_14'] < 75) & volatilidad_activa
    video_base_short = (df['ema_21'] < df['ema_89']) & (df['rsi_14'] < 45) & (df['rsi_14'] > 25) & volatilidad_activa

    long_1b_1a_300 = video_base_long & df['tendencia_alcista_300']
    short_1b_300 = video_base_short & en_horario_1am_11am & df['tendencia_bajista_300']
    short_2a_horario = op2a_short & en_horario_1am_11am

    # 4. Fusión Camaleón 3: Compras activas 24H | Ventas activas solo 1:00 AM a 11:00 AM
    df['senal_long'] = long_1b_1a_300 | op2a_long
    df['senal_short'] = short_1b_300 | short_2a_horario

    # Identificador de motor y asignación de Stop Loss específico
    df['stop_loss'] = np.nan
    df['motor_origen'] = "Ninguno"

    df.loc[long_1b_1a_300 == True, 'stop_loss'] = df['close'] - (df['atr_14'] * mult_atr_sl)
    df.loc[long_1b_1a_300 == True, 'motor_origen'] = "Camaleon3_M1_Impulso"

    df.loc[op2a_long == True, 'stop_loss'] = df['soporte_pullback']
    df.loc[op2a_long == True, 'motor_origen'] = "Camaleon3_M2_Pullback"

    df.loc[short_1b_300 == True, 'stop_loss'] = df['close'] + (df['atr_14'] * mult_atr_sl)
    df.loc[short_1b_300 == True, 'motor_origen'] = "Camaleon3_M1_Impulso"

    df.loc[short_2a_horario == True, 'stop_loss'] = df['resistencia_pullback']
    df.loc[short_2a_horario == True, 'motor_origen'] = "Camaleon3_M2_Pullback"

    df['distancia_riesgo'] = (df['close'] - df['stop_loss']).abs()
    df['take_profit'] = np.nan
    df.loc[df['senal_long'] == True, 'take_profit'] = df['close'] + (df['distancia_riesgo'] * ratio_rr)
    df.loc[df['senal_short'] == True, 'take_profit'] = df['close'] - (df['distancia_riesgo'] * ratio_rr)

    return df

# --- GESTIÓN DE RIESGO MONETARIO CON ESCUDO DE MARGEN (EVITA ERROR 10019) ---
def calcular_volumen(symbol, precio_entrada, stop_loss, riesgo_porcentaje=1.0, orden_tipo=mt5.ORDER_TYPE_BUY):
    account_info = mt5.account_info()
    if account_info is None:
        return None

    balance = account_info.balance
    margen_libre = account_info.margin_free
    riesgo_dinero = balance * (riesgo_porcentaje / 100.0)

    symbol_info = mt5.symbol_info(symbol)
    if symbol_info is None:
        return None

    tick_size = symbol_info.trade_tick_size
    tick_value = symbol_info.trade_tick_value
    distancia_precio = abs(precio_entrada - stop_loss)

    if distancia_precio <= 0:
        return symbol_info.volume_min

    distancia_ticks = distancia_precio / tick_size
    perdida_por_lote = distancia_ticks * tick_value

    if perdida_por_lote <= 0:
        return symbol_info.volume_min

    # 1. Cálculo teórico por riesgo (1%)
    volumen_calculado = riesgo_dinero / perdida_por_lote
    step = symbol_info.volume_step
    volumen_final = math.floor(volumen_calculado / step) * step
    volumen_final = max(volumen_final, symbol_info.volume_min)
    volumen_final = min(volumen_final, symbol_info.volume_max)
    volumen_final = round(volumen_final, 2)

    # 2. Escudo contra Error 10019 (Máximo 85% del Margen Libre)
    margen_requerido = mt5.order_calc_margin(orden_tipo, symbol, volumen_final, float(precio_entrada))
    limite_margen_seguro = margen_libre * 0.85

    if margen_requerido is not None and margen_requerido > limite_margen_seguro:
        if limite_margen_seguro <= 0:
            logging.error("❌ Margen libre insuficiente en la cuenta para abrir nuevas posiciones.")
            return None

        factor_reduccion = limite_margen_seguro / margen_requerido
        volumen_ajustado = volumen_final * factor_reduccion
        volumen_final = math.floor(volumen_ajustado / step) * step

        if volumen_final < symbol_info.volume_min:
            logging.error(f"❌ No alcanza el margen ni para el lote mínimo ({symbol_info.volume_min}).")
            return None

        volumen_final = round(volumen_final, 2)
        logging.warning(
            f"⚠️ Escudo de Margen activado: Exigía ${margen_requerido:.2f} USD. "
            f"Lotaje recortado a {volumen_final} lotes para evitar rechazo 10019."
        )

    return volumen_final

def preparar_orden(symbol, orden_tipo, volumen, precio, sl, tp, comentario="Camaleon3_H1", magic_number=1003):
    symbol_info = mt5.symbol_info(symbol)
    digitos = symbol_info.digits if symbol_info is not None else 2

    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": float(volumen),
        "type": orden_tipo,
        "price": round(float(precio), digitos),
        "sl": round(float(sl), digitos),
        "tp": round(float(tp), digitos),
        "deviation": 20,
        "magic": magic_number,
        "comment": comentario,
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    return request

def enviar_orden(orden_request):
    logging.info(f"Enviando orden ({orden_request['comment']}) al mercado...")
    resultado = mt5.order_send(orden_request)
    if resultado is None:
        logging.error(f"❌ Error al enviar la orden. MT5 error: {mt5.last_error()}")
        return False
    if resultado.retcode == mt5.TRADE_RETCODE_DONE:
        logging.info(
            f"✅ ¡ORDEN EJECUTADA! Ticket: {resultado.order} | "
            f"Lotes: {resultado.volume} | Precio: {resultado.price} | "
            f"SL: {orden_request['sl']} | TP: {orden_request['tp']}"
        )
        return True
    else:
        logging.error(f"❌ Orden RECHAZADA. RetCode: {resultado.retcode} | Mensaje: {resultado.comment}")
        return False

# --- BUCLE PRINCIPAL DE PRODUCCIÓN (CAMALEÓN 3 EN H1) ---
if __name__ == "__main__":

    ## --- 1. TUS CREDENCIALES Y PARÁMETROS --- ##
    NUMERO_CUENTA = 5057029126
    PASSWORD = "O!P1HpPe"  # <-- Pon tu contraseña real aquí
    SERVIDOR = "MetaQuotes-Demo"

    SIMBOLO_OBJETIVO = "XAUUSD"
    TIMEFRAME_OPERATIVO = mt5.TIMEFRAME_H1
    VELAS_HISTORIAL = 600            # 600 velas para que la EMA 300 converja con precisión
    RIESGO_POR_OPERACION = 1.0       # 1.0% del balance por trade
    RATIO_RR = 2.0                   # Ratio Riesgo/Beneficio 1:2
    ## ---------------------------------------- ##

    if conectar_metatrader(NUMERO_CUENTA, PASSWORD, SERVIDOR):
        if verificar_simbolo(SIMBOLO_OBJETIVO):
            print("\n--- INICIANDO BOT EN VIVO: ARQUITECTURA CAMALEÓN 3 (FUSIÓN TOTAL H1) ---")
            print(f"🦎 Escaneando {SIMBOLO_OBJETIVO} en H1 (1AM-11AM: L&S | 11AM-1AM: Solo Compras). Ctrl+C para detener.")

            ultima_vela_procesada = None

            while True:
                try:
                    # 1. ESCUDO DE CONEXIÓN
                    terminal_info = mt5.terminal_info()
                    if terminal_info is None or not terminal_info.connected:
                        logging.warning("Conexión perdida con MetaTrader 5. Intentando reconectar...")
                        conectar_metatrader(NUMERO_CUENTA, PASSWORD, SERVIDOR)
                        time.sleep(5)
                        continue

                    # 2. DESCARGA DE DATOS (600 VELAS H1)
                    datos_crudos = obtener_datos_historicos(SIMBOLO_OBJETIVO, TIMEFRAME_OPERATIVO, VELAS_HISTORIAL)

                    if datos_crudos is not None and len(datos_crudos) > 305:
                        df_actual = procesar_datos(datos_crudos, ratio_rr=RATIO_RR)
                        vela_en_formacion_time = df_actual['time'].iloc[-1]

                        # 3. SINCRONIZACIÓN INICIAL
                        if ultima_vela_procesada is None:
                            ultima_vela_procesada = vela_en_formacion_time
                            logging.info(f"Sincronizado con éxito. Esperando cierre de la vela H1 ({vela_en_formacion_time})...")

                        # 4. NUEVA VELA H1 DETECTADA
                        elif vela_en_formacion_time > ultima_vela_procesada:
                            vela_cerrada = df_actual.iloc[-2]
                            hora_col = int(vela_cerrada['hora_colombia'])
                            modo_horario = "1B (Compras y Ventas)" if (1 <= hora_col <= 11) else "1A (Solo Compras)"
                            logging.info(
                                f"NUEVA VELA H1: {vela_en_formacion_time} | Hora Col: {hora_col:02d}:00 | "
                                f"Modo activo: {modo_horario}"
                            )

                            # A. Filtro de Rollover y Fin de Semana
                            if not horario_permitido():
                                logging.warning("Mercado en horario de Rollover (16:00-18:00) o Fin de semana. Ignorando señales.")
                                ultima_vela_procesada = vela_en_formacion_time
                                continue

                            # B. Gestor de Posición Activa (Máximo 1 operación abierta en XAUUSD)
                            posiciones_abiertas = mt5.positions_get(symbol=SIMBOLO_OBJETIVO)
                            if posiciones_abiertas is not None and len(posiciones_abiertas) > 0:
                                logging.info(f"Ya existe una operación abierta en {SIMBOLO_OBJETIVO}. Ignorando nuevas señales.")
                                ultima_vela_procesada = vela_en_formacion_time
                                continue

                            # C. Evaluación y Disparo de COMPRA (LONG)
                            if vela_cerrada['senal_long'] == True and vela_cerrada['distancia_riesgo'] > 0:
                                motor = vela_cerrada['motor_origen']
                                logging.info(
                                    f"🟢 ¡SEÑAL DE COMPRA ({motor})! Cierre: {vela_cerrada['close']:.2f} | "
                                    f"EMA300: {vela_cerrada['ema_300']:.2f} | RSI: {vela_cerrada['rsi_14']:.1f}"
                                )
                                tick_actual = mt5.symbol_info_tick(SIMBOLO_OBJETIVO)
                                if tick_actual is not None:
                                    precio_ej = tick_actual.ask
                                    sl_orden = vela_cerrada['stop_loss']
                                    dist_real = abs(precio_ej - sl_orden)
                                    tp_orden = precio_ej + (dist_real * RATIO_RR)

                                    lote = calcular_volumen(
                                        SIMBOLO_OBJETIVO, precio_ej, sl_orden,
                                        riesgo_porcentaje=RIESGO_POR_OPERACION,
                                        orden_tipo=mt5.ORDER_TYPE_BUY
                                    )
                                    if lote is not None:
                                        orden = preparar_orden(
                                            SIMBOLO_OBJETIVO, mt5.ORDER_TYPE_BUY,
                                            lote, precio_ej, sl_orden, tp_orden, comentario=motor
                                        )
                                        enviar_orden(orden)

                            # D. Evaluación y Disparo de VENTA (SHORT)
                            elif vela_cerrada['senal_short'] == True and vela_cerrada['distancia_riesgo'] > 0:
                                motor = vela_cerrada['motor_origen']
                                logging.info(
                                    f"🔴 ¡SEÑAL DE VENTA ({motor})! Cierre: {vela_cerrada['close']:.2f} | "
                                    f"EMA300: {vela_cerrada['ema_300']:.2f} | RSI: {vela_cerrada['rsi_14']:.1f}"
                                )
                                tick_actual = mt5.symbol_info_tick(SIMBOLO_OBJETIVO)
                                if tick_actual is not None:
                                    precio_ej = tick_actual.bid
                                    sl_orden = vela_cerrada['stop_loss']
                                    dist_real = abs(sl_orden - precio_ej)
                                    tp_orden = precio_ej - (dist_real * RATIO_RR)

                                    lote = calcular_volumen(
                                        SIMBOLO_OBJETIVO, precio_ej, sl_orden,
                                        riesgo_porcentaje=RIESGO_POR_OPERACION,
                                        orden_tipo=mt5.ORDER_TYPE_SELL
                                    )
                                    if lote is not None:
                                        orden = preparar_orden(
                                            SIMBOLO_OBJETIVO, mt5.ORDER_TYPE_SELL,
                                            lote, precio_ej, sl_orden, tp_orden, comentario=motor
                                        )
                                        enviar_orden(orden)
                            else:
                                logging.info("Sin señal en este cierre. Esperando siguiente hora...")

                            ultima_vela_procesada = vela_en_formacion_time

                    time.sleep(10)

                except KeyboardInterrupt:
                    logging.info("🛑 Bot detenido manualmente por el usuario mediante Ctrl+C.")
                    break

                except Exception as e:
                    logging.error(f"ERROR CRÍTICO INESPERADO: {e}")
                    time.sleep(30)

    mt5.shutdown()