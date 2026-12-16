import MetaTrader5 as mt5
import pandas as pd
import numpy as np
from datetime import datetime
import time
import sys

# --- 1. CONEXIÓN INTELIGENTE AL BROKER (EVITA ERROR -6) ---
def conectar_metatrader(login_id, password, server):
    print("Iniciando MetaTrader 5 en modo Laboratorio (Filtro Horario 1 AM - 11 AM)...")
    mt5.shutdown()
    time.sleep(1)

    if not mt5.initialize():
        print(f"❌ Error crítico al inicializar: {mt5.last_error()}")
        print("👉 SOLUCIÓN: Abre tu ventana de MetaTrader 5, haz doble clic en tu cuenta 5057029126 y dale Aceptar.")
        sys.exit()

    # Verificamos si MetaTrader 5 ya tiene tu cuenta conectada para no desconectarla por error
    cuenta_actual = mt5.account_info()
    if cuenta_actual is not None and cuenta_actual.login == login_id:
        print(f"✅ Sesión activa detectada automáticamente en la cuenta {login_id}.")
        return

    # Solo intenta hacer login manual si pusiste tu contraseña real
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
        print(f"❌ El símbolo '{symbol}' no existe en tu broker.")
        return False
    if not symbol_info.visible:
        if not mt5.symbol_select(symbol, True):
            return False
    return True

# --- 2. DESCARGA MASIVA DE DATOS (POR RANGO DE FECHAS) ---
def obtener_datos_por_fecha(symbol, timeframe, fecha_inicio, fecha_fin):
    rates = mt5.copy_rates_range(symbol, timeframe, fecha_inicio, fecha_fin)
    if rates is None or len(rates) == 0:
        print(f"❌ Error al descargar datos. Código: {mt5.last_error()}")
        return None
    return rates

