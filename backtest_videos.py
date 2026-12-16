import MetaTrader5 as mt5
import pandas as pd
import numpy as np
from datetime import datetime
import time
import sys

# --- 1. CONEXIÓN INTELIGENTE AL BROKER ---
def conectar_metatrader(login_id, password, server):
    print("Iniciando MetaTrader 5 en modo Laboratorio (Arquitectura Camaleón 1B + 1A + 2A)...")
    mt5.shutdown()
    time.sleep(1)

    if not mt5.initialize():
        print(f"❌ Error crítico al inicializar: {mt5.last_error()}")
        sys.exit()

    cuenta_actual = mt5.account_info()
    if cuenta_actual is not None and cuenta_actual.login == login_id:
        print(f"✅ Sesión activa detectada automáticamente en la cuenta {login_id}.")
        return

    if password != "TuPasswordRealAqui":
        if mt5.login(login=login_id, password=password, server=server):
            print("✅ Conexión exitosa al broker.")
        else:
            print(f"❌ Error de login: {mt5.last_error()}")
            mt5.shutdown()
            sys.exit()
    else:
        print("❌ Tu MetaTrader 5 está desconectado y no pusiste tu contraseña en PASSWORD.")
        mt5.shutdown()
        sys.exit()

def verificar_simbolo(symbol):
    symbol_info = mt5.symbol_info(symbol)
    if symbol_info is None:
        return False
    if not symbol_info.visible:
        if not mt5.symbol_select(symbol, True):
            return False
    return True

# --- 2. DESCARGA MASIVA DE DATOS ---
def obtener_datos_masivos(symbol, timeframe, numero_velas):
    rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, numero_velas)
    if rates is None or len(rates) == 0:
        return None
    return rates

