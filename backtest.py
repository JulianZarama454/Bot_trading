import MetaTrader5 as mt5
import pandas as pd
import numpy as np
import math
from datetime import datetime
import sys
import matplotlib.pyplot as plt
import time
import logging
from datetime import datetime

# --- TAREA 6.4: FILTROS DE HORARIO OPERATIVO ---
def horario_permitido():
    """
    Verifica si es seguro operar, bloqueando los fines de semana y el cierre diario (Rollover).
    """
    ahora = datetime.now()
    
    # 1. Filtro de Fin de Semana (5 = Sábado, 6 = Domingo)
    if ahora.weekday() >= 5:
        return False
        
    # 2. Filtro de Spread Alto / Rollover (Ej: Bloquear entre las 16:00 y las 18:00 de tu hora local)
    # *Nota: Ajusta estas horas para que coincidan con la zona de rollover (17:00 EST / 22:00 GMT)
    if 16 <= ahora.hour <= 18:
        return False
        
    return True
# --- TAREA 6.3: CONFIGURACIÓN DE LOGGING INSTITUCIONAL ---
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler("bot_execution.log", encoding='utf-8'),
        logging.StreamHandler() # Mantiene la salida visual en tu consola
    ]
)
def conectar_metatrader(login_id, password, server):
    """
    Inicializa MT5. Diseñado para no colapsar el bot si el broker está caído.
    """
    logging.info("Iniciando MetaTrader 5...")
    if not mt5.initialize():
        logging.error(f"Error al inicializar MT5: {mt5.last_error()}")
        return False

    logging.info(f"Conectando a la cuenta {login_id} en el servidor {server}...")
    if mt5.login(login=login_id, password=password, server=server):
        logging.info("✅ Conexión exitosa al broker.")
        return True
    else:
        logging.error(f"❌ Error de login: {mt5.last_error()}")
        # Apagamos el intento local, pero NO matamos el bot (sin sys.exit)
        mt5.shutdown()
        return False

def verificar_simbolo(symbol):
    symbol_info = mt5.symbol_info(symbol)
    if symbol_info is None or not symbol_info.visible:
        if not mt5.symbol_select(symbol, True):
            return False
    return True

def obtener_datos_historicos(symbol, timeframe, numero_velas):
    rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, numero_velas)
    return rates

def procesar_datos(datos_crudos):
    df = pd.DataFrame(datos_crudos)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    df = df.drop(columns=['real_volume', 'spread'])
    
    df['ema_100'] = df['close'].ewm(span=100, adjust=False).mean()
    df['tendencia_alcista'] = df['close'] > df['ema_100']
    df['tendencia_bajista'] = df['close'] < df['ema_100']
    
    df['vela_bajista'] = (df['close'] < df['close'].shift(1)).astype(int)
    df['vela_alcista'] = (df['close'] > df['close'].shift(1)).astype(int)
    
    df['pullback_long'] = (df['vela_bajista'].rolling(window=2).sum() == 2) & df['tendencia_alcista']
    df['pullback_short'] = (df['vela_alcista'].rolling(window=2).sum() == 2) & df['tendencia_bajista']
    
    df['resistencia_pullback'] = df['high'].shift(1).rolling(window=3).max()
    df['soporte_pullback'] = df['low'].shift(1).rolling(window=3).min()
    
    df['cuerpo_vela'] = abs(df['close'] - df['open'])
    df['rango_vela'] = df['high'] - df['low']
    df['rango_vela'] = df['rango_vela'].replace(0, 0.0001)
    
    df['senal_long'] = (df['close'] > df['resistencia_pullback']) & \
                       (df['cuerpo_vela'] > 0.5 * df['rango_vela']) & \
                       (df['pullback_long'].shift(1) | df['pullback_long'].shift(2)) & \
                       (df['low'] > df['ema_100'])

    df['senal_short'] = (df['close'] < df['soporte_pullback']) & \
                        (df['cuerpo_vela'] > 0.5 * df['rango_vela']) & \
                        (df['pullback_short'].shift(1) | df['pullback_short'].shift(2)) & \
                        (df['high'] < df['ema_100'])
    
    df['stop_loss'] = np.nan
    df.loc[df['senal_long'] == True, 'stop_loss'] = df['soporte_pullback']
    df.loc[df['senal_short'] == True, 'stop_loss'] = df['resistencia_pullback']
    
    RATIO_RR = 2.0 
    df['distancia_riesgo'] = abs(df['close'] - df['stop_loss'])
    
    df['take_profit'] = np.nan
    df.loc[df['senal_long'] == True, 'take_profit'] = df['close'] + (df['distancia_riesgo'] * RATIO_RR)
    df.loc[df['senal_short'] == True, 'take_profit'] = df['close'] - (df['distancia_riesgo'] * RATIO_RR)
    
    df = df.round({'open': 2, 'high': 2, 'low': 2, 'close': 2, 'ema_100': 2, 
                   'resistencia_pullback': 2, 'soporte_pullback': 2, 'stop_loss': 2, 'take_profit': 2})
    return df

