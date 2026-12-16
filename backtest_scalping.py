import MetaTrader5 as mt5
import pandas as pd
import numpy as np
import math
import sys

# =====================================================================
# 1. CONEXIÓN SEGURA Y CALIBRACIÓN REAL DEL CONTRATO DE ORO (100 OZ)
# =====================================================================
def conectar_metatrader_seguro(login_id, password, server):
    print("Iniciando Laboratorio de Scalping (Etapa 4.1: Profit Lock + Desbloqueo de Ganadoras)...")
    if mt5.initialize():
        cuenta_actual = mt5.account_info()
        if cuenta_actual is not None and cuenta_actual.login == login_id:
            print(f"✅ Sesión activa detectada automáticamente en la cuenta {login_id} ({server}).")
            return True

    if password != "TuPasswordRealAqui":
        if mt5.login(login=login_id, password=password, server=server):
            print(f"✅ Conexión exitosa a la cuenta {login_id}.")
            return True
        else:
            print(f"❌ Error de login: {mt5.last_error()}")
            sys.exit()
    else:
        print("❌ No se detectó sesión activa. Abre MT5 o coloca tu PASSWORD real.")
        sys.exit()

def obtener_especificaciones_simbolo(symbol):
    info = mt5.symbol_info(symbol)
    if info is None:
        print(f"❌ El símbolo '{symbol}' no existe en el broker.")
        sys.exit()
    if not info.visible:
        mt5.symbol_select(symbol, True)

    tick = mt5.symbol_info_tick(symbol)
    precio_ref = float(tick.ask) if tick is not None and tick.ask > 0 else 4138.0

    margen_por_lote = mt5.order_calc_margin(mt5.ORDER_TYPE_BUY, symbol, 1.0, precio_ref)
    if margen_por_lote is None or margen_por_lote <= 0:
        margen_por_lote = 4138.0

    valor_1_usd_lote = mt5.order_calc_profit(mt5.ORDER_TYPE_BUY, symbol, 1.0, precio_ref, precio_ref + 1.0)
    if valor_1_usd_lote is None or valor_1_usd_lote <= 0:
        valor_1_usd_lote = float(info.trade_contract_size) if info.trade_contract_size > 0 else 100.0

    print(f"⚙️ Calibración {symbol} -> Precio Ref: ${precio_ref:,.2f} | "
          f"Valor $1.00 mov/lote: ${valor_1_usd_lote:,.2f} USD | Margen/lote: ${margen_por_lote:,.2f} USD")

    return {
        'point': info.point,
        'volume_min': info.volume_min,
        'volume_max': info.volume_max,
        'volume_step': info.volume_step,
        'margen_por_lote': margen_por_lote,
        'valor_1_usd_lote': valor_1_usd_lote
    }

def obtener_datos_masivos(symbol, timeframe, numero_velas):
    rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, numero_velas)
    if rates is None or len(rates) == 0:
        return None
    return rates

# =====================================================================
# 2. CAPAS MACRO H1 Y M15 (SIN LOOK-AHEAD BIAS)
# =====================================================================
def preparar_capas_macro(datos_h1, datos_m15):
    df_h1_out = None
    df_m15_out = None

    if datos_h1 is not None:
        df_h1 = pd.DataFrame(datos_h1)[['time', 'close']].copy()
        df_h1['time'] = pd.to_datetime(df_h1['time'], unit='s')
        ema21 = df_h1['close'].ewm(span=21, adjust=False).mean()
        ema89 = df_h1['close'].ewm(span=89, adjust=False).mean()
        ema200 = df_h1['close'].ewm(span=200, adjust=False).mean()

        df_h1['h1_alcista'] = ((df_h1['close'] > ema200) & (ema21 > ema89)).shift(1).fillna(False)
        df_h1['h1_bajista'] = ((df_h1['close'] < ema200) & (ema21 < ema89)).shift(1).fillna(False)
        df_h1_out = df_h1[['time', 'h1_alcista', 'h1_bajista']].sort_values('time')

    if datos_m15 is not None:
        df_m15 = pd.DataFrame(datos_m15)[['time', 'close']].copy()
        df_m15['time'] = pd.to_datetime(df_m15['time'], unit='s')
        ema21_m = df_m15['close'].ewm(span=21, adjust=False).mean()
        ema89_m = df_m15['close'].ewm(span=89, adjust=False).mean()
        ema200_m = df_m15['close'].ewm(span=200, adjust=False).mean()

        df_m15['m15_alcista'] = ((df_m15['close'] > ema200_m) & (ema21_m > ema89_m)).shift(1).fillna(False)
        df_m15['m15_bajista'] = ((df_m15['close'] < ema200_m) & (ema21_m < ema89_m)).shift(1).fillna(False)
        df_m15_out = df_m15[['time', 'm15_alcista', 'm15_bajista']].sort_values('time')

    return df_h1_out, df_m15_out

