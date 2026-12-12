from __future__ import annotations

import calendar
import io
import json
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import BaseModel, Field, field_validator
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.core.brand import dibujar_encabezado_y_marca_agua_alfa
from app.modelos import Sucursal, TasaDiaria, Usuario
from app.modelos_admin import (
    ActivoFijo,
    AuditLog,
    ConciliacionBancaria,
    ContratoPoliza,
    FacturaGastoFiscal,
    Nomina,
    NominaDetalle,
    NominaNovedadQuincena,
    ObligacionLegal,
    PrestamoPersonal,
    RetencionFiscal,
)
from app.modelos_finanzas import (
    EstadoLiquidacionComision,
    EstadoMovimientoTesoreria,
    EstadoVenta,
    EstadoVerificacionPago,
    ExtractoBancario,
    InstrumentoFinanciero,
    LiquidacionComision,
    MonedaInstrumento,
    MovimientoTesoreria,
    Pago,
    TipoDocumentoPago,
    TipoMovimientoPago,
    Venta,
    VentaDetalle,
)
from app.rutas.logistica import generar_correlativo
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import requerir_admin, requerir_direccion_lectura
from app.servicios.contabilidad import crear_asiento_contable
from app.servicios.limpieza_simulacion import limpiar_datos_simulacion
from app.servicios.nomina_calculo import calcular_nomina_quincena
from app.utils.permisos import require_permission


enrutador = APIRouter(prefix="/api/admin", tags=["Departamento de Administración y Finanzas"])


def _cuenta_gasto_por_categoria(categoria: str, descripcion: str = "") -> str:
    txt = f"{categoria} {descripcion}".upper()
    if any(k in txt for k in ("ENVIO", "ENVÍO", "DELIVERY", "DESPACHO", "FLETE")):
        return "6.1.02"
    if "ALQUILER" in txt and ("ALMACEN" in txt or "ALMACÉN" in txt):
        return "7.2.02"
    if "ALQUILER" in txt:
        return "7.2.01"
    if "CONDOMINIO" in txt:
        return "7.2.03"
    if any(k in txt for k in ("SENIAT", "ISLR", "IGTF", "IVA")):
        return "9.1.01"
    if any(k in txt for k in ("ALCALDIA", "ALCALDÍA", "MUNICIPAL", "PATENTE", "ISAE")):
        return "9.1.02"
    if any(k in txt for k in ("SERVICIO", "INTERNET", "ELECTRICIDAD", "AGUA", "TELEFON")):
        return "7.3.01"
    if "GARANTIA" in txt or "GARANTÍA" in txt:
        return "6.1.03"
    if "COMISION" in txt and "BANC" in txt:
        return "8.1.01"
    return "7.3.02"


def _q2(valor: Decimal | float | int | str) -> Decimal:
    return Decimal(str(valor or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _r2(valor: Decimal) -> float:
    return float(_q2(valor))


def _tasa_bcv_fecha(bd: Session, fecha_ref: date) -> Decimal:
    t = bd.query(TasaDiaria).filter(TasaDiaria.fecha <= fecha_ref).order_by(TasaDiaria.fecha.desc()).first()
    if t and t.tasa_bcv and t.tasa_bcv > 0:
        return Decimal(t.tasa_bcv)
    return Decimal("1")


def registrar_auditoria(
    bd: Session,
    usuario: Usuario,
    modulo: str,
    accion: str,
    entidad_id: int | str,
    datos_anteriores: dict[str, Any] | None = None,
    datos_nuevos: dict[str, Any] | None = None,
) -> None:
    """Registra una entrada inmutable en audit_logs."""
    bd.add(
        AuditLog(
            usuario_id=usuario.id,
            usuario_nombre=usuario.nombre,
            rol=usuario.rol,
            modulo=modulo.upper(),
            accion=accion.upper(),
            entidad_id=str(entidad_id),
            datos_anteriores_json=json.dumps(datos_anteriores or {}, default=str, ensure_ascii=False),
            datos_nuevos_json=json.dumps(datos_nuevos or {}, default=str, ensure_ascii=False),
        )
    )


def _descontar_en_tesoreria(
    bd: Session,
    usuario: Usuario,
    instrumento_id: int,
    monto_usd: Decimal,
    fecha_op: date,
    categoria: str,
    origen_tipo: str,
    origen_id: int,
    referencia: str,
    nota: str,
) -> Pago:
    inst = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.id == instrumento_id, InstrumentoFinanciero.activo.is_(True))
        .first()
    )
    if inst is None:
        raise HTTPException(status_code=404, detail="Instrumento financiero no encontrado.")
    from app.servicios.instrumentos import exigir_instrumento_liquido

    exigir_instrumento_liquido(inst, "egresos, gastos, compras o nómina")

    tasa_bcv = _tasa_bcv_fecha(bd, fecha_op)
    monto_origen = _q2(monto_usd * tasa_bcv) if inst.moneda == MonedaInstrumento.BS.value else _q2(monto_usd)

    pago = Pago(
        instrumento_id=inst.id,
        fecha=fecha_op,
        tipo_movimiento=TipoMovimientoPago.EGRESO.value,
        tipo_documento=TipoDocumentoPago.GASTO.value,
        monto_moneda_origen=monto_origen,
        moneda=inst.moneda,
        tasa_bcv_dia=tasa_bcv,
        tasa_usdt_dia=tasa_bcv,
        usd_nominal=_q2(monto_usd),
        usd_real=_q2(monto_usd),
        cubre_promo_usd=_q2(monto_usd),
        referencia=referencia.strip(),
        estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
        verificado_por_id=usuario.id,
        anulado=False,
        categoria=categoria,
        origen_tipo=origen_tipo,
        origen_id=origen_id,
        nota=nota,
    )
    bd.add(pago)
    bd.flush()
    return pago


# ---------------- 1. Gastos Operativos, Servicios y CxP ----------------


class FacturaGastoCrearEntrada(BaseModel):
    rif_proveedor: str = Field(default="", max_length=40)
    razon_social: str = Field(min_length=2, max_length=180)
    numero_factura: str = Field(default="", max_length=60)
    numero_control: str = Field(default="", max_length=60)
    fecha_emision: date | None = None
    fecha_vencimiento: date | None = None
    categoria: str = Field(default="Varios", max_length=80)
    subcategoria_servicio: str = Field(default="", max_length=120)
    referencia_pago: str = Field(default="", max_length=120)
    es_deducible: bool = True
    es_recurrente: bool = False
    base_imponible_bs: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    monto_exento_bs: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    alicuota_iva: Decimal = Field(default=Decimal("16.00"), ge=Decimal("0"))
    igtf_bs: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    tasa_bcv_fecha: Decimal | None = Field(default=None, gt=Decimal("0"))
    observaciones: str = Field(default="", max_length=500)

    @field_validator("fecha_emision", "fecha_vencimiento", "tasa_bcv_fecha", mode="before")
    @classmethod
    def _opt_vacio_a_none(cls, v: Any) -> Any:
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("base_imponible_bs", "monto_exento_bs", "alicuota_iva", "igtf_bs", mode="before")
    @classmethod
    def _num_vacio_a_cero(cls, v: Any) -> Any:
        if v is None or (isinstance(v, str) and not v.strip()):
            return Decimal("0")
        if isinstance(v, str):
            return v.strip().replace(",", ".")
        return v


class PagarGastoEntrada(BaseModel):
    instrumento_pago_id: int
    monto_usd: Decimal = Field(gt=Decimal("0"))
    referencia: str = Field(default="", max_length=120)
    nota: str = Field(default="", max_length=255)