# --- 3. MOTOR MATEMÁTICO CON FILTRO DE HORARIO ---
def procesar_datos(datos_crudos, tipo_estrategia=1, solo_compras=False, ratio_rr=2.0, mult_atr_sl=2.0,
                   usar_filtro_horario=True, hora_inicio_col=1, hora_fin_col=11, desfase_servidor_horas=8):
    df = pd.DataFrame(datos_crudos)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    df = df.drop(columns=['real_volume', 'spread'])

    # Convertimos la hora grabada en la vela del servidor (GMT+3) a Hora Colombia (UTC-5)
    df['hora_colombia'] = (df['time'] - pd.Timedelta(hours=desfase_servidor_horas)).dt.hour

    if usar_filtro_horario:
        filtro_horario = (df['hora_colombia'] >= hora_inicio_col) & (df['hora_colombia'] <= hora_fin_col)
    else:
        filtro_horario = True

    # A. Cálculo del ATR (14) y su Media de 20 periodos
    high_low = df['high'] - df['low']
    high_close = (df['high'] - df['close'].shift(1)).abs()
    low_close = (df['low'] - df['close'].shift(1)).abs()
    rango_verdadero = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    
    df['atr_14'] = rango_verdadero.ewm(alpha=1/14, adjust=False).mean()
    df['atr_sma_20'] = df['atr_14'].rolling(window=20).mean()

    if tipo_estrategia == 1:
        # ESTRATEGIA 1 (Videos 1 y 9): EMA 21 + EMA 89 + RSI(14) + Filtro ATR
        df['ema_21'] = df['close'].ewm(span=21, adjust=False).mean()
        df['ema_89'] = df['close'].ewm(span=89, adjust=False).mean()

        delta = df['close'].diff()
        ganancia = delta.clip(lower=0)
        perdida = -1 * delta.clip(upper=0)
        media_ganancia = ganancia.ewm(alpha=1/14, adjust=False).mean()
        media_perdida = perdida.ewm(alpha=1/14, adjust=False).mean()
        rs = media_ganancia / media_perdida.replace(0, 0.0001)
        df['rsi_14'] = 100 - (100 / (1 + rs))

        volatilidad_activa = df['atr_14'] > df['atr_sma_20']

        df['senal_long'] = (df['ema_21'] > df['ema_89']) & \
                           (df['rsi_14'] > 55) & (df['rsi_14'] < 75) & \
                           volatilidad_activa & filtro_horario

        if solo_compras:
            df['senal_short'] = False
        else:
            df['senal_short'] = (df['ema_21'] < df['ema_89']) & \
                                (df['rsi_14'] < 45) & (df['rsi_14'] > 25) & \
                                volatilidad_activa & filtro_horario

    elif tipo_estrategia == 2:
        # ESTRATEGIA 2 (Video 4): Ruptura de Canales de Donchian (20 periodos)
        df['techo_donchian'] = df['high'].shift(1).rolling(window=20).max()
        df['piso_donchian'] = df['low'].shift(1).rolling(window=20).min()
        
        df['senal_long'] = (df['close'] > df['techo_donchian']) & filtro_horario
        df['senal_short'] = False if solo_compras else ((df['close'] < df['piso_donchian']) & filtro_horario)

    # B. Cálculo de Stop Loss y Take Profit basados en el ATR
    df['stop_loss'] = np.nan
    df.loc[df['senal_long'] == True, 'stop_loss'] = df['close'] - (df['atr_14'] * mult_atr_sl)
    df.loc[df['senal_short'] == True, 'stop_loss'] = df['close'] + (df['atr_14'] * mult_atr_sl)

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
        if pd.isna(row['atr_sma_20']) or index < 100:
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
    
    ## --- 1. TUS CREDENCIALES AQUI --- ##
    NUMERO_CUENTA = 5057029126
    PASSWORD = "TuPasswordRealAqui"  
    SERVIDOR = "MetaQuotes-Demo"
    ## -------------------------------- ##

    SIMBOLO_OBJETIVO = "XAUUSD"
    
    # NUEVO: Definir el rango de fechas exacto (Año, Mes, Día)
    FECHA_INICIO = datetime(2025, 1, 1) 
    FECHA_FIN = datetime(2026, 1, 1)

    # --- CONFIGURACIÓN DEL FILTRO HORARIO (1:00 AM a 11:00 AM COLOMBIA) ---
    USAR_FILTRO_HORARIO = True
    HORA_INICIO_COLOMBIA = 1   
    HORA_FIN_COLOMBIA = 11     
    DESFASE_SERVIDOR = 8       

    conectar_metatrader(NUMERO_CUENTA, PASSWORD, SERVIDOR)

    if verificar_simbolo(SIMBOLO_OBJETIVO):
        pruebas = [
            {"nombre": "PRUEBA 1: EMA 21/89 + RSI (H1) | Compras y Ventas", "tf": mt5.TIMEFRAME_H1,  "est": 1, "solo_long": False},
            {"nombre": "PRUEBA 2: EMA 21/89 + RSI (H4) | Solo Compras",     "tf": mt5.TIMEFRAME_H4,  "est": 1, "solo_long": True},
            {"nombre": "PRUEBA 3: Donchian (M15)       | Solo Compras",     "tf": mt5.TIMEFRAME_M15, "est": 2, "solo_long": True},
            {"nombre": "PRUEBA 4: Donchian (M15)       | Compras y Ventas", "tf": mt5.TIMEFRAME_M15, "est": 2, "solo_long": False},
            {"nombre": "PRUEBA 5: EMA 21/89 + RSI (H1) | Solo Compras",     "tf": mt5.TIMEFRAME_H1,  "est": 1, "solo_long": True},
            {"nombre": "PRUEBA 6: Donchian (M5)       | Solo Compras",     "tf": mt5.TIMEFRAME_M5, "est": 2, "solo_long": True},
            {"nombre": "PRUEBA 7: Donchian (M5)       | Compras y Ventas", "tf": mt5.TIMEFRAME_M5, "est": 2, "solo_long": False},
            {"nombre": "PRUEBA 8: EMA 21/89 + RSI (M5) | Solo Compras",     "tf": mt5.TIMEFRAME_M5,  "est": 1, "solo_long": True},
            {"nombre": "PRUEBA 9: EMA 21/89 + RSI (M5) | Compras y Ventas", "tf": mt5.TIMEFRAME_M5,  "est": 1, "solo_long": False},

            {"nombre": "PRUEBA 10: Donchian (M1)       | Solo Compras",     "tf": mt5.TIMEFRAME_M1, "est": 2, "solo_long": True},
            {"nombre": "PRUEBA 11: Donchian (M1)       | Compras y Ventas", "tf": mt5.TIMEFRAME_M1, "est": 2, "solo_long": False},
            {"nombre": "PRUEBA 12: EMA 21/89 + RSI (M1) | Solo Compras",     "tf": mt5.TIMEFRAME_M1,  "est": 1, "solo_long": True},
            {"nombre": "PRUEBA 13: EMA 21/89 + RSI (M1) | Compras y Ventas", "tf": mt5.TIMEFRAME_M1,  "est": 1, "solo_long": False},
        ]

        cache_datos = {}

        print(f"\n🕒 EJECUTANDO PRUEBAS DEL {FECHA_INICIO.strftime('%Y-%m-%d')} AL {FECHA_FIN.strftime('%Y-%m-%d')}")
        print("=" * 85)

        for p in pruebas:
            tf = p["tf"]
            if tf not in cache_datos:
                # AQUÍ LLAMAMOS A LA NUEVA FUNCIÓN CON LAS FECHAS
                cache_datos[tf] = obtener_datos_por_fecha(SIMBOLO_OBJETIVO, tf, FECHA_INICIO, FECHA_FIN)
            
            datos_crudos = cache_datos[tf]
            if datos_crudos is not None:
                df_limpio = procesar_datos(
                    datos_crudos,
                    tipo_estrategia=p["est"],
                    solo_compras=p["solo_long"],
                    usar_filtro_horario=USAR_FILTRO_HORARIO,
                    hora_inicio_col=HORA_INICIO_COLOMBIA,
                    hora_fin_col=HORA_FIN_COLOMBIA,
                    desfase_servidor_horas=DESFASE_SERVIDOR
                )
                res = ejecutar_simulacion(df_limpio)
                
                print(f"\n📌 {p['nombre']} (Velas analizadas en este año: {len(datos_crudos)})")
                if res:
                    print(f"   Operaciones: {res['Total']} | Win Rate: {res['Win_Rate']:.2f}% | Profit Factor: {res['Profit_Factor']:.2f}")
                    print(f"   Beneficio Neto: ${res['Beneficio_Neto']:,.2f} | Max Drawdown: ${res['Max_DD']:,.2f} ({res['Max_DD_Pct']:.2f}%)")
                else:
                    print("   ⚠️ Sin operaciones en este rango horario.")

        print("\n" + "=" * 85)

    mt5.shutdown()