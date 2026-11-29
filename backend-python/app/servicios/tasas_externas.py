from __future__ import annotations

import json
import re
import ssl
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any


URL_DOLARAPI_VE = "https://ve.dolarapi.com/v1/dolares"
URL_BCV_OFICIAL = "https://www.bcv.org.ve/"

# Feriados nacionales / bancarios fijos de Venezuela (mes, día)
FERIADOS_FIJOS_VE: set[tuple[int, int]] = {
    (1, 1),    # Año Nuevo
    (4, 19),   # Declaración de la Independencia
    (5, 1),    # Día del Trabajador
    (6, 24),   # Batalla de Carabobo
    (7, 5),    # Día de la Independencia
    (7, 24),   # Natalicio del Libertador
    (10, 12),  # Día de la Resistencia Indígena
    (12, 24),  # Nochebuena (bancario)
    (12, 25),  # Navidad
    (12, 31),  # Fin de Año (bancario)
}

# Feriados bancarios adicionales configurables por fecha exacta (ej. lunes bancarios / carnaval / semana santa)
FERIADOS_BANCARIOS_ADICIONALES: set[date] = set()

_DIAS_CORTOS_ES = {
    0: "Lun",
    1: "Mar",
    2: "Mié",
    3: "Jue",
    4: "Vie",
    5: "Sáb",
    6: "Dom",
}


def es_dia_habil_bancario(fecha_ref: date, feriados: set[date] | None = None) -> bool:
    """Retorna True si la fecha es Lunes–Viernes y no es feriado bancario."""
    if fecha_ref.weekday() >= 5:
        return False
    if (fecha_ref.month, fecha_ref.day) in FERIADOS_FIJOS_VE:
        return False
    if fecha_ref in FERIADOS_BANCARIOS_ADICIONALES:
        return False
    if feriados and fecha_ref in feriados:
        return False
    return True


def calcular_fecha_valor_bcv(fecha_operacion: date, feriados: set[date] | None = None) -> date:
    """
    Regla oficial BCV Venezuela:
    - Lunes a Viernes (día hábil): usa la fecha de operación (o próximo día hábil si es feriado).
    - Sábado (desde 00:00) y Domingo: usa automáticamente el próximo día hábil bancario
      (lunes, o martes si el lunes es feriado).
    """
    if fecha_operacion.weekday() < 5 and es_dia_habil_bancario(fecha_operacion, feriados):
        return fecha_operacion
    candidato = fecha_operacion + timedelta(days=1)
    while not es_dia_habil_bancario(candidato, feriados):
        candidato += timedelta(days=1)
    return candidato


def formatear_etiqueta_vigencia_bcv(
    fecha_operacion: date,
    fecha_valor_bcv: date | None,
) -> str | None:
    """Genera la etiqueta visual 'Próximo día hábil: Lun DD/MM' para fines de semana o días con fecha valor futura."""
    if fecha_valor_bcv is None:
        return None
    if fecha_operacion.weekday() >= 5 or fecha_valor_bcv > fecha_operacion:
        dia_nom = _DIAS_CORTOS_ES.get(fecha_valor_bcv.weekday(), "")
        return f"Próximo día hábil: {dia_nom} {fecha_valor_bcv.strftime('%d/%m')}"
    return None


def _a_decimal_positivo(valor: Any) -> Decimal | None:
    if valor is None:
        return None
    try:
        dec = Decimal(str(valor)).quantize(Decimal("0.0001"))
        return dec if dec > 0 else None
    except (InvalidOperation, ValueError):
        return None