# =====================================================================
# 3. MOTOR DE CONFLUENCIA (OPCIÓN 3A-2) EN M5 Y M1
# =====================================================================
def procesar_indicadores_confluencia(datos_crudos, df_h1_macro, df_m15_macro,
                                     hora_inicio_col=1, hora_fin_col=11, desfase_servidor_horas=8):
    df = pd.DataFrame(datos_crudos)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    df = df.sort_values('time').reset_index(drop=True)

    if df_h1_macro is not None:
        df = pd.merge_asof(df, df_h1_macro, on='time', direction='backward')
    else:
        df['h1_alcista'] = True
        df['h1_bajista'] = True

    if df_m15_macro is not None:
        df = pd.merge_asof(df, df_m15_macro, on='time', direction='backward')
    else:
        df['m15_alcista'] = True
        df['m15_bajista'] = True

    cols_macro = ['h1_alcista', 'h1_bajista', 'm15_alcista', 'm15_bajista']
    df[cols_macro] = df[cols_macro].fillna(False)

    # Ventana Institucional: 01:00 AM a 11:00 AM Hora Colombia
    df['hora_colombia'] = (df['time'] - pd.Timedelta(hours=desfase_servidor_horas)).dt.hour
    filtro_horario = (df['hora_colombia'] >= hora_inicio_col) & (df['hora_colombia'] <= hora_fin_col)

    # Indicadores Base
    df['ema_21'] = df['close'].ewm(span=21, adjust=False).mean()
    df['ema_89'] = df['close'].ewm(span=89, adjust=False).mean()
    df['ema_300'] = df['close'].ewm(span=300, adjust=False).mean()

    delta = df['close'].diff()
    ganancia = delta.clip(lower=0)
    perdida = -1 * delta.clip(upper=0)
    rs = ganancia.ewm(alpha=1/14, adjust=False).mean() / perdida.ewm(alpha=1/14, adjust=False).mean().replace(0, 0.0001)
    df['rsi_14'] = 100 - (100 / (1 + rs))

    high_low = df['high'] - df['low']
    high_close = (df['high'] - df['close'].shift(1)).abs()
    low_close = (df['low'] - df['close'].shift(1)).abs()
    rango_verdadero = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    df['atr_14'] = rango_verdadero.ewm(alpha=1/14, adjust=False).mean()
    df['atr_sma_20'] = df['atr_14'].rolling(window=20).mean()
    volatilidad_activa = df['atr_14'] > df['atr_sma_20']

    # Geometría del Pullback + Ruptura sobre EMA 300 (Opción 3A-2)
    vela_1_bajista = df['close'].shift(1) < df['open'].shift(1)
    vela_2_bajista = df['close'].shift(2) < df['open'].shift(2)
    vela_1_alcista = df['close'].shift(1) > df['open'].shift(1)
    vela_2_alcista = df['close'].shift(2) > df['open'].shift(2)

    ruptura_alcista = (df['close'] > df['open']) & (df['close'] > df[['high']].shift(1).join(df[['high']].shift(2), lsuffix='_1', rsuffix='_2').max(axis=1))
    ruptura_bajista = (df['close'] < df['open']) & (df['close'] < df[['low']].shift(1).join(df[['low']].shift(2), lsuffix='_1', rsuffix='_2').min(axis=1))

    min_bloque_3 = pd.concat([df['low'], df['low'].shift(1), df['low'].shift(2)], axis=1).min(axis=1)
    max_bloque_3 = pd.concat([df['high'], df['high'].shift(1), df['high'].shift(2)], axis=1).max(axis=1)

    bloque_sobre_ema300 = (df['close'] > df['ema_300']) & (min_bloque_3 > df['ema_300'])
    bloque_bajo_ema300 = (df['close'] < df['ema_300']) & (max_bloque_3 < df['ema_300'])

    dist_sl_long = (df['close'] - min_bloque_3).abs()
    dist_sl_short = (max_bloque_3 - df['close']).abs()

    filtro_atr_long = (dist_sl_long >= 0.6 * df['atr_14']) & (dist_sl_long <= 3.0 * df['atr_14'])
    filtro_atr_short = (dist_sl_short >= 0.6 * df['atr_14']) & (dist_sl_short <= 3.0 * df['atr_14'])

    m2_long = vela_1_bajista & vela_2_bajista & ruptura_alcista & bloque_sobre_ema300 & filtro_atr_long
    m2_short = vela_1_alcista & vela_2_alcista & ruptura_bajista & bloque_bajo_ema300 & filtro_atr_short

    confluencia_long = m2_long & (df['ema_21'] > df['ema_89']) & (df['rsi_14'] > 50) & (df['rsi_14'] < 75) & volatilidad_activa
    confluencia_short = m2_short & (df['ema_21'] < df['ema_89']) & (df['rsi_14'] < 50) & (df['rsi_14'] > 25) & volatilidad_activa

    df['base_long'] = confluencia_long & filtro_horario
    df['base_short'] = confluencia_short & filtro_horario
    df['stop_loss'] = np.where(df['base_long'], min_bloque_3,
                      np.where(df['base_short'], max_bloque_3, np.nan))
    df['distancia_riesgo'] = (df['close'] - df['stop_loss']).abs()

    return df

