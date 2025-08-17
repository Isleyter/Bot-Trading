# ======================================================================================================================
# Archivo: bot_link_scalping_mejorado_v3.py
# Descripción: Bot de trading para scalping de LINKUSDT en Binance con gestión de posiciones y reporte en Telegram.
# Versión: 3.0 (adaptado para LINKUSDT)
# ======================================================================================================================

import os
import time
import json
import requests
import logging
import threading
from datetime import datetime
from decimal import Decimal, ROUND_DOWN, getcontext
from binance.client import Client
from binance.enums import *
from dotenv import load_dotenv
from ta.trend import EMAIndicator
from ta.momentum import RSIIndicator
import pandas as pd

# ========== CONFIGURACIÓN GLOBAL DE DECIMAL ==========
getcontext().prec = 20

# ========== IDENTIFICADOR DEL BOT ==========
NOMBRE_BOT = "🟢 [SPOT-vivo-LINK/USDT-ORDEN-V303]"
# Se agrega un identificador único para las órdenes en Binance
BOT_ID = "LINK_BOT_V303"

# ========== CARGA SEGURA DE VARIABLES DE ENTORNO ==========
load_dotenv('.env.vivo.rafael')
API_KEY = os.getenv("API_KEY")
API_SECRET = os.getenv("API_SECRET")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

if not all([API_KEY, API_SECRET, TELEGRAM_TOKEN, TELEGRAM_CHAT_ID]):
    logging.error("¡ERROR! Una o más variables de entorno no están configuradas. El bot no puede iniciar.")
    exit(1)

# ========== CONFIGURACIÓN DEL BOT ==========
SYMBOL = "LINKUSDT"
CAPITAL_TOTAL_USDT = Decimal("500")
INVERSION_INICIAL_USDT = Decimal("100") # Se define una inversión inicial para la primera compra
# Nuevo parámetro: Multiplicador de capital para cada compra sucesiva
CAPITAL_MULTIPLICADOR_COMPRA = Decimal("1.2") 
MAX_COMPRAS_SIMULTANEAS = 5
INTERVALO_KLINES = "5m"
ESTADO_FILE = "vivo-spotlinkORD-V303.json"
REINTENTOS_API = 5
TIEMPO_REINTENTO_API_SECS = 7

# Parámetros de la estrategia de scalping
EMA_WINDOW_SHORT = 12
EMA_WINDOW_LONG = 26
RSI_WINDOW = 14
RSI_COMPRA_MAX = 55
RSI_VENTA_FORZADA = 75
DESCUENTO_COMPRA_DCA_PCT = Decimal("0.988")

# Parámetros de la nueva lógica de venta progresiva ajustados para rentabilidad real
GANANCIA_MINIMA_ACTIVACION_PCT = Decimal("1.1") 
GANANCIA_AVANZADA_PCT = Decimal("1.3")
TRAIL_STOP_PORCENTAJE_BASICO = Decimal("0.996")
TRAIL_STOP_PORCENTAJE_AVANZADO = Decimal("0.997")
# Nuevo parámetro: Porcentaje de caída para el trailing stop por RSI
TRAIL_STOP_PORCENTAJE_RSI = Decimal("0.998")

# ========== INICIALIZACIÓN DE CLIENTE Y CONFIGURACIÓN DE LOGGING ==========
client = Client(API_KEY, API_SECRET)

logging.basicConfig(level=logging.INFO,
                    format='%(asctime)s - %(threadName)s - %(levelname)s - %(message)s',
                    handlers=[
                        logging.FileHandler("vivo-spotlinkORD-V303_log"),
                        logging.StreamHandler()
                    ])

# ========== ESTADO DEL BOT (se cargará o inicializará) ==========
estado = {
    "ordenes": [],
    "ganancia_total": Decimal("0"),
    "compras_activas": 0,
    "max_precio_actual_posicion": None,
    "usdt_bruto_invertido": Decimal("0"),
    "modo_venta_por_rsi": False # Nuevo flag para el modo de venta por RSI
}