@enrutador.get("/gastos")
def listar_gastos(
    estado: str | None = Query(default=None),
    categoria: str | None = Query(default=None),
    _usuario: Usuario = Depends(require_permission("gastos", modo="ver")),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    q = bd.query(FacturaGastoFiscal).order_by(FacturaGastoFiscal.fecha_emision.desc(), FacturaGastoFiscal.id.desc())
    if estado:
        q = q.filter(FacturaGastoFiscal.estado == estado.upper())
    if categoria:
        q = q.filter(FacturaGastoFiscal.categoria == categoria)
    filas = q.limit(200).all()
    return [
        {
            "id": f.id,
            "rif_proveedor": f.rif_proveedor,
            "razon_social": f.razon_social,
            "numero_factura": f.numero_factura,
            "numero_control": f.numero_control,
            "fecha_emision": f.fecha_emision.isoformat(),
            "fecha_vencimiento": f.fecha_vencimiento.isoformat() if f.fecha_vencimiento else None,
            "categoria": f.categoria,
            "subcategoria_servicio": f.subcategoria_servicio or "",
            "referencia_pago": f.referencia_pago or "",
            "es_deducible": f.es_deducible,
            "es_recurrente": f.es_recurrente,
            "base_imponible_bs": _r2(f.base_imponible_bs),
            "monto_exento_bs": _r2(f.monto_exento_bs),
            "alicuota_iva": float(f.alicuota_iva),
            "monto_iva_bs": _r2(f.monto_iva_bs),
            "igtf_bs": _r2(f.igtf_bs),
            "monto_total_bs": _r2(f.monto_total_bs),
            "tasa_bcv_fecha": float(f.tasa_bcv_fecha),
            "monto_total_usd": _r2(f.monto_total_usd),
            "monto_pagado_usd": _r2(f.monto_pagado_usd),
            "saldo_pendiente_usd": _r2(max(Decimal("0"), f.monto_total_usd - f.monto_pagado_usd)),
            "estado": f.estado,
            "observaciones": f.observaciones,
        }
        for f in filas
    ]


@enrutador.post("/gastos", status_code=status.HTTP_201_CREATED)
def crear_factura_gasto(
    datos: FacturaGastoCrearEntrada,
    usuario_actual: Usuario = Depends(require_permission("gastos", modo="editar")),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    fecha_em = datos.fecha_emision or obtener_fecha_hoy()
    tasa = datos.tasa_bcv_fecha or _tasa_bcv_fecha(bd, fecha_em)
    iva_bs = _q2(datos.base_imponible_bs * (datos.alicuota_iva / Decimal("100")))
    total_bs = _q2(datos.base_imponible_bs + datos.monto_exento_bs + iva_bs + datos.igtf_bs)
    total_usd = _q2(total_bs / tasa) if tasa > 0 else Decimal("0")

    gasto = FacturaGastoFiscal(
        rif_proveedor=datos.rif_proveedor.strip().upper(),
        razon_social=datos.razon_social.strip(),
        numero_factura=datos.numero_factura.strip(),
        numero_control=datos.numero_control.strip(),
        fecha_emision=fecha_em,
        fecha_vencimiento=datos.fecha_vencimiento,
        categoria=datos.categoria.strip(),
        subcategoria_servicio=datos.subcategoria_servicio.strip(),
        referencia_pago=datos.referencia_pago.strip(),
        es_deducible=datos.es_deducible,
        es_recurrente=datos.es_recurrente,
        base_imponible_bs=_q2(datos.base_imponible_bs),
        monto_exento_bs=_q2(datos.monto_exento_bs),
        alicuota_iva=datos.alicuota_iva,
        monto_iva_bs=iva_bs,
        igtf_bs=_q2(datos.igtf_bs),
        monto_total_bs=total_bs,
        tasa_bcv_fecha=tasa,
        monto_total_usd=total_usd,
        monto_pagado_usd=Decimal("0"),
        estado="PENDIENTE",
        observaciones=datos.observaciones.strip(),
        registrado_por_id=usuario_actual.id,
    )
    bd.add(gasto)
    bd.flush()
    registrar_auditoria(
        bd,
        usuario_actual,
        "GASTOS_CXP",
        "CREAR",
        gasto.id,
        datos_nuevos={"razon_social": gasto.razon_social, "monto_total_usd": float(total_usd)},
    )
    bd.commit()
    return {
        "id": gasto.id,
        "razon_social": gasto.razon_social,
        "categoria": gasto.categoria,
        "subcategoria_servicio": gasto.subcategoria_servicio,
        "referencia_pago": gasto.referencia_pago,
        "monto_iva_bs": _r2(iva_bs),
        "monto_total_bs": _r2(total_bs),
        "monto_total_usd": _r2(total_usd),
        "estado": gasto.estado,
    }


@enrutador.post("/gastos/{gasto_id}/pagar")
def pagar_factura_gasto(
    gasto_id: int,
    datos: PagarGastoEntrada,
    usuario_actual: Usuario = Depends(require_permission("gastos", modo="editar")),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    gasto = bd.query(FacturaGastoFiscal).filter(FacturaGastoFiscal.id == gasto_id).first()
    if gasto is None:
        raise HTTPException(status_code=404, detail="Factura de gasto no encontrada.")
    if gasto.estado == "PAGADA":
        raise HTTPException(status_code=400, detail="Esta factura ya está pagada en su totalidad.")

    pendiente = gasto.monto_total_usd - gasto.monto_pagado_usd
    if datos.monto_usd > pendiente + Decimal("0.01"):
        raise HTTPException(
            status_code=400,
            detail=f"El monto excede el saldo pendiente (${_r2(pendiente):.2f}).",
        )

    estado_ant = gasto.estado
    pago = _descontar_en_tesoreria(
        bd=bd,
        usuario=usuario_actual,
        instrumento_id=datos.instrumento_pago_id,
        monto_usd=datos.monto_usd,
        fecha_op=obtener_fecha_hoy(),
        categoria=f"Gasto · {gasto.categoria}" + (f" ({gasto.subcategoria_servicio})" if gasto.subcategoria_servicio else ""),
        origen_tipo="FACTURA_GASTO",
        origen_id=gasto.id,
        referencia=datos.referencia or gasto.referencia_pago or gasto.numero_factura,
        nota=datos.nota or f"Pago a {gasto.razon_social} ({gasto.numero_factura})",
    )
    if datos.referencia.strip():
        gasto.referencia_pago = datos.referencia.strip()
    gasto.monto_pagado_usd = _q2(gasto.monto_pagado_usd + datos.monto_usd)
    gasto.estado = "PAGADA" if gasto.monto_pagado_usd >= gasto.monto_total_usd - Decimal("0.01") else "PARCIAL"

    cta_gasto = _cuenta_gasto_por_categoria(gasto.categoria, gasto.observaciones)
    crear_asiento_contable(
        bd=bd,
        usuario=usuario_actual,
        fecha_op=obtener_fecha_hoy(),
        descripcion=f"Pago Gasto ({gasto.categoria}): {gasto.razon_social} - {gasto.observaciones[:80]}",
        origen_tipo="FACTURA_GASTO",
        origen_id=gasto.id,
        lineas=[
            {"cuenta_codigo": cta_gasto, "debe_usd": datos.monto_usd, "haber_usd": 0, "nota": gasto.observaciones[:120]},
            {"cuenta_codigo": "1.1.01", "debe_usd": 0, "haber_usd": datos.monto_usd, "nota": f"Egreso pago {gasto.numero_factura}"},
        ],
    )

    registrar_auditoria(
        bd,
        usuario_actual,
        "GASTOS_CXP",
        "PAGAR",
        gasto.id,
        datos_anteriores={"estado": estado_ant},
        datos_nuevos={"estado": gasto.estado, "monto_pagado_usd": float(gasto.monto_pagado_usd), "pago_id": pago.id},
    )
    bd.commit()
    return {
        "id": gasto.id,
        "estado": gasto.estado,
        "monto_pagado_usd": _r2(gasto.monto_pagado_usd),
        "pago_id": pago.id,
    }


@enrutador.post("/cxp/{cxp_id}/pagar")
def pagar_cuenta_por_pagar_proveedor(
    cxp_id: int,
    datos: PagarGastoEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Registra un abono parcial o total a una Cuenta por Pagar de proveedor (crédito/consignación) en partida doble."""
    from app.modelos_finanzas import CuentaPorPagar

    cxp = bd.query(CuentaPorPagar).filter(CuentaPorPagar.id == cxp_id).first()
    if cxp is None:
        raise HTTPException(status_code=404, detail="Cuenta por pagar no encontrada.")
    if cxp.estado == "PAGADA" or Decimal(cxp.monto_pendiente_usd or 0) <= Decimal("0"):
        raise HTTPException(status_code=400, detail="Esta cuenta por pagar ya está liquidada.")

    pendiente = _q2(Decimal(cxp.monto_pendiente_usd or 0))
    if datos.monto_usd > pendiente + Decimal("0.01"):
        raise HTTPException(
            status_code=400,
            detail=f"El monto (${_r2(datos.monto_usd):.2f}) excede el saldo pendiente (${_r2(pendiente):.2f}).",
        )

    estado_ant = cxp.estado
    pago = _descontar_en_tesoreria(
        bd=bd,
        usuario=usuario_actual,
        instrumento_id=datos.instrumento_pago_id,
        monto_usd=datos.monto_usd,
        fecha_op=obtener_fecha_hoy(),
        categoria=f"Pago Proveedor · {cxp.proveedor_nombre}",
        origen_tipo="CXP_PROVEEDOR",
        origen_id=cxp.id,
        referencia=datos.referencia or cxp.referencia or f"CXP-{cxp.id}",
        nota=datos.nota or f"Abono a proveedor {cxp.proveedor_nombre} ({cxp.concepto})",
    )
    pago.tipo_documento = TipoDocumentoPago.COMPRA.value

    nuevo_pendiente = max(Decimal("0"), _q2(pendiente - datos.monto_usd))
    cxp.monto_pendiente_usd = nuevo_pendiente
    cxp.estado = "PAGADA" if nuevo_pendiente <= Decimal("0.01") else "PARCIAL"

    crear_asiento_contable(
        bd=bd,
        usuario=usuario_actual,
        fecha_op=obtener_fecha_hoy(),
        descripcion=f"Abono CxP Proveedor {cxp.proveedor_nombre}: {cxp.concepto[:80]}",
        origen_tipo="CXP_PROVEEDOR",
        origen_id=cxp.id,
        lineas=[
            {"cuenta_codigo": "2.1.01", "debe_usd": datos.monto_usd, "haber_usd": 0, "nota": f"Rebaja CxP {cxp.proveedor_nombre}"},
            {"cuenta_codigo": "1.1.01", "debe_usd": 0, "haber_usd": datos.monto_usd, "nota": f"Pago proveedor {cxp.referencia or cxp.id}"},
        ],
    )

    registrar_auditoria(
        bd,
        usuario_actual,
        "GASTOS_CXP",
        "PAGAR_CXP",
        cxp.id,
        datos_anteriores={"estado": estado_ant, "monto_pendiente_usd": float(pendiente)},
        datos_nuevos={"estado": cxp.estado, "monto_pendiente_usd": float(nuevo_pendiente), "pago_id": pago.id},
    )
    bd.commit()
    return {
        "id": cxp.id,
        "proveedor_nombre": cxp.proveedor_nombre,
        "estado": cxp.estado,
        "monto_abonado_usd": _r2(datos.monto_usd),
        "monto_pendiente_usd": _r2(nuevo_pendiente),
        "pago_id": pago.id,
    }


# ---------------- 2. Fiscal y Tributario (Libros IVA, Retenciones, Obligaciones) ----------------


@enrutador.get("/fiscal/libros")
def obtener_libros_iva(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    _usuario: Usuario = Depends(require_permission("gestion_fiscal", modo="ver")),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    f_fin = fecha_fin or hoy
    f_ini = fecha_inicio or date(f_fin.year, f_fin.month, 1)

    compras = (
        bd.query(FacturaGastoFiscal)
        .filter(
            FacturaGastoFiscal.es_deducible.is_(True),
            FacturaGastoFiscal.fecha_emision >= f_ini,
            FacturaGastoFiscal.fecha_emision <= f_fin,
            FacturaGastoFiscal.estado != "ANULADA",
        )
        .order_by(FacturaGastoFiscal.fecha_emision.asc())
        .all()
    )
    ventas = (
        bd.query(Venta)
        .options(joinedload(Venta.cliente))
        .filter(
            Venta.es_factura.is_(True),
            Venta.fecha >= f_ini,
            Venta.fecha <= f_fin,
            Venta.estado.notin_([EstadoVenta.ANULADA.value, EstadoVenta.DEVUELTA.value]),
        )
        .order_by(Venta.fecha.asc())
        .all()
    )

    libro_compras = [
        {
            "fecha": c.fecha_emision.isoformat(),
            "rif": c.rif_proveedor,
            "razon_social": c.razon_social,
            "numero_factura": c.numero_factura,
            "numero_control": c.numero_control,
            "base_imponible_bs": _r2(c.base_imponible_bs),
            "exento_bs": _r2(c.monto_exento_bs),
            "alicuota": float(c.alicuota_iva),
            "iva_bs": _r2(c.monto_iva_bs),
            "igtf_bs": _r2(c.igtf_bs),
            "total_bs": _r2(c.monto_total_bs),
            "tasa_bcv": float(c.tasa_bcv_fecha),
            "total_usd": _r2(c.monto_total_usd),
        }
        for c in compras
    ]

    libro_ventas: list[dict[str, Any]] = []
    for v in ventas:
        tasa_v = Decimal(v.tasa_bcv_snapshot or 1)
        total_bs_v = _q2(Decimal(v.total_promo_usd or 0) * tasa_v)
        base_bs_v = _q2(total_bs_v / Decimal("1.16"))
        iva_bs_v = _q2(total_bs_v - base_bs_v)
        libro_ventas.append(
            {
                "fecha": v.fecha.isoformat(),
                "rif": v.cliente.rif_cedula if v.cliente else "V-00000000",
                "razon_social": v.cliente.nombre if v.cliente else "Consumidor Final",
                "numero_factura": v.numero_venta,
                "numero_control": v.numero_venta,
                "base_imponible_bs": _r2(base_bs_v),
                "exento_bs": 0.0,
                "alicuota": 16.0,
                "iva_bs": _r2(iva_bs_v),
                "total_bs": _r2(total_bs_v),
                "tasa_bcv": float(tasa_v),
                "total_usd": _r2(Decimal(v.total_promo_usd or 0)),
            }
        )

    credito_fiscal_bs = sum((Decimal(str(x["iva_bs"])) for x in libro_compras), Decimal("0"))
    debito_fiscal_bs = sum((Decimal(str(x["iva_bs"])) for x in libro_ventas), Decimal("0"))
    cuota_tributaria_bs = _q2(debito_fiscal_bs - credito_fiscal_bs)

    return {
        "periodo": {"fecha_inicio": f_ini.isoformat(), "fecha_fin": f_fin.isoformat()},
        "resumen": {
            "debito_fiscal_bs": _r2(debito_fiscal_bs),
            "credito_fiscal_bs": _r2(credito_fiscal_bs),
            "cuota_tributaria_bs": _r2(cuota_tributaria_bs),
            "facturas_compras": len(libro_compras),
            "facturas_ventas": len(libro_ventas),
        },
        "libro_compras": libro_compras,
        "libro_ventas": libro_ventas,
    }


@enrutador.get("/fiscal/libros/excel")
def exportar_libro_iva_excel(
    tipo: str = Query(pattern="^(COMPRAS|VENTAS)$"),
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> StreamingResponse:
    datos = obtener_libros_iva(fecha_inicio, fecha_fin, usuario, bd)
    filas = datos["libro_compras"] if tipo == "COMPRAS" else datos["libro_ventas"]

    wb = Workbook()
    ws = wb.active
    ws.title = f"Libro_{tipo}"
    ws.append([f"ALFA IMPORTACIONES, C.A. — RIF J-50793794-1 — LIBRO DE {tipo} (IVA)"])
    ws.append([f"Periodo: {datos['periodo']['fecha_inicio']} al {datos['periodo']['fecha_fin']}"])
    ws.append([])
    headers = [
        "Fecha",
        "RIF",
        "Razón Social",
        "Nro. Factura",
        "Nro. Control",
        "Base Imponible (Bs)",
        "Exento (Bs)",
        "Alícuota (%)",
        "IVA (Bs)",
        "Total (Bs)",
        "Tasa BCV",
        "Equivalente USD",
    ]
    ws.append(headers)
    fill = PatternFill(start_color="003566", end_color="003566", fill_type="solid")
    for idx in range(1, len(headers) + 1):
        c = ws.cell(row=4, column=idx)
        c.fill = fill
        c.font = Font(color="FFFFFF", bold=True)
        c.alignment = Alignment(horizontal="center")

    for r in filas:
        ws.append([
            r["fecha"],
            r["rif"],
            r["razon_social"],
            r["numero_factura"],
            r["numero_control"],
            r["base_imponible_bs"],
            r["exento_bs"],
            r["alicuota"],
            r["iva_bs"],
            r["total_bs"],
            r["tasa_bcv"],
            r["total_usd"],
        ])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="libro_{tipo.lower()}_iva.xlsx"'},
    )


class RetencionCrearEntrada(BaseModel):
    tipo: str = Field(pattern="^(IVA|ISLR)$")
    factura_gasto_id: int | None = None
    rif_sujeto: str = Field(min_length=4, max_length=40)
    razon_social: str = Field(min_length=2, max_length=180)
    numero_factura_ref: str = Field(default="", max_length=60)
    numero_control_ref: str = Field(default="", max_length=60)
    fecha_emision: date | None = None
    base_imponible_bs: Decimal = Field(gt=Decimal("0"))
    porcentaje_retencion: Decimal = Field(gt=Decimal("0"), le=Decimal("100"))
    concepto: str = Field(default="", max_length=200)


@enrutador.get("/fiscal/retenciones")
def listar_retenciones(
    _usuario: Usuario = Depends(require_permission("gestion_fiscal", modo="ver")),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    filas = bd.query(RetencionFiscal).order_by(RetencionFiscal.id.desc()).limit(150).all()
    return [
        {
            "id": r.id,
            "numero_comprobante": r.numero_comprobante,
            "tipo": r.tipo,
            "rif_sujeto": r.rif_sujeto,
            "razon_social": r.razon_social,
            "numero_factura_ref": r.numero_factura_ref,
            "fecha_emision": r.fecha_emision.isoformat(),
            "periodo_fiscal": r.periodo_fiscal,
            "base_imponible_bs": _r2(r.base_imponible_bs),
            "porcentaje_retencion": float(r.porcentaje_retencion),
            "monto_retenido_bs": _r2(r.monto_retenido_bs),
            "monto_retenido_usd": _r2(r.monto_retenido_usd),
            "concepto": r.concepto,
            "estado": r.estado,
        }
        for r in filas
    ]


@enrutador.post("/fiscal/retenciones", status_code=status.HTTP_201_CREATED)
def crear_retencion(
    datos: RetencionCrearEntrada,
    usuario_actual: Usuario = Depends(require_permission("gestion_fiscal", modo="editar")),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    fecha_em = datos.fecha_emision or obtener_fecha_hoy()
    periodo = fecha_em.strftime("%Y%m")
    count = bd.query(func.count(RetencionFiscal.id)).filter(RetencionFiscal.periodo_fiscal == periodo).scalar() or 0
    num_comp = f"{periodo}{int(count) + 1:08d}"

    tasa = _tasa_bcv_fecha(bd, fecha_em)
    retenido_bs = _q2(datos.base_imponible_bs * (datos.porcentaje_retencion / Decimal("100")))
    retenido_usd = _q2(retenido_bs / tasa) if tasa > 0 else Decimal("0")

    ret = RetencionFiscal(
        numero_comprobante=num_comp,
        tipo=datos.tipo,
        factura_gasto_id=datos.factura_gasto_id,
        rif_sujeto=datos.rif_sujeto.strip().upper(),
        razon_social=datos.razon_social.strip(),
        numero_factura_ref=datos.numero_factura_ref.strip(),
        numero_control_ref=datos.numero_control_ref.strip(),
        fecha_emision=fecha_em,
        periodo_fiscal=periodo,
        base_imponible_bs=_q2(datos.base_imponible_bs),
        porcentaje_retencion=datos.porcentaje_retencion,
        monto_retenido_bs=retenido_bs,
        monto_retenido_usd=retenido_usd,
        concepto=datos.concepto.strip() or f"Retención {datos.tipo}",
        registrado_por_id=usuario_actual.id,
    )
    bd.add(ret)
    bd.flush()
    registrar_auditoria(
        bd,
        usuario_actual,
        "FISCAL",
        "CREAR",
        ret.id,
        datos_nuevos={"comprobante": num_comp, "tipo": ret.tipo, "monto_retenido_bs": float(retenido_bs)},
    )
    bd.commit()
    return {
        "id": ret.id,
        "numero_comprobante": ret.numero_comprobante,
        "tipo": ret.tipo,
        "monto_retenido_bs": _r2(retenido_bs),
        "monto_retenido_usd": _r2(retenido_usd),
    }


@enrutador.get("/fiscal/retenciones/{retencion_id}/pdf")
def descargar_comprobante_retencion_pdf(
    retencion_id: int,
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> Response:
    ret = bd.query(RetencionFiscal).filter(RetencionFiscal.id == retencion_id).first()
    if ret is None:
        raise HTTPException(status_code=404, detail="Comprobante de retención no encontrado.")

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = dibujar_encabezado_y_marca_agua_alfa(
        c,
        f"COMPROBANTE DE RETENCIÓN DE {ret.tipo}",
        f"Nro. Comprobante: {ret.numero_comprobante}  |  Fecha: {ret.fecha_emision.isoformat()}  |  Periodo: {ret.periodo_fiscal}",
    )
    c.setFont("Helvetica", 10)
    c.drawString(45, y, f"Sujeto Retenido: {ret.razon_social}")
    c.drawString(45, y - 16, f"RIF Sujeto Retenido: {ret.rif_sujeto}")
    c.drawString(45, y - 32, f"Factura Ref.: {ret.numero_factura_ref or '—'}   Control: {ret.numero_control_ref or '—'}")
    c.drawString(45, y - 48, f"Concepto: {ret.concepto}")

    c.line(45, y - 62, 565, y - 62)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(45, y - 82, f"Base Imponible / Impuesto: Bs. {float(ret.base_imponible_bs):,.2f}")
    c.drawString(45, y - 99, f"Porcentaje de Retención: {float(ret.porcentaje_retencion):.2f}%")
    c.drawString(45, y - 117, f"MONTO RETENIDO: Bs. {float(ret.monto_retenido_bs):,.2f}  (Ref. USD ${float(ret.monto_retenido_usd):,.2f})")

    c.setFont("Helvetica", 9)
    c.drawString(45, y - 180, "_______________________________                    _______________________________")
    c.drawString(45, y - 194, "Firma y Sello Agente de Retención                   Firma y Sello Sujeto Retenido")
    c.showPage()
    c.save()
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="retencion_{ret.numero_comprobante}.pdf"'},
    )


class ObligacionCrearEntrada(BaseModel):
    organismo: str = Field(pattern="^(SENIAT|ALCALDIA|PARAFISCAL|PERMISOLOGIA)$")
    tipo_obligacion: str = Field(min_length=2, max_length=120)
    descripcion: str = Field(default="", max_length=255)
    periodo: str = Field(default="", max_length=40)
    fecha_vencimiento: date
    monto_estimado_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))


class PagarObligacionEntrada(BaseModel):
    instrumento_pago_id: int
    monto_pagado_usd: Decimal = Field(gt=Decimal("0"))
    referencia_pago: str = Field(default="", max_length=120)


@enrutador.get("/fiscal/obligaciones")
def listar_obligaciones(
    organismo: str | None = Query(default=None),
    _usuario: Usuario = Depends(require_permission("gestion_fiscal", modo="ver")),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    q = bd.query(ObligacionLegal).order_by(ObligacionLegal.fecha_vencimiento.asc())
    if organismo:
        q = q.filter(ObligacionLegal.organismo == organismo.upper())
    return [
        {
            "id": o.id,
            "organismo": o.organismo,
            "tipo_obligacion": o.tipo_obligacion,
            "descripcion": o.descripcion,
            "periodo": o.periodo,
            "fecha_vencimiento": o.fecha_vencimiento.isoformat(),
            "monto_estimado_usd": _r2(o.monto_estimado_usd),
            "monto_pagado_usd": _r2(o.monto_pagado_usd),
            "estado": o.estado,
            "referencia_pago": o.referencia_pago,
            "fecha_pago": o.fecha_pago.isoformat() if o.fecha_pago else None,
        }
        for o in q.all()
    ]


@enrutador.post("/fiscal/obligaciones", status_code=status.HTTP_201_CREATED)
def crear_obligacion(
    datos: ObligacionCrearEntrada,
    usuario_actual: Usuario = Depends(require_permission("gestion_fiscal", modo="editar")),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ob = ObligacionLegal(
        organismo=datos.organismo,
        tipo_obligacion=datos.tipo_obligacion.strip(),
        descripcion=datos.descripcion.strip(),
        periodo=datos.periodo.strip(),
        fecha_vencimiento=datos.fecha_vencimiento,
        monto_estimado_usd=_q2(datos.monto_estimado_usd),
        estado="PENDIENTE",
    )
    bd.add(ob)
    bd.flush()
    registrar_auditoria(
        bd,
        usuario_actual,
        "OBLIGACIONES_LEGALES",
        "CREAR",
        ob.id,
        datos_nuevos={"organismo": ob.organismo, "tipo": ob.tipo_obligacion, "vencimiento": ob.fecha_vencimiento.isoformat()},
    )
    bd.commit()
    return {"id": ob.id, "organismo": ob.organismo, "tipo_obligacion": ob.tipo_obligacion, "estado": ob.estado}


@enrutador.post("/fiscal/obligaciones/{obligacion_id}/pagar")
def pagar_obligacion(
    obligacion_id: int,
    datos: PagarObligacionEntrada,
    usuario_actual: Usuario = Depends(require_permission("gestion_fiscal", modo="editar")),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ob = bd.query(ObligacionLegal).filter(ObligacionLegal.id == obligacion_id).first()
    if ob is None:
        raise HTTPException(status_code=404, detail="Obligación legal no encontrada.")
    if ob.estado == "PAGADA":
        raise HTTPException(status_code=400, detail="Esta obligación ya fue pagada.")

    hoy = obtener_fecha_hoy()
    pago = _descontar_en_tesoreria(
        bd=bd,
        usuario=usuario_actual,
        instrumento_id=datos.instrumento_pago_id,
        monto_usd=datos.monto_pagado_usd,
        fecha_op=hoy,
        categoria=f"Impuesto/Parafiscal · {ob.organismo}",
        origen_tipo="OBLIGACION_LEGAL",
        origen_id=ob.id,
        referencia=datos.referencia_pago or ob.tipo_obligacion,
        nota=f"Pago {ob.organismo} - {ob.tipo_obligacion} ({ob.periodo})",
    )
    ob.estado = "PAGADA"
    ob.monto_pagado_usd = _q2(datos.monto_pagado_usd)
    ob.instrumento_pago_id = datos.instrumento_pago_id
    ob.pago_id = pago.id
    ob.referencia_pago = datos.referencia_pago.strip()
    ob.fecha_pago = hoy

    org_up = (ob.organismo or "").upper()
    cta_ob = "9.1.01" if "SENIAT" in org_up else ("9.1.02" if "ALCALD" in org_up else "7.1.05")
    crear_asiento_contable(
        bd=bd,
        usuario=usuario_actual,
        fecha_op=hoy,
        descripcion=f"Pago Obligación {ob.organismo} - {ob.tipo_obligacion} ({ob.periodo})",
        origen_tipo="OBLIGACION_LEGAL",
        origen_id=ob.id,
        lineas=[
            {"cuenta_codigo": cta_ob, "debe_usd": datos.monto_pagado_usd, "haber_usd": 0, "nota": f"{ob.organismo} {ob.tipo_obligacion}"},
            {"cuenta_codigo": "1.1.01", "debe_usd": 0, "haber_usd": datos.monto_pagado_usd, "nota": f"Egreso {ob.organismo}"},
        ],
    )

    registrar_auditoria(
        bd,
        usuario_actual,
        "OBLIGACIONES_LEGALES",
        "PAGAR",
        ob.id,
        datos_anteriores={"estado": "PENDIENTE"},
        datos_nuevos={"estado": "PAGADA", "monto_pagado_usd": float(ob.monto_pagado_usd), "pago_id": pago.id},
    )
    bd.commit()
    return {"id": ob.id, "estado": ob.estado, "pago_id": pago.id, "monto_pagado_usd": _r2(ob.monto_pagado_usd)}


# ---------------- 3. Nómina, RRHH y Parafiscales (LOTTT) ----------------


class NominaItemEntrada(BaseModel):
    personal_id: int
    bonos_extras_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    otras_deducciones_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    observacion: str = Field(default="", max_length=255)


class NominaCrearEntrada(BaseModel):
    tipo_periodo: str = Field(default="QUINCENAL", pattern="^(QUINCENAL|MENSUAL)$")
    fecha_inicio: date
    fecha_fin: date
    observaciones: str = Field(default="", max_length=400)
    items: list[NominaItemEntrada] = Field(min_length=1)


class PagarNominaEntrada(BaseModel):
    instrumento_pago_id: int
    referencia_pago: str = Field(default="", max_length=120)


@enrutador.get("/nominas")
def listar_nominas(
    _usuario: Usuario = Depends(require_permission("gestion_laboral", modo="ver")),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    nominas = (
        bd.query(Nomina)
        .options(joinedload(Nomina.detalles))
        .order_by(Nomina.id.desc())
        .limit(50)
        .all()
    )
    return [
        {
            "id": n.id,
            "codigo": n.codigo,
            "tipo_periodo": n.tipo_periodo,
            "fecha_inicio": n.fecha_inicio.isoformat(),
            "fecha_fin": n.fecha_fin.isoformat(),
            "tasa_bcv_aplicada": float(n.tasa_bcv_aplicada),
            "total_asignaciones_usd": _r2(n.total_asignaciones_usd),
            "total_deducciones_usd": _r2(n.total_deducciones_usd),
            "total_neto_usd": _r2(n.total_neto_usd),
            "estado": n.estado,
            "referencia_pago": n.referencia_pago,
            "detalles": [
                {
                    "id": d.id,
                    "personal_id": d.personal_id,
                    "nombre_trabajador": d.nombre_trabajador,
                    "cargo": d.cargo,
                    "salario_periodo_usd": _r2(d.salario_periodo_usd),
                    "cestaticket_usd": _r2(d.cestaticket_usd),
                    "bonos_extras_usd": _r2(d.bonos_extras_usd),
                    "ivss_usd": _r2(d.ivss_usd),
                    "rpe_usd": _r2(d.rpe_usd),
                    "faov_usd": _r2(d.faov_usd),
                    "otras_deducciones_usd": _r2(d.otras_deducciones_usd),
                    "neto_pagar_usd": _r2(d.neto_pagar_usd),
                    "neto_pagar_bs": _r2(d.neto_pagar_bs),
                }
                for d in n.detalles
            ],
        }
        for n in nominas
    ]


@enrutador.post("/nominas", status_code=status.HTTP_201_CREATED)
def crear_nomina(
    datos: NominaCrearEntrada,
    usuario_actual: Usuario = Depends(require_permission("gestion_laboral", modo="editar")),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    factor = Decimal("0.5") if datos.tipo_periodo == "QUINCENAL" else Decimal("1")
    tasa_bcv = _tasa_bcv_fecha(bd, datos.fecha_fin)
    codigo = generar_correlativo(bd, Nomina, Nomina.codigo, "NOM")

    nom = Nomina(
        codigo=codigo,
        tipo_periodo=datos.tipo_periodo,
        fecha_inicio=datos.fecha_inicio,
        fecha_fin=datos.fecha_fin,
        tasa_bcv_aplicada=tasa_bcv,
        estado="BORRADOR",
        observaciones=datos.observaciones.strip(),
        creado_por_id=usuario_actual.id,
    )
    bd.add(nom)
    bd.flush()

    tot_asig = Decimal("0")
    tot_ded = Decimal("0")
    tot_neto = Decimal("0")

    for it in datos.items:
        persona = bd.query(Usuario).filter(Usuario.id == it.personal_id).first()
        if persona is None:
            raise HTTPException(status_code=404, detail=f"Personal ID {it.personal_id} no encontrado.")
        sal_per = _q2(Decimal(persona.salario_base_usd or 0) * factor)
        cesta = _q2(Decimal(persona.bono_alimentacion_usd or 0) * factor)
        bonos = _q2(Decimal(persona.bonos_fijos_usd or 0) * factor + it.bonos_extras_usd)
        asig = sal_per + cesta + bonos

        # Deducciones legales Venezuela (LOTTT) sobre salario base del periodo
        ivss = _q2(sal_per * Decimal("0.04"))
        rpe = _q2(sal_per * Decimal("0.005"))
        faov = _q2(sal_per * Decimal("0.01"))
        ded = ivss + rpe + faov + _q2(it.otras_deducciones_usd)
        neto_usd = max(Decimal("0"), _q2(asig - ded))
        neto_bs = _q2(neto_usd * tasa_bcv)

        bd.add(
            NominaDetalle(
                nomina_id=nom.id,
                personal_id=persona.id,
                nombre_trabajador=persona.nombre,
                cargo=persona.cargo or persona.rol,
                salario_periodo_usd=sal_per,
                cestaticket_usd=cesta,
                bonos_extras_usd=bonos,
                ivss_usd=ivss,
                rpe_usd=rpe,
                faov_usd=faov,
                otras_deducciones_usd=_q2(it.otras_deducciones_usd),
                neto_pagar_usd=neto_usd,
                neto_pagar_bs=neto_bs,
                observacion=it.observacion.strip(),
            )
        )
        tot_asig += asig
        tot_ded += ded
        tot_neto += neto_usd

    nom.total_asignaciones_usd = _q2(tot_asig)
    nom.total_deducciones_usd = _q2(tot_ded)
    nom.total_neto_usd = _q2(tot_neto)

    registrar_auditoria(
        bd,
        usuario_actual,
        "NOMINA",
        "CREAR",
        nom.id,
        datos_nuevos={"codigo": codigo, "total_neto_usd": float(tot_neto)},
    )
    bd.commit()
    return {
        "id": nom.id,
        "codigo": nom.codigo,
        "total_asignaciones_usd": _r2(tot_asig),
        "total_deducciones_usd": _r2(tot_ded),
        "total_neto_usd": _r2(tot_neto),
        "estado": nom.estado,
    }


@enrutador.post("/nominas/{nomina_id}/pagar")
def pagar_nomina(
    nomina_id: int,
    datos: PagarNominaEntrada,
    usuario_actual: Usuario = Depends(require_permission("gestion_laboral", modo="editar")),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    nom = bd.query(Nomina).filter(Nomina.id == nomina_id).first()
    if nom is None:
        raise HTTPException(status_code=404, detail="Nómina no encontrada.")
    if nom.estado == "PAGADA":
        raise HTTPException(status_code=400, detail="Esta nómina ya fue pagada.")

    pago = _descontar_en_tesoreria(
        bd=bd,
        usuario=usuario_actual,
        instrumento_id=datos.instrumento_pago_id,
        monto_usd=nom.total_neto_usd,
        fecha_op=obtener_fecha_hoy(),
        categoria="Nómina y Personal",
        origen_tipo="NOMINA",
        origen_id=nom.id,
        referencia=datos.referencia_pago or nom.codigo,
        nota=f"Pago Nómina {nom.codigo} ({nom.fecha_inicio} al {nom.fecha_fin})",
    )
    nom.estado = "PAGADA"
    nom.instrumento_pago_id = datos.instrumento_pago_id
    nom.pago_id = pago.id
    nom.referencia_pago = datos.referencia_pago.strip()

    # Contabilizar nómina desglosada por cuenta 7.1.01–7.1.04
    detalles_nom = (
        bd.query(NominaDetalle)
        .options(joinedload(NominaDetalle.personal))
        .filter(NominaDetalle.nomina_id == nom.id)
        .all()
    )
    grupos_nom: dict[str, Decimal] = {}
    for det in detalles_nom:
        rol = (det.personal.rol if det.personal else "").upper()
        cargo = (det.cargo or (det.personal.nombre if det.personal else "")).upper()
        if rol in ("ENCARGADO_TIENDA", "LIDER") or "ENCARGADO" in cargo:
            cta_n = "7.1.01"
        elif rol == "ADMINISTRACION" or "ADMINISTRAD" in cargo:
            cta_n = "7.1.02"
        elif rol in ("DIRECCION", "DIRECTOR") or any(k in cargo for k in ("DIRECTOR", "SOCIO", "ACCIONISTA")):
            cta_n = "7.1.03"
        else:
            cta_n = "7.1.04"
        grupos_nom[cta_n] = grupos_nom.get(cta_n, Decimal("0")) + Decimal(det.neto_pagar_usd or 0)

    if grupos_nom and nom.total_neto_usd > 0:
        lineas_nom = [
            {"cuenta_codigo": cta_c, "debe_usd": m_c, "haber_usd": 0, "nota": f"Nómina {nom.codigo} ({cta_c})"}
            for cta_c, m_c in sorted(grupos_nom.items())
            if m_c > 0
        ]
        lineas_nom.append(
            {"cuenta_codigo": "1.1.01", "debe_usd": 0, "haber_usd": nom.total_neto_usd, "nota": f"Pago Nómina {nom.codigo}"}
        )
        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=obtener_fecha_hoy(),
            descripcion=f"Pago Nómina {nom.codigo} ({nom.fecha_inicio} al {nom.fecha_fin}) {nom.observaciones[:60]}",
            origen_tipo="NOMINA",
            origen_id=nom.id,
            lineas=lineas_nom,
        )

    registrar_auditoria(
        bd,
        usuario_actual,
        "NOMINA",
        "PAGAR",
        nom.id,
        datos_anteriores={"estado": "BORRADOR"},
        datos_nuevos={"estado": "PAGADA", "pago_id": pago.id, "total_neto_usd": float(nom.total_neto_usd)},
    )
    bd.commit()
    return {"id": nom.id, "codigo": nom.codigo, "estado": nom.estado, "pago_id": pago.id}


class NominaPagoRapidoEntrada(BaseModel):
    usuario_id: int
    tipo_pago: Literal["QUINCENA", "ADELANTO", "ADELANTO_SUELDO", "PRESTAMO"] = "QUINCENA"
    monto_usd: Decimal | None = Field(default=None, gt=Decimal("0"))
    descuento_deuda_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    instrumento_id: int
    referencia_pago: str = Field(default="", max_length=120)
    fecha_pago: date | None = None
    quincena: str | None = Field(default=None, max_length=12)  # Ej: 2026-12-Q1 o 2026-12-Q2
    permitir_excedente: bool = False
    dias_laborados_prorrateo: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("15"))
    dias_extras: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    factor_dia_extra: Decimal = Field(default=Decimal("1.00"), ge=Decimal("0"))
    horas_extras: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    factor_hora_extra: Decimal = Field(default=Decimal("1.50"), ge=Decimal("0"))
    dias_no_trabajados: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    detalle_novedades: str = Field(default="", max_length=600)
    notas: str = Field(default="", max_length=500)


def _parsear_quincena(quincena: str | None, fecha_ref: date) -> tuple[str, date, date, str]:
    """Devuelve (codigo_quincena, fecha_inicio, fecha_fin, etiqueta_legible)."""
    raw = (quincena or "").strip().upper()
    if raw:
        partes = raw.split("-")
        if len(partes) == 3 and partes[2] in ("Q1", "Q2"):
            try:
                anio = int(partes[0])
                mes = int(partes[1])
                ultimo = calendar.monthrange(anio, mes)[1]
                if partes[2] == "Q1":
                    return f"{anio:04d}-{mes:02d}-Q1", date(anio, mes, 1), date(anio, mes, 15), f"1ra Quincena {mes:02d}/{anio:04d} (01 al 15)"
                return f"{anio:04d}-{mes:02d}-Q2", date(anio, mes, 16), date(anio, mes, ultimo), f"2da Quincena {mes:02d}/{anio:04d} (16 al {ultimo})"
            except ValueError:
                pass
    ultimo = calendar.monthrange(fecha_ref.year, fecha_ref.month)[1]
    if fecha_ref.day <= 15:
        return (
            f"{fecha_ref.year:04d}-{fecha_ref.month:02d}-Q1",
            fecha_ref.replace(day=1),
            fecha_ref.replace(day=15),
            f"1ra Quincena {fecha_ref.month:02d}/{fecha_ref.year:04d} (01 al 15)",
        )
    return (
        f"{fecha_ref.year:04d}-{fecha_ref.month:02d}-Q2",
        fecha_ref.replace(day=16),
        fecha_ref.replace(day=ultimo),
        f"2da Quincena {fecha_ref.month:02d}/{fecha_ref.year:04d} (16 al {ultimo})",
    )


def _calcular_estado_quincena_empleado(
    bd: Session,
    emp: Usuario,
    quincena: str | None = None,
    fecha_ref: date | None = None,
    dias_laborados_override: Decimal | None = None,
    dias_extras: Decimal = Decimal("0.00"),
    factor_dia_extra: Decimal = Decimal("1.00"),
    horas_extras: Decimal = Decimal("0.00"),
    factor_hora_extra: Decimal = Decimal("1.50"),
    dias_no_trabajados: Decimal = Decimal("0.00"),
    descuento_adelantos_usd: Decimal = Decimal("0.00"),
) -> dict[str, Any]:
    ref = fecha_ref or obtener_fecha_hoy()
    cod_q, f_ini, f_fin, etiqueta_q = _parsear_quincena(quincena, ref)

    sal = Decimal(emp.salario_base_usd or 0)
    alim = Decimal(emp.bono_alimentacion_usd or 0)
    fijos = Decimal(emp.bonos_fijos_usd or 0)
    sueldo_mensual = _q2(sal + alim + fijos)
    jornada = Decimal(getattr(emp, "horas_jornada_diaria", None) or Decimal("8.00"))

    detalles_q = (
        bd.query(NominaDetalle)
        .join(Nomina, Nomina.id == NominaDetalle.nomina_id)
        .options(joinedload(NominaDetalle.nomina))
        .filter(
            NominaDetalle.personal_id == emp.id,
            Nomina.estado == "PAGADA",
            Nomina.fecha_inicio == f_ini,
            Nomina.fecha_fin == f_fin,
        )
        .order_by(NominaDetalle.id.desc())
        .all()
    )
    pagado_q = _q2(
        sum(
            (Decimal(d.neto_pagar_usd or 0) for d in detalles_q),
            Decimal("0"),
        )
    )

    # Si ya existe una novedad guardada para esta quincena y no se pasaron overrides manuales,
    # usamos su neto calculado para determinar si la quincena ya se cubrió al 100%.
    ultima_nov = (
        bd.query(NominaNovedadQuincena)
        .filter(
            NominaNovedadQuincena.usuario_id == emp.id,
            NominaNovedadQuincena.quincena == cod_q,
        )
        .order_by(NominaNovedadQuincena.id.desc())
        .first()
    )
    hay_inputs_novedad = any(
        [
            dias_laborados_override is not None,
            dias_extras > Decimal("0"),
            horas_extras > Decimal("0"),
            dias_no_trabajados > Decimal("0"),
            descuento_adelantos_usd > Decimal("0"),
        ]
    )
    if ultima_nov and not hay_inputs_novedad:
        calc = calcular_nomina_quincena(
            sueldo_base_mensual=sueldo_mensual,
            fecha_inicio_q=f_ini,
            fecha_fin_q=f_fin,
            fecha_ingreso=emp.fecha_ingreso,
            fecha_egreso=getattr(emp, "fecha_egreso", None),
            horas_jornada_diaria=jornada,
            dias_laborados_override=Decimal(ultima_nov.dias_laborados_prorrateo),
            dias_extras=Decimal(ultima_nov.dias_extras),
            factor_dia_extra=Decimal(ultima_nov.factor_dia_extra),
            horas_extras=Decimal(ultima_nov.horas_extras),
            factor_hora_extra=Decimal(ultima_nov.factor_hora_extra),
            dias_no_trabajados=Decimal(ultima_nov.dias_no_trabajados),
            descuento_adelantos_usd=Decimal(ultima_nov.monto_descuento_adelantos_usd),
            total_pagado_quincena_usd=pagado_q,
        )
    else:
        calc = calcular_nomina_quincena(
            sueldo_base_mensual=sueldo_mensual,
            fecha_inicio_q=f_ini,
            fecha_fin_q=f_fin,
            fecha_ingreso=emp.fecha_ingreso,
            fecha_egreso=getattr(emp, "fecha_egreso", None),
            horas_jornada_diaria=jornada,
            dias_laborados_override=dias_laborados_override,
            dias_extras=dias_extras,
            factor_dia_extra=factor_dia_extra,
            horas_extras=horas_extras,
            factor_hora_extra=factor_hora_extra,
            dias_no_trabajados=dias_no_trabajados,
            descuento_adelantos_usd=descuento_adelantos_usd,
            total_pagado_quincena_usd=pagado_q,
        )

    adelantos_q = (
        bd.query(PrestamoPersonal)
        .filter(
            PrestamoPersonal.usuario_id == emp.id,
            PrestamoPersonal.tipo == "ADELANTO",
            PrestamoPersonal.fecha >= f_ini,
            PrestamoPersonal.fecha <= f_fin,
        )
        .all()
    )
    total_adelantos_q = _q2(sum((Decimal(a.monto_original_usd or 0) for a in adelantos_q), Decimal("0")))

    deudas_activas = (
        bd.query(PrestamoPersonal)
        .filter(
            PrestamoPersonal.usuario_id == emp.id,
            PrestamoPersonal.estado == "PENDIENTE",
            PrestamoPersonal.saldo_pendiente_usd > Decimal("0"),
        )
        .order_by(PrestamoPersonal.id.asc())
        .all()
    )
    saldo_deudas = _q2(sum((Decimal(d.saldo_pendiente_usd or 0) for d in deudas_activas), Decimal("0")))

    return {
        "usuario_id": emp.id,
        "nombre": emp.nombre,
        "fecha_ingreso": emp.fecha_ingreso.isoformat() if emp.fecha_ingreso else None,
        "fecha_egreso": emp.fecha_egreso.isoformat() if getattr(emp, "fecha_egreso", None) else None,
        "quincena_codigo": cod_q,
        "etiqueta_quincena": etiqueta_q,
        "fecha_inicio": f_ini.isoformat(),
        "fecha_fin": f_fin.isoformat(),
        "quincena_base_usd": calc["monto_prorrateado_usd"],
        "pagado_quincena_usd": _r2(pagado_q),
        "adelantos_quincena_usd": _r2(total_adelantos_q),
        "disponible_quincena_usd": calc["faltante_sueldo_usd"],
        "saldo_deudas_pendientes_usd": _r2(saldo_deudas),
        **calc,
        "pagos_quincena": [
            {
                "nomina_id": d.nomina_id,
                "detalle_id": d.id,
                "codigo": d.nomina.codigo if d.nomina else "",
                "bruto_usd": _r2(Decimal(d.salario_periodo_usd or 0) + Decimal(d.cestaticket_usd or 0) + Decimal(d.bonos_extras_usd or 0)),
                "deducciones_usd": _r2(Decimal(d.otras_deducciones_usd or 0)),
                "neto_pagar_usd": _r2(d.neto_pagar_usd),
                "referencia_pago": d.nomina.referencia_pago if d.nomina else "",
                "comprobante_pdf_url": f"/api/admin/nominas/{d.nomina_id}/recibo/{d.id}/pdf",
            }
            for d in detalles_q
        ],
    }


@enrutador.get("/nominas/estado-quincena")
def obtener_estado_quincena_empleado(
    usuario_id: int = Query(..., gt=0),
    quincena: str | None = Query(default=None),
    dias_laborados_prorrateo: Decimal | None = Query(default=None, ge=Decimal("0"), le=Decimal("15")),
    dias_extras: Decimal = Query(default=Decimal("0"), ge=Decimal("0")),
    factor_dia_extra: Decimal = Query(default=Decimal("1.00"), ge=Decimal("0")),
    horas_extras: Decimal = Query(default=Decimal("0"), ge=Decimal("0")),
    factor_hora_extra: Decimal = Query(default=Decimal("1.50"), ge=Decimal("0")),
    dias_no_trabajados: Decimal = Query(default=Decimal("0"), ge=Decimal("0")),
    descuento_deuda_usd: Decimal = Query(default=Decimal("0"), ge=Decimal("0")),
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    emp = bd.query(Usuario).filter(Usuario.id == usuario_id).first()
    if emp is None:
        raise HTTPException(status_code=404, detail="Colaborador no encontrado.")
    return _calcular_estado_quincena_empleado(
        bd,
        emp,
        quincena=quincena,
        dias_laborados_override=dias_laborados_prorrateo,
        dias_extras=dias_extras,
        factor_dia_extra=factor_dia_extra,
        horas_extras=horas_extras,
        factor_hora_extra=factor_hora_extra,
        dias_no_trabajados=dias_no_trabajados,
        descuento_adelantos_usd=descuento_deuda_usd,
    )


@enrutador.get("/nominas/deudas-empleados")
def listar_deudas_y_adelantos_empleados(
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    deudas = (
        bd.query(PrestamoPersonal)
        .options(joinedload(PrestamoPersonal.usuario).joinedload(Usuario.sucursal))
        .filter(
            PrestamoPersonal.estado == "PENDIENTE",
            PrestamoPersonal.saldo_pendiente_usd > Decimal("0"),
        )
        .order_by(PrestamoPersonal.fecha.desc(), PrestamoPersonal.id.desc())
        .all()
    )
    por_emp: dict[int, dict[str, Any]] = {}
    total_prestamos = Decimal("0")
    total_adelantos = Decimal("0")
    for d in deudas:
        u = d.usuario
        uid = d.usuario_id
        saldo = Decimal(d.saldo_pendiente_usd or 0)
        if d.tipo == "ADELANTO":
            total_adelantos += saldo
        else:
            total_prestamos += saldo
        if uid not in por_emp:
            por_emp[uid] = {
                "usuario_id": uid,
                "nombre": u.nombre if u else f"Usuario #{uid}",
                "cedula": (u.cedula or "") if u else "",
                "cargo": (u.cargo or u.rol) if u else "",
                "sucursal": u.sucursal.nombre if (u and u.sucursal) else "General",
                "saldo_total_usd": Decimal("0"),
                "items": [],
            }
        por_emp[uid]["saldo_total_usd"] += saldo
        por_emp[uid]["items"].append(
            {
                "id": d.id,
                "tipo": d.tipo,
                "fecha": d.fecha.isoformat(),
                "monto_original_usd": _r2(d.monto_original_usd),
                "saldo_pendiente_usd": _r2(saldo),
                "referencia": d.referencia or "",
                "nota": d.nota or "",
            }
        )
    empleados_out = [
        {**v, "saldo_total_usd": _r2(v["saldo_total_usd"])}
        for v in sorted(por_emp.values(), key=lambda x: x["saldo_total_usd"], reverse=True)
    ]
    return {
        "total_prestamos_usd": _r2(total_prestamos),
        "total_adelantos_usd": _r2(total_adelantos),
        "total_deudas_usd": _r2(total_prestamos + total_adelantos),
        "cantidad_empleados": len(empleados_out),
        "empleados": empleados_out,
    }


@enrutador.get("/nominas/personal-rapido")
def listar_personal_pago_rapido(
    q: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    """Lista colaboradores activos (buscable por nombre o cédula) con quincena sugerida y deudas abiertas."""
    usuarios = (
        bd.query(Usuario)
        .options(joinedload(Usuario.sucursal))
        .filter(Usuario.activo.is_(True))
        .order_by(Usuario.nombre.asc())
        .all()
    )
    deudas_abiertas = (
        bd.query(PrestamoPersonal)
        .filter(
            PrestamoPersonal.estado == "PENDIENTE",
            PrestamoPersonal.saldo_pendiente_usd > Decimal("0"),
        )
        .order_by(PrestamoPersonal.id.asc())
        .all()
    )
    deudas_por_uid: dict[int, list[PrestamoPersonal]] = {}
    for d in deudas_abiertas:
        deudas_por_uid.setdefault(d.usuario_id, []).append(d)

    filtro = (q or "").strip().lower()
    salida: list[dict[str, Any]] = []
    for u in usuarios:
        ced = (u.cedula or "").strip()
        if filtro and filtro not in (u.nombre or "").lower() and filtro not in ced.lower():
            continue
        sal = Decimal(u.salario_base_usd or 0)
        alim = Decimal(u.bono_alimentacion_usd or 0)
        fijos = Decimal(u.bonos_fijos_usd or 0)
        quincena_sug = _q2((sal + alim + fijos) / Decimal("2"))
        deudas_u = deudas_por_uid.get(u.id, [])
        saldo_deudas = _q2(sum((Decimal(d.saldo_pendiente_usd or 0) for d in deudas_u), Decimal("0")))
        salida.append(
            {
                "usuario_id": u.id,
                "nombre": u.nombre,
                "cedula": ced,
                "rol": u.rol,
                "cargo": u.cargo or u.rol,
                "sucursal": u.sucursal.nombre if u.sucursal else "General",
                "fecha_ingreso": u.fecha_ingreso.isoformat() if u.fecha_ingreso else None,
                "fecha_egreso": u.fecha_egreso.isoformat() if getattr(u, "fecha_egreso", None) else None,
                "horas_jornada_diaria": float(getattr(u, "horas_jornada_diaria", None) or Decimal("8.00")),
                "salario_base_usd": _r2(sal),
                "sueldo_base_usd": _r2(sal),
                "bonos_mensuales_usd": _r2(alim + fijos),
                "sueldo_total_mensual_usd": _r2(sal + alim + fijos),
                "comision_pasillo_pct": float(getattr(u, "comision_pasillo_pct", 0) or 0),
                "comision_leads_pct": float(getattr(u, "comision_leads_pct", 0) or 0),
                "comision_liderazgo_pct": float(getattr(u, "comision_liderazgo_pct", 0) or 0),
                "quincena_sugerida_usd": _r2(quincena_sug),
                "saldo_prestamos_adelantos_usd": _r2(saldo_deudas),
                "deudas_pendientes": [
                    {
                        "id": d.id,
                        "tipo": d.tipo,
                        "fecha": d.fecha.isoformat(),
                        "monto_original_usd": _r2(d.monto_original_usd),
                        "saldo_pendiente_usd": _r2(d.saldo_pendiente_usd),
                        "nota": d.nota,
                    }
                    for d in deudas_u
                ],
            }
        )
    return salida


@enrutador.post("/nominas/pago-rapido", status_code=status.HTTP_201_CREATED)
def registrar_pago_rapido_nomina(
    datos: NominaPagoRapidoEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Pago rápido de Nómina Quincenal (con descuento total o parcial FIFO de préstamos/adelantos),
    Adelanto de Sueldo o Préstamo al Personal con asiento contable cuadrado ($0.00).
    """
    emp = (
        bd.query(Usuario)
        .filter(Usuario.id == datos.usuario_id, Usuario.activo.is_(True))
        .first()
    )
    if emp is None:
        raise HTTPException(status_code=404, detail="Colaborador no encontrado o inactivo.")

    inst = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.id == datos.instrumento_id)
        .first()
    )
    if inst is None:
        raise HTTPException(status_code=404, detail="Instrumento bancario no encontrado.")
    from app.servicios.instrumentos import exigir_instrumento_liquido

    exigir_instrumento_liquido(inst, "pagos de nómina, adelantos o préstamos al personal")

    tipo_norm = "ADELANTO" if datos.tipo_pago == "ADELANTO_SUELDO" else datos.tipo_pago
    fecha_op = datos.fecha_pago or obtener_fecha_hoy()
    cod_q, f_ini_q, f_fin_q, etiqueta_q = _parsear_quincena(datos.quincena, fecha_op)

    calc_novedad: dict[str, Any] | None = None
    if tipo_norm == "QUINCENA":
        estado_q = _calcular_estado_quincena_empleado(
            bd,
            emp,
            quincena=cod_q,
            fecha_ref=fecha_op,
            dias_laborados_override=datos.dias_laborados_prorrateo,
            dias_extras=datos.dias_extras,
            factor_dia_extra=datos.factor_dia_extra,
            horas_extras=datos.horas_extras,
            factor_hora_extra=datos.factor_hora_extra,
            dias_no_trabajados=datos.dias_no_trabajados,
            descuento_adelantos_usd=datos.descuento_deuda_usd,
        )
        calc_novedad = estado_q
        if not datos.permitir_excedente and estado_q["bloqueado_doble_pago"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"{emp.nombre} ya tiene la quincena {cod_q} pagada al 100% "
                    f"(${estado_q['pagado_quincena_usd']:.2f} de ${estado_q['sueldo_neto_quincena_usd']:.2f}). "
                    "Solo puedes registrar un ADELANTO_SUELDO."
                ),
            )
        if datos.monto_usd is not None:
            monto_bruto = _q2(datos.monto_usd)
        else:
            monto_bruto = _q2(estado_q["bruto_devengado_usd"])
            if monto_bruto <= Decimal("0"):
                raise HTTPException(
                    status_code=400,
                    detail="El colaborador tiene sueldo/novedades en $0.00 para esta quincena; indica el monto a pagar.",
                )
    else:
        if datos.monto_usd is None:
            et_req = "préstamo al personal" if tipo_norm == "PRESTAMO" else "adelanto de sueldo"
            raise HTTPException(status_code=400, detail=f"Indica el monto en USD del {et_req}.")
        monto_bruto = _q2(datos.monto_usd)

    descuento_usd = Decimal("0.00")
    deudas_emp: list[PrestamoPersonal] = []
    if tipo_norm == "QUINCENA" and datos.descuento_deuda_usd > Decimal("0"):
        descuento_usd = _q2(datos.descuento_deuda_usd)
        if descuento_usd > monto_bruto:
            raise HTTPException(
                status_code=400,
                detail=f"El descuento (${descuento_usd:.2f}) no puede superar el monto de la quincena (${monto_bruto:.2f}).",
            )
        deudas_emp = (
            bd.query(PrestamoPersonal)
            .filter(
                PrestamoPersonal.usuario_id == emp.id,
                PrestamoPersonal.estado == "PENDIENTE",
                PrestamoPersonal.saldo_pendiente_usd > Decimal("0"),
            )
            .order_by(PrestamoPersonal.id.asc())
            .all()
        )
        saldo_deuda_total = _q2(sum((Decimal(d.saldo_pendiente_usd or 0) for d in deudas_emp), Decimal("0")))
        if descuento_usd > saldo_deuda_total:
            raise HTTPException(
                status_code=400,
                detail=f"El descuento (${descuento_usd:.2f}) excede la deuda pendiente del colaborador (${saldo_deuda_total:.2f}).",
            )

    neto_desembolsar = _q2(monto_bruto - descuento_usd)
    if (
        tipo_norm == "QUINCENA"
        and calc_novedad is not None
        and not datos.permitir_excedente
        and neto_desembolsar > Decimal(str(calc_novedad["faltante_sueldo_usd"])) + Decimal("0.01")
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"El pago (${neto_desembolsar:.2f}) excede el faltante de la quincena {cod_q} "
                f"(${calc_novedad['faltante_sueldo_usd']:.2f}). Si deseas dar dinero adicional usa ADELANTO_SUELDO."
            ),
        )

    tasa_row = (
        bd.query(TasaDiaria)
        .filter(TasaDiaria.fecha <= fecha_op)
        .order_by(TasaDiaria.fecha.desc())
        .first()
    )
    tasa = Decimal(tasa_row.tasa_bcv) if tasa_row and tasa_row.tasa_bcv else Decimal("1")
    monto_orig = _q2(neto_desembolsar * tasa) if inst.moneda == MonedaInstrumento.BS.value else neto_desembolsar

    prefijo = "PRE" if tipo_norm == "PRESTAMO" else ("ADL" if tipo_norm == "ADELANTO" else "QNC")
    etiqueta = (
        "Préstamo al personal"
        if tipo_norm == "PRESTAMO"
        else ("Adelanto de sueldo" if tipo_norm == "ADELANTO" else "Pago quincenal")
    )
    ref = datos.referencia_pago.strip() or f"{prefijo}-{fecha_op.strftime('%Y%m%d')}-{emp.id}"

    pago_id: int | None = None
    if neto_desembolsar > Decimal("0"):
        pago = Pago(
            instrumento_id=inst.id,
            fecha=fecha_op,
            tipo_movimiento=TipoMovimientoPago.EGRESO.value,
            tipo_documento=TipoDocumentoPago.GASTO.value,
            monto_moneda_origen=monto_orig,
            moneda=inst.moneda,
            tasa_bcv_dia=tasa,
            tasa_usdt_dia=tasa,
            usd_nominal=neto_desembolsar,
            usd_real=neto_desembolsar,
            cubre_promo_usd=neto_desembolsar,
            referencia=ref,
            estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
            verificado_por_id=usuario_actual.id,
            anulado=False,
            categoria=etiqueta,
            origen_tipo="NOMINA",
            nota=f"{etiqueta} · {emp.nombre} ({emp.cedula or 'S/C'}) · {datos.notas.strip()}".strip(" ·"),
        )
        bd.add(pago)
        bd.flush()
        pago_id = pago.id

    nomina_id: int | None = None
    detalle_id: int | None = None
    prestamo_personal_id: int | None = None
    nuevo_saldo_deuda = Decimal("0.00")

    if tipo_norm == "QUINCENA":
        if descuento_usd > Decimal("0"):
            restante = descuento_usd
            for d in deudas_emp:
                if restante <= Decimal("0"):
                    break
                saldo_d = Decimal(d.saldo_pendiente_usd or 0)
                aplicar = min(saldo_d, restante)
                nuevo_s = _q2(saldo_d - aplicar)
                d.saldo_pendiente_usd = nuevo_s
                if nuevo_s <= Decimal("0"):
                    d.estado = "PAGADO"
                restante = _q2(restante - aplicar)
            nuevo_saldo_deuda = _q2(sum((Decimal(d.saldo_pendiente_usd or 0) for d in deudas_emp), Decimal("0")))

        f_ini = f_ini_q
        f_fin = f_fin_q

        codigo_nom = generar_correlativo(bd, Nomina, Nomina.codigo, "NOM")
        nom = Nomina(
            codigo=codigo_nom,
            tipo_periodo="QUINCENAL",
            fecha_inicio=f_ini,
            fecha_fin=f_fin,
            tasa_bcv_aplicada=tasa,
            estado="PAGADA",
            total_asignaciones_usd=monto_bruto,
            total_deducciones_usd=descuento_usd,
            total_neto_usd=neto_desembolsar,
            instrumento_pago_id=inst.id,
            pago_id=pago_id,
            referencia_pago=ref,
            observaciones=f"Pago rápido {cod_q} · {emp.nombre}" + (f" · {datos.notas.strip()}" if datos.notas.strip() else ""),
            creado_por_id=usuario_actual.id,
        )
        bd.add(nom)
        bd.flush()
        det = NominaDetalle(
            nomina_id=nom.id,
            personal_id=emp.id,
            nombre_trabajador=emp.nombre,
            cargo=emp.cargo or emp.rol,
            salario_periodo_usd=monto_bruto,
            cestaticket_usd=Decimal("0"),
            bonos_extras_usd=Decimal("0"),
            ivss_usd=Decimal("0"),
            rpe_usd=Decimal("0"),
            faov_usd=Decimal("0"),
            otras_deducciones_usd=descuento_usd,
            neto_pagar_usd=neto_desembolsar,
            neto_pagar_bs=_q2(neto_desembolsar * tasa),
            observacion=datos.notas.strip()[:255],
        )
        bd.add(det)
        bd.flush()
        nomina_id = nom.id
        detalle_id = det.id

        if calc_novedad is not None:
            bd.add(
                NominaNovedadQuincena(
                    usuario_id=emp.id,
                    quincena=cod_q,
                    nomina_id=nom.id,
                    detalle_id=det.id,
                    dias_base_quincena=15,
                    dias_laborados_prorrateo=_q2(calc_novedad["dias_laborados_prorrateo"]),
                    es_prorrateado=bool(calc_novedad["es_prorrateado"]),
                    dias_extras=_q2(calc_novedad["dias_extras"]),
                    factor_dia_extra=_q2(calc_novedad["factor_dia_extra"]),
                    horas_extras=_q2(calc_novedad["horas_extras"]),
                    factor_hora_extra=_q2(calc_novedad["factor_hora_extra"]),
                    dias_no_trabajados=_q2(calc_novedad["dias_no_trabajados"]),
                    sueldo_mensual_aplicado_usd=_q2(calc_novedad["sueldo_base_mensual_usd"]),
                    monto_prorrateado_usd=_q2(calc_novedad["monto_prorrateado_usd"]),
                    monto_dias_extras_usd=_q2(calc_novedad["monto_dias_extras_usd"]),
                    monto_horas_extras_usd=_q2(calc_novedad["monto_horas_extras_usd"]),
                    monto_descuento_faltas_usd=_q2(calc_novedad["monto_descuento_faltas_usd"]),
                    monto_descuento_adelantos_usd=descuento_usd,
                    sueldo_neto_quincena_usd=_q2(calc_novedad["sueldo_neto_quincena_usd"]),
                    detalle_novedades=(datos.detalle_novedades or datos.notas).strip(),
                )
            )

        rol_u = (emp.rol or "").upper()
        cta_nom = (
            "7.1.01"
            if rol_u in ("ENCARGADO_TIENDA", "LIDER")
            else ("7.1.02" if rol_u == "ADMINISTRACION" else ("7.1.03" if rol_u in ("DIRECCION", "DIRECTOR") else "7.1.04"))
        )
        lineas_asiento: list[dict[str, Any]] = [
            {"cuenta_codigo": cta_nom, "debe_usd": monto_bruto, "haber_usd": Decimal("0"), "nota": f"Quincena {emp.nombre}"}
        ]
        if neto_desembolsar > Decimal("0"):
            lineas_asiento.append(
                {"cuenta_codigo": "1.1.01", "debe_usd": Decimal("0"), "haber_usd": neto_desembolsar, "nota": f"Pago quincena {emp.nombre}"}
            )
        if descuento_usd > Decimal("0"):
            lineas_asiento.append(
                {"cuenta_codigo": "1.1.02", "debe_usd": Decimal("0"), "haber_usd": descuento_usd, "nota": f"Descuento préstamo/adelanto {emp.nombre}"}
            )
        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=fecha_op,
            descripcion=f"Pago rápido quincenal {codigo_nom} ({emp.nombre})",
            origen_tipo="NOMINA",
            origen_id=nom.id,
            lineas=lineas_asiento,
        )
    else:
        pp = PrestamoPersonal(
            usuario_id=emp.id,
            tipo=tipo_norm,
            fecha=fecha_op,
            monto_original_usd=monto_bruto,
            saldo_pendiente_usd=monto_bruto,
            estado="PENDIENTE",
            pago_id=pago_id,
            referencia=ref,
            nota=datos.notas.strip() or etiqueta,
            creado_por_id=usuario_actual.id,
        )
        bd.add(pp)
        bd.flush()
        prestamo_personal_id = pp.id
        nuevo_saldo_deuda = monto_bruto
        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=fecha_op,
            descripcion=f"{etiqueta} {emp.nombre}",
            origen_tipo="PRESTAMO_PERSONAL",
            origen_id=pp.id,
            lineas=[
                {"cuenta_codigo": "1.1.02", "debe_usd": monto_bruto, "haber_usd": Decimal("0"), "nota": f"CxC {etiqueta} {emp.nombre}"},
                {"cuenta_codigo": "1.1.01", "debe_usd": Decimal("0"), "haber_usd": monto_bruto, "nota": f"Desembolso {etiqueta} {emp.nombre}"},
            ],
        )

    bd.commit()
    return {
        "mensaje": f"{etiqueta} registrado para {emp.nombre}.",
        "tipo_pago": tipo_norm,
        "quincena_codigo": cod_q,
        "etiqueta_quincena": etiqueta_q,
        "monto_bruto_usd": _r2(monto_bruto),
        "descuento_deuda_usd": _r2(descuento_usd),
        "neto_desembolsado_usd": _r2(neto_desembolsar),
        "nuevo_saldo_deuda_usd": _r2(nuevo_saldo_deuda),
        "pago_id": pago_id,
        "nomina_id": nomina_id,
        "detalle_id": detalle_id,
        "prestamo_personal_id": prestamo_personal_id,
        "calculo_novedades": calc_novedad,
        "comprobante_pdf_url": (
            f"/api/admin/nominas/{nomina_id}/recibo/{detalle_id}/pdf"
            if nomina_id and detalle_id
            else None
        ),
    }


