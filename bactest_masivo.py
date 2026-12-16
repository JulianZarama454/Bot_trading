import MetaTrader5 as mt5
import pandas as pd
import numpy as np
from datetime import datetime
import sys

# --- 1. CONEXIÓN AL BROKER ---
def conectar_metatrader(login_id, password, server):
    print("Iniciando MetaTrader 5 en modo Backtest...")
    if not mt5.initialize():
        print(f"Error crítico al inicializar: {mt5.last_error()}")
        sys.exit()

    if mt5.login(login=login_id, password=password, server=server):
        print("✅ Conexión exitosa al broker.")
    else:
        print(f"❌ Error de login: {mt5.last_error()}")
        mt5.shutdown()
        sys.exit()

# --- 2. DESCARGA MASIVA DE DATOS ---
def obtener_datos_masivos(symbol, timeframe, numero_velas):
    print(f"\nSolicitando {numero_velas} velas históricas de {symbol} al servidor...")
    rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, numero_velas)
    if rates is None or len(rates) == 0:
        print(f"❌ Error al descargar datos. Código: {mt5.last_error()}")
        return None
    print(f"✅ El broker entregó un máximo histórico de {len(rates)} velas.")
    return rates

# --- 3. MOTOR MATEMÁTICO DE LA ESTRATEGIA ---
def procesar_datos(datos_crudos):
    print("Procesando matriz de datos y calculando indicadores...")
    df = pd.DataFrame(datos_crudos)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    df = df.drop(columns=['real_volume', 'spread'])
    
    # Indicadores y Tendencia
    df['ema_100'] = df['close'].ewm(span=300, adjust=False).mean()
    df['tendencia_alcista'] = df['close'] > df['ema_100']
    df['tendencia_bajista'] = df['close'] < df['ema_100']
    
    # Pullbacks
    df['vela_bajista'] = (df['close'] < df['close'].shift(1)).astype(int)
    df['vela_alcista'] = (df['close'] > df['close'].shift(1)).astype(int)
    df['pullback_long'] = (df['vela_bajista'].rolling(window=2).sum() == 2) & df['tendencia_alcista']
    df['pullback_short'] = (df['vela_alcista'].rolling(window=2).sum() == 2) & df['tendencia_bajista']
    
    # Niveles Estructurales
    df['resistencia_pullback'] = df['high'].shift(1).rolling(window=3).max()
    df['soporte_pullback'] = df['low'].shift(1).rolling(window=3).min()
    
    # Fuerza de la vela
    df['cuerpo_vela'] = abs(df['close'] - df['open'])
    df['rango_vela'] = df['high'] - df['low']
    df['rango_vela'] = df['rango_vela'].replace(0, 0.0001)
    
    # Señales de Entrada
    df['senal_long'] = (df['close'] > df['resistencia_pullback']) & \
                       (df['cuerpo_vela'] > 0.5 * df['rango_vela']) & \
                       (df['pullback_long'].shift(1) | df['pullback_long'].shift(2)) & \
                       (df['low'] > df['ema_100'])

    df['senal_short'] = (df['close'] < df['soporte_pullback']) & \
                        (df['cuerpo_vela'] > 0.5 * df['rango_vela']) & \
                        (df['pullback_short'].shift(1) | df['pullback_short'].shift(2)) & \
                        (df['high'] < df['ema_100'])
    
    # Stop Loss y Take Profit
    df['stop_loss'] = np.nan
    df.loc[df['senal_long'] == True, 'stop_loss'] = df['soporte_pullback']
    df.loc[df['senal_short'] == True, 'stop_loss'] = df['resistencia_pullback']
    
    RATIO_RR = 2.0 
    df['distancia_riesgo'] = abs(df['close'] - df['stop_loss'])
    
    df['take_profit'] = np.nan
    df.loc[df['senal_long'] == True, 'take_profit'] = df['close'] + (df['distancia_riesgo'] * RATIO_RR)
    df.loc[df['senal_short'] == True, 'take_profit'] = df['close'] - (df['distancia_riesgo'] * RATIO_RR)
    
    return df