# ========== FUNCIONES PARA GESTIONAR EL ESTADO ==========
def guardar_estado():
    """Guarda el estado actual del bot en un archivo JSON."""
    try:
        estado_para_guardar = {
            "ordenes": [
                {
                    "cantidad": str(o["cantidad"]), 
                    "precio": str(o["precio"]), 
                    "usdt_invertido": str(o["usdt_invertido"]),
                    "orden_id_binance": o.get("orden_id_binance") # Se guarda el nuevo campo
                } for o in estado["ordenes"]
            ],
            "ganancia_total": str(estado["ganancia_total"]),
            "compras_activas": estado["compras_activas"],
            "max_precio_actual_posicion": str(estado["max_precio_actual_posicion"]) if estado["max_precio_actual_posicion"] is not None else None,
            "usdt_bruto_invertido": str(estado["usdt_bruto_invertido"]),
            "modo_venta_por_rsi": estado["modo_venta_por_rsi"] # Se guarda el nuevo flag
        }
        with open(ESTADO_FILE, "w") as f:
            json.dump(estado_para_guardar, f, indent=4)
        logging.debug("Estado guardado correctamente.")
    except Exception as e:
        logging.error(f"Error al guardar el estado: {e}")

def cargar_estado():
    """Carga el estado del bot desde un archivo JSON si existe, o lo inicializa."""
    global estado
    if os.path.exists(ESTADO_FILE):
        try:
            with open(ESTADO_FILE, "r") as f:
                cargado = json.load(f)
            estado["ganancia_total"] = Decimal(cargado.get("ganancia_total", "0"))
            estado["compras_activas"] = cargado.get("compras_activas", 0)
            estado["max_precio_actual_posicion"] = Decimal(cargado["max_precio_actual_posicion"]) if cargado.get("max_precio_actual_posicion") is not None else None
            estado["usdt_bruto_invertido"] = Decimal(cargado.get("usdt_bruto_invertido", "0"))
            # Se carga el nuevo campo `orden_id_binance`
            estado["ordenes"] = [
                {
                    "cantidad": Decimal(o["cantidad"]), 
                    "precio": Decimal(o["precio"]), 
                    "usdt_invertido": Decimal(o.get("usdt_invertido", "0")),
                    "orden_id_binance": o.get("orden_id_binance")
                }
                for o in cargado.get("ordenes", [])
            ]
            estado["modo_venta_por_rsi"] = cargado.get("modo_venta_por_rsi", False) # Se carga el nuevo flag
            logging.info("Estado cargado desde archivo.")
        except json.JSONDecodeError as e:
            logging.error(f"Error al decodificar el archivo de estado JSON. El archivo puede estar corrupto: {e}. Se reiniciará el estado.")
            _inicializar_estado_predeterminado()
        except Exception as e:
            logging.error(f"Error desconocido al cargar el estado: {e}. Se reiniciará el estado.")
            _inicializar_estado_predeterminado()
    else:
        logging.info("Archivo de estado no encontrado. Iniciando con estado predeterminado.")
        _inicializar_estado_predeterminado()

def _inicializar_estado_predeterminado():
    """Inicializa el diccionario de estado con valores predeterminados."""
    global estado
    estado = {
        "ordenes": [],
        "ganancia_total": Decimal("0"),
        "compras_activas": 0,
        "max_precio_actual_posicion": None,
        "usdt_bruto_invertido": Decimal("0"),
        "modo_venta_por_rsi": False
    }

# ========== FUNCIONES UTILITARIAS ==========
def enviar_telegram(mensaje, html_parse=True):
    """Envía un mensaje a Telegram."""
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        logging.warning("Variables de Telegram no configuradas. No se puede enviar el mensaje.")
        return

    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
        payload = {
            "chat_id": TELEGRAM_CHAT_ID,
            "text": f"{NOMBRE_BOT} {mensaje}"
        }
        if html_parse:
            payload["parse_mode"] = "HTML"

        response = requests.post(url, json=payload, timeout=15)
        response.raise_for_status()
        logging.debug(f"Mensaje de Telegram enviado: {mensaje}")
    except requests.exceptions.Timeout:
        logging.error(f"Timeout al enviar mensaje a Telegram.")
    except requests.exceptions.ConnectionError as e:
        logging.error(f"Error de conexión al enviar mensaje a Telegram: {e}")
    except requests.exceptions.HTTPError as e:
        logging.error(f"Error HTTP al enviar mensaje a Telegram: {e.response.status_code} - {e.response.text}")
    except Exception as e:
        logging.error(f"Error inesperado al enviar Telegram: {e}")