@enrutador.get("/nominas/{nomina_id}/recibo/{detalle_id}/pdf")
def descargar_recibo_nomina_pdf(
    nomina_id: int,
    detalle_id: int,
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> Response:
    det = (
        bd.query(NominaDetalle)
        .options(
            joinedload(NominaDetalle.nomina).joinedload(Nomina.instrumento_pago),
            joinedload(NominaDetalle.personal).joinedload(Usuario.sucursal),
        )
        .filter(NominaDetalle.id == detalle_id, NominaDetalle.nomina_id == nomina_id)
        .first()
    )
    if det is None:
        raise HTTPException(status_code=404, detail="Recibo de nómina no encontrado.")

    novedad = (
        bd.query(NominaNovedadQuincena)
        .filter(NominaNovedadQuincena.detalle_id == det.id)
        .order_by(NominaNovedadQuincena.id.desc())
        .first()
    )

    emp = det.personal
    nom = det.nomina
    cedula_emp = (emp.cedula or "S/C") if emp else "S/C"
    sede_emp = emp.sucursal.nombre if (emp and emp.sucursal) else "General"
    metodo_pago = nom.instrumento_pago.nombre if (nom and nom.instrumento_pago) else "Tesorería"
    ref_pago = (nom.referencia_pago or "—") if nom else "—"
    tasa_bcv = float(nom.tasa_bcv_aplicada or 1) if nom else 1.0

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = dibujar_encabezado_y_marca_agua_alfa(
        c,
        "COMPROBANTE DE PAGO DE NÓMINA",
        f"Nómina: {nom.codigo}  |  Periodo: {nom.fecha_inicio} al {nom.fecha_fin}  |  Estado: {nom.estado}",
    )
    c.setFont("Helvetica-Bold", 10)
    c.drawString(45, y, "DATOS DEL TRABAJADOR Y PAGO")
    y -= 18
    c.setFont("Helvetica", 9.5)
    c.drawString(45, y, f"Trabajador: {det.nombre_trabajador}   |   Cédula: {cedula_emp}")
    y -= 16
    c.drawString(45, y, f"Cargo: {det.cargo or '—'}   |   Sede / Tienda: {sede_emp}")
    y -= 16
    c.drawString(45, y, f"Instrumento de Pago: {metodo_pago}   |   Referencia: {ref_pago}   |   Tasa BCV: Bs. {tasa_bcv:,.2f}")
    y -= 24

    c.setFont("Helvetica-Bold", 10)
    c.drawString(45, y, "DESGLOSE DE ASIGNACIONES Y DEDUCCIONES")
    y -= 18
    c.setFont("Helvetica", 9.5)
    if novedad is not None:
        etq_pror = " (Prorrateado por ingreso/salida)" if novedad.es_prorrateado else " (Quincena completa)"
        c.drawString(
            45,
            y,
            f"Sueldo Base Mensual: ${float(novedad.sueldo_mensual_aplicado_usd):,.2f}  |  "
            f"Días laborados: {float(novedad.dias_laborados_prorrateo):.2f} / 15{etq_pror}",
        )
        y -= 16
        c.drawString(45, y, f"  Base prorrateada quincena:")
        c.drawRightString(545, y, f"${float(novedad.monto_prorrateado_usd):,.2f}")
        y -= 15
        if float(novedad.dias_extras) > 0:
            c.drawString(
                45,
                y,
                f"  (+) Días extras ({float(novedad.dias_extras):.2f} días x {float(novedad.factor_dia_extra):.2f}x):",
            )
            c.drawRightString(545, y, f"+${float(novedad.monto_dias_extras_usd):,.2f}")
            y -= 15
        if float(novedad.horas_extras) > 0:
            c.drawString(
                45,
                y,
                f"  (+) Horas extras ({float(novedad.horas_extras):.2f} hrs x {float(novedad.factor_hora_extra):.2f}x):",
            )
            c.drawRightString(545, y, f"+${float(novedad.monto_horas_extras_usd):,.2f}")
            y -= 15
        if float(novedad.dias_no_trabajados) > 0:
            c.drawString(
                45,
                y,
                f"  (-) Descuento por días no trabajados ({float(novedad.dias_no_trabajados):.2f} días):",
            )
            c.drawRightString(545, y, f"-${float(novedad.monto_descuento_faltas_usd):,.2f}")
            y -= 15
        if float(novedad.monto_descuento_adelantos_usd) > 0:
            c.drawString(45, y, "  (-) Descuento por adelantos / préstamos de sueldo:")
            c.drawRightString(545, y, f"-${float(novedad.monto_descuento_adelantos_usd):,.2f}")
            y -= 15
        if novedad.detalle_novedades:
            y -= 4
            c.setFont("Helvetica-Oblique", 8.5)
            c.drawString(45, y, f"Detalle de novedades: {novedad.detalle_novedades[:95]}")
            y -= 14
    else:
        c.drawString(45, y, f"Salario / Quincena periodo: ${float(det.salario_periodo_usd):,.2f}   |   Cestaticket: ${float(det.cestaticket_usd):,.2f}   |   Bonos: ${float(det.bonos_extras_usd):,.2f}")
        y -= 18
        c.drawString(45, y, f"Deducciones LOTTT -> IVSS: -${float(det.ivss_usd):,.2f} | RPE: -${float(det.rpe_usd):,.2f} | FAOV: -${float(det.faov_usd):,.2f} | Préstamos / Otras: -${float(det.otras_deducciones_usd):,.2f}")
        if det.observacion:
            y -= 18
            c.drawString(45, y, f"Observación: {det.observacion[:95]}")

    y -= 24
    c.setFont("Helvetica-Bold", 12)
    c.drawString(45, y, f"NETO A PAGAR / MONTO ENTREGADO: ${float(det.neto_pagar_usd):,.2f} USD   (Bs. {float(det.neto_pagar_bs):,.2f})")
    y -= 65

    c.setFont("Helvetica", 9)
    c.line(45, y, 250, y)
    c.line(330, y, 540, y)
    c.drawString(45, y - 14, f"Recibido Conforme Empleado: {det.nombre_trabajador}")
    c.drawString(45, y - 26, f"C.I.: {cedula_emp}")
    c.drawString(330, y - 14, "Entregado por Administración / Dirección")
    c.drawString(330, y - 26, "Alfa Importaciones")

    c.showPage()
    c.save()
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="recibo_{nom.codigo}_{det.id}.pdf"'},
    )