# --- TAREA 3.3: MÓDULO DE LOTAJE DINÁMICO ---
def calcular_volumen(symbol, precio_entrada, stop_loss, riesgo_porcentaje=1.0):
    """
    Calcula el tamaño de lote exacto para arriesgar el X% del balance de la cuenta.
    """
    # 1. Leer el balance actual directamente del servidor
    account_info = mt5.account_info()
    if account_info is None:
        print("❌ Error al leer la cuenta.")
        return None
        
    balance = account_info.balance
    riesgo_dinero = balance * (riesgo_porcentaje / 100.0)
    
    # 2. Leer las especificaciones técnicas del activo (Oro)
    symbol_info = mt5.symbol_info(symbol)
    if symbol_info is None:
        return None
        
    tick_size = symbol_info.trade_tick_size
    tick_value = symbol_info.trade_tick_value
    
    # 3. ¿Cuántos ticks hay de distancia entre la Entrada y el SL?
    distancia_precio = abs(precio_entrada - stop_loss)
    if distancia_precio <= 0:
        return symbol_info.volume_min
        
    distancia_ticks = distancia_precio / tick_size
    
    # 4. ¿Cuánto dinero se pierde por 1 lote estándar en esa distancia?
    perdida_por_lote = distancia_ticks * tick_value
    
    # 5. Calcular lotaje exacto y redondear al múltiplo permitido por el broker (ej. 0.01)
    if perdida_por_lote > 0:
        volumen_calculado = riesgo_dinero / perdida_por_lote
        step = symbol_info.volume_step
        
        # math.floor asegura que redondeemos hacia abajo para nunca pasarnos del riesgo
        volumen_final = math.floor(volumen_calculado / step) * step
        
        # Asegurar que esté dentro de los límites de volumen permitidos
        volumen_final = max(volumen_final, symbol_info.volume_min)
        volumen_final = min(volumen_final, symbol_info.volume_max)
        
        return round(volumen_final, 2)
        
    return symbol_info.volume_min
# --- TAREA 3.4: ESTRUCTURACIÓN DE LA ORDEN ---
def preparar_orden(symbol, orden_tipo, volumen, precio, sl, tp, magic_number=1001):
    """
    Crea el diccionario estricto (Request) que exige MetaTrader 5 para enviar una orden al mercado.
    """
    request = {
        "action": mt5.TRADE_ACTION_DEAL, # Acción de operar en el mercado (Market Order)
        "symbol": symbol,
        "volume": float(volumen),
        "type": orden_tipo,              # mt5.ORDER_TYPE_BUY o mt5.ORDER_TYPE_SELL
        "price": float(precio),
        "sl": float(sl),
        "tp": float(tp),
        "deviation": 20,                 # Tolerancia de slippage en puntos
        "magic": magic_number,           # ID único del bot
        "comment": "Bot_Trend_Pullback",
        "type_time": mt5.ORDER_TIME_GTC, # Good Till Cancelled
        "type_filling": mt5.ORDER_FILLING_IOC, # Immediate or Cancel (estándar para la mayoría de brokers)
    }
    return request

# --- TAREA 3.5: MOTOR DE EJECUCIÓN ---
def enviar_orden(orden_request):
    """
    Envía la orden estructurada al broker y verifica el resultado de la transacción.
    """
    print("\nEnviando orden al mercado...")
    
    # 1. Enviar la orden
    resultado = mt5.order_send(orden_request)
    
    # 2. Verificar si la plataforma aceptó el envío (no significa que se haya ejecutado aún, solo que se envió bien)
    if resultado is None:
        print(f"❌ Error al enviar la orden. Código interno MT5: {mt5.last_error()}")
        return False
        
    # 3. Leer el código de respuesta del broker (retcode)
    # 10009 significa TRADE_RETCODE_DONE (Ejecución perfecta)
    if resultado.retcode == mt5.TRADE_RETCODE_DONE:
        print(f"✅ ¡ORDEN EJECUTADA CON ÉXITO! Ticket: {resultado.order}")
        print(f"   - Volumen: {resultado.volume}")
        print(f"   - Precio de Ejecución Real: {resultado.price}")
        return True
    else:
        # Si el broker rechazó la orden, mostramos por qué
        print(f"❌ Orden RECHAZADA por el broker. RetCode: {resultado.retcode}")
        print(f"   - Mensaje del servidor: {resultado.comment}")
        return False
if __name__ == "__main__":
    pd.set_option('display.max_columns', None)
    
    ## --- TUS CREDENCIALES AQUI --- ##
    NUMERO_CUENTA = 5057029126
    PASSWORD = "O!P1HpPe" 
    SERVIDOR = "MetaQuotes-Demo"
    ## ----------------------------- ##
    
    conectar_metatrader(NUMERO_CUENTA, PASSWORD, SERVIDOR)
    
    SIMBOLO_OBJETIVO = "XAUUSD"
    if verificar_simbolo(SIMBOLO_OBJETIVO):
        
        print("\n--- INICIANDO SPRINT 6: FORWARD TESTING (MERCADO EN VIVO) ---")
        print(f"🤖 Bot escaneando {SIMBOLO_OBJETIVO} en temporalidad H1. Presiona Ctrl+C para detener.")
        