# --- 3. MOTOR MATEMÁTICO: ARQUITECTURA CAMALEÓN (1B + 1A + 2A) ---
def procesar_datos(datos_crudos, modo_bot=1, ratio_rr=2.0, mult_atr_sl=2.0,
                   hora_inicio_col=1, hora_fin_col=11, desfase_servidor_horas=8):
    df = pd.DataFrame(datos_crudos)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    df = df.drop(columns=['real_volume', 'spread'])

    # Conversión de Hora del Servidor (GMT+3) a Hora Local Colombia (UTC-5)
    df['hora_colombia'] = (df['time'] - pd.Timedelta(hours=desfase_servidor_horas)).dt.hour
    
    # Ventanas Horarias:
    # Ventana Activa: 1:00 AM a 11:00 AM (Opera Compras y Ventas como Opción 1B)
    # Ventana Restante: 11:00 AM a 1:00 AM (Opera Solo Compras como Opción 1A)
    en_horario_1am_11am = (df['hora_colombia'] >= hora_inicio_col) & (df['hora_colombia'] <= hora_fin_col)
    en_horario_11am_1am = ~en_horario_1am_11am

    # --- 1. INDICADORES BASE ---
    high_low = df['high'] - df['low']
    high_close = (df['high'] - df['close'].shift(1)).abs()
    low_close = (df['low'] - df['close'].shift(1)).abs()
    rango_verdadero = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    
    df['atr_14'] = rango_verdadero.ewm(alpha=1/14, adjust=False).mean()
    df['atr_sma_20'] = df['atr_14'].rolling(window=20).mean()
    
    volatilidad_activa = df['atr_14'] > df['atr_sma_20']
    mercado_estancado = ~volatilidad_activa  # Régimen de baja volatilidad / rango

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

    # --- 2. ESTRUCTURA DE OPCIÓN 2A (TU BOT REFINADO: PULLBACK + EMA 300) ---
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

    # Gatillos base Opción 2A (24 Horas)
    op2a_long = (df['close'] > df['resistencia_pullback']) & \
                (df['cuerpo_vela'] > 0.5 * df['rango_vela']) & \
                (df['pullback_long'].shift(1) | df['pullback_long'].shift(2)) & \
                (df['soporte_pullback'] > df['ema_300']) & sl_sano_long

    op2a_short = (df['close'] < df['soporte_pullback']) & \
                 (df['cuerpo_vela'] > 0.5 * df['rango_vela']) & \
                 (df['pullback_short'].shift(1) | df['pullback_short'].shift(2)) & \
                 (df['resistencia_pullback'] < df['ema_300']) & sl_sano_short

    # Gatillos base Opción 1 (Video: EMA 21/89 + RSI + ATR)
    video_base_long = (df['ema_21'] > df['ema_89']) & (df['rsi_14'] > 55) & (df['rsi_14'] < 75) & volatilidad_activa
    video_base_short = (df['ema_21'] < df['ema_89']) & (df['rsi_14'] < 45) & (df['rsi_14'] > 25) & volatilidad_activa

    df['stop_loss'] = np.nan

    if modo_bot == 1:
        # BASELINE 1: OPCIÓN 1B ORIGINAL (Solo 1AM-11AM, L&S)
        df['senal_long'] = video_base_long & en_horario_1am_11am
        df['senal_short'] = video_base_short & en_horario_1am_11am
        df.loc[df['senal_long'] == True, 'stop_loss'] = df['close'] - (df['atr_14'] * mult_atr_sl)
        df.loc[df['senal_short'] == True, 'stop_loss'] = df['close'] + (df['atr_14'] * mult_atr_sl)

    elif modo_bot == 2:
        # BASELINE 2: OPCIÓN 2A ORIGINAL (Tu Bot Refinado 24H, L&S)
        df['senal_long'] = op2a_long
        df['senal_short'] = op2a_short
        df.loc[df['senal_long'] == True, 'stop_loss'] = df['soporte_pullback']
        df.loc[df['senal_short'] == True, 'stop_loss'] = df['resistencia_pullback']

    elif modo_bot == 3:
        # CAMALEÓN 1 (Tu Idea Pura):
        # - 1AM a 11AM: Opción 1B (Compras y Ventas con Volatilidad Activa)
        # - 11AM a 1AM: Opción 1A (Solo Compras con Volatilidad Activa)
        # - Si Mercado Estancado (ATR <= SMA 20): Opera con Opción 2A (Pullback + EMA 300)
        long_1b_1a = video_base_long  # Tanto de 1AM-11AM como de 11AM-1AM permite Compras
        short_1b = video_base_short & en_horario_1am_11am  # Ventas solo de 1AM a 11AM
        
        long_2a_estancado = op2a_long & mercado_estancado
        short_2a_estancado = op2a_short & mercado_estancado

        df['senal_long'] = long_1b_1a | long_2a_estancado
        df['senal_short'] = short_1b | short_2a_estancado

        df.loc[long_1b_1a == True, 'stop_loss'] = df['close'] - (df['atr_14'] * mult_atr_sl)
        df.loc[long_2a_estancado == True, 'stop_loss'] = df['soporte_pullback']
        df.loc[short_1b == True, 'stop_loss'] = df['close'] + (df['atr_14'] * mult_atr_sl)
        df.loc[short_2a_estancado == True, 'stop_loss'] = df['resistencia_pullback']

    elif modo_bot == 4:
        # CAMALEÓN 2 (Tu Idea + Escudo Macro EMA 300 contra rangos tipo 2013-2018):
        # Exige que 1B y 1A también estén alineados con la EMA 300 de la Opción 2A,
        # y cuando el mercado está estancado opera con la Opción 2A.
        long_1b_1a_300 = video_base_long & df['tendencia_alcista_300']
        short_1b_300 = video_base_short & en_horario_1am_11am & df['tendencia_bajista_300']

        long_2a_estancado = op2a_long & mercado_estancado
        short_2a_estancado = op2a_short & mercado_estancado

        df['senal_long'] = long_1b_1a_300 | long_2a_estancado
        df['senal_short'] = short_1b_300 | short_2a_estancado

        df.loc[long_1b_1a_300 == True, 'stop_loss'] = df['close'] - (df['atr_14'] * mult_atr_sl)
        df.loc[long_2a_estancado == True, 'stop_loss'] = df['soporte_pullback']
        df.loc[short_1b_300 == True, 'stop_loss'] = df['close'] + (df['atr_14'] * mult_atr_sl)
        df.loc[short_2a_estancado == True, 'stop_loss'] = df['resistencia_pullback']

    elif modo_bot == 5:
        # CAMALEÓN 3 (Fusión Total 24H):
        # Horario dinámico (1B de 1AM-11AM + 1A de 11AM-1AM con filtro EMA 300)
        # + Opción 2A activa siempre (con o sin volatilidad) respetando el mismo horario (Ventas solo 1AM-11AM)
        long_1b_1a_300 = video_base_long & df['tendencia_alcista_300']
        short_1b_300 = video_base_short & en_horario_1am_11am & df['tendencia_bajista_300']
        
        short_2a_horario = op2a_short & en_horario_1am_11am

        df['senal_long'] = long_1b_1a_300 | op2a_long
        df['senal_short'] = short_1b_300 | short_2a_horario

        df.loc[long_1b_1a_300 == True, 'stop_loss'] = df['close'] - (df['atr_14'] * mult_atr_sl)
        df.loc[op2a_long == True, 'stop_loss'] = df['soporte_pullback']
        df.loc[short_1b_300 == True, 'stop_loss'] = df['close'] + (df['atr_14'] * mult_atr_sl)
        df.loc[short_2a_horario == True, 'stop_loss'] = df['resistencia_pullback']

    # Cálculo común de Distancia de Riesgo y Take Profit (Ratio 1:2)
    df['distancia_riesgo'] = (df['close'] - df['stop_loss']).abs()
    df['take_profit'] = np.nan
    df.loc[df['senal_long'] == True, 'take_profit'] = df['close'] + (df['distancia_riesgo'] * ratio_rr)
    df.loc[df['senal_short'] == True, 'take_profit'] = df['close'] - (df['distancia_riesgo'] * ratio_rr)

    return df