def obtener_datos_klines():
    """Obtiene datos históricos de velas japonesas de Binance con reintentos."""
    for i in range(REINTENTOS_API):
        try:
            binance_interval = getattr(Client, f"KLINE_INTERVAL_{INTERVALO_KLINES.upper()}", INTERVALO_KLINES)
            klines = client.get_klines(symbol=SYMBOL, interval=binance_interval, limit=max(EMA_WINDOW_LONG, RSI_WINDOW) + 20)
            if not klines:
                logging.warning(f"No se recibieron datos de klines para {SYMBOL}. Reintentando ({i+1}/{REINTENTOS_API}).")
                time.sleep(TIEMPO_REINTENTO_API_SECS)
                continue

            df = pd.DataFrame(klines, columns=["open_time", "open", "high", "low", "close", "volume",
                                               "close_time", "quote_asset_volume", "number_of_trades",
                                               "taker_buy_base_asset_volume", "taker_buy_quote_asset_volume", "ignore"])
            df["close"] = pd.to_numeric(df["close"])
            return df
        except Exception as e:
            logging.error(f"Error al obtener klines (intento {i+1}/{REINTENTOS_API}): {e}")
            time.sleep(TIEMPO_REINTENTO_API_SECS)

    error_msg = f"❌ ERROR CRÍTICO: No se pudieron obtener los datos de Klines después de {REINTENTOS_API} reintentos. El bot podría estar operando con datos desactualizados o detenerse."
    enviar_telegram(error_msg)
    logging.critical(error_msg)
    return None

def calcular_indicadores(df):
    """Calcula EMA y RSI a partir del DataFrame de precios."""
    required_length = max(EMA_WINDOW_LONG, RSI_WINDOW)
    if len(df) < required_length:
        logging.warning(f"No hay suficientes datos ({len(df)}) para calcular indicadores. Se necesitan al menos {required_length}. Saltando cálculo.")
        return None, None, None

    try:
        ema20_series = EMAIndicator(close=df["close"], window=EMA_WINDOW_SHORT).ema_indicator()
        ema100_series = EMAIndicator(close=df["close"], window=EMA_WINDOW_LONG).ema_indicator()
        rsi_series = RSIIndicator(close=df["close"], window=RSI_WINDOW).rsi()

        if ema20_series.isnull().all() or ema100_series.isnull().all() or rsi_series.isnull().all():
            logging.warning("Algunos indicadores resultaron en NaN. Puede que necesites más datos históricos.")
            return None, None, None

        return Decimal(str(ema20_series.iloc[-1])), Decimal(str(ema100_series.iloc[-1])), Decimal(str(rsi_series.iloc[-1]))
    except Exception as e:
        logging.error(f"Error al calcular indicadores: {e}", exc_info=True)
        return None, None, None

def obtener_precio_actual():
    """Obtiene el precio actual del símbolo desde Binance con reintentos."""
    for i in range(REINTENTOS_API):
        try:
            ticker = client.get_symbol_ticker(symbol=SYMBOL)
            return Decimal(ticker["price"])
        except Exception as e:
            logging.error(f"Error al obtener precio actual (intento {i+1}/{REINTENTOS_API}): {e}")
            time.sleep(TIEMPO_REINTENTO_API_SECS)

    error_msg = f"❌ ERROR CRÍTICO: No se pudo obtener el precio actual después de {REINTENTOS_API} reintentos. El bot no puede operar con seguridad."
    enviar_telegram(error_msg)
    logging.critical(error_msg)
    return None

# ========== FUNCIONES DE TRADING ==========
def _obtener_symbol_filters():
    """Función auxiliar para obtener los filtros de cantidad y precio del símbolo."""
    try:
        info = client.get_symbol_info(SYMBOL)
        if not info:
            logging.error(f"No se pudo obtener la información del símbolo {SYMBOL}.")
            return None

        filters = {f['filterType']: f for f in info['filters']}

        lot_size_filter = filters.get('LOT_SIZE')
        price_filter = filters.get('PRICE_FILTER')
        min_notional_filter = filters.get('NOTIONAL')

        if not all([lot_size_filter, price_filter, min_notional_filter]):
            logging.error(f"Faltan filtros esenciales para {SYMBOL}. (LOT_SIZE, PRICE_FILTER, MIN_NOTIONAL)")
            return None

        return {
            'minQty': Decimal(lot_size_filter['minQty']),
            'stepSize': Decimal(lot_size_filter['stepSize']),
            'minPrice': Decimal(price_filter['minPrice']),
            'tickSize': Decimal(price_filter['tickSize']),
            'minNotional': Decimal(min_notional_filter['minNotional'])
        }
    except Exception as e:
        logging.error(f"Error al obtener filtros del símbolo {SYMBOL}: {e}", exc_info=True)
        return None

SYMBOL_FILTERS = None
def cargar_filtros_simbolo():
    global SYMBOL_FILTERS
    SYMBOL_FILTERS = _obtener_symbol_filters()
    if SYMBOL_FILTERS:
        logging.info(f"Filtros de {SYMBOL} cargados: {SYMBOL_FILTERS}")
    else:
        logging.error(f"¡ADVERTENCIA CRÍTICA! No se pudieron cargar los filtros de {SYMBOL}. El bot no podrá validar órdenes correctamente.")
        enviar_telegram(f"❌ ADVERTENCIA: No se pudieron cargar los filtros de {SYMBOL}. Las operaciones podrían fallar.")

