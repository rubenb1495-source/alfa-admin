"""
Cálculo puro y centralizado de Nómina Quincenal (mes comercial 30 días / quincena 15 días):
- Prorrateo automático por fecha_ingreso y/o fecha_egreso dentro de la quincena.
- Días extras (con factor configurable 1.0x / 1.5x / 2.0x).
- Horas extras (con factor configurable 1.5x / 2.0x).
- Descuentos por días no trabajados (faltas) y por adelantos/préstamos pendientes.
- Total neto quincenal y faltante por pagar para control de bloqueo anti-doble pago.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any


def _q2(v: Decimal | float | int | str) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _r2(v: Decimal | float | int | str) -> float:
    return float(_q2(v))


def calcular_dias_prorrateo_quincena(
    fecha_inicio_q: date,
    fecha_fin_q: date,
    fecha_ingreso: date | None = None,
    fecha_egreso: date | None = None,
) -> tuple[Decimal, bool, str]:
    """
    Calcula los días laborados efectivos en base comercial de 15 días.
    Retorna (dias_laborados, es_prorrateado, motivo_prorrateo).
    """
    if fecha_ingreso and fecha_ingreso > fecha_fin_q:
        return Decimal("0.00"), True, f"Ingreso posterior a la quincena ({fecha_ingreso.isoformat()})"
    if fecha_egreso and fecha_egreso < fecha_inicio_q:
        return Decimal("0.00"), True, f"Egreso previo a la quincena ({fecha_egreso.isoformat()})"

    ingreso_en_q = bool(fecha_ingreso and fecha_ingreso > fecha_inicio_q)
    egreso_en_q = bool(fecha_egreso and fecha_egreso < fecha_fin_q)

    if not ingreso_en_q and not egreso_en_q:
        return Decimal("15.00"), False, ""

    ini_ef = fecha_ingreso if ingreso_en_q and fecha_ingreso else fecha_inicio_q
    fin_ef = fecha_egreso if egreso_en_q and fecha_egreso else fecha_fin_q

    if fin_ef < ini_ef:
        return Decimal("0.00"), True, "Rango de ingreso/egreso fuera de la quincena"

    # En Q2 (16 al último día del mes), si la fecha final llega hasta fin de mes,
    # ajustamos contra base comercial 15 días para mantener consistencia (ej. mes 31 días).
    dias_calendario = (fin_ef - ini_ef).days + 1
    dias_efectivos = min(15, max(0, dias_calendario))

    motivos: list[str] = []
    if ingreso_en_q and fecha_ingreso:
        motivos.append(f"Ingreso el {fecha_ingreso.strftime('%d/%m/%Y')}")
    if egreso_en_q and fecha_egreso:
        motivos.append(f"Egreso el {fecha_egreso.strftime('%d/%m/%Y')}")
    return Decimal(str(dias_efectivos)).quantize(Decimal("0.01")), True, " · ".join(motivos)


def calcular_nomina_quincena(
    sueldo_base_mensual: Decimal,
    fecha_inicio_q: date,
    fecha_fin_q: date,
    fecha_ingreso: date | None = None,
    fecha_egreso: date | None = None,
    horas_jornada_diaria: Decimal = Decimal("8.00"),
    dias_laborados_override: Decimal | None = None,
    dias_extras: Decimal = Decimal("0.00"),
    factor_dia_extra: Decimal = Decimal("1.00"),
    horas_extras: Decimal = Decimal("0.00"),
    factor_hora_extra: Decimal = Decimal("1.50"),
    dias_no_trabajados: Decimal = Decimal("0.00"),
    descuento_adelantos_usd: Decimal = Decimal("0.00"),
    total_pagado_quincena_usd: Decimal = Decimal("0.00"),
) -> dict[str, Any]:
    sueldo_m = _q2(max(Decimal("0"), Decimal(str(sueldo_base_mensual or 0))))
    jornada = Decimal(str(horas_jornada_diaria or 8))
    if jornada <= Decimal("0"):
        jornada = Decimal("8.00")

    salario_diario = sueldo_m / Decimal("30")
    salario_hora = salario_diario / jornada

    dias_auto, es_prorrateado_auto, motivo_auto = calcular_dias_prorrateo_quincena(
        fecha_inicio_q=fecha_inicio_q,
        fecha_fin_q=fecha_fin_q,
        fecha_ingreso=fecha_ingreso,
        fecha_egreso=fecha_egreso,
    )
    if dias_laborados_override is not None:
        dias_lab = _q2(max(Decimal("0"), min(Decimal("15"), Decimal(str(dias_laborados_override)))))
        es_prorrateado = dias_lab < Decimal("15.00") or es_prorrateado_auto
        motivo = motivo_auto or ("Ajuste manual de días laborados" if dias_lab < Decimal("15.00") else "")
    else:
        dias_lab = dias_auto
        es_prorrateado = es_prorrateado_auto
        motivo = motivo_auto

    d_ext = _q2(max(Decimal("0"), Decimal(str(dias_extras or 0))))
    f_dia = _q2(max(Decimal("0"), Decimal(str(factor_dia_extra or 1))))
    h_ext = _q2(max(Decimal("0"), Decimal(str(horas_extras or 0))))
    f_hor = _q2(max(Decimal("0"), Decimal(str(factor_hora_extra or 1.5))))
    d_fal = _q2(max(Decimal("0"), Decimal(str(dias_no_trabajados or 0))))
    desc_adl = _q2(max(Decimal("0"), Decimal(str(descuento_adelantos_usd or 0))))
    ya_pagado = _q2(max(Decimal("0"), Decimal(str(total_pagado_quincena_usd or 0))))

    monto_base_prorrateado = _q2(salario_diario * dias_lab)
    monto_dias_extras = _q2(d_ext * salario_diario * f_dia)
    monto_horas_extras = _q2(h_ext * salario_hora * f_hor)
    monto_descuento_faltas = _q2(d_fal * salario_diario)

    bruto_devengado = _q2(
        max(
            Decimal("0"),
            monto_base_prorrateado + monto_dias_extras + monto_horas_extras - monto_descuento_faltas,
        )
    )
    sueldo_neto_quincena = _q2(max(Decimal("0"), bruto_devengado - desc_adl))
    faltante_sueldo = _q2(max(Decimal("0"), sueldo_neto_quincena - ya_pagado))

    quincena_pagada = (
        (sueldo_neto_quincena > Decimal("0") and faltante_sueldo <= Decimal("0.01"))
        or (sueldo_neto_quincena == Decimal("0") and ya_pagado > Decimal("0"))
    )

    return {
        "sueldo_base_mensual_usd": _r2(sueldo_m),
        "salario_diario_usd": _r2(salario_diario),
        "salario_hora_usd": float(salario_hora.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)),
        "horas_jornada_diaria": float(jornada),
        "dias_base_quincena": 15,
        "dias_laborados_prorrateo": float(dias_lab),
        "es_prorrateado": es_prorrateado,
        "motivo_prorrateo": motivo,
        "dias_extras": float(d_ext),
        "factor_dia_extra": float(f_dia),
        "horas_extras": float(h_ext),
        "factor_hora_extra": float(f_hor),
        "dias_no_trabajados": float(d_fal),
        "monto_prorrateado_usd": _r2(monto_base_prorrateado),
        "monto_dias_extras_usd": _r2(monto_dias_extras),
        "monto_horas_extras_usd": _r2(monto_horas_extras),
        "monto_descuento_faltas_usd": _r2(monto_descuento_faltas),
        "monto_descuento_adelantos_usd": _r2(desc_adl),
        "bruto_devengado_usd": _r2(bruto_devengado),
        "sueldo_neto_quincena_usd": _r2(sueldo_neto_quincena),
        "total_pagado_quincena_usd": _r2(ya_pagado),
        "faltante_sueldo_usd": _r2(faltante_sueldo),
        "quincena_pagada": quincena_pagada,
        "bloqueado_doble_pago": quincena_pagada,
    }


ORIGENES_DIGITALES_LEAD = {"LEAD", "WHATSAPP", "INSTAGRAM", "TIKTOK", "FACEBOOK"}
ROLES_DOBLE_ESCALA = {"ASESORA", "ENCARGADO_TIENDA", "LIDER", "LIDER_VENTAS"}


def es_origen_lead(origen_venta: str | None) -> bool:
    orig = (origen_venta or "PASILLO").strip().upper()
    return orig in ORIGENES_DIGITALES_LEAD


def tasas_comision_defecto_por_rol(rol: str | None) -> tuple[Decimal, Decimal]:
    """Devuelve (comision_pasillo_pct, comision_leads_pct) por defecto según rol comercial de Alfa."""
    r = (rol or "").strip().upper()
    if r in ("ENCARGADO_TIENDA", "ENCARGADO", "LIDER", "LIDER_VENTAS"):
        return Decimal("5.00"), Decimal("8.00")
    if r == "ASESORA":
        return Decimal("1.00"), Decimal("8.00")
    return Decimal("0.00"), Decimal("0.00")


def normalizar_tasa_liderazgo_entrada(valor: Decimal | float | int | str | None) -> Decimal:
    """Normaliza comision_liderazgo_pct a fracción decimal Numeric(5,4) (ej. 0.0200 para 2%).
    Si llega > 1 (ej. 2 o 2.0 en porcentaje), divide entre 100 automáticamente."""
    if valor is None or valor == "":
        return Decimal("0.0000")
    dec = Decimal(str(valor))
    if dec <= Decimal("0"):
        return Decimal("0.0000")
    if dec > Decimal("1"):
        dec = dec / Decimal("100")
    if dec > Decimal("1"):
        dec = Decimal("1.0000")
    return dec.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def obtener_tasa_liderazgo_empleado(usuario: Any) -> Decimal:
    """Devuelve la fracción decimal de comisión por liderazgo (ej. Decimal('0.0200') = 2%)."""
    if usuario is None:
        return Decimal("0.0000")
    raw = getattr(usuario, "comision_liderazgo_pct", None)
    if raw is None:
        return Decimal("0.0000")
    return normalizar_tasa_liderazgo_entrada(raw)


def obtener_tasas_comision_empleado(usuario: Any) -> tuple[Decimal, Decimal]:
    """
    Lee directamente (comision_pasillo_pct, comision_leads_pct) de la ficha del empleado.
    Si ambos están en 0.00 (usuarios históricos sin configurar), usa el fallback por rol comercial.
    """
    if usuario is None:
        return Decimal("0.00"), Decimal("0.00")
    pasillo = _q2(getattr(usuario, "comision_pasillo_pct", 0) or 0)
    leads = _q2(getattr(usuario, "comision_leads_pct", 0) or 0)
    if pasillo > Decimal("0") or leads > Decimal("0"):
        return pasillo, leads
    return tasas_comision_defecto_por_rol(getattr(usuario, "rol", ""))


def obtener_porcentaje_comision_venta(usuario: Any, origen_venta: str | None) -> Decimal:
    pasillo_pct, leads_pct = obtener_tasas_comision_empleado(usuario)
    return leads_pct if es_origen_lead(origen_venta) else pasillo_pct
