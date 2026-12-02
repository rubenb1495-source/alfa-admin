from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.configuracion import configuracion
from app.modelos import TasaDiaria, Usuario
from app.modelos_admin import AuditLog
from app.modelos_contabilidad import PlanCuenta
from app.modelos_finanzas import (
    EstadoVerificacionPago,
    EstadoVueltoPagoMovil,
    InstrumentoFinanciero,
    MonedaInstrumento,
    Pago,
    TipoMovimientoPago,
    Venta,
    VueltoPagoMovil,
)
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import requerir_admin, requerir_direccion_lectura
from app.servicios.contabilidad import crear_asiento_contable


enrutador = APIRouter(prefix="/api/administracion/vueltos", tags=["Vueltos en Bs (Pago Móvil)"])


def _q2(valor: Decimal | float | int) -> Decimal:
    return Decimal(str(valor or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _r2(valor: Decimal | float | int) -> float:
    return float(_q2(valor))


def _tz_caracas():
    try:
        return ZoneInfo(configuracion.ZONA_HORARIA)
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=-4))


def ahora_caracas() -> datetime:
    return datetime.now(_tz_caracas())


def normalizar_caracas(dt: datetime) -> datetime:
    tz = _tz_caracas()
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz)
    return dt.astimezone(tz)


def calcular_fecha_limite_pago(fecha_solicitud: datetime) -> datetime:
    """
    Regla de plazo de pago de vueltos en Bs (America/Caracas):
    - Lunes a Jueves -> día siguiente a las 11:00 AM.
    - Viernes, Sábado o Domingo -> lunes siguiente a las 11:00 AM.
    """
    dt = normalizar_caracas(fecha_solicitud)
    wd = dt.weekday()  # 0=Lun, 1=Mar, 2=Mie, 3=Jue, 4=Vie, 5=Sab, 6=Dom
    if wd in (0, 1, 2, 3):
        dias_extra = 1
    elif wd == 4:
        dias_extra = 3
    elif wd == 5:
        dias_extra = 2
    else:
        dias_extra = 1
    fecha_objetivo = dt.date() + timedelta(days=dias_extra)
    return datetime(
        fecha_objetivo.year,
        fecha_objetivo.month,
        fecha_objetivo.day,
        11,
        0,
        0,
        tzinfo=_tz_caracas(),
    )


def asegurar_cuenta_vueltos_por_pagar(bd: Session) -> None:
    """Garantiza idempotentemente la cuenta puente 2.1.05 Vueltos por Pagar (Pago Móvil)."""
    existe = bd.query(PlanCuenta.id).filter(PlanCuenta.codigo == "2.1.05").first()
    if existe is None:
        bd.add(
            PlanCuenta(
                codigo="2.1.05",
                nombre="Vueltos por Pagar (Pago Móvil)",
                tipo="PASIVO",
                naturaleza="ACREEDORA",
                activa=True,
            )
        )
        bd.flush()


def etiqueta_plazo_vuelto(v: VueltoPagoMovil, ref_now: datetime | None = None) -> str:
    if v.estado == EstadoVueltoPagoMovil.PAGADO.value:
        return "PAGADO"
    if v.estado == EstadoVueltoPagoMovil.ANULADO.value:
        return "ANULADO"
    ahora = normalizar_caracas(ref_now or ahora_caracas())
    limite = normalizar_caracas(v.fecha_limite_pago)
    if ahora > limite:
        return f"VENCIDO (plazo {limite.strftime('%d/%m %I:%M %p')})"
    if limite.weekday() == 0 and normalizar_caracas(v.fecha_solicitud).weekday() in (4, 5, 6):
        return f"PENDIENTE — Plazo hasta lunes {limite.strftime('%d/%m')} 11:00 AM"
    return f"PENDIENTE — Plazo hasta mañana {limite.strftime('%d/%m')} 11:00 AM"