# ======================================================================================================================
# LÓGICA DE COMPRA MODIFICADA
# Se agrega el multiplicador de capital a la lógica de compra.
# Se añade el newClientOrderId para identificar la orden
# ======================================================================================================================
def comprar():
    """Ejecuta una orden de compra de mercado en Binance con un monto_usdt dinámico."""
    global SYMBOL_FILTERS
    if SYMBOL_FILTERS is None:
        cargar_filtros_simbolo()
        if SYMBOL_FILTERS is None:
            logging.error("No se pudieron cargar los filtros del símbolo. Imposible realizar compra.")
            return None

    precio = obtener_precio_actual()
    if precio is None:
        return None

    num_compras_hechas = len(estado["ordenes"])
    capital_a_usar = INVERSION_INICIAL_USDT * (CAPITAL_MULTIPLICADOR_COMPRA ** num_compras_hechas)
    
    if estado["usdt_bruto_invertido"] + capital_a_usar > CAPITAL_TOTAL_USDT:
        logging.warning(f"No se puede realizar la compra. Capital total invertido (${estado['usdt_bruto_invertido'] + capital_a_usar:.2f}) excede el límite (${CAPITAL_TOTAL_USDT:.2f}).")
        return None

    cantidad_base = (capital_a_usar / precio)
    cantidad = (cantidad_base // SYMBOL_FILTERS['stepSize']) * SYMBOL_FILTERS['stepSize']
    cantidad = cantidad.quantize(SYMBOL_FILTERS['stepSize'], rounding=ROUND_DOWN)
    
    if cantidad < SYMBOL_FILTERS['minQty']:
        logging.warning(f"La cantidad calculada ({cantidad:.4f}) es menor que la cantidad mínima permitida ({SYMBOL_FILTERS['minQty']:.4f}). No se realizará la compra.")
        enviar_telegram(f"⚠️ Alerta: Cantidad de compra ({cantidad:.4f} {SYMBOL}) es menor al mínimo ({SYMBOL_FILTERS['minQty']:.4f}). Compra cancelada.")
        return None

    valor_nominal = cantidad * precio
    if valor_nominal < SYMBOL_FILTERS['minNotional']:
        logging.warning(f"El valor nominal de la orden ({valor_nominal:.2f} USDT) es menor al mínimo requerido ({SYMBOL_FILTERS['minNotional']:.2f}). Compra cancelada.")
        enviar_telegram(f"⚠️ Alerta: Valor nominal de compra (${valor_nominal:.2f}) es menor al mínimo (${SYMBOL_FILTERS['minNotional']:.2f}). Compra cancelada.")
        return None

    try:
        # Se añade un ID único para la orden del cliente
        client_order_id = f"{BOT_ID}_{int(time.time())}"
        orden_data = client.order_market_buy(
            symbol=SYMBOL, 
            quantity=float(cantidad),
            newClientOrderId=client_order_id
        )
        
        precio_ejecucion = Decimal(0)
        cantidad_ejecutada = Decimal(0)
        if 'fills' in orden_data and orden_data['fills']:
            total_usdt_real = Decimal(0)
            for fill in orden_data['fills']:
                fill_qty = Decimal(fill['qty'])
                fill_price = Decimal(fill['price'])
                total_usdt_real += fill_qty * fill_price
                cantidad_ejecutada += fill_qty

            if cantidad_ejecutada > 0:
                precio_ejecucion = (total_usdt_real / cantidad_ejecutada).quantize(SYMBOL_FILTERS['tickSize'], rounding=ROUND_DOWN)
            else:
                precio_ejecucion = precio
                total_usdt_real = precio_ejecucion * cantidad
                cantidad_ejecutada = cantidad
        else:
            precio_ejecucion = precio
            cantidad_ejecutada = cantidad
            total_usdt_real = precio_ejecucion * cantidad_ejecutada

        logging.info(f"🟢 Compra ejecutada: {cantidad_ejecutada:.4f} {SYMBOL} a ${precio_ejecucion:.2f}")

        estado["usdt_bruto_invertido"] += total_usdt_real
        
        # Se guarda el ID de la orden de Binance
        return {
            "cantidad": cantidad_ejecutada, 
            "precio": precio_ejecucion, 
            "usdt_invertido": total_usdt_real,
            "orden_id_binance": orden_data.get('orderId')
        }
    except Exception as e:
        logging.error(f"Error al ejecutar compra en Binance: {e}", exc_info=True)
        enviar_telegram(f"❌ ERROR COMPRA: No se pudo ejecutar la orden de compra. Detalles: {e}")
        return None


# ======================================================================================================================
# LÓGICA DE VENTA MODIFICADA
# Se agrega la verificación del saldo real antes de vender
# ======================================================================================================================
def vender(cantidad_a_vender):
    """Ejecuta una orden de venta de mercado en Binance.
    Verifica el saldo disponible antes de vender."""
    global SYMBOL_FILTERS
    if SYMBOL_FILTERS is None:
        cargar_filtros_simbolo()
        if SYMBOL_FILTERS is None:
            logging.error("No se pudieron cargar los filtros del símbolo. Imposible realizar venta.")
            return None

    # === VERIFICACIÓN CRÍTICA: Saldo disponible del activo ===
    try:
        # Se obtiene el saldo real de LINK en la cuenta
        link_balance = Decimal(client.get_asset_balance(asset=SYMBOL.replace('USDT',''))['free'])
        logging.info(f"Saldo disponible de LINK: {link_balance:.4f}")
    except Exception as e:
        logging.error(f"Error al obtener el saldo de LINK: {e}")
        enviar_telegram(f"❌ ERROR: No se pudo obtener el saldo de LINK. Venta cancelada.")
        return None

    cantidad_ajustada = (cantidad_a_vender // SYMBOL_FILTERS['stepSize']) * SYMBOL_FILTERS['stepSize']
    cantidad_ajustada = cantidad_ajustada.quantize(SYMBOL_FILTERS['stepSize'], rounding=ROUND_DOWN)

    # Si la cantidad ajustada es mayor que el saldo real, se cancela la venta
    if cantidad_ajustada > link_balance:
        logging.warning(f"La cantidad a vender ({cantidad_ajustada:.4f}) es mayor que el saldo de LINK disponible ({link_balance:.4f}). Venta cancelada.")
        enviar_telegram(f"❌ ERROR VENTA: Se intentó vender una cantidad mayor a la disponible. Posible conflicto con otro bot. Venta cancelada.")
        return None
    # ========================================================

    precio_actual = obtener_precio_actual()
    if precio_actual is None:
        return None

    if cantidad_ajustada < SYMBOL_FILTERS['minQty']:
        logging.warning(f"La cantidad a vender ({cantidad_ajustada:.4f}) es menor que la cantidad mínima permitida ({SYMBOL_FILTERS['minQty']:.4f}). Venta cancelada.")
        enviar_telegram(f"⚠️ Alerta: Cantidad a vender ({cantidad_ajustada:.4f} {SYMBOL}) es menor al mínimo ({SYMBOL_FILTERS['minQty']:.4f}). Venta cancelada.")
        return None

    valor_nominal = cantidad_ajustada * precio_actual
    if valor_nominal < SYMBOL_FILTERS['minNotional']:
        logging.warning(f"El valor nominal de la orden de venta ({valor_nominal:.2f} USDT) es menor al mínimo requerido ({SYMBOL_FILTERS['minNotional']:.2f}). Venta cancelada.")
        enviar_telegram(f"⚠️ Alerta: Valor nominal de venta (${valor_nominal:.2f}) es menor al mínimo (${SYMBOL_FILTERS['minNotional']:.2f}). Venta cancelada.")
        return None

    try:
        orden_data = client.order_market_sell(
            symbol=SYMBOL, 
            quantity=float(cantidad_ajustada),
            newClientOrderId=f"{BOT_ID}_{int(time.time())}"
        )

        cantidad_ejecutada = Decimal(0)
        usdt_recibido = Decimal(0)
        precio_ejecucion = Decimal(0)

        if 'fills' in orden_data and orden_data['fills']:
            for fill in orden_data['fills']:
                fill_qty = Decimal(fill['qty'])
                fill_price = Decimal(fill['price'])
                usdt_recibido += fill_qty * fill_price
                cantidad_ejecutada += fill_qty

            if cantidad_ejecutada > 0:
                precio_ejecucion = (usdt_recibido / cantidad_ejecutada).quantize(SYMBOL_FILTERS['tickSize'], rounding=ROUND_DOWN)
            else:
                precio_ejecucion = precio_actual
                usdt_recibido = precio_ejecucion * cantidad_ajustada
        else:
            precio_ejecucion = precio_actual
            cantidad_ejecutada = cantidad_ajustada
            usdt_recibido = precio_ejecucion * cantidad_ajustada

        logging.info(f"🔴 Venta ejecutada: {cantidad_ejecutada:.4f} {SYMBOL} a ${precio_ejecucion:.2f}")
        return {"cantidad_vendida": cantidad_ejecutada, "precio_venta": precio_ejecucion, "usdt_recibido": usdt_recibido}
    except Exception as e:
        logging.error(f"Error al ejecutar venta en Binance: {e}", exc_info=True)
        enviar_telegram(f"❌ ERROR VENTA: No se pudo ejecutar la orden de venta. Detalles: {e}")
        return None

# ======================================================================================================================
# LÓGICA DE PROCESAMIENTO DE ÓRDENES SIN CAMBIOS
# ======================================================================================================================
def procesar_ordenes():
    """Gestiona las posiciones abiertas del bot y aplica estrategias de salida."""
    if not estado["ordenes"]:
        estado["max_precio_actual_posicion"] = None
        estado["usdt_bruto_invertido"] = Decimal("0")
        estado["modo_venta_por_rsi"] = False # Resetear el flag
        return

    total_link = sum([o["cantidad"] for o in estado["ordenes"]])
    precio_actual = obtener_precio_actual()
    if precio_actual is None:
        return

    valor_actual = total_link * precio_actual
    
    ganancia = valor_actual - estado["usdt_bruto_invertido"]
    ganancia_pct = (ganancia / estado["usdt_bruto_invertido"]) * 100 if estado["usdt_bruto_invertido"] > 0 else Decimal('0')
    
    logging.info(f"Posición actual: LINK={total_link:.4f}, Invertido=${estado['usdt_bruto_invertido']:.2f}, Valor=${valor_actual:.2f}, Ganancia=${ganancia:.2f} ({ganancia_pct:.2f}%)")

    # Si estamos en modo de venta por RSI, la lógica principal es el trailing stop.
    if estado["modo_venta_por_rsi"]:
        if estado["max_precio_actual_posicion"] is None or precio_actual > estado["max_precio_actual_posicion"]:
            estado["max_precio_actual_posicion"] = precio_actual

        if precio_actual < estado["max_precio_actual_posicion"] * TRAIL_STOP_PORCENTAJE_RSI:
            logging.info(f"Se activó el trailing stop por RSI alto. Venta en ganancia.")
            orden_venta = vender(total_link)
            if orden_venta:
                ganancia_final = orden_venta["usdt_recibido"] - estado["usdt_bruto_invertido"]
                estado["ganancia_total"] += ganancia_final
                
                enviar_telegram(f"🚀 **VENTA CON TRAILING STOP POR RSI**\n"
                                f"━━━━━━━━━━━━━━━━━━\n"
                                f"▫️ Caída desde el pico: **{100 - (precio_actual / estado['max_precio_actual_posicion']) * 100:.2f}%**\n"
                                f"▫️ Cantidad vendida: **{orden_venta['cantidad_vendida']:.4f} {SYMBOL}**\n"
                                f"▫️ Precio de entrada promedio: **${estado['usdt_bruto_invertido'] / total_link:.2f}**\n"
                                f"▫️ Precio de salida: **${orden_venta['precio_venta']:.2f}**\n"
                                f"▫️ USDT invertido: **${estado['usdt_bruto_invertido']:.2f}**\n"
                                f"▫️ USDT recibido: **${orden_venta['usdt_recibido']:.2f}**\n"
                                f"▫️ Ganancia de esta operación: **${ganancia_final:.2f} USDT ({ganancia_pct:.2f}%)**\n"
                                f"▫️ Ganancia total acumulada: **${estado['ganancia_total']:.2f} USDT**\n"
                                f"━━━━━━━━━━━━━━━━━━")

                estado["ordenes"] = []
                estado["compras_activas"] = 0
                estado["max_precio_actual_posicion"] = None
                estado["usdt_bruto_invertido"] = Decimal("0")
                estado["modo_venta_por_rsi"] = False
                guardar_estado()
            return
        else:
            logging.info(f"Modo Trailing RSI activado. Monitoreando. Precio máximo: ${estado['max_precio_actual_posicion']:.2f}. Precio actual: ${precio_actual:.2f}.")
            return

    if ganancia_pct > 0:
        if estado["max_precio_actual_posicion"] is None or precio_actual > estado["max_precio_actual_posicion"]:
            estado["max_precio_actual_posicion"] = precio_actual
    
    if ganancia_pct >= GANANCIA_AVANZADA_PCT:
        if estado["max_precio_actual_posicion"] is not None and \
           precio_actual < estado["max_precio_actual_posicion"] * TRAIL_STOP_PORCENTAJE_AVANZADO:
            logging.info(f"Se activó el trailing stop avanzado. Ganancia > {GANANCIA_AVANZADA_PCT}%")

            orden_venta = vender(total_link)
            if orden_venta:
                ganancia_final = orden_venta["usdt_recibido"] - estado["usdt_bruto_invertido"]
                estado["ganancia_total"] += ganancia_final
                
                enviar_telegram(f"🚀 **VENTA CON TRAILING STOP AVANZADO**\n"
                                f"━━━━━━━━━━━━━━━━━━\n"
                                f"▫️ Cantidad vendida: **{orden_venta['cantidad_vendida']:.4f} {SYMBOL}**\n"
                                f"▫️ Precio de entrada promedio: **${estado['usdt_bruto_invertido'] / total_link:.2f}**\n"
                                f"▫️ Precio de salida: **${orden_venta['precio_venta']:.2f}**\n"
                                f"▫️ USDT invertido: **${estado['usdt_bruto_invertido']:.2f}**\n"
                                f"▫️ USDT recibido: **${orden_venta['usdt_recibido']:.2f}**\n"
                                f"▫️ Ganancia de esta operación: **${ganancia_final:.2f} USDT ({ganancia_pct:.2f}%)**\n"
                                f"▫️ Ganancia total acumulada: **${estado['ganancia_total']:.2f} USDT**\n"
                                f"━━━━━━━━━━━━━━━━━━")

                estado["ordenes"] = []
                estado["compras_activas"] = 0
                estado["max_precio_actual_posicion"] = None
                estado["usdt_bruto_invertido"] = Decimal("0")
                estado["modo_venta_por_rsi"] = False
                guardar_estado()
            return
            
    elif ganancia_pct >= GANANCIA_MINIMA_ACTIVACION_PCT:
        if estado["max_precio_actual_posicion"] is not None and \
           precio_actual < estado["max_precio_actual_posicion"] * TRAIL_STOP_PORCENTAJE_BASICO:
            logging.info(f"Se activó el trailing stop básico. Ganancia entre {GANANCIA_MINIMA_ACTIVACION_PCT}% y {GANANCIA_AVANZADA_PCT}%.")
            orden_venta = vender(total_link)
            if orden_venta:
                ganancia_final = orden_venta["usdt_recibido"] - estado["usdt_bruto_invertido"]
                estado["ganancia_total"] += ganancia_final

                enviar_telegram(f"🎯 **VENTA CON TRAILING STOP BÁSICO**\n"
                                f"━━━━━━━━━━━━━━━━━━\n"
                                f"▫️ Cantidad vendida: **{orden_venta['cantidad_vendida']:.4f} {SYMBOL}**\n"
                                f"▫️ Precio de entrada promedio: **${estado['usdt_bruto_invertido'] / total_link:.2f}**\n"
                                f"▫️ Precio de salida: **${orden_venta['precio_venta']:.2f}**\n"
                                f"▫️ USDT invertido: **${estado['usdt_bruto_invertido']:.2f}**\n"
                                f"▫️ USDT recibido: **${orden_venta['usdt_recibido']:.2f}**\n"
                                f"▫️ Ganancia de esta operación: **${ganancia_final:.2f} USDT ({ganancia_pct:.2f}%)**\n"
                                f"▫️ Ganancia total acumulada: **${estado['ganancia_total']:.2f} USDT**\n"
                                f"━━━━━━━━━━━━━━━━━━")

                estado["ordenes"] = []
                estado["compras_activas"] = 0
                estado["max_precio_actual_posicion"] = None
                estado["usdt_bruto_invertido"] = Decimal("0")
                estado["modo_venta_por_rsi"] = False
                guardar_estado()
            return

    df = obtener_datos_klines()
    if df is not None and len(df) >= max(EMA_WINDOW_LONG, RSI_WINDOW):
        _, _, rsi = calcular_indicadores(df)
        if rsi is not None and rsi > RSI_VENTA_FORZADA and ganancia_pct >= GANANCIA_MINIMA_ACTIVACION_PCT and not estado["modo_venta_por_rsi"]:
            logging.info(f"RSI alto ({rsi:.2f}) detectado. Activando modo de venta por RSI.")
            estado["modo_venta_por_rsi"] = True
            estado["max_precio_actual_posicion"] = precio_actual # Se inicia el trailing desde este punto
            enviar_telegram(f"⚠️ **ALERTA RSI ALTO ({rsi:.2f})**\n"
                            f"━━━━━━━━━━━━━━━━━━\n"
                            f"Se ha activado el **Trailing Stop por RSI**. El bot venderá si el precio cae un **{100 - TRAIL_STOP_PORCENTAJE_RSI * 100:.2f}%** desde el pico de la posición.")
            guardar_estado()


# ========== BUCLE PRINCIPAL DE MONITOREO ==========
def monitorear():
    """Bucle principal que monitorea el mercado y ejecuta la lógica de trading."""
    logging.info(f"Hilo de monitoreo iniciado para {SYMBOL}.")
    while True:
        try:
            df = obtener_datos_klines()
            if df is None:
                time.sleep(TIEMPO_REINTENTO_API_SECS * 2)
                continue

            ema20, ema100, rsi = calcular_indicadores(df)
            if ema20 is None or ema100 is None or rsi is None:
                logging.warning("No se pudieron calcular indicadores. Esperando antes de reintentar.")
                time.sleep(TIEMPO_REINTENTO_API_SECS * 2)
                continue

            precio_actual = obtener_precio_actual()
            if precio_actual is None:
                time.sleep(TIEMPO_REINTENTO_API_SECS * 2)
                continue

            logging.info(f"[{datetime.now().strftime('%H:%M:%S')}] Precio: {precio_actual:.2f}, EMA12: {ema20:.2f}, EMA26: {ema100:.2f}, RSI: {rsi:.2f}. Compras activas: {len(estado['ordenes'])}/{MAX_COMPRAS_SIMULTANEAS}")

            # --- Lógica de Compra ---
            if len(estado["ordenes"]) < MAX_COMPRAS_SIMULTANEAS:
                dca_condition = False
                if not estado["ordenes"]:
                    dca_condition = True
                else:
                    ultima_compra_precio = estado["ordenes"][-1]["precio"]
                    caida_pct = ((ultima_compra_precio - precio_actual) / ultima_compra_precio) * 100
                    if precio_actual <= ultima_compra_precio * DESCUENTO_COMPRA_DCA_PCT:
                        dca_condition = True
                        logging.info(f"Aplicando DCA: Precio actual (${precio_actual:.2f}) es {caida_pct:.2f}% menor que la última compra (${ultima_compra_precio:.2f}).")
                    else:
                        logging.debug(f"Condición de DCA no cumplida. Caída actual: {caida_pct:.2f}% (requerido: {100 - DESCUENTO_COMPRA_DCA_PCT * 100:.2f}%)")

                if dca_condition and ema20 > ema100 and rsi <= RSI_COMPRA_MAX:
                    logging.info("Condiciones de compra cumplidas. Realizando compra...")
                    nueva_compra = comprar()
                    if nueva_compra:
                        estado["ordenes"].append(nueva_compra)
                        estado["compras_activas"] = len(estado["ordenes"])
                        mensaje = (f"📈 **COMPRA EXITOSA**\n"
                                   f"━━━━━━━━━━━━━━━━━━\n"
                                   f"▫️ Moneda: **{SYMBOL}**\n"
                                   f"▫️ Cantidad: **{nueva_compra['cantidad']:.4f} LINK**\n"
                                   f"▫️ Precio: **${nueva_compra['precio']:.2f}**\n"
                                   f"▫️ Compras activas: **{estado['compras_activas']}/{MAX_COMPRAS_SIMULTANEAS}**\n"
                                   f"▫️ USDT Invertido: **${estado['usdt_bruto_invertido']:.2f}**\n"
                                   f"━━━━━━━━━━━━━━━━━━")
                        enviar_telegram(mensaje)
                        guardar_estado()
            
            # --- Lógica de Venta ---
            procesar_ordenes()

            time.sleep(60)

        except Exception as e:
            logging.error(f"Error inesperado en el bucle principal: {e}", exc_info=True)
            enviar_telegram(f"❌ ERROR CRÍTICO: El bot ha encontrado un error y se detendrá. Detalles: {e}")
            break

# ========== FUNCIÓN PRINCIPAL DE INICIO ==========
def main():
    """Función principal para inicializar y correr el bot."""
    logging.info("Iniciando Bot...")
    cargar_estado()
    cargar_filtros_simbolo()
    
    # Iniciar el hilo de monitoreo
    monitorear_thread = threading.Thread(target=monitorear, name="MonitorThread")
    monitorear_thread.start()
    
    # Mantener el hilo principal vivo
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        logging.info("Bot detenido manualmente. Guardando estado final.")
        guardar_estado()
        enviar_telegram("⚠️ **Bot detenido** por el usuario. El estado ha sido guardado.")

if __name__ == "__main__":
    main()