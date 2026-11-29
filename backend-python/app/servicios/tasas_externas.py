from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any


URL_DOLARAPI_VE = "https://ve.dolarapi.com/v1/dolares"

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


def consultar_tasas_automaticas(
    timeout_segundos: float = 5.0,
    fecha_operacion: date | None = None,
    feriados: set[date] | None = None,
) -> dict[str, Any] | None:
    """
    Consulta las tasas oficiales (BCV) y paralela/USDT en tiempo real desde ve.dolarapi.com.
    En sábado y domingo valida si la fecha publicada corresponde al próximo día hábil bancario.
    Devuelve None si ocurre cualquier error de red, timeout o formato (nunca lanza excepción).
    """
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
            if getattr(resp, "status", 200) != 200:
                return None
            crudo = resp.read().decode("utf-8", errors="replace")
            datos = json.loads(crudo)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
        return None

    if not isinstance(datos, list):
        return None

    tasa_bcv: Decimal | None = None
    tasa_usdt: Decimal | None = None
    fecha_api_bcv: date | None = None

    for item in datos:
        if not isinstance(item, dict):
            continue
        fuente = str(item.get("fuente") or "").strip().lower()
        nombre = str(item.get("nombre") or "").strip().lower()
        valor = _a_decimal_positivo(item.get("promedio")) or _a_decimal_positivo(item.get("venta"))
        if valor is None:
            continue
        if fuente == "oficial" or "bcv" in nombre or "oficial" in nombre:
            tasa_bcv = valor
            fecha_api_bcv = (
                _parsear_fecha_iso(item.get("fechaValor"))
                or _parsear_fecha_iso(item.get("fecha_valor"))
                or _parsear_fecha_iso(item.get("fechaActualizacion"))
            )
        elif fuente == "paralelo" or "paralelo" in nombre or "usdt" in nombre:
            tasa_usdt = valor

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
        # Si es fin de semana y la API reportó una fecha anterior al viernes tarde / no confirmó el próximo día hábil
        if fecha_api_bcv is not None and fecha_api_bcv < fecha_operacion - timedelta(days=2):
            requiere_verificacion = True

    return {
        "tasa_bcv": tasa_bcv,
        "tasa_usdt": tasa_usdt,
        "fuente_tasa": "API_VIVO",
        "fecha_valor_bcv": fecha_valor_esperada or fecha_api_bcv,
        "requiere_verificacion_bcv": requiere_verificacion,
    }