# --- BUCLE PRINCIPAL CON LOGGING ---
        ultima_vela_procesada = None
        
        while True:
            try:
                terminal_info = mt5.terminal_info()
                if terminal_info is None or not terminal_info.connected:
                    logging.warning("Conexión perdida con MetaTrader 5 o el Broker. Intentando reconectar...")
                    conectar_metatrader(NUMERO_CUENTA, PASSWORD, SERVIDOR)
                    time.sleep(5)
                    continue
                
                datos_crudos = obtener_datos_historicos(SIMBOLO_OBJETIVO, mt5.TIMEFRAME_H1, 200)
                
                if datos_crudos is not None and len(datos_crudos) > 0:
                    df_actual = procesar_datos(datos_crudos)
                    vela_en_formacion_time = df_actual['time'].iloc[-1]
                    
                    if ultima_vela_procesada is None:
                        ultima_vela_procesada = vela_en_formacion_time
                        logging.info(f"Sincronizado. Esperando el cierre de la vela de las {vela_en_formacion_time}...")
                    
                    elif vela_en_formacion_time > ultima_vela_procesada:
                        logging.info(f"NUEVA VELA DETECTADA: {vela_en_formacion_time}. Analizando cierre anterior...")
                        
                        # 1. Filtro de horario operativo
                        if not horario_permitido():
                            logging.warning("Mercado en horario peligroso (Spread alto o Fin de semana). Ignorando señales.")
                            ultima_vela_procesada = vela_en_formacion_time
                            continue
                        
                        # 2. Gestor de posición activa en vivo (Solo 1 operación a la vez)
                        posiciones_abiertas = mt5.positions_get(symbol=SIMBOLO_OBJETIVO)
                        if posiciones_abiertas is not None and len(posiciones_abiertas) > 0:
                            logging.info(f"Ya existe una operación abierta en {SIMBOLO_OBJETIVO}. Ignorando nuevas señales.")
                            ultima_vela_procesada = vela_en_formacion_time
                            continue
                            
                        vela_cerrada = df_actual.iloc[-2]
                        
                        # 3. Evaluación y Ejecución de COMPRA (LONG)
                        if vela_cerrada['senal_long'] == True:
                            logging.info(f"🟢 ¡SEÑAL DE COMPRA DETECTADA! Precio cierre: {vela_cerrada['close']}")
                            
                            tick_actual = mt5.symbol_info_tick(SIMBOLO_OBJETIVO)
                            if tick_actual is not None:
                                precio_ejecucion = tick_actual.ask
                                sl_orden = vela_cerrada['stop_loss']
                                tp_orden = vela_cerrada['take_profit']
                                
                                lote = calcular_volumen(SIMBOLO_OBJETIVO, precio_ejecucion, sl_orden, riesgo_porcentaje=1.0)
                                if lote is not None:
                                    orden = preparar_orden(SIMBOLO_OBJETIVO, mt5.ORDER_TYPE_BUY, lote, precio_ejecucion, sl_orden, tp_orden)
                                    enviar_orden(orden)
                        
                        # 4. Evaluación y Ejecución de VENTA (SHORT)
                        elif vela_cerrada['senal_short'] == True:
                            logging.info(f"🔴 ¡SEÑAL DE VENTA DETECTADA! Precio cierre: {vela_cerrada['close']}")
                            
                            tick_actual = mt5.symbol_info_tick(SIMBOLO_OBJETIVO)
                            if tick_actual is not None:
                                precio_ejecucion = tick_actual.bid
                                sl_orden = vela_cerrada['stop_loss']
                                tp_orden = vela_cerrada['take_profit']
                                
                                lote = calcular_volumen(SIMBOLO_OBJETIVO, precio_ejecucion, sl_orden, riesgo_porcentaje=1.0)
                                if lote is not None:
                                    orden = preparar_orden(SIMBOLO_OBJETIVO, mt5.ORDER_TYPE_SELL, lote, precio_ejecucion, sl_orden, tp_orden)
                                    enviar_orden(orden)
                        else:
                            logging.info("Sin señal en este cierre. Esperando siguiente hora...")
                            
                        ultima_vela_procesada = vela_en_formacion_time
                    
                    # El descanso se mantiene igual
                    time.sleep(10)
                
            except KeyboardInterrupt:
                logging.info("Bot detenido manualmente por el usuario mediante Ctrl+C.")
                break 
                
            except Exception as e:
                logging.error(f"ERROR CRÍTICO INESPERADO: {e}")
                logging.info("El bot se pausará por 30 segundos antes de reintentar...")
                time.sleep(30)
                
    mt5.shutdown()