# --- 4. SIMULADOR DE EJECUCIÓN ---
def ejecutar_simulacion(df_limpio, ratio_rr=2.0):
    trade_abierto = False
    tipo_operacion = None
    sl_activo = 0.0
    tp_activo = 0.0
    historial_trades = []

    for index, row in df_limpio.iterrows():
        if index < 305:
            continue

        if trade_abierto:
            if tipo_operacion == 'LONG':
                if row['low'] <= sl_activo:
                    historial_trades.append({'Resultado': 'PERDIDA'})
                    trade_abierto = False
                elif row['high'] >= tp_activo:
                    historial_trades.append({'Resultado': 'GANANCIA'})
                    trade_abierto = False
            elif tipo_operacion == 'SHORT':
                if row['high'] >= sl_activo:
                    historial_trades.append({'Resultado': 'PERDIDA'})
                    trade_abierto = False
                elif row['low'] <= tp_activo:
                    historial_trades.append({'Resultado': 'GANANCIA'})
                    trade_abierto = False
            continue

        if not trade_abierto:
            if row['senal_long'] == True and row['distancia_riesgo'] > 0:
                trade_abierto = True
                tipo_operacion = 'LONG'
                sl_activo = row['stop_loss']
                tp_activo = row['take_profit']
            elif row['senal_short'] == True and row['distancia_riesgo'] > 0:
                trade_abierto = True
                tipo_operacion = 'SHORT'
                sl_activo = row['stop_loss']
                tp_activo = row['take_profit']

    df_trades = pd.DataFrame(historial_trades)
    if df_trades.empty:
        return None

    total_trades = len(df_trades)
    ganancias = len(df_trades[df_trades['Resultado'] == 'GANANCIA'])
    win_rate = (ganancias / total_trades) * 100

    RIESGO_USD = 1000
    df_trades['Ganancia_USD'] = df_trades['Resultado'].apply(lambda x: RIESGO_USD * ratio_rr if x == 'GANANCIA' else -RIESGO_USD)

    beneficio_bruto = df_trades[df_trades['Ganancia_USD'] > 0]['Ganancia_USD'].sum()
    perdida_bruta = abs(df_trades[df_trades['Ganancia_USD'] < 0]['Ganancia_USD'].sum())
    beneficio_neto = beneficio_bruto - perdida_bruta
    profit_factor = beneficio_bruto / perdida_bruta if perdida_bruta > 0 else beneficio_bruto

    CAPITAL_INICIAL = 100000
    df_trades['Capital_Acumulado'] = CAPITAL_INICIAL + df_trades['Ganancia_USD'].cumsum()
    df_trades['Capital_Maximo'] = df_trades['Capital_Acumulado'].cummax()
    df_trades['Drawdown'] = df_trades['Capital_Maximo'] - df_trades['Capital_Acumulado']

    max_drawdown = df_trades['Drawdown'].max()
    max_drawdown_pct = (max_drawdown / CAPITAL_INICIAL) * 100

    return {
        'Total': total_trades,
        'Win_Rate': win_rate,
        'Profit_Factor': profit_factor,
        'Beneficio_Neto': beneficio_neto,
        'Max_DD': max_drawdown,
        'Max_DD_Pct': max_drawdown_pct
    }