# =====================================================================
# 4. SIMULADOR ETAPA 4.1: PROFIT LOCK (+0.25R) Y DISPARO TARDÍO (1.25R)
# =====================================================================
def ejecutar_simulacion_etapa4_1(df, specs, modo_direccion="L&S_BASE",
                                 trigger_be_rr=1.25, profit_lock_rr=0.25, ratio_rr=2.0,
                                 factor_racha=1.0, dist_min_sl_usd=2.0, mult_min_atr_sl=0.6,
                                 tope_max_lotes=5.0, slippage_puntos=5):
    CAPITAL_INICIAL = 100000.0
    RIESGO_BASE_USD = 1000.0
    LIMITE_MARGEN_LIBRE = CAPITAL_INICIAL * 0.85

    point = specs['point']
    valor_1_usd_lote = specs['valor_1_usd_lote']
    step = specs['volume_step']
    vol_min = specs['volume_min']
    vol_max = specs['volume_max']
    margen_1_lote = specs['margen_por_lote']

    if modo_direccion == "L&S_BASE":
        s_long = df['base_long'].values
        s_short = df['base_short'].values
    elif modo_direccion == "SOLO_COMPRAS":
        s_long = df['base_long'].values
        s_short = np.zeros(len(df), dtype=bool)
    elif modo_direccion == "MTF_H1":
        s_long = (df['base_long'] & df['h1_alcista']).values
        s_short = (df['base_short'] & df['h1_bajista']).values
    elif modo_direccion == "MTF_H1_M15":
        s_long = (df['base_long'] & df['h1_alcista'] & df['m15_alcista']).values
        s_short = (df['base_short'] & df['h1_bajista'] & df['m15_bajista']).values
    elif modo_direccion == "CAMALEON_SCALPING":
        # Compras libres en Confluencia + Ventas solo si H1 y M15 están bajistas
        s_long = df['base_long'].values
        s_short = (df['base_short'] & df['h1_bajista'] & df['m15_bajista']).values

    highs = df['high'].values
    lows = df['low'].values
    closes = df['close'].values
    spreads = df['spread'].values
    sls = df['stop_loss'].values
    dist_riesgo = df['distancia_riesgo'].values
    atrs = df['atr_14'].values

    trade_abierto = False
    en_profit_lock = False
    tipo_op = None
    precio_entrada = 0.0
    d_precio_activo = 0.0
    sl_activo = 0.0
    tp_activo = 0.0
    nivel_disparo_be = 0.0
    lotes_activos = 0.0
    riesgo_real_usd = 0.0
    costo_spread_trade_usd = 0.0

    perdidas_consecutivas = 0
    historial_trades = []

    for i in range(305, len(df)):
        if trade_abierto:
            if tipo_op == 'LONG':
                if lows[i] <= sl_activo:
                    if en_profit_lock:
                        ganancia_lock_bruta = riesgo_real_usd * profit_lock_rr
                        pnl_neto_lock = ganancia_lock_bruta - costo_spread_trade_usd
                        historial_trades.append({
                            'Resultado': 'PROFIT_LOCK',
                            'Lotes': lotes_activos,
                            'Costo_Spread_USD': costo_spread_trade_usd,
                            'PnL_Real_USD': pnl_neto_lock
                        })
                        perdidas_consecutivas = 0  # Un Profit Lock positivo resetea la racha negativa
                    else:
                        historial_trades.append({
                            'Resultado': 'PERDIDA',
                            'Lotes': lotes_activos,
                            'Costo_Spread_USD': costo_spread_trade_usd,
                            'PnL_Real_USD': -riesgo_real_usd - costo_spread_trade_usd
                        })
                        perdidas_consecutivas += 1
                    trade_abierto = False
                    continue

                if highs[i] >= tp_activo:
                    ganancia_bruta = riesgo_real_usd * ratio_rr
                    historial_trades.append({
                        'Resultado': 'GANANCIA',
                        'Lotes': lotes_activos,
                        'Costo_Spread_USD': costo_spread_trade_usd,
                        'PnL_Real_USD': ganancia_bruta - costo_spread_trade_usd
                    })
                    perdidas_consecutivas = 0
                    trade_abierto = False
                    continue

                if (trigger_be_rr > 0) and (not en_profit_lock) and (highs[i] >= nivel_disparo_be):
                    en_profit_lock = True
                    sl_activo = precio_entrada + (d_precio_activo * profit_lock_rr)

            elif tipo_op == 'SHORT':
                if highs[i] >= sl_activo:
                    if en_profit_lock:
                        ganancia_lock_bruta = riesgo_real_usd * profit_lock_rr
                        pnl_neto_lock = ganancia_lock_bruta - costo_spread_trade_usd
                        historial_trades.append({
                            'Resultado': 'PROFIT_LOCK',
                            'Lotes': lotes_activos,
                            'Costo_Spread_USD': costo_spread_trade_usd,
                            'PnL_Real_USD': pnl_neto_lock
                        })
                        perdidas_consecutivas = 0
                    else:
                        historial_trades.append({
                            'Resultado': 'PERDIDA',
                            'Lotes': lotes_activos,
                            'Costo_Spread_USD': costo_spread_trade_usd,
                            'PnL_Real_USD': -riesgo_real_usd - costo_spread_trade_usd
                        })
                        perdidas_consecutivas += 1
                    trade_abierto = False
                    continue

                if lows[i] <= tp_activo:
                    ganancia_bruta = riesgo_real_usd * ratio_rr
                    historial_trades.append({
                        'Resultado': 'GANANCIA',
                        'Lotes': lotes_activos,
                        'Costo_Spread_USD': costo_spread_trade_usd,
                        'PnL_Real_USD': ganancia_bruta - costo_spread_trade_usd
                    })
                    perdidas_consecutivas = 0
                    trade_abierto = False
                    continue

                if (trigger_be_rr > 0) and (not en_profit_lock) and (lows[i] <= nivel_disparo_be):
                    en_profit_lock = True
                    sl_activo = precio_entrada - (d_precio_activo * profit_lock_rr)

            continue

        if s_long[i] or s_short[i]:
            d_precio = dist_riesgo[i]
            atr_actual = atrs[i]
            if np.isnan(d_precio) or d_precio <= 0 or np.isnan(atr_actual):
                continue

            umbral_min_sl = max(dist_min_sl_usd, mult_min_atr_sl * atr_actual)
            if d_precio < umbral_min_sl:
                continue

            perdida_por_lote = d_precio * valor_1_usd_lote
            if perdida_por_lote <= 0:
                continue

            riesgo_actual_usd = RIESGO_BASE_USD
            if perdidas_consecutivas >= 2:
                riesgo_actual_usd = RIESGO_BASE_USD * factor_racha

            vol_calc = riesgo_actual_usd / perdida_por_lote
            vol_final = math.floor(vol_calc / step) * step
            vol_final = max(vol_min, min(vol_final, vol_max))

            if (vol_final * margen_1_lote) > LIMITE_MARGEN_LIBRE:
                vol_final = math.floor((LIMITE_MARGEN_LIBRE / margen_1_lote) / step) * step

            if vol_final > tope_max_lotes:
                vol_final = tope_max_lotes

            vol_final = round(vol_final, 2)
            if vol_final < vol_min:
                continue

            riesgo_efectivo = vol_final * perdida_por_lote
            puntos_friccion = spreads[i] + slippage_puntos
            distancia_spread_usd = puntos_friccion * point
            costo_spread_total = vol_final * (distancia_spread_usd * valor_1_usd_lote)

            trade_abierto = True
            en_profit_lock = False
            tipo_op = 'LONG' if s_long[i] else 'SHORT'
            precio_entrada = closes[i]
            d_precio_activo = d_precio
            sl_activo = sls[i]

            if tipo_op == 'LONG':
                tp_activo = precio_entrada + (d_precio * ratio_rr)
                nivel_disparo_be = precio_entrada + (d_precio * trigger_be_rr)
            else:
                tp_activo = precio_entrada - (d_precio * ratio_rr)
                nivel_disparo_be = precio_entrada - (d_precio * trigger_be_rr)

            lotes_activos = vol_final
            riesgo_real_usd = riesgo_efectivo
            costo_spread_trade_usd = costo_spread_total

    if not historial_trades:
        return None

    df_res = pd.DataFrame(historial_trades)
    total_ops = len(df_res)
    ganadas = len(df_res[df_res['Resultado'] == 'GANANCIA'])
    locks = len(df_res[df_res['Resultado'] == 'PROFIT_LOCK'])
    perdidas = len(df_res[df_res['Resultado'] == 'PERDIDA'])

    wr_positivo = ((ganadas + locks) / total_ops) * 100.0 if total_ops > 0 else 0.0

    costo_total_spread = df_res['Costo_Spread_USD'].sum()
    bruto_pos_real = df_res[df_res['PnL_Real_USD'] > 0]['PnL_Real_USD'].sum()
    bruto_neg_real = abs(df_res[df_res['PnL_Real_USD'] < 0]['PnL_Real_USD'].sum())
    neto_real = df_res['PnL_Real_USD'].sum()
    pf_real = bruto_pos_real / bruto_neg_real if bruto_neg_real > 0 else bruto_pos_real

    cap_acum = CAPITAL_INICIAL + df_res['PnL_Real_USD'].cumsum()
    cap_max = np.maximum(CAPITAL_INICIAL, cap_acum.cummax())
    dd_real_usd = (cap_max - cap_acum).max()
    dd_real_pct = (dd_real_usd / CAPITAL_INICIAL) * 100.0

    return {
        'Total_Ops': total_ops,
        'Ganadas_TP': ganadas,
        'Profit_Locks': locks,
        'Perdidas': perdidas,
        'WR_Positivo': wr_positivo,
        'Lote_Prom': df_res['Lotes'].mean(),
        'Costo_Spread': costo_total_spread,
        'PF_Real': pf_real,
        'Neto_Real': neto_real,
        'DD_Real_Pct': dd_real_pct
    }