if __name__ == "__main__":
    
    ## --- TUS CREDENCIALES AQUI --- ##
    NUMERO_CUENTA = 5057029126
    PASSWORD = "O!P1HpPe" # <-- Pon tu contraseña real aquí
    SERVIDOR = "MetaQuotes-Demo"
    ## ----------------------------- ##
    
    conectar_metatrader(NUMERO_CUENTA, PASSWORD, SERVIDOR)
    
    SIMBOLO_OBJETIVO = "XAUUSD"
    TIMEFRAME = mt5.TIMEFRAME_H1
    VELAS_A_PEDIR = 400  # 1 millón de velas solicitadas
    
    datos_crudos = obtener_datos_masivos(SIMBOLO_OBJETIVO, TIMEFRAME, VELAS_A_PEDIR)
    
    if datos_crudos is not None:
        df_limpio = procesar_datos(datos_crudos)
        
        print("\n--- INICIANDO SIMULACIÓN DE BACKTESTING ---")
        
        # --- MOTOR DEL TIEMPO ---
        trade_abierto = False
        tipo_operacion = None
        sl_activo = 0.0
        tp_activo = 0.0
        fecha_entrada = None
        precio_entrada = 0.0
        
        historial_trades = []
        
        for index, row in df_limpio.iterrows():
            if pd.isna(row['ema_100']) or index < 5:
                continue
            
            # 1. GESTIÓN DE LA POSICIÓN ACTIVA
            if trade_abierto:
                if tipo_operacion == 'LONG':
                    if row['low'] <= sl_activo:
                        historial_trades.append({'Tipo': 'LONG', 'Entrada': fecha_entrada, 'Salida': row['time'], 'Precio_In': precio_entrada, 'Precio_Out': sl_activo, 'Resultado': 'PERDIDA'})
                        trade_abierto = False
                    elif row['high'] >= tp_activo:
                        historial_trades.append({'Tipo': 'LONG', 'Entrada': fecha_entrada, 'Salida': row['time'], 'Precio_In': precio_entrada, 'Precio_Out': tp_activo, 'Resultado': 'GANANCIA'})
                        trade_abierto = False
                        
                elif tipo_operacion == 'SHORT':
                    if row['high'] >= sl_activo:
                        historial_trades.append({'Tipo': 'SHORT', 'Entrada': fecha_entrada, 'Salida': row['time'], 'Precio_In': precio_entrada, 'Precio_Out': sl_activo, 'Resultado': 'PERDIDA'})
                        trade_abierto = False
                    elif row['low'] <= tp_activo:
                        historial_trades.append({'Tipo': 'SHORT', 'Entrada': fecha_entrada, 'Salida': row['time'], 'Precio_In': precio_entrada, 'Precio_Out': tp_activo, 'Resultado': 'GANANCIA'})
                        trade_abierto = False
                continue 

            # 2. BÚSQUEDA DE SEÑALES (SI NO HAY TRADE ABIERTO)
            if not trade_abierto:
                if row['senal_long'] == True:
                    trade_abierto = True
                    tipo_operacion = 'LONG'
                    sl_activo = row['stop_loss']
                    tp_activo = row['take_profit']
                    fecha_entrada = row['time']
                    precio_entrada = row['close']
                    
                elif row['senal_short'] == True:
                    trade_abierto = True
                    tipo_operacion = 'SHORT'
                    sl_activo = row['stop_loss']
                    tp_activo = row['take_profit']
                    fecha_entrada = row['time']
                    precio_entrada = row['close']
                    
        # --- CÁLCULO DE MÉTRICAS INSTITUCIONALES ---
        df_trades = pd.DataFrame(historial_trades)
        
        if not df_trades.empty:
            total_trades = len(df_trades)
            ganancias = len(df_trades[df_trades['Resultado'] == 'GANANCIA'])
            perdidas = len(df_trades[df_trades['Resultado'] == 'PERDIDA'])
            win_rate = (ganancias / total_trades) * 100 if total_trades > 0 else 0.0
            
            RIESGO_USD = 1000
            RATIO_RR = 2.0
            
            df_trades['Ganancia_USD'] = df_trades['Resultado'].apply(lambda x: RIESGO_USD * RATIO_RR if x == 'GANANCIA' else -RIESGO_USD)
            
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
            
            print(f"\n✅ BACKTEST FINALIZADO. Rango evaluado: {df_limpio['time'].iloc[0]} a {df_limpio['time'].iloc[-1]}")
            print("\n--- MÉTRICAS FINANCIERAS ---")
            print(f"Total Operaciones: {total_trades}")
            print(f"Win Rate:          {win_rate:.2f}%")
            print(f"Profit Factor:     {profit_factor:.2f}")
            print(f"Beneficio Neto:    ${beneficio_neto:,.2f}")
            print(f"Maximum Drawdown:  ${max_drawdown:,.2f} ({max_drawdown_pct:.2f}%)")
        else:
            print("\n⚠️ El backtest no encontró operaciones en este periodo.")
            
    mt5.shutdown()