# ---------------- 3B. Registro Unificado de Nuevo Ingreso y Ficha Integral ----------------


class NuevoIngresoPersonalEntrada(BaseModel):
    usuario_id: int | None = None
    nombre: str = Field(min_length=2, max_length=150)
    cedula: str = Field(default="", max_length=40)
    telefono: str = Field(default="", max_length=40)
    correo: str = Field(default="", max_length=160)
    usuario: str = Field(default="", max_length=120)
    clave_temporal: str = Field(default="", max_length=120)
    tiene_acceso: bool = True
    rol: str = Field(default="ASESORA", max_length=40)
    modalidad: str = Field(default="PRESENCIAL", max_length=20)
    sucursal_id: int | None = None
    cargo: str = Field(default="", max_length=120)
    categoria_laboral: str = Field(default="ASESOR", max_length=40)
    fecha_ingreso: date | None = None
    fecha_egreso: date | None = None
    horas_jornada_diaria: Decimal = Field(default=Decimal("8.00"), gt=Decimal("0"), le=Decimal("24"))
    salario_base_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    sueldo_base_usd: Decimal | None = Field(default=None, ge=Decimal("0"))
    bono_alimentacion_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    bonos_fijos_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    tipo_contrato: str = Field(default="TIEMPO_INDETERMINADO", max_length=40)
    cuenta_bancaria_pago: str = Field(default="", max_length=120)
    esquema_comision: str = Field(default="", max_length=120)
    porcentaje_comision: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    comision_pasillo_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    comision_leads_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    comision_liderazgo_pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    meta_mensual_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    notas_laborales: str = Field(default="", max_length=1000)

    @field_validator("fecha_ingreso", "fecha_egreso", "porcentaje_comision", mode="before")
    @classmethod
    def _vacio_a_none(cls, v: Any) -> Any:
        if isinstance(v, str) and not v.strip():
            return None
        return v