def serializar_vuelto_pm(v: VueltoPagoMovil, ref_now: datetime | None = None) -> dict[str, Any]:
    ahora = normalizar_caracas(ref_now or ahora_caracas())
    limite = normalizar_caracas(v.fecha_limite_pago)
    solicitud = normalizar_caracas(v.fecha_solicitud)
    esta_vencido = v.estado == EstadoVueltoPagoMovil.PENDIENTE.value and ahora > limite

    return {
        "id": v.id,
        "codigo": v.codigo,
        "venta_id": v.venta_id,
        "numero_nota": v.venta.numero_venta if v.venta else f"VTA-{v.venta_id}",
        "fecha_venta": v.venta.fecha.isoformat() if v.venta and v.venta.fecha else solicitud.date().isoformat(),
        "sucursal_id": v.sucursal_id,
        "sucursal_nombre": v.sucursal.nombre if v.sucursal else "Tienda",
        "solicitado_por_id": v.solicitado_por_id,
        "solicitado_por_nombre": v.solicitado_por.nombre if v.solicitado_por else "Asesora",
        "metodo_recibido": v.metodo_recibido,
        "monto_venta_usd": _r2(v.monto_venta_usd),
        "monto_recibido_usd": _r2(v.monto_recibido_usd),
        "vuelto_usd": _r2(v.vuelto_usd),
        "tasa_usdt_aplicada": _r2(v.tasa_usdt_aplicada),
        "vuelto_bs": _r2(v.vuelto_bs),
        "cliente_banco": v.cliente_banco,
        "cliente_telefono": v.cliente_telefono,
        "cliente_cedula": v.cliente_cedula,
        "cliente_titular": v.cliente_titular,
        "estado": v.estado,
        "esta_vencido": esta_vencido,
        "etiqueta_estado": etiqueta_plazo_vuelto(v, ahora),
        "fecha_solicitud": solicitud.isoformat(),
        "fecha_limite_pago": limite.isoformat(),
        "cuenta_salida_id": v.cuenta_salida_id,
        "cuenta_salida_nombre": v.cuenta_salida.nombre if v.cuenta_salida else None,
        "referencia_pago": v.referencia_pago or "",
        "comprobante_url": v.comprobante_url or "",
        "fecha_pago": normalizar_caracas(v.fecha_pago).isoformat() if v.fecha_pago else None,
        "pagado_por_id": v.pagado_por_id,
        "pagado_por_nombre": v.pagado_por.nombre if v.pagado_por else None,
    }