if __name__ == "__main__":
    
    NUMERO_CUENTA = 5057029126
    PASSWORD = "TuPasswordRealAqui"
    SERVIDOR = "MetaQuotes-Demo"

    SIMBOLO_OBJETIVO = "XAUUSD"
    VELAS_A_PEDIR = 1000000 # Prueba con 1000000 y luego con 10000 para ver el mercado actual

    HORA_INICIO_COLOMBIA = 1   # 1:00 AM
    HORA_FIN_COLOMBIA = 11     # 11:00 AM
    DESFASE_SERVIDOR = 8       # MetaQuotes-Demo (GMT+3) vs Colombia (UTC-5)

    conectar_metatrader(NUMERO_CUENTA, PASSWORD, SERVIDOR)

    if verificar_simbolo(SIMBOLO_OBJETIVO):
        pruebas = [
            {"nombre": "BASE 1: OPCIÓN 1B PURA (M5)      | 1AM-11AM L&S",                          "tf": mt5.TIMEFRAME_M5, "modo": 1},
            {"nombre": "BASE 2: OPCIÓN 2A PURA (M5)      | 24H Pullback + EMA 300",                "tf": mt5.TIMEFRAME_M5, "modo": 2},
            {"nombre": "CAMALEÓN 1 (Tu Idea Pura M5)     | 1B(1-11) + 1A(11-1) + 2A(Sin Volat.)",  "tf": mt5.TIMEFRAME_M5, "modo": 3},
            {"nombre": "CAMALEÓN 2 (Tu Idea + EMA300 M5) | 1B/1A con EMA300 + 2A(Sin Volat.)",     "tf": mt5.TIMEFRAME_M5, "modo": 4},
            {"nombre": "CAMALEÓN 3 (Fusión Total M5)     | 1B/1A con EMA300 + 2A Activa 24H",      "tf": mt5.TIMEFRAME_M5, "modo": 5},
            {"nombre": "CAMALEÓN 4 (Tu Idea Pura M5)     | 1B(1-11) + 1A(11-1) + 2A(Sin Volat.)",  "tf": mt5.TIMEFRAME_M5, "modo": 3},
            {"nombre": "CAMALEÓN 5 (Fusión Total M5)     | 1B/1A con EMA300 + 2A Activa 24H",      "tf": mt5.TIMEFRAME_M5, "modo": 5},

            {"nombre": "BASE 1: OPCIÓN 1B PURA (M1)      | 1AM-11AM L&S",                          "tf": mt5.TIMEFRAME_M1, "modo": 1},
            {"nombre": "BASE 2: OPCIÓN 2A PURA (M1)      | 24H Pullback + EMA 300",                "tf": mt5.TIMEFRAME_M1, "modo": 2},
            {"nombre": "CAMALEÓN 1 (Tu Idea Pura M1)     | 1B(1-11) + 1A(11-1) + 2A(Sin Volat.)",  "tf": mt5.TIMEFRAME_M1, "modo": 3},
            {"nombre": "CAMALEÓN 2 (Tu Idea + EMA300 M1) | 1B/1A con EMA300 + 2A(Sin Volat.)",     "tf": mt5.TIMEFRAME_M1, "modo": 4},
            {"nombre": "CAMALEÓN 3 (Fusión Total M1)     | 1B/1A con EMA300 + 2A Activa 24H",      "tf": mt5.TIMEFRAME_M1, "modo": 5},
            {"nombre": "CAMALEÓN 4 (Tu Idea Pura M1)     | 1B(1-11) + 1A(11-1) + 2A(Sin Volat.)",  "tf": mt5.TIMEFRAME_M1, "modo": 3},
            {"nombre": "CAMALEÓN 5 (Fusión Total M1)     | 1B/1A con EMA300 + 2A Activa 24H",      "tf": mt5.TIMEFRAME_M1, "modo": 5},
        ]

        cache_datos = {}

        print(f"\n🦎 LABORATORIO CAMALEÓN: COMBINANDO OPCIÓN 1B (1AM-11AM) + 1A (11AM-1AM) + 2A (RANGOS)")
        print("=" * 95)

        for p in pruebas:
            tf = p["tf"]
            if tf not in cache_datos:
                cache_datos[tf] = obtener_datos_masivos(SIMBOLO_OBJETIVO, tf, VELAS_A_PEDIR)
            
            datos_crudos = cache_datos[tf]
            if datos_crudos is not None:
                df_limpio = procesar_datos(
                    datos_crudos,
                    modo_bot=p["modo"],
                    hora_inicio_col=HORA_INICIO_COLOMBIA,
                    hora_fin_col=HORA_FIN_COLOMBIA,
                    desfase_servidor_horas=DESFASE_SERVIDOR
                )
                res = ejecutar_simulacion(df_limpio)
                
                print(f"\n📌 {p['nombre']} (Velas: {len(datos_crudos)})")
                if res:
                    print(f"   Operaciones: {res['Total']} | Win Rate: {res['Win_Rate']:.2f}% | Profit Factor: {res['Profit_Factor']:.2f}")
                    print(f"   Beneficio Neto: ${res['Beneficio_Neto']:,.2f} | Max Drawdown: ${res['Max_DD']:,.2f} ({res['Max_DD_Pct']:.2f}%)")
                else:
                    print("   ⚠️ Sin operaciones en este rango.")

        print("\n" + "=" * 95)

    mt5.shutdown()