def _esquema_comision_por_defecto(rol: str) -> tuple[str, Decimal]:
    r = (rol or "").upper()
    if r == "TECNICO":
        return "50% Mano de Obra Servicio Técnico", Decimal("50.00")
    if r in ("ASESORA", "LIDER_VENTAS"):
        return "Comisión por Ventas de Equipos/Accesorios", Decimal("3.00")
    if r in ("ENCARGADO_TIENDA", "LIDER"):
        return "Bono por Meta de Tienda", Decimal("1.00")
    return "Sin esquema variable (Salario Fijo)", Decimal("0.00")


@enrutador.post("/nominas/nuevo-ingreso", status_code=status.HTTP_201_CREATED)
def registrar_nuevo_ingreso_unificado(
    datos: NuevoIngresoPersonalEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Registro unificado de nuevo ingreso: crea (o actualiza/vincula) en un solo paso
    el perfil de sistema (opcional) y la ficha laboral/nómina/comisiones del colaborador.
    """
    from app.seguridad import generar_hash_clave

    rol_norm = datos.rol.strip().upper()
    correo_norm = datos.correo.strip().lower() or None
    usuario_norm = datos.usuario.strip() or None

    if datos.tiene_acceso and not usuario_norm and not correo_norm:
        usuario_norm = " ".join(datos.nombre.strip().split())

    esquema_def, pct_def = _esquema_comision_por_defecto(rol_norm)
    esquema_final = datos.esquema_comision.strip() or esquema_def
    pct_final = _q2(datos.porcentaje_comision) if datos.porcentaje_comision is not None else pct_def

    if datos.usuario_id:
        u = bd.query(Usuario).filter(Usuario.id == datos.usuario_id).first()
        if u is None:
            raise HTTPException(status_code=404, detail="Colaborador no encontrado para actualizar.")
        accion_aud = "ACTUALIZAR_INGRESO"
    else:
        if correo_norm:
            dup_c = bd.query(Usuario).filter(func.lower(Usuario.correo) == correo_norm).first()
            if dup_c:
                raise HTTPException(status_code=409, detail=f"Ya existe un colaborador con el correo {correo_norm}.")
        if usuario_norm:
            dup_u = bd.query(Usuario).filter(func.lower(Usuario.usuario) == usuario_norm.lower()).first()
            if dup_u:
                raise HTTPException(status_code=409, detail=f"Ya existe un colaborador con el usuario '{usuario_norm}'.")
        if datos.tiene_acceso and len(datos.clave_temporal.strip()) < 6:
            raise HTTPException(
                status_code=400,
                detail="Para personal con acceso al sistema debes indicar una clave temporal de al menos 6 caracteres.",
            )
        u = Usuario(
            nombre=datos.nombre.strip(),
            rol=rol_norm,
            activo=True,
        )
        bd.add(u)
        accion_aud = "NUEVO_INGRESO"

    u.nombre = datos.nombre.strip()
    u.cedula = datos.cedula.strip().upper()
    u.telefono = datos.telefono.strip()
    u.correo = correo_norm
    u.usuario = usuario_norm if datos.tiene_acceso else u.usuario
    u.tiene_acceso = datos.tiene_acceso
    u.rol = rol_norm
    u.modalidad = datos.modalidad.strip().upper() or "PRESENCIAL"
    u.sucursal_id = datos.sucursal_id
    u.cargo = datos.cargo.strip() or rol_norm
    u.categoria_laboral = datos.categoria_laboral.strip().upper() or "ASESOR"
    u.fecha_ingreso = datos.fecha_ingreso or u.fecha_ingreso or obtener_fecha_hoy()
    u.fecha_egreso = datos.fecha_egreso
    u.horas_jornada_diaria = _q2(datos.horas_jornada_diaria)
    sueldo_final = datos.sueldo_base_usd if datos.sueldo_base_usd is not None else datos.salario_base_usd
    u.salario_base_usd = _q2(sueldo_final)
    u.bono_alimentacion_usd = _q2(datos.bono_alimentacion_usd)
    u.bonos_fijos_usd = _q2(datos.bonos_fijos_usd)
    u.tipo_contrato = datos.tipo_contrato.strip().upper() or "TIEMPO_INDETERMINADO"
    u.cuenta_bancaria_pago = datos.cuenta_bancaria_pago.strip()
    u.esquema_comision = esquema_final
    u.porcentaje_comision = pct_final
    if datos.comision_pasillo_pct is not None:
        u.comision_pasillo_pct = _q2(datos.comision_pasillo_pct)
    if datos.comision_leads_pct is not None:
        u.comision_leads_pct = _q2(datos.comision_leads_pct)
    if datos.comision_liderazgo_pct is not None:
        from app.servicios.nomina_calculo import normalizar_tasa_liderazgo_entrada

        u.comision_liderazgo_pct = normalizar_tasa_liderazgo_entrada(datos.comision_liderazgo_pct)
    u.meta_mensual_usd = _q2(datos.meta_mensual_usd)
    u.notas_laborales = datos.notas_laborales.strip()
    u.activo = True

    if datos.tiene_acceso and datos.clave_temporal.strip():
        u.clave_hash = generar_hash_clave(datos.clave_temporal.strip())
        u.debe_cambiar_clave = True
    elif not datos.tiene_acceso and not u.clave_hash:
        u.clave_hash = None

    bd.flush()
    registrar_auditoria(
        bd,
        usuario_actual,
        "PERSONAL_NOMINA",
        accion_aud,
        u.id,
        datos_nuevos={
            "nombre": u.nombre,
            "rol": u.rol,
            "cargo": u.cargo,
            "tiene_acceso": u.tiene_acceso,
            "salario_base_usd": float(u.salario_base_usd),
        },
    )
    bd.commit()
    bd.refresh(u)
    return {
        "mensaje": f"Ficha de {u.nombre} guardada correctamente.",
        "usuario_id": u.id,
        "nombre": u.nombre,
        "cedula": u.cedula,
        "rol": u.rol,
        "cargo": u.cargo,
        "tiene_acceso": u.tiene_acceso,
        "salario_base_usd": _r2(u.salario_base_usd),
        "sueldo_base_usd": _r2(u.salario_base_usd),
        "comision_pasillo_pct": float(u.comision_pasillo_pct or 0),
        "comision_leads_pct": float(u.comision_leads_pct or 0),
        "comision_liderazgo_pct": float(getattr(u, "comision_liderazgo_pct", 0) or 0),
        "esquema_comision": u.esquema_comision,
        "porcentaje_comision": float(u.porcentaje_comision),
    }


@enrutador.get("/nominas/ficha-empleado/{usuario_id}")
def obtener_ficha_integral_empleado(
    usuario_id: int,
    quincena: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Devuelve la Ficha Integral 360° del colaborador (RRHH, quincena, deudas, pagos PDF y comisiones)."""
    emp = (
        bd.query(Usuario)
        .options(joinedload(Usuario.sucursal))
        .filter(Usuario.id == usuario_id)
        .first()
    )
    if emp is None:
        raise HTTPException(status_code=404, detail="Colaborador no encontrado.")

    estado_q = _calcular_estado_quincena_empleado(bd, emp, quincena=quincena)

    # Historial de pagos de nómina
    detalles_hist = (
        bd.query(NominaDetalle)
        .join(Nomina, Nomina.id == NominaDetalle.nomina_id)
        .options(joinedload(NominaDetalle.nomina).joinedload(Nomina.instrumento_pago))
        .filter(NominaDetalle.personal_id == emp.id)
        .order_by(Nomina.fecha_inicio.desc(), NominaDetalle.id.desc())
        .limit(24)
        .all()
    )
    historial_nomina = [
        {
            "nomina_id": d.nomina_id,
            "detalle_id": d.id,
            "codigo": d.nomina.codigo if d.nomina else "",
            "tipo_periodo": d.nomina.tipo_periodo if d.nomina else "QUINCENAL",
            "fecha_inicio": d.nomina.fecha_inicio.isoformat() if d.nomina else "",
            "fecha_fin": d.nomina.fecha_fin.isoformat() if d.nomina else "",
            "estado": d.nomina.estado if d.nomina else "",
            "bruto_usd": _r2(Decimal(d.salario_periodo_usd or 0) + Decimal(d.cestaticket_usd or 0) + Decimal(d.bonos_extras_usd or 0)),
            "deducciones_usd": _r2(Decimal(d.ivss_usd or 0) + Decimal(d.rpe_usd or 0) + Decimal(d.faov_usd or 0) + Decimal(d.otras_deducciones_usd or 0)),
            "neto_pagar_usd": _r2(d.neto_pagar_usd),
            "neto_pagar_bs": _r2(d.neto_pagar_bs),
            "instrumento": d.nomina.instrumento_pago.nombre if (d.nomina and d.nomina.instrumento_pago) else "—",
            "referencia_pago": d.nomina.referencia_pago if d.nomina else "",
            "comprobante_pdf_url": f"/api/admin/nominas/{d.nomina_id}/recibo/{d.id}/pdf",
        }
        for d in detalles_hist
    ]

    # Préstamos y adelantos (activos + historial)
    prestamos_todos = (
        bd.query(PrestamoPersonal)
        .filter(PrestamoPersonal.usuario_id == emp.id)
        .order_by(PrestamoPersonal.fecha.desc(), PrestamoPersonal.id.desc())
        .limit(30)
        .all()
    )
    deudas_out = [
        {
            "id": p.id,
            "tipo": p.tipo,
            "fecha": p.fecha.isoformat(),
            "monto_original_usd": _r2(p.monto_original_usd),
            "saldo_pendiente_usd": _r2(p.saldo_pendiente_usd),
            "estado": p.estado,
            "referencia": p.referencia or "",
            "nota": p.nota or "",
        }
        for p in prestamos_todos
    ]

    # Resumen de comisiones liquidadas / pendientes
    liqs = (
        bd.query(LiquidacionComision)
        .filter(LiquidacionComision.personal_id == emp.id)
        .order_by(LiquidacionComision.id.desc())
        .limit(12)
        .all()
    )
    total_comisiones_pagadas = _q2(
        sum((Decimal(l.monto_total_usd or 0) for l in liqs if getattr(l, "estado", EstadoLiquidacionComision.PAGADA.value) == EstadoLiquidacionComision.PAGADA.value), Decimal("0"))
    )
    ventas_mes = (
        bd.query(func.count(Venta.id), func.coalesce(func.sum(Venta.total_promo_usd), 0))
        .filter(
            Venta.asesor_id == emp.id,
            Venta.estado != EstadoVenta.ANULADA.value,
        )
        .first()
    )

    sal = Decimal(emp.salario_base_usd or 0)
    alim = Decimal(emp.bono_alimentacion_usd or 0)
    fijos = Decimal(emp.bonos_fijos_usd or 0)
    total_mensual = _q2(sal + alim + fijos)

    return {
        "colaborador": {
            "usuario_id": emp.id,
            "nombre": emp.nombre,
            "cedula": emp.cedula or "",
            "telefono": emp.telefono or "",
            "correo": emp.correo or "",
            "usuario": emp.usuario or "",
            "tiene_acceso": bool(emp.tiene_acceso),
            "activo": bool(emp.activo),
            "rol": emp.rol,
            "modalidad": emp.modalidad or "PRESENCIAL",
            "sucursal_id": emp.sucursal_id,
            "sucursal": emp.sucursal.nombre if emp.sucursal else "General",
            "cargo": emp.cargo or emp.rol,
            "categoria_laboral": emp.categoria_laboral or "ASESOR",
            "fecha_ingreso": emp.fecha_ingreso.isoformat() if emp.fecha_ingreso else None,
            "fecha_egreso": emp.fecha_egreso.isoformat() if getattr(emp, "fecha_egreso", None) else None,
            "horas_jornada_diaria": float(getattr(emp, "horas_jornada_diaria", None) or Decimal("8.00")),
            "tipo_contrato": emp.tipo_contrato or "TIEMPO_INDETERMINADO",
            "cuenta_bancaria_pago": emp.cuenta_bancaria_pago or "",
            "salario_base_usd": _r2(sal),
            "sueldo_base_usd": _r2(sal),
            "bono_alimentacion_usd": _r2(alim),
            "bonos_fijos_usd": _r2(fijos),
            "total_mensual_usd": _r2(total_mensual),
            "quincena_base_usd": _r2(total_mensual / Decimal("2")),
            "comision_pasillo_pct": float(getattr(emp, "comision_pasillo_pct", 0) or 0),
            "comision_leads_pct": float(getattr(emp, "comision_leads_pct", 0) or 0),
            "comision_liderazgo_pct": float(getattr(emp, "comision_liderazgo_pct", 0) or 0),
            "esquema_comision": emp.esquema_comision or _esquema_comision_por_defecto(emp.rol)[0],
            "porcentaje_comision": float(emp.porcentaje_comision or 0),
            "meta_mensual_usd": _r2(Decimal(emp.meta_mensual_usd or 0)),
            "notas_laborales": emp.notas_laborales or "",
        },
        "estado_quincena": estado_q,
        "deudas_y_prestamos": deudas_out,
        "historial_nomina": historial_nomina,
        "comisiones": {
            "total_liquidado_usd": _r2(total_comisiones_pagadas),
            "cantidad_ventas_completadas": int(ventas_mes[0] or 0) if ventas_mes else 0,
            "volumen_ventas_usd": _r2(Decimal(ventas_mes[1] or 0)) if ventas_mes else 0.0,
            "liquidaciones_recientes": [
                {
                    "id": l.id,
                    "codigo": l.codigo,
                    "periodo": f"{l.fecha_inicio} al {l.fecha_fin}",
                    "total_comision_usd": _r2(l.monto_total_usd),
                    "estado": getattr(l, "estado", "PAGADA"),
                }
                for l in liqs
            ],
        },
    }


@enrutador.get("/nominas/provisiones")
def calcular_provisiones_laborales(
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    personal = bd.query(Usuario).filter(Usuario.activo.is_(True), Usuario.salario_base_usd > 0).all()
    filas: list[dict[str, Any]] = []
    tot_pasivo = Decimal("0")
    for p in personal:
        sal_mensual = Decimal(p.salario_base_usd or 0)
        sal_diario = sal_mensual / Decimal("30")
        meses_serv = max(1, int((hoy - p.fecha_ingreso).days / 30)) if p.fecha_ingreso else 1
        trimestres = max(1, meses_serv // 3)
        prestaciones = _q2(sal_diario * Decimal(15 * trimestres))
        vacaciones = _q2(sal_diario * Decimal("15") * (Decimal(min(12, meses_serv)) / Decimal("12")))
        utilidades = _q2(sal_diario * Decimal("30") * (Decimal(min(12, meses_serv)) / Decimal("12")))
        subtotal = prestaciones + vacaciones + utilidades
        tot_pasivo += subtotal
        filas.append(
            {
                "personal_id": p.id,
                "nombre": p.nombre,
                "cargo": p.cargo or p.rol,
                "fecha_ingreso": p.fecha_ingreso.isoformat() if p.fecha_ingreso else None,
                "salario_base_usd": _r2(sal_mensual),
                "prestaciones_usd": _r2(prestaciones),
                "vacaciones_usd": _r2(vacaciones),
                "utilidades_usd": _r2(utilidades),
                "total_pasivo_usd": _r2(subtotal),
            }
        )
    return {"total_pasivo_laboral_usd": _r2(tot_pasivo), "trabajadores": filas}


# ---------------- 4. Conciliación Bancaria ----------------


class ConciliacionCerrarEntrada(BaseModel):
    instrumento_id: int
    fecha_inicio: date
    fecha_fin: date
    saldo_banco: Decimal
    observaciones: str = Field(default="", max_length=400)


@enrutador.get("/conciliacion")
def obtener_conciliacion_bancaria(
    instrumento_id: int = Query(...),
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    f_fin = fecha_fin or hoy
    f_ini = fecha_inicio or date(f_fin.year, f_fin.month, 1)

    inst = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.id == instrumento_id).first()
    if inst is None:
        raise HTTPException(status_code=404, detail="Instrumento no encontrado.")

    pagos = (
        bd.query(Pago)
        .filter(
            Pago.instrumento_id == instrumento_id,
            Pago.anulado.is_(False),
            Pago.fecha >= f_ini,
            Pago.fecha <= f_fin,
        )
        .order_by(Pago.fecha.asc(), Pago.id.asc())
        .all()
    )
    extractos = (
        bd.query(ExtractoBancario)
        .filter(
            ExtractoBancario.instrumento_id == instrumento_id,
            ExtractoBancario.fecha >= f_ini,
            ExtractoBancario.fecha <= f_fin,
        )
        .order_by(ExtractoBancario.fecha.asc(), ExtractoBancario.id.asc())
        .all()
    )

    # Saldo en libros acumulado hasta fecha_fin
    pagos_hasta = (
        bd.query(Pago)
        .filter(Pago.instrumento_id == instrumento_id, Pago.anulado.is_(False), Pago.fecha <= f_fin)
        .all()
    )
    neto = sum(
        (
            Decimal(p.monto_moneda_origen) * (Decimal("-1") if p.tipo_movimiento == TipoMovimientoPago.EGRESO.value else Decimal("1"))
            for p in pagos_hasta
        ),
        Decimal("0"),
    )
    saldo_libros = _q2(Decimal(inst.saldo_inicial or 0) + neto)
    conciliados = sum(1 for p in pagos if p.conciliado)

    return {
        "instrumento": {"id": inst.id, "nombre": inst.nombre, "moneda": inst.moneda},
        "periodo": {"fecha_inicio": f_ini.isoformat(), "fecha_fin": f_fin.isoformat()},
        "saldo_libros": _r2(saldo_libros),
        "movimientos_sistema": len(pagos),
        "movimientos_conciliados": conciliados,
        "partidas_transito": len(pagos) - conciliados,
        "extractos_banco": [
            {
                "id": e.id,
                "fecha": e.fecha.isoformat(),
                "referencia": e.referencia,
                "descripcion": e.descripcion,
                "monto_con_signo": _r2(e.monto_con_signo),
                "conciliado": e.conciliado,
            }
            for e in extractos
        ],
    }


@enrutador.post("/conciliacion/cerrar", status_code=status.HTTP_201_CREATED)
def cerrar_conciliacion(
    datos: ConciliacionCerrarEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    res = obtener_conciliacion_bancaria(
        datos.instrumento_id, datos.fecha_inicio, datos.fecha_fin, usuario_actual, bd
    )
    saldo_lib = Decimal(str(res["saldo_libros"]))
    diferencia = _q2(datos.saldo_banco - saldo_lib)

    cierre = ConciliacionBancaria(
        instrumento_id=datos.instrumento_id,
        fecha_inicio=datos.fecha_inicio,
        fecha_fin=datos.fecha_fin,
        saldo_libros=saldo_lib,
        saldo_banco=_q2(datos.saldo_banco),
        diferencia=diferencia,
        movimientos_conciliados=res["movimientos_conciliados"],
        partidas_transito=res["partidas_transito"],
        observaciones=datos.observaciones.strip(),
        cerrado_por_id=usuario_actual.id,
    )
    bd.add(cierre)
    bd.flush()
    registrar_auditoria(
        bd,
        usuario_actual,
        "CONCILIACION",
        "CONCILIAR",
        cierre.id,
        datos_nuevos={"instrumento_id": datos.instrumento_id, "diferencia": float(diferencia)},
    )
    bd.commit()
    return {
        "id": cierre.id,
        "saldo_libros": _r2(saldo_lib),
        "saldo_banco": _r2(datos.saldo_banco),
        "diferencia": _r2(diferencia),
        "estado": cierre.estado,
    }


# ---------------- 5. Activos Fijos y Contratos ----------------


class ActivoFijoCrearEntrada(BaseModel):
    codigo_activo: str = Field(min_length=2, max_length=40)
    descripcion: str = Field(min_length=2, max_length=255)
    categoria: str = Field(default="Mobiliario", max_length=80)
    sucursal_id: int | None = None
    responsable: str = Field(default="", max_length=150)
    fecha_compra: date
    costo_usd: Decimal = Field(gt=Decimal("0"))
    vida_util_meses: int = Field(default=60, ge=1, le=600)
    estado: str = Field(default="ACTIVO", pattern="^(ACTIVO|EN_REPARACION|DESINCORPORADO)$")


@enrutador.get("/activos")
def listar_activos_fijos(
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    hoy = obtener_fecha_hoy()
    activos = bd.query(ActivoFijo).options(joinedload(ActivoFijo.sucursal)).order_by(ActivoFijo.id.desc()).all()
    resultado: list[dict[str, Any]] = []
    for a in activos:
        dep_mensual = _q2(a.costo_usd / Decimal(a.vida_util_meses))
        meses_trans = max(0, int((hoy - a.fecha_compra).days / 30))
        dep_acum = min(a.costo_usd, _q2(dep_mensual * Decimal(meses_trans)))
        valor_libros = max(Decimal("0"), _q2(a.costo_usd - dep_acum))
        resultado.append(
            {
                "id": a.id,
                "codigo_activo": a.codigo_activo,
                "descripcion": a.descripcion,
                "categoria": a.categoria,
                "sucursal": a.sucursal.nombre if a.sucursal else "General",
                "responsable": a.responsable,
                "fecha_compra": a.fecha_compra.isoformat(),
                "costo_usd": _r2(a.costo_usd),
                "vida_util_meses": a.vida_util_meses,
                "depreciacion_mensual_usd": _r2(dep_mensual),
                "depreciacion_acumulada_usd": _r2(dep_acum),
                "valor_libros_usd": _r2(valor_libros),
                "estado": a.estado,
            }
        )
    return resultado


@enrutador.post("/activos", status_code=status.HTTP_201_CREATED)
def crear_activo_fijo(
    datos: ActivoFijoCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cod = datos.codigo_activo.strip().upper()
    if bd.query(ActivoFijo).filter(ActivoFijo.codigo_activo == cod).first():
        raise HTTPException(status_code=409, detail=f"El código de activo '{cod}' ya existe.")
    activo = ActivoFijo(
        codigo_activo=cod,
        descripcion=datos.descripcion.strip(),
        categoria=datos.categoria.strip(),
        sucursal_id=datos.sucursal_id,
        responsable=datos.responsable.strip(),
        fecha_compra=datos.fecha_compra,
        costo_usd=_q2(datos.costo_usd),
        vida_util_meses=datos.vida_util_meses,
        estado=datos.estado,
    )
    bd.add(activo)
    bd.flush()
    registrar_auditoria(bd, usuario_actual, "ACTIVOS_FIJOS", "CREAR", activo.id, datos_nuevos={"codigo": cod})
    bd.commit()
    return {"id": activo.id, "codigo_activo": activo.codigo_activo, "estado": activo.estado}


class ContratoCrearEntrada(BaseModel):
    tipo: str = Field(default="ARRENDAMIENTO", max_length=50)
    proveedor_contraparte: str = Field(min_length=2, max_length=160)
    descripcion: str = Field(min_length=2, max_length=255)
    fecha_inicio: date
    fecha_vencimiento: date
    canon_mensual_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    sucursal_id: int | None = None


@enrutador.get("/contratos")
def listar_contratos(
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    hoy = obtener_fecha_hoy()
    contratos = bd.query(ContratoPoliza).options(joinedload(ContratoPoliza.sucursal)).order_by(ContratoPoliza.fecha_vencimiento.asc()).all()
    return [
        {
            "id": c.id,
            "tipo": c.tipo,
            "proveedor_contraparte": c.proveedor_contraparte,
            "descripcion": c.descripcion,
            "fecha_inicio": c.fecha_inicio.isoformat(),
            "fecha_vencimiento": c.fecha_vencimiento.isoformat(),
            "canon_mensual_usd": _r2(c.canon_mensual_usd),
            "dias_para_vencer": (c.fecha_vencimiento - hoy).days,
            "alerta_vencimiento": (c.fecha_vencimiento - hoy).days <= 30,
            "estado": c.estado,
            "sucursal": c.sucursal.nombre if c.sucursal else "General",
        }
        for c in contratos
    ]


@enrutador.post("/contratos", status_code=status.HTTP_201_CREATED)
def crear_contrato(
    datos: ContratoCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ct = ContratoPoliza(
        tipo=datos.tipo.strip().upper(),
        proveedor_contraparte=datos.proveedor_contraparte.strip(),
        descripcion=datos.descripcion.strip(),
        fecha_inicio=datos.fecha_inicio,
        fecha_vencimiento=datos.fecha_vencimiento,
        canon_mensual_usd=_q2(datos.canon_mensual_usd),
        sucursal_id=datos.sucursal_id,
    )
    bd.add(ct)
    bd.flush()
    registrar_auditoria(bd, usuario_actual, "CONTRATOS", "CREAR", ct.id, datos_nuevos={"contraparte": ct.proveedor_contraparte})
    bd.commit()
    return {"id": ct.id, "tipo": ct.tipo, "estado": ct.estado}


# ---------------- 6. Auditoría Inmutable y Estado de Resultados (P&L) ----------------


@enrutador.get("/auditoria-operativa")
def resumen_auditoria_operativa(
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Resumen de auditoría operativa y seguridad para el módulo dedicado /dashboard/auditoria."""
    from app.modelos_admin import ActivoFijoMovimiento

    ventas_anuladas = (
        bd.query(Venta)
        .options(joinedload(Venta.sucursal), joinedload(Venta.asesor))
        .filter(Venta.estado == EstadoVenta.ANULADA.value)
        .order_by(Venta.id.desc())
        .limit(50)
        .all()
    )
    ventas_sin_cargador = (
        bd.query(Venta)
        .options(joinedload(Venta.sucursal), joinedload(Venta.asesor))
        .filter(Venta.sin_cargador.is_(True))
        .order_by(Venta.id.desc())
        .limit(50)
        .all()
    )
    cuentas_bloqueadas = (
        bd.query(Usuario)
        .filter(Usuario.cuenta_bloqueada.is_(True))
        .order_by(Usuario.id.desc())
        .all()
    )
    movs_activos = (
        bd.query(ActivoFijoMovimiento)
        .options(joinedload(ActivoFijoMovimiento.activo), joinedload(ActivoFijoMovimiento.usuario))
        .order_by(ActivoFijoMovimiento.id.desc())
        .limit(50)
        .all()
    )
    return {
        "totales": {
            "ventas_anuladas": len(ventas_anuladas),
            "ventas_sin_cargador": len(ventas_sin_cargador),
            "cuentas_bloqueadas": len(cuentas_bloqueadas),
            "movimientos_activos": len(movs_activos),
        },
        "ventas_anuladas": [
            {
                "id": v.id,
                "numero_venta": v.numero_venta,
                "fecha": v.fecha.isoformat(),
                "sucursal": v.sucursal.nombre if v.sucursal else "General",
                "asesor": v.asesor.nombre if v.asesor else "—",
                "monto_usd": _r2(v.total_promo_usd),
                "motivo": v.motivo_anulacion or "Anulada",
            }
            for v in ventas_anuladas
        ],
        "ventas_sin_cargador": [
            {
                "id": v.id,
                "numero_venta": v.numero_venta,
                "fecha": v.fecha.isoformat(),
                "sucursal": v.sucursal.nombre if v.sucursal else "General",
                "asesor": v.asesor.nombre if v.asesor else "—",
                "monto_usd": _r2(v.total_promo_usd),
                "motivo": v.motivo_sin_cargador or "Entregado sin cargador",
            }
            for v in ventas_sin_cargador
        ],
        "cuentas_bloqueadas": [
            {
                "id": u.id,
                "nombre": u.nombre,
                "correo": u.correo or "",
                "rol": u.rol,
                "intentos_fallidos": u.intentos_fallidos,
            }
            for u in cuentas_bloqueadas
        ],
        "movimientos_activos": [
            {
                "id": m.id,
                "codigo_activo": m.activo.codigo_activo if m.activo else f"#{m.activo_id}",
                "tipo_movimiento": m.tipo_movimiento,
                "origen": m.sucursal_origen,
                "destino": m.sucursal_destino,
                "usuario": m.usuario.nombre if m.usuario else "Admin",
                "motivo": m.motivo,
                "fecha": m.fecha.isoformat() if m.fecha else None,
            }
            for m in movs_activos
        ],
    }


@enrutador.get("/auditoria")
def listar_auditoria(
    modulo: str | None = Query(default=None),
    accion: str | None = Query(default=None),
    usuario_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(require_permission("auditoria", modo="ver")),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    q = bd.query(AuditLog).order_by(AuditLog.id.desc())
    if modulo:
        q = q.filter(AuditLog.modulo == modulo.upper())
    if accion:
        q = q.filter(AuditLog.accion == accion.upper())
    if usuario_id is not None:
        q = q.filter(AuditLog.usuario_id == usuario_id)
    return [
        {
            "id": a.id,
            "usuario_id": a.usuario_id,
            "usuario_nombre": a.usuario_nombre,
            "rol": a.rol,
            "fecha_hora": a.fecha_hora.isoformat() if a.fecha_hora else None,
            "modulo": a.modulo,
            "accion": a.accion,
            "entidad_id": a.entidad_id,
            "datos_anteriores": json.loads(a.datos_anteriores_json or "{}"),
            "datos_nuevos": json.loads(a.datos_nuevos_json or "{}"),
        }
        for a in q.limit(200).all()
    ]


@enrutador.get("/estado-resultados")
def obtener_estado_resultados(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    f_fin = fecha_fin or hoy
    f_ini = fecha_inicio or date(f_fin.year, f_fin.month, 1)

    ventas_q = (
        bd.query(Venta)
        .options(joinedload(Venta.detalles))
        .filter(
            Venta.fecha >= f_ini,
            Venta.fecha <= f_fin,
            Venta.estado.notin_([EstadoVenta.ANULADA.value, EstadoVenta.DEVUELTA.value]),
        )
    )
    if sucursal_id is not None:
        ventas_q = ventas_q.filter(Venta.sucursal_id == sucursal_id)
    ventas = ventas_q.all()

    ingresos_ventas = sum((Decimal(v.total_promo_usd or 0) for v in ventas), Decimal("0"))
    costo_ventas = sum(
        (Decimal(d.costo_total_snapshot_usd or 0) for v in ventas for d in v.detalles),
        Decimal("0"),
    )
    utilidad_bruta = ingresos_ventas - costo_ventas

    gastos_operativos = sum(
        (
            Decimal(g.monto_total_usd or 0)
            for g in bd.query(FacturaGastoFiscal)
            .filter(
                FacturaGastoFiscal.fecha_emision >= f_ini,
                FacturaGastoFiscal.fecha_emision <= f_fin,
                FacturaGastoFiscal.estado != "ANULADA",
            )
            .all()
        ),
        Decimal("0"),
    )
    nomina_pagada = sum(
        (
            Decimal(n.total_neto_usd or 0)
            for n in bd.query(Nomina)
            .filter(
                Nomina.fecha_fin >= f_ini,
                Nomina.fecha_fin <= f_fin,
                Nomina.estado == "PAGADA",
            )
            .all()
        ),
        Decimal("0"),
    )
    comisiones_pagadas = sum(
        (
            Decimal(l.monto_total_usd or 0)
            for l in bd.query(LiquidacionComision)
            .filter(
                LiquidacionComision.fecha_fin >= f_ini,
                LiquidacionComision.fecha_fin <= f_fin,
                LiquidacionComision.estado == EstadoLiquidacionComision.PAGADA.value,
            )
            .all()
        ),
        Decimal("0"),
    )
    impuestos_pagados = sum(
        (
            Decimal(o.monto_pagado_usd or 0)
            for o in bd.query(ObligacionLegal)
            .filter(
                ObligacionLegal.fecha_pago >= f_ini,
                ObligacionLegal.fecha_pago <= f_fin,
                ObligacionLegal.estado == "PAGADA",
            )
            .all()
        ),
        Decimal("0"),
    )
    resultado_cambiario = sum(
        (
            Decimal(m.diferencial_usd or 0)
            for m in bd.query(MovimientoTesoreria)
            .filter(
                MovimientoTesoreria.fecha >= f_ini,
                MovimientoTesoreria.fecha <= f_fin,
                MovimientoTesoreria.estado == EstadoMovimientoTesoreria.CONFIRMADO.value,
            )
            .all()
        ),
        Decimal("0"),
    )

    utilidad_neta = (
        utilidad_bruta
        - gastos_operativos
        - nomina_pagada
        - comisiones_pagadas
        - impuestos_pagados
        + resultado_cambiario
    )

    return {
        "periodo": {"fecha_inicio": f_ini.isoformat(), "fecha_fin": f_fin.isoformat()},
        "ingresos_ventas_usd": _r2(ingresos_ventas),
        "costo_ventas_usd": _r2(costo_ventas),
        "utilidad_bruta_usd": _r2(utilidad_bruta),
        "gastos_operativos_usd": _r2(gastos_operativos),
        "nomina_usd": _r2(nomina_pagada),
        "comisiones_pagadas_usd": _r2(comisiones_pagadas),
        "impuestos_parafiscales_usd": _r2(impuestos_pagados),
        "resultado_cambiario_usd": _r2(resultado_cambiario),
        "utilidad_neta_operativa_usd": _r2(utilidad_neta),
    }


@enrutador.get("/estado-resultados/excel")
def exportar_pnl_excel(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> StreamingResponse:
    pnl = obtener_estado_resultados(fecha_inicio, fecha_fin, None, usuario, bd)
    wb = Workbook()
    ws = wb.active
    ws.title = "Estado_Resultados"
    ws.append(["ALFA IMPORTACIONES, C.A. — ESTADO DE RESULTADOS (P&L)"])
    ws.append([f"Periodo: {pnl['periodo']['fecha_inicio']} al {pnl['periodo']['fecha_fin']}"])
    ws.append([])
    ws.append(["Concepto", "Monto USD"])
    for etiqueta, clave in [
        ("Ingresos por Ventas", "ingresos_ventas_usd"),
        ("(-) Costo de Ventas (COGS)", "costo_ventas_usd"),
        ("= Utilidad Bruta", "utilidad_bruta_usd"),
        ("(-) Gastos Operativos", "gastos_operativos_usd"),
        ("(-) Nómina Pagada", "nomina_usd"),
        ("(-) Comisiones Pagadas", "comisiones_pagadas_usd"),
        ("(-) Impuestos y Parafiscales", "impuestos_parafiscales_usd"),
        ("(+/-) Resultado Cambiario (Tesorería)", "resultado_cambiario_usd"),
        ("= UTILIDAD NETA OPERATIVA", "utilidad_neta_operativa_usd"),
    ]:
        ws.append([etiqueta, pnl[clave]])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="estado_resultados_alfa.xlsx"'},
    )


@enrutador.get("/estado-resultados/pdf")
def exportar_pnl_pdf(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> Response:
    pnl = obtener_estado_resultados(fecha_inicio, fecha_fin, None, usuario, bd)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = dibujar_encabezado_y_marca_agua_alfa(
        c,
        "ESTADO DE RESULTADOS GERENCIAL (P&L)",
        f"Periodo: {pnl['periodo']['fecha_inicio']} al {pnl['periodo']['fecha_fin']}",
    )
    for etiqueta, clave, negrita in [
        ("Ingresos por Ventas", "ingresos_ventas_usd", False),
        ("(-) Costo de Ventas (COGS)", "costo_ventas_usd", False),
        ("= Utilidad Bruta", "utilidad_bruta_usd", True),
        ("(-) Gastos Operativos", "gastos_operativos_usd", False),
        ("(-) Nómina Pagada", "nomina_usd", False),
        ("(-) Comisiones Pagadas", "comisiones_pagadas_usd", False),
        ("(-) Impuestos y Parafiscales", "impuestos_parafiscales_usd", False),
        ("(+/-) Resultado Cambiario (Tesorería)", "resultado_cambiario_usd", False),
        ("= UTILIDAD NETA OPERATIVA", "utilidad_neta_operativa_usd", True),
    ]:
        c.setFont("Helvetica-Bold" if negrita else "Helvetica", 11 if negrita else 10)
        c.drawString(45, y, etiqueta)
        c.drawRightString(555, y, f"$ {pnl[clave]:,.2f}")
        y -= 22
    c.showPage()
    c.save()
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="estado_resultados_alfa.pdf"'},
    )


class LimpiarSimulacionEntrada(BaseModel):
    confirmacion: str = Field(min_length=5, max_length=60)
    prefijo: str = Field(default="[SIM-ALFA]", min_length=4, max_length=40)


@enrutador.post("/limpiar-simulacion")
def ejecutar_limpieza_simulacion(
    datos: LimpiarSimulacionEntrada,
    _usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Elimina únicamente registros etiquetados con `[SIM-ALFA]` sin tocar datos de producción."""
    if datos.confirmacion.strip() != "ELIMINAR-SIM-ALFA":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Confirmación inválida. Envía confirmacion='ELIMINAR-SIM-ALFA'.",
        )
    return limpiar_datos_simulacion(bd, prefijo=datos.prefijo.strip())