def _parsear_fecha_iso(valor: Any) -> date | None:
    if not valor or not isinstance(valor, str):
        return None
    texto = valor.strip()
    try:
        if len(texto) == 10:
            return date.fromisoformat(texto)
        return datetime.fromisoformat(texto.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def consultar_bcv_oficial(timeout_segundos: float = 6.0) -> dict[str, Any] | None:
    """
    Consulta directamente el portal oficial del BCV (https://www.bcv.org.ve/)
    para obtener la tasa USD oficial y su Fecha Valor exacta (ej. Lunes en fines de semana).
    """
    req = urllib.request.Request(
        URL_BCV_OFICIAL,
        headers={
            "Accept": "text/html,application/xhtml+xml",
            "User-Agent": "Mozilla/5.0 (compatible; AlfaImportacionesAdmin/1.0)",
        },
        method="GET",
    )
    try:
        ctx = ssl._create_unverified_context()
        with urllib.request.urlopen(req, timeout=timeout_segundos, context=ctx) as resp:
            if getattr(resp, "status", 200) != 200:
                return None
            html = resp.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None

    m_usd = re.search(
        r"USD\s*</span>.*?<strong[^>]*>\s*([0-9.,]+)\s*</strong>",
        html,
        re.S | re.I,
    )
    if not m_usd:
        m_usd = re.search(
            r'id=["\']dolar["\'].*?<strong[^>]*>\s*([0-9.,]+)\s*</strong>',
            html,
            re.S | re.I,
        )
    if not m_usd:
        return None

    raw_num = m_usd.group(1).strip()
    if "," in raw_num and "." in raw_num:
        raw_num = raw_num.replace(".", "").replace(",", ".")
    elif "," in raw_num:
        raw_num = raw_num.replace(",", ".")
    tasa_bcv = _a_decimal_positivo(raw_num)
    if tasa_bcv is None:
        return None

    m_fecha = re.search(r'Fecha Valor:.*?content=["\']([^"\']+)["\']', html, re.S | re.I)
    fecha_valor = _parsear_fecha_iso(m_fecha.group(1)) if m_fecha else None
    return {
        "tasa_bcv": tasa_bcv,
        "fecha_valor_bcv": fecha_valor,
    }


def consultar_tasas_automaticas(
    timeout_segundos: float = 5.0,
    fecha_operacion: date | None = None,
    feriados: set[date] | None = None,
) -> dict[str, Any] | None:
    """
    Consulta la tasa oficial BCV directamente en bcv.org.ve (con Fecha Valor del próximo día hábil
    en fines de semana) y la tasa paralela/USDT en ve.dolarapi.com.
    Devuelve None si no se obtiene ninguna tasa válida (nunca lanza excepción).
    """
    bcv_oficial = consultar_bcv_oficial(timeout_segundos=max(timeout_segundos, 6.0))

    datos: Any = None
    req = urllib.request.Request(
        URL_DOLARAPI_VE,
        headers={
            "Accept": "application/json",
            "User-Agent": "AlfaImportacionesAdmin/1.0",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_segundos) as resp:
            if getattr(resp, "status", 200) == 200:
                crudo = resp.read().decode("utf-8", errors="replace")
                datos = json.loads(crudo)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
        datos = None

    tasa_bcv_api: Decimal | None = None
    tasa_usdt: Decimal | None = None
    fecha_api_bcv: date | None = None

    if isinstance(datos, list):
        for item in datos:
            if not isinstance(item, dict):
                continue
            fuente = str(item.get("fuente") or "").strip().lower()
            nombre = str(item.get("nombre") or "").strip().lower()
            valor = _a_decimal_positivo(item.get("promedio")) or _a_decimal_positivo(item.get("venta"))
            if valor is None:
                continue
            if fuente == "oficial" or "bcv" in nombre or "oficial" in nombre:
                tasa_bcv_api = valor
                fecha_api_bcv = (
                    _parsear_fecha_iso(item.get("fechaValor"))
                    or _parsear_fecha_iso(item.get("fecha_valor"))
                    or _parsear_fecha_iso(item.get("fechaActualizacion"))
                )
            elif fuente == "paralelo" or "paralelo" in nombre or "usdt" in nombre:
                tasa_usdt = valor

    tasa_bcv: Decimal | None = None
    fecha_valor_real: date | None = None
    if bcv_oficial is not None:
        tasa_bcv = bcv_oficial["tasa_bcv"]
        fecha_valor_real = bcv_oficial.get("fecha_valor_bcv")
    elif tasa_bcv_api is not None:
        tasa_bcv = tasa_bcv_api
        fecha_valor_real = fecha_api_bcv

    if tasa_bcv is None:
        return None
    if tasa_usdt is None:
        tasa_usdt = tasa_bcv

    fecha_valor_esperada = (
        calcular_fecha_valor_bcv(fecha_operacion, feriados)
        if fecha_operacion is not None
        else None
    )
    requiere_verificacion = False
    if fecha_operacion is not None and fecha_operacion.weekday() >= 5 and fecha_valor_esperada is not None:
        if fecha_valor_real is None or fecha_valor_real < fecha_valor_esperada:
            requiere_verificacion = True

    return {
        "tasa_bcv": tasa_bcv,
        "tasa_usdt": tasa_usdt,
        "fuente_tasa": "API_VIVO",
        "fecha_valor_bcv": fecha_valor_real or fecha_valor_esperada,
        "requiere_verificacion_bcv": requiere_verificacion,
    }
