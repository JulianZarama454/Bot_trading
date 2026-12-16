🦎 Bot de Trading Algorítmico en Oro (XAUUSD) — Python & MetaTrader 5

Sistema cuantitativo de trading algorítmico desarrollado en Python e integrado de forma nativa con MetaTrader 5 (MT5) para operar Oro (XAUUSD).

El proyecto combina un bot de producción en tiempo real basado en la arquitectura híbrida Camaleón 3 (H1) junto con un laboratorio de backtesting institucional para pruebas masivas, validación multi-temporalidad (MTF) y simulación de costos reales de mercado (spread, slippage y margen).

📁 Estructura del Proyecto

bot_trading/
├── bot_forex_env/          # Entorno virtual de Python (dependencias aisladas)
├── main.py                 # 🚀 Bot de Producción en vivo (Arquitectura Camaleón 3 - H1)
├── backtest_scalping.py    # 🔬 Laboratorio de Scalping M5/M1 (MTF, Spread Real y Profit Lock)
├── backtest_videos.py      # 🧪 Laboratorio Camaleón (Comparativa 1B, 2A y Camaleón 1-3)
├── backtest_videos_dos.py  # 📅 Simulador por rango de fechas (EMA 21/89 + RSI vs. Donchian)
├── bactest_masivo.py       # 📊 Simulador histórico base (Pullback + EMA 300 en H1)
├── backtest.py             # 🗂️ Versión base del motor de Forward Testing (Sprint 6 - EMA 100)
└── bot_execution.log       # 📝 Registro institucional (telemetría, señales y reconexiones)


🧠 Arquitectura del Bot en Producción (main.py)

El script principal ejecuta la estrategia Camaleón 3 (Fusión Total H1) sobre XAUUSD, diseñada para adaptarse tanto a la liquidez de las sesiones como a la tendencia macro:

1. Motores de Señales

Motor 1 — Impulso (Camaleon3_M1_Impulso):

Tendencia: EMA 21 > EMA 89 (compras) o EMA 21 < EMA 89 (ventas), alineado con el escudo macro de la EMA 300.

Momentum: RSI(14) entre 55 y 75 para compras, o entre 25 y 45 para ventas.

Volatilidad: ATR(14) > SMA(20) del ATR.

Stop Loss: Dinámico basado en 2.0 * ATR(14).

Motor 2 — Pullback Estructural (Camaleon3_M2_Pullback):

Detecta retrocesos de 2 velas consecutivas en contra de la tendencia macro (EMA 300).

Dispara al cierre de una vela fuerte (cuerpo > 50% del rango) que rompe el máximo/mínimo de las últimas 3 velas.

Stop Loss: Estructural en el soporte/resistencia del pullback, validado dentro de un rango sano (0.5 * ATR a 3.0 * ATR).

2. Conmutación Horaria Inteligente (Hora Colombia UTC-5)

El bot convierte automáticamente la hora del servidor del broker (GMT+3, desfase de 8 horas) a hora local:

01:00 AM – 11:00 AM (Londres + Nueva York): Opera en Modo 1B (Compras y Ventas) aprovechando la alta liquidez institucional.

11:00 AM – 01:00 AM (Tarde y Sesión Asiática): Cambia automáticamente a Modo 1A (Solo Compras) para evitar ventas falsas en contra del sesgo estructural del Oro.

Filtro de Protección (horario_permitido): Bloquea nuevas entradas durante fines de semana y en la ventana de Rollover (16:00 a 18:00 hora local) para evitar spreads extremos.

3. Gestión de Riesgo y Blindajes Operativos

Lotaje Dinámico (1% de Riesgo): Calcula el volumen exacto según el balance actual y la distancia al Stop Loss, buscando un Ratio Riesgo/Beneficio de 1:2.

Escudo de Margen (Anti-Error 10019): Verifica el margen requerido mediante mt5.order_calc_margin() y recorta automáticamente el lotaje si supera el 85% del margen libre.

Aislamiento de Terminal y Reconexión: Se conecta a una ruta dedicada de terminal64.exe verificando el número de cuenta Demo, con limpieza de tuberías IPC (mt5.shutdown()) y reconexión automática ante caídas de red.

Control de Exposición: Permite un máximo de 1 operación abierta a la vez en XAUUSD (identificada con magic_number = 1003).

🔬 Laboratorio de Backtesting

backtest_scalping.py (Etapa 4.1): Motor avanzado para M5 y M1 que incorpora capas macro Multi-Temporalidad (H1 y M15) sin look-ahead bias (pd.merge_asof), calibración real del contrato de Oro (100 oz), descuento exacto del spread histórico + slippage, límite máximo de lotes (5.0), freno de riesgo tras rachas perdedoras y gestión dinámica con Profit Lock (+0.25R al alcanzar 1.25R).

backtest_videos.py: Compara en una sola ejecución las arquitecturas Base (1B y 2A) frente a las variantes Camaleón 1, 2 y 3.

backtest_videos_dos.py: Permite auditar estrategias de EMA 21/89 + RSI y Canales de Donchian en rangos de fechas exactos (copy_rates_range).

bactest_masivo.py: Simulador histórico rápido para la estrategia base de Pullback + EMA 300.

⚙️ Requisitos e Instalación

Prerrequisitos

Sistema Operativo: Windows (requerido por la librería oficial de MetaTrader 5 para Python).

Python: 3.10 o superior.

MetaTrader 5: Terminal instalado con el botón Algo Trading activado.

Instalación

Clona o ubica la carpeta del proyecto y activa el entorno virtual:

.\bot_forex_env\Scripts\activate


Instala las dependencias principales (si creas un entorno nuevo):

pip install MetaTrader5 pandas numpy matplotlib


🚀 Uso

1. Configurar Credenciales

Antes de ejecutar cualquier script, verifica las variables de conexión en el bloque if __name__ == "__main__"::

NUMERO_CUENTA = 0000000000          # Tu número de cuenta MT5
PASSWORD = "TU_PASSWORD_AQUI"       # Tu contraseña de MT5
SERVIDOR = "MetaQuotes-Demo"        # Servidor de tu broker


⚠️ Nota de Seguridad: Si vas a subir este proyecto a GitHub o compartirlo, nunca incluyas tu contraseña real ni tu número de cuenta directamente en el código. Utiliza variables de entorno o un archivo .env agregado al .gitignore.

2. Ejecutar el Bot en Vivo (Forward Testing)

python main.py


El bot sincronizará con la vela H1 actual, evaluará el mercado en cada cierre horario y guardará toda la actividad en bot_execution.log. Presiona Ctrl + C para detenerlo de forma segura.

3. Ejecutar el Laboratorio de Scalping

python backtest_scalping.py


(No interfiere con la sesión activa de main.py ni cierra la conexión de MetaTrader 5).

⚠️ Aviso Legal (Disclaimer)

Este software ha sido desarrollado con fines educativos, de investigación cuantitativa y pruebas en cuentas Demo (Forward Testing). El trading en mercados financieros (Forex y materias primas como el Oro) conlleva un alto nivel de riesgo y puede resultar en la pérdida total del capital. Los resultados obtenidos en backtesting no garantizan rendimientos futuros.