# =====================================================================
# 5. EJECUCIÓN DEL LABORATORIO (ETAPA 4.1: REFINAMIENTO QUIRÚRGICO)
# =====================================================================
if __name__ == "__main__":
    NUMERO_CUENTA = 5057029126
    PASSWORD = "TuPasswordRealAqui"
    SERVIDOR = "MetaQuotes-Demo"

    SIMBOLO = "XAUUSD"
    VELAS_A_PEDIR = 1000  # Prueba con 100000, 10000 y 1000000

    SLIPPAGE_PUNTOS = 5
    TOPE_MAX_LOTES = 5.0
    DIST_MIN_SL_M5_USD = 2.50
    DIST_MIN_SL_M1_USD = 1.50

    conectar_metatrader_seguro(NUMERO_CUENTA, PASSWORD, SERVIDOR)
    specs = obtener_especificaciones_simbolo(SIMBOLO)

    print("Descargando capas Macro H1 y M15...")
    datos_h1 = obtener_datos_masivos(SIMBOLO, mt5.TIMEFRAME_H1, 130000)
    datos_m15 = obtener_datos_masivos(SIMBOLO, mt5.TIMEFRAME_M15, 500000)
    df_h1_macro, df_m15_macro = preparar_capas_macro(datos_h1, datos_m15)

    pruebas = [
        {"nombre": "M5 | OPCIÓN 3A-2 (CONFLUENCIA + EMA 300)", "tf": mt5.TIMEFRAME_M5, "min_sl": DIST_MIN_SL_M5_USD},
        {"nombre": "M1 | OPCIÓN 3A-2 (CONFLUENCIA + EMA 300)", "tf": mt5.TIMEFRAME_M1, "min_sl": DIST_MIN_SL_M1_USD},
    ]

    # (modo_dir, trigger_be, profit_lock, ratio_rr, factor_racha, etiqueta)
    configuraciones_4_1 = [
        ("SOLO_COMPRAS",      1.25, 0.25, 2.0, 0.75, "1. SOLO COMPRAS | Trigger 1.25R -> Lock +0.25R | TP 2.0R | Racha 75%"),
        ("MTF_H1",            1.25, 0.25, 2.0, 0.75, "2. MTF H1 EMA200 | Trigger 1.25R -> Lock +0.25R | TP 2.0R | Racha 75%"),
        ("MTF_H1_M15",        1.25, 0.25, 2.0, 1.00, "3. DOBLE ESCUDO H1+M15 | Trigger 1.25R -> Lock +0.25R | TP 2.0R | Sin Freno"),
        ("CAMALEON_SCALPING", 1.25, 0.25, 2.0, 0.75, "4. CAMALEÓN SCALPING (Long Libre + Short H1/M15) | Lock +0.25R | TP 2.0R"),
        ("MTF_H1_M15",        1.00, 0.20, 1.5, 0.75, "5. TP ACELERADO 1.5R (H1+M15) | Trigger 1.0R -> Lock +0.20R | TP 1.5R"),
        ("L&S_BASE",          1.25, 0.25, 2.0, 0.75, "6. L&S CONFLUENCIA PURA | Trigger 1.25R -> Lock +0.25R | TP 2.0R"),
    ]

    cache_datos = {}
    print("\n" + "=" * 110)
    print(f"🔬 AUDITORÍA ETAPA 4.1 (PROFIT LOCK + DESBLOQUEO DE GANADORAS) | {SIMBOLO} | VELAS: {VELAS_A_PEDIR:,}")
    print("=" * 110)

    for p in pruebas:
        tf = p["tf"]
        if tf not in cache_datos:
            cache_datos[tf] = obtener_datos_masivos(SIMBOLO, tf, VELAS_A_PEDIR)

        datos = cache_datos[tf]
        if datos is None:
            continue

        df_proc = procesar_indicadores_confluencia(datos, df_h1_macro, df_m15_macro)

        print(f"\n📌 {p['nombre']} (Velas evaluadas: {len(datos):,})")
        print("-" * 110)

        for modo_dir, trig_be, p_lock, rr, f_racha, etiqueta in configuraciones_4_1:
            res = ejecutar_simulacion_etapa4_1(
                df_proc, specs, modo_direccion=modo_dir,
                trigger_be_rr=trig_be, profit_lock_rr=p_lock, ratio_rr=rr, factor_racha=f_racha,
                dist_min_sl_usd=p["min_sl"], tope_max_lotes=TOPE_MAX_LOTES, slippage_puntos=SLIPPAGE_PUNTOS
            )
            if res:
                cumple = "🟢 CUMPLE META INSTITUCIONAL" if (res['PF_Real'] >= 1.35 and res['DD_Real_Pct'] < 20.0) else ""
                print(f"  [{etiqueta}] {cumple}")
                print(f"     Ops: {res['Total_Ops']:,} (TP Completo: {res['Ganadas_TP']} | Profit Lock: {res['Profit_Locks']} | Perdidas: {res['Perdidas']}) "
                      f"| Trades en Verde: {res['WR_Positivo']:.2f}% | Lote Prom: {res['Lote_Prom']:.2f}")
                print(f"     👉 Real (Post-Spread) -> PF Real: {res['PF_Real']:.2f} | Spread: -${res['Costo_Spread']:,.2f} | "
                      f"Beneficio Neto Real: ${res['Neto_Real']:,.2f} | Max DD Real: {res['DD_Real_Pct']:.2f}%")
            else:
                print(f"  [{etiqueta}]: ⚠️ Sin operaciones.")

    print("\n" + "=" * 110)
    print("✅ Etapa 4.1 finalizada. Sesión de MetaTrader 5 intacta para main.py.")