@enrutador.get("")
def listar_vueltos_pago_movil(
    estado: str | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    fecha: date | None = Query(default=None),
    vencidos: bool | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Lista solicitudes de Vueltos en Bs por Pago Móvil con filtros y resumen operativo."""
    q = bd.query(VueltoPagoMovil).options(
        joinedload(VueltoPagoMovil.venta),
        joinedload(VueltoPagoMovil.sucursal),
        joinedload(VueltoPagoMovil.solicitado_por),
        joinedload(VueltoPagoMovil.cuenta_salida),
        joinedload(VueltoPagoMovil.pagado_por),
    )
    if estado:
        q = q.filter(VueltoPagoMovil.estado == estado.strip().upper())
    if sucursal_id is not None:
        q = q.filter(VueltoPagoMovil.sucursal_id == sucursal_id)

    filas = q.order_by(VueltoPagoMovil.id.desc()).limit(300).all()
    ahora = ahora_caracas()
    hoy = obtener_fecha_hoy()

    items: list[dict[str, Any]] = []
    for v in filas:
        ser = serializar_vuelto_pm(v, ahora)
        if fecha is not None:
            f_sol = normalizar_caracas(v.fecha_solicitud).date()
            f_pag = normalizar_caracas(v.fecha_pago).date() if v.fecha_pago else None
            if f_sol != fecha and f_pag != fecha:
                continue
        if vencidos is True and not ser["esta_vencido"]:
            continue
        if vencidos is False and ser["esta_vencido"]:
            continue
        items.append(ser)

    # Resumen global sobre pendientes actuales
    todos_pend = (
        bd.query(VueltoPagoMovil)
        .filter(VueltoPagoMovil.estado == EstadoVueltoPagoMovil.PENDIENTE.value)
        .all()
    )
    total_vencidos = 0
    total_pend_usd = Decimal("0")
    total_pend_bs = Decimal("0")
    for vp in todos_pend:
        if ahora > normalizar_caracas(vp.fecha_limite_pago):
            total_vencidos += 1
        total_pend_usd += Decimal(vp.vuelto_usd or 0)
        total_pend_bs += Decimal(vp.vuelto_bs or 0)

    pagados_hoy = [
        v
        for v in bd.query(VueltoPagoMovil)
        .filter(VueltoPagoMovil.estado == EstadoVueltoPagoMovil.PAGADO.value)
        .all()
        if v.fecha_pago and normalizar_caracas(v.fecha_pago).date() == hoy
    ]
    total_pagado_hoy_bs = sum((Decimal(v.vuelto_bs or 0) for v in pagados_hoy), Decimal("0"))

    cuentas_bs = (
        bd.query(InstrumentoFinanciero)
        .filter(
            InstrumentoFinanciero.activo.is_(True),
            InstrumentoFinanciero.moneda == MonedaInstrumento.BS.value,
        )
        .order_by(InstrumentoFinanciero.id.asc())
        .all()
    )

    tasa_vigente = (
        bd.query(TasaDiaria)
        .filter(TasaDiaria.fecha <= hoy)
        .order_by(TasaDiaria.fecha.desc())
        .first()
    )

    return {
        "resumen": {
            "total_pendientes": len(todos_pend),
            "total_vencidos": total_vencidos,
            "total_en_plazo": len(todos_pend) - total_vencidos,
            "total_pendiente_usd": _r2(total_pend_usd),
            "total_pendiente_bs": _r2(total_pend_bs),
            "total_pagados_hoy": len(pagados_hoy),
            "total_pagado_hoy_bs": _r2(total_pagado_hoy_bs),
        },
        "tasa_bcv_hoy": float(tasa_vigente.tasa_bcv) if tasa_vigente and tasa_vigente.tasa_bcv else 0.0,
        "tasa_usdt_hoy": float(tasa_vigente.tasa_usdt) if tasa_vigente and tasa_vigente.tasa_usdt else 0.0,
        "items": items,
        "cuentas_bs_disponibles": [
            {"id": c.id, "nombre": c.nombre, "moneda": c.moneda} for c in cuentas_bs
        ],
    }


class PagarVueltoEntrada(BaseModel):
    cuenta_salida_id: int
    referencia_pago: str = Field(min_length=2, max_length=120)
    comprobante_url: str = Field(default="", max_length=500)
    tipo_tasa: Literal["ORIGINAL", "USDT", "BCV", "BS_EXACTO"] = "ORIGINAL"
    monto_bs_override: Decimal | None = Field(default=None, gt=0)


@enrutador.post("/{vuelto_id}/pagar")
def pagar_vuelto_pago_movil(
    vuelto_id: int,
    datos: PagarVueltoEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Confirma el pago de un Vuelto en Bs por Pago Móvil (exclusivo ADMIN).
    Los montos (vuelto_usd, tasa_usdt_aplicada, vuelto_bs) son inmutables desde la venta.
    Descuenta del banco Bs elegido, liquida la cuenta puente 2.1.05 y registra auditoría.
    """
    vuelto = (
        bd.query(VueltoPagoMovil)
        .options(
            joinedload(VueltoPagoMovil.venta),
            joinedload(VueltoPagoMovil.sucursal),
            joinedload(VueltoPagoMovil.solicitado_por),
        )
        .filter(VueltoPagoMovil.id == vuelto_id)
        .first()
    )
    if vuelto is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Solicitud de vuelto no encontrada.",
        )
    if vuelto.estado != EstadoVueltoPagoMovil.PENDIENTE.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Este vuelto ya se encuentra en estado {vuelto.estado} y no puede pagarse nuevamente.",
        )

    cuenta = (
        bd.query(InstrumentoFinanciero)
        .filter(
            InstrumentoFinanciero.id == datos.cuenta_salida_id,
            InstrumentoFinanciero.activo.is_(True),
        )
        .first()
    )
    if cuenta is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cuenta bancaria de salida no encontrada o inactiva.",
        )
    if cuenta.moneda != MonedaInstrumento.BS.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La cuenta de salida para un Vuelto por Pago Móvil debe estar en Bolívares (BS).",
        )

    ahora = ahora_caracas()
    fecha_pago_date = ahora.date()
    numero_nota = vuelto.venta.numero_venta if vuelto.venta else f"VTA-{vuelto.venta_id}"

    # Recalcular monto en Bs si Administración eligió pagar a USDT, BCV o Bs exacto
    if datos.tipo_tasa != "ORIGINAL":
        tasa_vig = (
            bd.query(TasaDiaria)
            .filter(TasaDiaria.fecha <= fecha_pago_date)
            .order_by(TasaDiaria.fecha.desc())
            .first()
        )
        tasa_bcv_v = Decimal(tasa_vig.tasa_bcv) if tasa_vig and tasa_vig.tasa_bcv else Decimal("0")
        tasa_usdt_v = Decimal(tasa_vig.tasa_usdt) if tasa_vig and tasa_vig.tasa_usdt else Decimal("0")
        if datos.tipo_tasa == "USDT":
            if tasa_usdt_v <= Decimal("0"):
                raise HTTPException(status_code=400, detail="No existe tasa USDT vigente para recalcular el vuelto.")
            vuelto.tasa_usdt_aplicada = _q2(tasa_usdt_v)
            vuelto.vuelto_bs = _q2(Decimal(vuelto.vuelto_usd or 0) * tasa_usdt_v)
        elif datos.tipo_tasa == "BCV":
            if tasa_bcv_v <= Decimal("0"):
                raise HTTPException(status_code=400, detail="No existe tasa BCV vigente para recalcular el vuelto.")
            vuelto.tasa_usdt_aplicada = _q2(tasa_bcv_v)
            vuelto.vuelto_bs = _q2(Decimal(vuelto.vuelto_usd or 0) * tasa_bcv_v)
        elif datos.tipo_tasa == "BS_EXACTO":
            if datos.monto_bs_override is None or datos.monto_bs_override <= Decimal("0"):
                raise HTTPException(status_code=400, detail="Debes indicar el monto exacto en Bs para pagar.")
            vuelto.vuelto_bs = _q2(datos.monto_bs_override)
            if Decimal(vuelto.vuelto_usd or 0) > Decimal("0"):
                vuelto.tasa_usdt_aplicada = _q2(vuelto.vuelto_bs / Decimal(vuelto.vuelto_usd))

    # 1. Registrar egreso en Tesorería (Pago EGRESO en Bs del banco elegido)
    egreso_pago = Pago(
        venta_id=None,
        instrumento_id=cuenta.id,
        fecha=fecha_pago_date,
        tipo_movimiento=TipoMovimientoPago.EGRESO.value,
        tipo_documento="VUELTO_PM",
        monto_moneda_origen=_q2(vuelto.vuelto_bs),
        moneda=MonedaInstrumento.BS.value,
        tasa_bcv_dia=Decimal("0"),
        tasa_usdt_dia=_q2(vuelto.tasa_usdt_aplicada),
        usd_nominal=_q2(vuelto.vuelto_usd),
        usd_real=_q2(vuelto.vuelto_usd),
        cubre_promo_usd=Decimal("0"),
        referencia=datos.referencia_pago.strip(),
        estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
        verificado_por_id=usuario_actual.id,
        categoria="VUELTO_PAGO_MOVIL",
        origen_tipo="VUELTO_PAGO_MOVIL",
        origen_id=vuelto.id,
        nota=(
            f"Vuelto {vuelto.codigo} · Nota {numero_nota} · "
            f"{vuelto.cliente_titular} ({vuelto.cliente_banco} {vuelto.cliente_telefono})"
        ),
    )
    bd.add(egreso_pago)

    # 2. Actualizar estado del vuelto
    vuelto.estado = EstadoVueltoPagoMovil.PAGADO.value
    vuelto.cuenta_salida_id = cuenta.id
    vuelto.referencia_pago = datos.referencia_pago.strip()
    vuelto.comprobante_url = datos.comprobante_url.strip()
    vuelto.fecha_pago = ahora
    vuelto.pagado_por_id = usuario_actual.id

    # 3. Asiento contable: liquidar cuenta puente 2.1.05 Vueltos por Pagar vs 1.1.01 Cajas y Bancos
    asegurar_cuenta_vueltos_por_pagar(bd)
    crear_asiento_contable(
        bd=bd,
        usuario=usuario_actual,
        fecha_op=fecha_pago_date,
        descripcion=f"Pago Vuelto PM {vuelto.codigo} ({numero_nota}) · Ref {vuelto.referencia_pago}",
        origen_tipo="VUELTO_PAGO_MOVIL",
        origen_id=vuelto.id,
        lineas=[
            {
                "cuenta_codigo": "2.1.05",
                "debe_usd": _q2(vuelto.vuelto_usd),
                "haber_usd": Decimal("0"),
                "nota": f"Liquidación Vuelto por Pagar {vuelto.codigo} ({numero_nota})",
            },
            {
                "cuenta_codigo": "1.1.01",
                "debe_usd": Decimal("0"),
                "haber_usd": _q2(vuelto.vuelto_usd),
                "nota": f"Salida Bs {vuelto.vuelto_bs} por {cuenta.nombre} · Ref {vuelto.referencia_pago}",
            },
        ],
    )

    # 4. Auditoría
    bd.add(
        AuditLog(
            usuario_id=usuario_actual.id,
            usuario_nombre=usuario_actual.nombre,
            rol=usuario_actual.rol,
            modulo="TESORERIA",
            accion="PAGAR_VUELTO_PM",
            entidad_id=vuelto.codigo,
            datos_anteriores_json=json.dumps({"estado": "PENDIENTE"}, ensure_ascii=False),
            datos_nuevos_json=json.dumps(
                {
                    "estado": "PAGADO",
                    "codigo": vuelto.codigo,
                    "numero_nota": numero_nota,
                    "vuelto_usd": _r2(vuelto.vuelto_usd),
                    "tasa_usdt_aplicada": _r2(vuelto.tasa_usdt_aplicada),
                    "vuelto_bs": _r2(vuelto.vuelto_bs),
                    "cuenta_salida_id": cuenta.id,
                    "cuenta_salida_nombre": cuenta.nombre,
                    "referencia_pago": vuelto.referencia_pago,
                },
                ensure_ascii=False,
            ),
        )
    )
    bd.commit()
    bd.refresh(vuelto)

    vuelto_full = (
        bd.query(VueltoPagoMovil)
        .options(
            joinedload(VueltoPagoMovil.venta),
            joinedload(VueltoPagoMovil.sucursal),
            joinedload(VueltoPagoMovil.solicitado_por),
            joinedload(VueltoPagoMovil.cuenta_salida),
            joinedload(VueltoPagoMovil.pagado_por),
        )
        .filter(VueltoPagoMovil.id == vuelto.id)
        .first()
    )
    return {
        "mensaje": f"Vuelto {vuelto.codigo} marcado como PAGADO por Bs {_r2(vuelto.vuelto_bs):,.2f}.",
        "vuelto": serializar_vuelto_pm(vuelto_full or vuelto, ahora),
    }
