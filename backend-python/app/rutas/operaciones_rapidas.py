"""Endpoints de practicidad operativa (Prioridad 1 y Prioridad 2) para Alfa Importaciones:
- Corregir Venta (asesor, instrumento/referencia de pago, nota)
- Crear / Editar / Exportar Excel de Cuentas por Cobrar (CxC)
- Ingreso/Egreso directo, Anular movimiento y Exportar Excel de Tesorería
- Editar / Eliminar Gastos Operativos/Fiscales sincronizados con Tesorería
- Registrar y Conciliar en 1 clic desde Conciliación Bancaria
- Préstamos: Editar, Eliminar y Exportar Excel
- Cierre Diario: Exportar Historial a Excel
- Inventario de Equipos: Edición Rápida y Exportar Excel
- Catálogo: Editar Artículo y Exportar Excel
"""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import (
    CatalogoArticulo,
    RolUsuario,
    Sucursal,
    TasaDiaria,
    TipoArticulo,
    Usuario,
)
from app.modelos_admin import FacturaGastoFiscal
from app.modelos_contabilidad import PrestamoFinanciamiento, PrestamoPago
from app.modelos_finanzas import (
    CierreDiario,
    CuentaPorCobrar,
    EstadoCuentaPorCobrar,
    EstadoVenta,
    EstadoVerificacionPago,
    ExtractoBancario,
    InstrumentoFinanciero,
    MonedaInstrumento,
    Pago,
    TipoCuentaPorCobrar,
    TipoDocumentoPago,
    TipoMovimientoPago,
    Venta,
)
from app.modelos_logistica import Equipo, EstadoEquipo, Tercero, TipoTercero
from app.rutas.administracion import registrar_auditoria
from app.rutas.catalogo import (
    construir_articulo_salida,
    obtener_contexto_tasa,
    obtener_precio_vigente,
)
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import (
    ROLES_ADMINISTRATIVOS,
    obtener_usuario_actual,
    puede_ver_costos,
    requerir_roles,
)

enrutador = APIRouter(prefix="/api", tags=["Operaciones Rápidas y Correcciones"])


def _r2(valor: Decimal | float | int | None) -> Decimal:
    return Decimal(str(valor or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _obtener_tasa_bcv_fecha(bd: Session, fecha_ref: date) -> tuple[Decimal, Decimal]:
    tasa = (
        bd.query(TasaDiaria)
        .filter(TasaDiaria.fecha <= fecha_ref)
        .order_by(TasaDiaria.fecha.desc())
        .first()
    )
    bcv = tasa.tasa_bcv if tasa and tasa.tasa_bcv and tasa.tasa_bcv > 0 else Decimal("1")
    usdt = tasa.tasa_usdt if tasa and tasa.tasa_usdt and tasa.tasa_usdt > 0 else bcv
    return bcv, usdt


def _estilo_encabezado_xlsx(ws, columnas: list[str], color_hex: str = "003566") -> None:
    ws.append(columnas)
    fill = PatternFill(start_color=color_hex, end_color=color_hex, fill_type="solid")
    font = Font(bold=True, color="FFFFFF", size=10)
    for cell in ws[1]:
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(horizontal="center", vertical="center")


def _autoajustar_xlsx(ws) -> None:
    for col in ws.columns:
        max_len = 10
        col_letter = col[0].column_letter
        for cell in col:
            val = str(cell.value or "")
            if len(val) > max_len:
                max_len = min(len(val), 48)
        ws.column_dimensions[col_letter].width = max_len + 3


# ==============================================================================
# 1. CORREGIR VENTA (DIRECCION): Asesor, Nota e Instrumento/Referencia de Pagos
# ==============================================================================

class PagoCorreccionEntrada(BaseModel):
    pago_id: int
    instrumento_id: int | None = None
    referencia: str | None = Field(default=None, max_length=120)
    fecha: date | None = None


class VentaCorreccionEntrada(BaseModel):
    asesor_id: int | None = None
    limpiar_asesor: bool = False
    nota: str | None = Field(default=None, max_length=1000)
    pagos: list[PagoCorreccionEntrada] = Field(default_factory=list)


@enrutador.patch("/ventas/{venta_id}/corregir")
def corregir_venta_direccion(
    venta_id: int,
    datos: VentaCorreccionEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    venta = (
        bd.query(Venta)
        .options(joinedload(Venta.asesor), joinedload(Venta.pagos).joinedload(Pago.instrumento))
        .filter(Venta.id == venta_id)
        .first()
    )
    if venta is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Venta no encontrada.")
    if venta.estado == EstadoVenta.ANULADA.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No se puede corregir una venta que ya está anulada.",
        )

    anterior: dict[str, Any] = {
        "asesor_id": venta.asesor_id,
        "nota": venta.nota,
        "pagos": [
            {
                "pago_id": p.id,
                "instrumento_id": p.instrumento_id,
                "referencia": p.referencia,
                "fecha": p.fecha.isoformat(),
            }
            for p in venta.pagos
            if not p.anulado
        ],
    }

    if datos.limpiar_asesor:
        venta.asesor_id = None
    elif datos.asesor_id is not None:
        asesor = bd.query(Usuario).filter(Usuario.id == datos.asesor_id).first()
        if asesor is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asesor no encontrado.")
        venta.asesor_id = asesor.id

    if datos.nota is not None:
        venta.nota = datos.nota.strip()

    pagos_map = {p.id: p for p in venta.pagos if not p.anulado}
    for item in datos.pagos:
        pago = pagos_map.get(item.pago_id)
        if pago is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Pago #{item.pago_id} no pertenece a la venta {venta.numero_venta}.",
            )
        if item.instrumento_id is not None and item.instrumento_id != pago.instrumento_id:
            inst = (
                bd.query(InstrumentoFinanciero)
                .filter(
                    InstrumentoFinanciero.id == item.instrumento_id,
                    InstrumentoFinanciero.activo.is_(True),
                )
                .first()
            )
            if inst is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Instrumento financiero destino no encontrado o inactivo.",
                )
            if inst.moneda != pago.moneda:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"El instrumento '{inst.nombre}' ({inst.moneda}) debe tener la misma moneda que el pago original ({pago.moneda}).",
                )
            pago.instrumento_id = inst.id
        if item.referencia is not None:
            pago.referencia = item.referencia.strip()
        if item.fecha is not None:
            pago.fecha = item.fecha

    nuevo: dict[str, Any] = {
        "asesor_id": venta.asesor_id,
        "nota": venta.nota,
        "pagos": [
            {
                "pago_id": p.id,
                "instrumento_id": p.instrumento_id,
                "referencia": p.referencia,
                "fecha": p.fecha.isoformat(),
            }
            for p in venta.pagos
            if not p.anulado
        ],
    }

    registrar_auditoria(
        bd,
        usuario_actual,
        "VENTAS",
        "CORREGIR_VENTA",
        venta.numero_venta,
        anterior,
        nuevo,
    )
    bd.commit()
    return {
        "ok": True,
        "venta_id": venta.id,
        "numero_venta": venta.numero_venta,
        "mensaje": f"Nota {venta.numero_venta} corregida correctamente.",
    }


# ==============================================================================
# 2. CUENTAS POR COBRAR (CxC): Crear Manual, Editar/Anular y Exportar Excel
# ==============================================================================

class CxcCrearManualEntrada(BaseModel):
    cliente_id: int | None = None
    cliente_nombre: str = Field(default="", max_length=160)
    sucursal_id: int | None = None
    monto_original_usd: Decimal = Field(gt=0)
    nro_nota_anterior: str = Field(default="", max_length=60)
    fecha_venta_original: date | None = None
    fecha_vencimiento: date | None = None
    observaciones: str = Field(default="", max_length=500)


class CxcEditarEntrada(BaseModel):
    monto_original_usd: Decimal | None = Field(default=None, gt=0)
    saldo_pendiente_usd: Decimal | None = Field(default=None, ge=0)
    nro_nota_anterior: str | None = Field(default=None, max_length=60)
    fecha_vencimiento: date | None = None
    observaciones: str | None = Field(default=None, max_length=500)
    estado: Literal["PENDIENTE", "PAGADA", "ANULADA"] | None = None


@enrutador.post("/finanzas/cuentas-por-cobrar", status_code=status.HTTP_201_CREATED)
def crear_cxc_manual(
    datos: CxcCrearManualEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cliente: Tercero | None = None
    if datos.cliente_id:
        cliente = bd.query(Tercero).filter(Tercero.id == datos.cliente_id).first()
        if cliente is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cliente no encontrado.")
    elif datos.cliente_nombre.strip():
        nom = datos.cliente_nombre.strip()
        cliente = bd.query(Tercero).filter(Tercero.nombre.ilike(nom)).first()
        if cliente is None:
            cliente = Tercero(
                tipo=TipoTercero.CLIENTE.value,
                nombre=nom,
                rif_cedula="",
                telefono="",
                direccion="",
            )
            bd.add(cliente)
            bd.flush()
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Debes seleccionar un cliente o escribir el nombre del cliente.",
        )

    monto = _r2(datos.monto_original_usd)
    cxc = CuentaPorCobrar(
        venta_id=None,
        tipo=TipoCuentaPorCobrar.CLIENTE.value,
        cliente_id=cliente.id,
        monto_original_usd=monto,
        saldo_pendiente_usd=monto,
        estado=EstadoCuentaPorCobrar.PENDIENTE.value,
    )
    bd.add(cxc)
    bd.flush()

    registrar_auditoria(
        bd,
        usuario_actual,
        "FINANZAS",
        "CREAR_CXC_MANUAL",
        f"CXC-{cxc.id}",
        {},
        {
            "cliente": cliente.nombre,
            "monto_usd": float(monto),
            "nro_nota_anterior": datos.nro_nota_anterior.strip(),
            "observaciones": datos.observaciones.strip(),
        },
    )
    bd.commit()
    return {
        "id": cxc.id,
        "cliente": cliente.nombre,
        "monto_original_usd": float(cxc.monto_original_usd),
        "saldo_pendiente_usd": float(cxc.saldo_pendiente_usd),
        "estado": cxc.estado,
        "mensaje": f"Cuenta por cobrar #{cxc.id} registrada para {cliente.nombre}.",
    }


@enrutador.patch("/finanzas/cuentas-por-cobrar/{cxc_id}")
def editar_cxc_direccion(
    cxc_id: int,
    datos: CxcEditarEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cxc = bd.query(CuentaPorCobrar).filter(CuentaPorCobrar.id == cxc_id).first()
    if cxc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cuenta por cobrar no encontrada.")

    anterior = {
        "monto_original_usd": float(cxc.monto_original_usd),
        "saldo_pendiente_usd": float(cxc.saldo_pendiente_usd),
        "estado": cxc.estado,
    }

    if datos.monto_original_usd is not None:
        cxc.monto_original_usd = _r2(datos.monto_original_usd)
    if datos.saldo_pendiente_usd is not None:
        cxc.saldo_pendiente_usd = _r2(datos.saldo_pendiente_usd)
    if datos.estado is not None:
        cxc.estado = datos.estado
        if datos.estado in (EstadoCuentaPorCobrar.PAGADA.value, EstadoCuentaPorCobrar.ANULADA.value):
            cxc.saldo_pendiente_usd = Decimal("0.00")
    elif cxc.saldo_pendiente_usd == Decimal("0.00") and cxc.estado == EstadoCuentaPorCobrar.PENDIENTE.value:
        cxc.estado = EstadoCuentaPorCobrar.PAGADA.value

    nuevo = {
        "monto_original_usd": float(cxc.monto_original_usd),
        "saldo_pendiente_usd": float(cxc.saldo_pendiente_usd),
        "estado": cxc.estado,
    }
    registrar_auditoria(bd, usuario_actual, "FINANZAS", "EDITAR_CXC", f"CXC-{cxc.id}", anterior, nuevo)
    bd.commit()
    return {"ok": True, "id": cxc.id, **nuevo, "mensaje": f"Cuenta por cobrar #{cxc.id} actualizada."}


@enrutador.get("/finanzas/cuentas-por-cobrar/excel")
def exportar_cxc_excel(
    estado: str | None = Query(default=None),
    tipo: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    q = bd.query(CuentaPorCobrar).options(
        joinedload(CuentaPorCobrar.cliente),
        joinedload(CuentaPorCobrar.venta).joinedload(Venta.sucursal),
    )
    if estado:
        q = q.filter(CuentaPorCobrar.estado == estado.upper())
    if tipo:
        q = q.filter(CuentaPorCobrar.tipo == tipo.upper())
    filas = q.order_by(CuentaPorCobrar.estado.asc(), CuentaPorCobrar.id.desc()).all()

    wb = Workbook()
    ws = wb.active
    ws.title = "Cuentas por Cobrar"
    _estilo_encabezado_xlsx(
        ws,
        [
            "ID",
            "Tipo",
            "Cliente",
            "Sucursal",
            "Nota / Ref",
            "Fecha Venta",
            "Monto Original USD",
            "Saldo Pendiente USD",
            "Estado",
        ],
    )
    for c in filas:
        nota = c.venta.numero_venta if c.venta else f"CXC-{c.id}"
        suc = c.venta.sucursal.nombre if (c.venta and c.venta.sucursal) else ""
        fecha_v = c.venta.fecha.isoformat() if (c.venta and c.venta.fecha) else ""
        ws.append(
            [
                c.id,
                c.tipo,
                c.cliente.nombre if c.cliente else "Sin cliente",
                suc,
                nota,
                fecha_v,
                float(c.monto_original_usd or 0),
                float(c.saldo_pendiente_usd or 0),
                c.estado,
            ]
        )
    _autoajustar_xlsx(ws)
    buf = BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Cuentas_por_Cobrar_Alfa.xlsx"'},
    )


# ==============================================================================
# 3. TESORERÍA: Ingreso/Egreso Directo, Anular Movimiento y Exportar Excel
# ==============================================================================

class MovimientoDirectoTesoreriaEntrada(BaseModel):
    tipo_movimiento: Literal["INGRESO", "EGRESO"]
    instrumento_id: int
    fecha: date | None = None
    monto_moneda_origen: Decimal = Field(gt=0)
    referencia: str = Field(default="", max_length=120)
    nota: str = Field(min_length=3, max_length=500)


@enrutador.post("/finanzas/tesoreria/movimiento-directo", status_code=status.HTTP_201_CREATED)
def registrar_movimiento_directo_tesoreria(
    datos: MovimientoDirectoTesoreriaEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    inst = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.id == datos.instrumento_id, InstrumentoFinanciero.activo.is_(True))
        .first()
    )
    if inst is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Instrumento no encontrado o inactivo.")

    fecha_op = datos.fecha or obtener_fecha_hoy()
    bcv, usdt = _obtener_tasa_bcv_fecha(bd, fecha_op)
    monto_orig = _r2(datos.monto_moneda_origen)
    monto_usd = (
        _r2(monto_orig / bcv) if inst.moneda == MonedaInstrumento.BS.value else monto_orig
    )

    pago = Pago(
        venta_id=None,
        instrumento_id=inst.id,
        fecha=fecha_op,
        tipo_movimiento=datos.tipo_movimiento,
        tipo_documento=TipoDocumentoPago.TESORERIA.value,
        monto_moneda_origen=monto_orig,
        moneda=inst.moneda,
        tasa_bcv_dia=bcv,
        tasa_usdt_dia=usdt,
        usd_nominal=monto_usd,
        usd_real=monto_usd,
        cubre_promo_usd=Decimal("0.00"),
        referencia=datos.referencia.strip(),
        estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
        verificado_por_id=usuario_actual.id,
        nota=datos.nota.strip(),
    )
    bd.add(pago)
    bd.flush()

    registrar_auditoria(
        bd,
        usuario_actual,
        "TESORERIA",
        f"MOVIMIENTO_DIRECTO_{datos.tipo_movimiento}",
        f"PAGO-{pago.id}",
        {},
        {
            "instrumento": inst.nombre,
            "monto": float(monto_orig),
            "moneda": inst.moneda,
            "referencia": pago.referencia,
            "nota": pago.nota,
        },
    )
    bd.commit()
    return {
        "id": pago.id,
        "tipo_movimiento": pago.tipo_movimiento,
        "instrumento": inst.nombre,
        "monto_moneda_origen": float(pago.monto_moneda_origen),
        "moneda": pago.moneda,
        "usd_real": float(pago.usd_real),
        "mensaje": f"{datos.tipo_movimiento.title()} registrado en {inst.nombre}.",
    }


@enrutador.delete("/finanzas/tesoreria/movimientos/{pago_id}")
def anular_movimiento_tesoreria(
    pago_id: int,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    pago = bd.query(Pago).filter(Pago.id == pago_id).first()
    if pago is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Movimiento no encontrado.")
    if pago.venta_id is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Este pago pertenece a una Venta. Corrígelo o anúlalo desde Historial de Ventas.",
        )
    if pago.anulado:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Este movimiento ya está anulado.")

    if pago.extracto_id:
        ext = bd.query(ExtractoBancario).filter(ExtractoBancario.id == pago.extracto_id).first()
        if ext:
            ext.conciliado = False
        pago.extracto_id = None
        pago.conciliado = False

    pago.anulado = True
    registrar_auditoria(
        bd,
        usuario_actual,
        "TESORERIA",
        "ANULAR_MOVIMIENTO",
        f"PAGO-{pago.id}",
        {"anulado": False, "monto": float(pago.monto_moneda_origen), "nota": pago.nota},
        {"anulado": True},
    )
    bd.commit()
    return {"ok": True, "pago_id": pago.id, "mensaje": f"Movimiento #{pago.id} anulado correctamente."}


@enrutador.get("/finanzas/tesoreria/excel")
def exportar_tesoreria_excel(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    instrumento_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    wb = Workbook()
    ws_saldos = wb.active
    ws_saldos.title = "Saldos Actuales"
    _estilo_encabezado_xlsx(
        ws_saldos,
        ["ID", "Instrumento", "Moneda", "Saldo Inicial", "Ingresos", "Egresos", "Saldo Actual"],
    )

    insts = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.activo.is_(True))
        .order_by(InstrumentoFinanciero.id.asc())
        .all()
    )
    todos_pagos = bd.query(Pago).filter(Pago.anulado.is_(False)).all()
    ing_map: dict[int, Decimal] = {}
    egr_map: dict[int, Decimal] = {}
    for p in todos_pagos:
        if p.tipo_movimiento == TipoMovimientoPago.INGRESO.value:
            ing_map[p.instrumento_id] = ing_map.get(p.instrumento_id, Decimal("0")) + p.monto_moneda_origen
        elif p.tipo_movimiento == TipoMovimientoPago.EGRESO.value:
            egr_map[p.instrumento_id] = egr_map.get(p.instrumento_id, Decimal("0")) + p.monto_moneda_origen

    for inst in insts:
        si = getattr(inst, "saldo_inicial", None) or Decimal("0")
        ing = ing_map.get(inst.id, Decimal("0"))
        egr = egr_map.get(inst.id, Decimal("0"))
        ws_saldos.append([inst.id, inst.nombre, inst.moneda, float(si), float(ing), float(egr), float(si + ing - egr)])
    _autoajustar_xlsx(ws_saldos)

    ws_mov = wb.create_sheet("Movimientos")
    _estilo_encabezado_xlsx(
        ws_mov,
        ["ID", "Fecha", "Instrumento", "Movimiento", "Tipo Doc", "Monto Origen", "Moneda", "USD Real", "Referencia", "Conciliado", "Nota"],
        color_hex="000814",
    )
    q_mov = bd.query(Pago).options(joinedload(Pago.instrumento)).filter(Pago.anulado.is_(False))
    if desde:
        q_mov = q_mov.filter(Pago.fecha >= desde)
    if hasta:
        q_mov = q_mov.filter(Pago.fecha <= hasta)
    if instrumento_id:
        q_mov = q_mov.filter(Pago.instrumento_id == instrumento_id)
    for m in q_mov.order_by(Pago.fecha.desc(), Pago.id.desc()).limit(1000).all():
        ws_mov.append(
            [
                m.id,
                m.fecha.isoformat(),
                m.instrumento.nombre if m.instrumento else "",
                m.tipo_movimiento,
                m.tipo_documento,
                float(m.monto_moneda_origen or 0),
                m.moneda,
                float(m.usd_real or 0),
                m.referencia or "",
                "SI" if m.conciliado else "NO",
                m.nota or "",
            ]
        )
    _autoajustar_xlsx(ws_mov)

    buf = BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Tesoreria_Alfa.xlsx"'},
    )


# ==============================================================================
# 4. GASTOS OPERATIVOS/FISCALES: Editar y Eliminar (DIRECCION)
# ==============================================================================

class GastoEditarEntrada(BaseModel):
    fecha: date | None = None
    categoria: str | None = Field(default=None, max_length=60)
    proveedor: str | None = Field(default=None, max_length=160)
    numero_factura: str | None = Field(default=None, max_length=80)
    referencia_pago: str | None = Field(default=None, max_length=120)
    descripcion: str | None = Field(default=None, max_length=500)
    monto_total_usd: Decimal | None = Field(default=None, gt=0)
    tasa_bcv: Decimal | None = Field(default=None, gt=0)
    estado: Literal["PENDIENTE", "PARCIAL", "PAGADA"] | None = None


def _editar_gasto_impl(
    gasto_id: int,
    datos: GastoEditarEntrada,
    usuario_actual: Usuario,
    bd: Session,
) -> dict[str, Any]:
    gasto = bd.query(FacturaGastoFiscal).filter(FacturaGastoFiscal.id == gasto_id).first()
    if gasto is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Gasto operativo no encontrado.")

    anterior = {
        "fecha_emision": gasto.fecha_emision.isoformat(),
        "categoria": gasto.categoria,
        "razon_social": gasto.razon_social,
        "numero_factura": gasto.numero_factura,
        "monto_total_usd": float(gasto.monto_total_usd or 0),
        "referencia_pago": gasto.referencia_pago,
        "estado": gasto.estado,
    }

    if datos.fecha is not None:
        gasto.fecha_emision = datos.fecha
    if datos.categoria is not None and datos.categoria.strip():
        gasto.categoria = datos.categoria.strip()
    if datos.proveedor is not None and datos.proveedor.strip():
        gasto.razon_social = datos.proveedor.strip()
    if datos.numero_factura is not None and datos.numero_factura.strip():
        gasto.numero_factura = datos.numero_factura.strip()
    if datos.referencia_pago is not None:
        gasto.referencia_pago = datos.referencia_pago.strip()
    if datos.descripcion is not None:
        gasto.observaciones = datos.descripcion.strip()
    if datos.tasa_bcv is not None:
        gasto.tasa_bcv_fecha = datos.tasa_bcv
    if datos.monto_total_usd is not None:
        nuevo_usd = _r2(datos.monto_total_usd)
        gasto.monto_total_usd = nuevo_usd
        tasa_eff = gasto.tasa_bcv_fecha if gasto.tasa_bcv_fecha and gasto.tasa_bcv_fecha > 0 else _obtener_tasa_bcv_fecha(bd, gasto.fecha_emision)[0]
        gasto.tasa_bcv_fecha = tasa_eff
        gasto.monto_total_bs = _r2(nuevo_usd * tasa_eff)
        if gasto.estado == "PAGADA":
            gasto.monto_pagado_usd = nuevo_usd
    if datos.estado is not None:
        gasto.estado = datos.estado
        if datos.estado == "PAGADA":
            gasto.monto_pagado_usd = gasto.monto_total_usd
        elif datos.estado == "PENDIENTE":
            gasto.monto_pagado_usd = Decimal("0.00")

    # Sincronizar Pago vinculado por origen_tipo="GASTO" y origen_id=gasto.id si existe
    pago_vinc = (
        bd.query(Pago)
        .filter(Pago.origen_tipo == "GASTO", Pago.origen_id == gasto.id, Pago.anulado.is_(False))
        .first()
    )
    if pago_vinc is not None:
        pago_vinc.fecha = gasto.fecha_emision
        pago_vinc.referencia = gasto.referencia_pago or pago_vinc.referencia
        pago_vinc.usd_nominal = gasto.monto_total_usd
        pago_vinc.usd_real = gasto.monto_total_usd
        if pago_vinc.moneda == MonedaInstrumento.BS.value:
            pago_vinc.monto_moneda_origen = gasto.monto_total_bs
        else:
            pago_vinc.monto_moneda_origen = gasto.monto_total_usd
        pago_vinc.nota = f"Gasto {gasto.numero_factura} · {gasto.categoria} · {gasto.razon_social}"

    nuevo = {
        "fecha_emision": gasto.fecha_emision.isoformat(),
        "categoria": gasto.categoria,
        "razon_social": gasto.razon_social,
        "numero_factura": gasto.numero_factura,
        "monto_total_usd": float(gasto.monto_total_usd or 0),
        "referencia_pago": gasto.referencia_pago,
        "estado": gasto.estado,
    }
    registrar_auditoria(bd, usuario_actual, "FINANZAS", "EDITAR_GASTO", f"GAS-{gasto.id}", anterior, nuevo)
    bd.commit()
    return {"ok": True, "id": gasto.id, "numero_factura": gasto.numero_factura, "mensaje": f"Gasto {gasto.numero_factura} actualizado."}


def _eliminar_gasto_impl(
    gasto_id: int,
    usuario_actual: Usuario,
    bd: Session,
) -> dict[str, Any]:
    gasto = bd.query(FacturaGastoFiscal).filter(FacturaGastoFiscal.id == gasto_id).first()
    if gasto is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Gasto operativo no encontrado.")

    num_fac = gasto.numero_factura
    detalle_ant = {
        "id": gasto.id,
        "numero_factura": num_fac,
        "categoria": gasto.categoria,
        "razon_social": gasto.razon_social,
        "monto_total_usd": float(gasto.monto_total_usd or 0),
    }

    pagos_vinc = (
        bd.query(Pago)
        .filter(Pago.origen_tipo == "GASTO", Pago.origen_id == gasto.id, Pago.anulado.is_(False))
        .all()
    )
    for pago in pagos_vinc:
        if pago.extracto_id:
            ext = bd.query(ExtractoBancario).filter(ExtractoBancario.id == pago.extracto_id).first()
            if ext:
                ext.conciliado = False
            pago.extracto_id = None
            pago.conciliado = False
        pago.anulado = True

    bd.delete(gasto)
    registrar_auditoria(bd, usuario_actual, "FINANZAS", "ELIMINAR_GASTO", f"GAS-{gasto_id}", detalle_ant, {"eliminado": True})
    bd.commit()
    return {"ok": True, "id": gasto_id, "numero_factura": num_fac, "mensaje": f"Gasto {num_fac} eliminado y saldo de Tesorería revertido."}


@enrutador.patch("/admin/gastos/{gasto_id}")
def editar_gasto_admin(
    gasto_id: int,
    datos: GastoEditarEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _editar_gasto_impl(gasto_id, datos, usuario_actual, bd)


@enrutador.patch("/finanzas/gastos/{gasto_id}")
def editar_gasto_finanzas(
    gasto_id: int,
    datos: GastoEditarEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _editar_gasto_impl(gasto_id, datos, usuario_actual, bd)


@enrutador.delete("/admin/gastos/{gasto_id}")
def eliminar_gasto_admin(
    gasto_id: int,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _eliminar_gasto_impl(gasto_id, usuario_actual, bd)


@enrutador.delete("/finanzas/gastos/{gasto_id}")
def eliminar_gasto_finanzas(
    gasto_id: int,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _eliminar_gasto_impl(gasto_id, usuario_actual, bd)


# ==============================================================================
# 5. CONCILIACIÓN BANCARIA: "+ Registrar y Conciliar" en 1 clic desde Extracto
# ==============================================================================

class RegistrarYConciliarEntrada(BaseModel):
    tipo_registro: Literal["COMISION_BANCARIA", "GASTO_OPERATIVO", "INGRESO_TESORERIA", "EGRESO_TESORERIA"]
    categoria: str = Field(default="Otros", max_length=60)
    proveedor: str = Field(default="", max_length=160)
    descripcion: str = Field(default="", max_length=500)
    sucursal_id: int | None = None


@enrutador.post("/finanzas/conciliacion/extractos/{extracto_id}/registrar-y-conciliar")
def registrar_y_conciliar_desde_extracto(
    extracto_id: int,
    datos: RegistrarYConciliarEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ext = (
        bd.query(ExtractoBancario)
        .options(joinedload(ExtractoBancario.instrumento))
        .filter(ExtractoBancario.id == extracto_id)
        .first()
    )
    if ext is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Línea de extracto no encontrada.")
    if ext.conciliado:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Esta línea del extracto ya está conciliada.")

    inst = ext.instrumento
    moneda = inst.moneda if inst else MonedaInstrumento.BS.value
    monto_abs = _r2(abs(ext.monto_con_signo))
    bcv, usdt = _obtener_tasa_bcv_fecha(bd, ext.fecha)
    monto_usd = _r2(monto_abs / bcv) if moneda == MonedaInstrumento.BS.value else monto_abs
    monto_bs = monto_abs if moneda == MonedaInstrumento.BS.value else _r2(monto_abs * bcv)
    es_ingreso = ext.monto_con_signo > 0
    desc = datos.descripcion.strip() or ext.descripcion or "Movimiento bancario conciliado"
    prov = datos.proveedor.strip() or (inst.nombre if inst else "Banco")

    if datos.tipo_registro in ("COMISION_BANCARIA", "GASTO_OPERATIVO"):
        if es_ingreso:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Una línea positiva (crédito) del banco debe registrarse como INGRESO_TESORERIA.",
            )
        cat = "Comisiones Bancarias" if datos.tipo_registro == "COMISION_BANCARIA" else (datos.categoria.strip() or "Otros")
        cod = f"CONC-{ext.id}"
        gasto = FacturaGastoFiscal(
            rif_proveedor="J-00000000-0",
            razon_social=prov,
            numero_factura=cod,
            numero_control="",
            fecha_emision=ext.fecha,
            categoria=cat,
            subcategoria_servicio="",
            referencia_pago=ext.referencia or cod,
            es_deducible=True,
            es_recurrente=False,
            base_imponible_bs=Decimal("0.00"),
            monto_exento_bs=monto_bs,
            alicuota_iva=Decimal("0.00"),
            monto_iva_bs=Decimal("0.00"),
            igtf_bs=Decimal("0.00"),
            monto_total_bs=monto_bs,
            tasa_bcv_fecha=bcv,
            monto_total_usd=monto_usd,
            monto_pagado_usd=monto_usd,
            estado="PAGADA",
            observaciones=desc,
            registrado_por_id=usuario_actual.id,
        )
        bd.add(gasto)
        bd.flush()

        pago = Pago(
            venta_id=None,
            instrumento_id=ext.instrumento_id,
            fecha=ext.fecha,
            tipo_movimiento=TipoMovimientoPago.EGRESO.value,
            tipo_documento=TipoDocumentoPago.GASTO.value,
            monto_moneda_origen=monto_abs,
            moneda=moneda,
            tasa_bcv_dia=bcv,
            tasa_usdt_dia=usdt,
            usd_nominal=monto_usd,
            usd_real=monto_usd,
            cubre_promo_usd=Decimal("0.00"),
            referencia=ext.referencia or "",
            estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
            verificado_por_id=usuario_actual.id,
            conciliado=True,
            extracto_id=ext.id,
            categoria=cat,
            origen_tipo="GASTO",
            origen_id=gasto.id,
            nota=f"{cod} · {cat} · {desc}",
        )
        bd.add(pago)
        bd.flush()
    else:
        mov_tipo = TipoMovimientoPago.INGRESO.value if es_ingreso else TipoMovimientoPago.EGRESO.value
        pago = Pago(
            venta_id=None,
            instrumento_id=ext.instrumento_id,
            fecha=ext.fecha,
            tipo_movimiento=mov_tipo,
            tipo_documento=TipoDocumentoPago.TESORERIA.value,
            monto_moneda_origen=monto_abs,
            moneda=moneda,
            tasa_bcv_dia=bcv,
            tasa_usdt_dia=usdt,
            usd_nominal=monto_usd,
            usd_real=monto_usd,
            cubre_promo_usd=Decimal("0.00"),
            referencia=ext.referencia or "",
            estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
            verificado_por_id=usuario_actual.id,
            conciliado=True,
            extracto_id=ext.id,
            nota=desc,
        )
        bd.add(pago)
        bd.flush()

    ext.conciliado = True
    registrar_auditoria(
        bd,
        usuario_actual,
        "CONCILIACION",
        "REGISTRAR_Y_CONCILIAR",
        f"EXT-{ext.id}",
        {"conciliado": False},
        {"conciliado": True, "pago_id": pago.id, "tipo_registro": datos.tipo_registro, "monto": float(monto_abs)},
    )
    bd.commit()
    return {
        "ok": True,
        "extracto_id": ext.id,
        "pago_id": pago.id,
        "mensaje": f"Movimiento registrado y conciliado automáticamente (Ref {ext.referencia or ext.id}).",
    }


# ==============================================================================
# 6. PRÉSTAMOS (PRIORIDAD 2): Editar, Eliminar y Exportar Excel
# ==============================================================================

class PrestamoEditarEntrada(BaseModel):
    acreedor: str | None = Field(default=None, min_length=2, max_length=160)
    concepto: str | None = Field(default=None, max_length=255)
    capital_original_usd: Decimal | None = Field(default=None, gt=0)
    tasa_interes_mensual_pct: Decimal | None = Field(default=None, ge=0, le=100)
    fecha_desembolso: date | None = None
    fecha_vencimiento: date | None = None
    estado: Literal["ACTIVO", "PAGADO", "ANULADO"] | None = None


def _exportar_prestamos_excel_impl(bd: Session) -> Response:
    prestamos = (
        bd.query(PrestamoFinanciamiento)
        .options(joinedload(PrestamoFinanciamiento.pagos))
        .order_by(PrestamoFinanciamiento.id.desc())
        .all()
    )

    wb = Workbook()
    ws = wb.active
    ws.title = "Préstamos"
    _estilo_encabezado_xlsx(
        ws,
        [
            "ID",
            "Código",
            "Acreedor",
            "Concepto",
            "Fecha Desembolso",
            "Fecha Vencimiento",
            "Capital Original (USD)",
            "Saldo Capital (USD)",
            "Tasa Mensual (%)",
            "Intereses Pagados (USD)",
            "Estado",
        ],
    )

    ws_pagos = wb.create_sheet("Pagos de Préstamos")
    _estilo_encabezado_xlsx(
        ws_pagos,
        [
            "Préstamo Código",
            "Acreedor",
            "Fecha Pago",
            "Capital (USD)",
            "Interés (USD)",
            "Total Pagado (USD)",
            "Referencia",
        ],
        color_hex="000814",
    )

    for p in prestamos:
        ws.append(
            [
                p.id,
                p.codigo,
                p.acreedor,
                p.concepto or "",
                p.fecha_desembolso.isoformat() if p.fecha_desembolso else "",
                p.fecha_vencimiento.isoformat() if p.fecha_vencimiento else "",
                float(p.capital_original_usd or 0),
                float(p.saldo_capital_usd or 0),
                float(p.tasa_interes_mensual_pct or 0),
                float(p.total_intereses_pagados_usd or 0),
                p.estado,
            ]
        )
        for pg in p.pagos or []:
            ws_pagos.append(
                [
                    p.codigo,
                    p.acreedor,
                    pg.fecha.isoformat() if pg.fecha else "",
                    float(pg.monto_capital_usd or 0),
                    float(pg.monto_interes_usd or 0),
                    float(pg.monto_total_usd or 0),
                    pg.referencia or "",
                ]
            )

    _autoajustar_xlsx(ws)
    _autoajustar_xlsx(ws_pagos)
    buf = BytesIO()
    wb.save(buf)
    hoy_str = obtener_fecha_hoy().isoformat()
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="Prestamos_Alfa_{hoy_str}.xlsx"'},
    )


def _editar_prestamo_impl(
    prestamo_id: int,
    datos: PrestamoEditarEntrada,
    usuario_actual: Usuario,
    bd: Session,
) -> dict[str, Any]:
    prestamo = (
        bd.query(PrestamoFinanciamiento)
        .options(joinedload(PrestamoFinanciamiento.pagos))
        .filter(PrestamoFinanciamiento.id == prestamo_id)
        .first()
    )
    if prestamo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Préstamo no encontrado.")

    tiene_pagos = bool(prestamo.pagos)
    antes = {
        "acreedor": prestamo.acreedor,
        "concepto": prestamo.concepto,
        "capital_original_usd": float(prestamo.capital_original_usd or 0),
        "saldo_capital_usd": float(prestamo.saldo_capital_usd or 0),
        "tasa_interes_mensual_pct": float(prestamo.tasa_interes_mensual_pct or 0),
        "estado": prestamo.estado,
    }

    if datos.acreedor is not None:
        prestamo.acreedor = datos.acreedor.strip()
    if datos.concepto is not None:
        prestamo.concepto = datos.concepto.strip()
    if datos.fecha_vencimiento is not None:
        prestamo.fecha_vencimiento = datos.fecha_vencimiento
    if datos.estado is not None:
        prestamo.estado = datos.estado

    cambia_condiciones = (
        datos.capital_original_usd is not None
        or datos.tasa_interes_mensual_pct is not None
        or datos.fecha_desembolso is not None
    )
    if cambia_condiciones:
        if tiene_pagos:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Este préstamo ya tiene pagos registrados. Solo puedes editar acreedor, concepto, vencimiento y estado.",
            )
        if datos.capital_original_usd is not None:
            cap = _r2(datos.capital_original_usd)
            prestamo.capital_original_usd = cap
            prestamo.saldo_capital_usd = cap
        if datos.tasa_interes_mensual_pct is not None:
            prestamo.tasa_interes_mensual_pct = _r2(datos.tasa_interes_mensual_pct)
        if datos.fecha_desembolso is not None:
            prestamo.fecha_desembolso = datos.fecha_desembolso

    registrar_auditoria(
        bd,
        usuario_actual,
        "PRESTAMOS",
        "EDITAR_PRESTAMO",
        prestamo.codigo,
        antes,
        {
            "acreedor": prestamo.acreedor,
            "concepto": prestamo.concepto,
            "capital_original_usd": float(prestamo.capital_original_usd or 0),
            "saldo_capital_usd": float(prestamo.saldo_capital_usd or 0),
            "tasa_interes_mensual_pct": float(prestamo.tasa_interes_mensual_pct or 0),
            "estado": prestamo.estado,
        },
    )
    bd.commit()
    bd.refresh(prestamo)
    return {
        "ok": True,
        "id": prestamo.id,
        "codigo": prestamo.codigo,
        "acreedor": prestamo.acreedor,
        "concepto": prestamo.concepto,
        "capital_original_usd": float(prestamo.capital_original_usd or 0),
        "saldo_capital_usd": float(prestamo.saldo_capital_usd or 0),
        "tasa_interes_mensual_pct": float(prestamo.tasa_interes_mensual_pct or 0),
        "estado": prestamo.estado,
        "mensaje": f"Préstamo {prestamo.codigo} actualizado.",
    }


def _eliminar_prestamo_impl(
    prestamo_id: int,
    usuario_actual: Usuario,
    bd: Session,
) -> dict[str, Any]:
    prestamo = (
        bd.query(PrestamoFinanciamiento)
        .options(joinedload(PrestamoFinanciamiento.pagos))
        .filter(PrestamoFinanciamiento.id == prestamo_id)
        .first()
    )
    if prestamo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Préstamo no encontrado.")
    if prestamo.pagos:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No se puede eliminar un préstamo que ya tiene pagos registrados. Márcalo como ANULADO o PAGADO.",
        )

    antes = {
        "id": prestamo.id,
        "codigo": prestamo.codigo,
        "acreedor": prestamo.acreedor,
        "capital_original_usd": float(prestamo.capital_original_usd or 0),
    }
    cod = prestamo.codigo
    bd.delete(prestamo)
    registrar_auditoria(bd, usuario_actual, "PRESTAMOS", "ELIMINAR_PRESTAMO", cod, antes, {"eliminado": True})
    bd.commit()
    return {"ok": True, "id": prestamo_id, "mensaje": f"Préstamo {cod} eliminado correctamente."}


@enrutador.get("/contabilidad/prestamos/excel")
def exportar_prestamos_contabilidad_excel(
    _usuario: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    return _exportar_prestamos_excel_impl(bd)


@enrutador.get("/finanzas/prestamos/excel")
def exportar_prestamos_finanzas_excel(
    _usuario: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    return _exportar_prestamos_excel_impl(bd)


@enrutador.patch("/contabilidad/prestamos/{prestamo_id}")
def editar_prestamo_contabilidad(
    prestamo_id: int,
    datos: PrestamoEditarEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _editar_prestamo_impl(prestamo_id, datos, usuario_actual, bd)


@enrutador.patch("/finanzas/prestamos/{prestamo_id}")
def editar_prestamo_finanzas(
    prestamo_id: int,
    datos: PrestamoEditarEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _editar_prestamo_impl(prestamo_id, datos, usuario_actual, bd)


@enrutador.delete("/contabilidad/prestamos/{prestamo_id}")
def eliminar_prestamo_contabilidad(
    prestamo_id: int,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _eliminar_prestamo_impl(prestamo_id, usuario_actual, bd)


@enrutador.delete("/finanzas/prestamos/{prestamo_id}")
def eliminar_prestamo_finanzas(
    prestamo_id: int,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _eliminar_prestamo_impl(prestamo_id, usuario_actual, bd)


# ==============================================================================
# 7. CIERRE DIARIO (PRIORIDAD 2): Exportar Historial a Excel
# ==============================================================================

def _exportar_cierres_excel_impl(sucursal_id: int | None, bd: Session) -> Response:
    q = (
        bd.query(CierreDiario)
        .options(joinedload(CierreDiario.sucursal), joinedload(CierreDiario.cerrado_por))
        .order_by(CierreDiario.fecha.desc(), CierreDiario.id.desc())
    )
    if sucursal_id is not None:
        q = q.filter(CierreDiario.sucursal_id == sucursal_id)
    cierres = q.limit(500).all()

    wb = Workbook()
    ws = wb.active
    ws.title = "Cierres Diarios"
    _estilo_encabezado_xlsx(
        ws,
        [
            "ID",
            "Fecha",
            "Sucursal",
            "Encargado de Tienda",
            "Cerrado Por",
            "Tasa BCV",
            "Total Ventas (USD)",
            "Efectivo USD",
            "Recibido en Administración",
            "Observaciones",
        ],
    )

    for c in cierres:
        try:
            resumen = json.loads(c.resumen_json or "{}")
        except Exception:
            resumen = {}
        rec = resumen.get("recepcion_administracion") or {}
        estado_rec = (
            f"Recibido ({rec.get('fecha_recepcion') or ''})"
            if rec.get("recibido")
            else "Pendiente"
        )
        total_ventas = float(((resumen.get("ventas_dia") or {}).get("total_promo_usd")) or 0)
        efectivo_usd = 0.0
        for it in resumen.get("recibido_por_instrumento") or []:
            nom = str(it.get("instrumento") or "").lower()
            mon = str(it.get("moneda") or "").upper()
            if mon == "USD" and "efectivo" in nom and "caja chica" not in nom:
                efectivo_usd += float(it.get("total_usd") or 0)
        ws.append(
            [
                c.id,
                c.fecha.isoformat(),
                c.sucursal.nombre if c.sucursal else "Consolidado",
                c.encargado_tienda_nombre or "",
                c.cerrado_por.nombre if c.cerrado_por else "",
                float(c.tasa_bcv or 0),
                total_ventas,
                round(efectivo_usd, 2),
                estado_rec,
                c.observaciones or "",
            ]
        )

    _autoajustar_xlsx(ws)
    buf = BytesIO()
    wb.save(buf)
    hoy_str = obtener_fecha_hoy().isoformat()
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="Cierres_Diarios_Alfa_{hoy_str}.xlsx"'},
    )


@enrutador.get("/cierre-diario/excel")
def exportar_cierre_diario_excel(
    sucursal_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(
        requerir_roles(
            RolUsuario.DIRECCION,
            RolUsuario.ADMINISTRACION,
            RolUsuario.DIRECTOR,
            RolUsuario.ENCARGADO_TIENDA,
        )
    ),
    bd: Session = Depends(obtener_bd),
) -> Response:
    return _exportar_cierres_excel_impl(sucursal_id, bd)


@enrutador.get("/finanzas/cierre-caja/excel")
def exportar_cierre_caja_excel_alias(
    sucursal_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(
        requerir_roles(
            RolUsuario.DIRECCION,
            RolUsuario.ADMINISTRACION,
            RolUsuario.DIRECTOR,
            RolUsuario.ENCARGADO_TIENDA,
        )
    ),
    bd: Session = Depends(obtener_bd),
) -> Response:
    return _exportar_cierres_excel_impl(sucursal_id, bd)


# ==============================================================================
# 8. INVENTARIO DE EQUIPOS (PRIORIDAD 2): Edición Rápida y Exportar Excel
# ==============================================================================

class EquipoEditarRapidoEntrada(BaseModel):
    serial: str | None = Field(default=None, min_length=2, max_length=100)
    modelo: str | None = Field(default=None, max_length=160)
    configuracion: str | None = Field(default=None, max_length=255)
    categoria: str | None = Field(default=None, max_length=100)
    ubicacion_id: int | None = None
    estado: str | None = None
    precio_promo_usd: Decimal | None = Field(default=None, ge=0)
    costo_compra_usd: Decimal | None = Field(default=None, ge=0)
    costo_flete_usd: Decimal | None = Field(default=None, ge=0)
    costo_taller_usd: Decimal | None = Field(default=None, ge=0)
    nota: str | None = Field(default=None, max_length=1000)


@enrutador.get("/inventario/equipos/excel")
def exportar_inventario_equipos_excel(
    busqueda: str | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    estado: str | None = Query(default=None),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    ver_costos = puede_ver_costos(usuario_actual.rol)
    q = bd.query(Equipo).options(joinedload(Equipo.ubicacion))
    if sucursal_id is not None:
        q = q.filter(Equipo.ubicacion_id == sucursal_id)
    if estado and estado.strip():
        q = q.filter(Equipo.estado == estado.strip().upper())
    if busqueda and busqueda.strip():
        texto = f"%{busqueda.strip()}%"
        q = q.filter(
            or_(
                Equipo.serial.ilike(texto),
                Equipo.modelo.ilike(texto),
                Equipo.configuracion.ilike(texto),
                Equipo.categoria.ilike(texto),
            )
        )
    equipos = q.order_by(Equipo.id.desc()).limit(2000).all()

    wb = Workbook()
    ws = wb.active
    ws.title = "Inventario Equipos"
    columnas = [
        "ID",
        "Serial",
        "Modelo",
        "Configuración",
        "Categoría",
        "Sucursal",
        "Estado",
        "Precio Promo (USD)",
    ]
    if ver_costos:
        columnas.extend(["Costo Compra (USD)", "Flete (USD)", "Taller (USD)", "Costo Final (USD)"])
    columnas.extend(["Grado Estético", "Nota"])
    _estilo_encabezado_xlsx(ws, columnas)

    for eq in equipos:
        fila: list[Any] = [
            eq.id,
            eq.serial,
            eq.modelo,
            eq.configuracion,
            eq.categoria,
            eq.ubicacion.nombre if eq.ubicacion else "",
            eq.estado,
            float(eq.precio_promo_usd or 0),
        ]
        if ver_costos:
            fila.extend(
                [
                    float(eq.costo_compra_usd or 0),
                    float(eq.costo_flete_usd or 0),
                    float(eq.costo_taller_usd or 0),
                    float(eq.costo_final_usd or 0),
                ]
            )
        fila.extend([eq.grado_estetico or "", eq.nota or ""])
        ws.append(fila)

    _autoajustar_xlsx(ws)
    buf = BytesIO()
    wb.save(buf)
    hoy_str = obtener_fecha_hoy().isoformat()
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="Inventario_Equipos_Alfa_{hoy_str}.xlsx"'},
    )


@enrutador.patch("/inventario/equipos/{equipo_id}")
def editar_equipo_rapido(
    equipo_id: int,
    datos: EquipoEditarRapidoEntrada,
    usuario_actual: Usuario = Depends(
        requerir_roles(RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION, RolUsuario.LOGISTICA)
    ),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    eq = (
        bd.query(Equipo)
        .options(joinedload(Equipo.ubicacion))
        .filter(Equipo.id == equipo_id)
        .first()
    )
    if eq is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipo no encontrado.")

    antes = {
        "serial": eq.serial,
        "modelo": eq.modelo,
        "configuracion": eq.configuracion,
        "categoria": eq.categoria,
        "ubicacion_id": eq.ubicacion_id,
        "estado": eq.estado,
        "precio_promo_usd": float(eq.precio_promo_usd or 0),
        "nota": eq.nota,
    }

    if datos.serial is not None:
        serial_norm = datos.serial.strip().upper()
        if serial_norm != eq.serial:
            dup = bd.query(Equipo).filter(Equipo.serial == serial_norm, Equipo.id != eq.id).first()
            if dup is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"El serial '{serial_norm}' ya pertenece a otro equipo.",
                )
            eq.serial = serial_norm
    if datos.modelo is not None:
        eq.modelo = datos.modelo.strip()
    if datos.configuracion is not None:
        eq.configuracion = datos.configuracion.strip()
    if datos.categoria is not None:
        eq.categoria = datos.categoria.strip() or "Laptop"
    if datos.ubicacion_id is not None:
        suc = bd.query(Sucursal).filter(Sucursal.id == datos.ubicacion_id).first()
        if suc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sucursal no encontrada.")
        eq.ubicacion_id = suc.id
    if datos.estado is not None:
        est_norm = datos.estado.strip().upper()
        validos = {e.value for e in EstadoEquipo}
        if est_norm not in validos:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Estado de equipo inválido.")
        eq.estado = est_norm
    if datos.precio_promo_usd is not None:
        eq.precio_promo_usd = _r2(datos.precio_promo_usd)
    if datos.nota is not None:
        eq.nota = datos.nota.strip()

    ver_costos = puede_ver_costos(usuario_actual.rol)
    if ver_costos:
        recalc_costo = False
        if datos.costo_compra_usd is not None:
            eq.costo_compra_usd = _r2(datos.costo_compra_usd)
            recalc_costo = True
        if datos.costo_flete_usd is not None:
            eq.costo_flete_usd = _r2(datos.costo_flete_usd)
            recalc_costo = True
        if datos.costo_taller_usd is not None:
            eq.costo_taller_usd = _r2(datos.costo_taller_usd)
            recalc_costo = True
        if recalc_costo:
            eq.costo_final_usd = _r2(
                (eq.costo_compra_usd or Decimal("0"))
                + (eq.costo_flete_usd or Decimal("0"))
                + (eq.costo_taller_usd or Decimal("0"))
                + (eq.costo_componentes_usd or Decimal("0"))
                + (eq.comision_preparacion_usd or Decimal("0"))
            )

    registrar_auditoria(
        bd,
        usuario_actual,
        "INVENTARIO",
        "EDITAR_EQUIPO",
        eq.serial,
        antes,
        {
            "serial": eq.serial,
            "modelo": eq.modelo,
            "configuracion": eq.configuracion,
            "categoria": eq.categoria,
            "ubicacion_id": eq.ubicacion_id,
            "estado": eq.estado,
            "precio_promo_usd": float(eq.precio_promo_usd or 0),
            "nota": eq.nota,
        },
    )
    bd.commit()
    bd.refresh(eq)

    resp: dict[str, Any] = {
        "ok": True,
        "id": eq.id,
        "serial": eq.serial,
        "modelo": eq.modelo,
        "configuracion": eq.configuracion,
        "categoria": eq.categoria,
        "ubicacion_id": eq.ubicacion_id,
        "estado": eq.estado,
        "precio_promo_usd": float(eq.precio_promo_usd or 0),
        "nota": eq.nota,
    }
    if ver_costos:
        resp["costo_compra_usd"] = float(eq.costo_compra_usd or 0)
        resp["costo_flete_usd"] = float(eq.costo_flete_usd or 0)
        resp["costo_taller_usd"] = float(eq.costo_taller_usd or 0)
        resp["costo_final_usd"] = float(eq.costo_final_usd or 0)
    return resp


# ==============================================================================
# 9. CATÁLOGO (PRIORIDAD 2): Editar Artículo y Exportar Excel
# ==============================================================================

class ArticuloCatalogoEditarEntrada(BaseModel):
    sku: str | None = Field(default=None, min_length=2, max_length=80)
    descripcion: str | None = Field(default=None, min_length=2, max_length=255)
    tipo: TipoArticulo | None = None
    categoria: str | None = Field(default=None, max_length=100)
    activo: bool | None = None


@enrutador.get("/catalogo/excel")
def exportar_catalogo_excel(
    busqueda: str | None = Query(default=None),
    tipo: TipoArticulo | None = Query(default=None),
    categoria: str | None = Query(default=None),
    incluir_inactivos: bool = Query(default=False),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    hoy = obtener_fecha_hoy()
    recargo_pct, tasa_bcv_hoy = obtener_contexto_tasa(bd, hoy)
    incluir_costo = puede_ver_costos(usuario_actual.rol)

    q = bd.query(CatalogoArticulo).options(joinedload(CatalogoArticulo.precios))
    if not incluir_inactivos:
        q = q.filter(CatalogoArticulo.activo.is_(True))
    if tipo is not None:
        q = q.filter(CatalogoArticulo.tipo == tipo.value)
    if categoria and categoria.strip():
        q = q.filter(CatalogoArticulo.categoria.ilike(f"%{categoria.strip()}%"))
    if busqueda and busqueda.strip():
        txt = f"%{busqueda.strip()}%"
        q = q.filter(or_(CatalogoArticulo.sku.ilike(txt), CatalogoArticulo.descripcion.ilike(txt)))
    articulos = q.order_by(CatalogoArticulo.sku.asc()).all()

    wb = Workbook()
    ws = wb.active
    ws.title = "Catálogo"
    cols = [
        "SKU",
        "Descripción",
        "Tipo",
        "Categoría",
        "Precio Promo (USD)",
        "Precio Regular (USD)",
        "Precio Regular (Bs)",
    ]
    if incluir_costo:
        cols.append("Costo Referencia (USD)")
    cols.append("Estado")
    _estilo_encabezado_xlsx(ws, cols)

    for art in articulos:
        item = construir_articulo_salida(
            articulo=art,
            precio=obtener_precio_vigente(art, hoy),
            recargo_pct=recargo_pct,
            tasa_bcv_hoy=tasa_bcv_hoy,
            incluir_costo=incluir_costo,
        )
        fila: list[Any] = [
            item["sku"],
            item["descripcion"],
            item["tipo"].value if hasattr(item["tipo"], "value") else str(item["tipo"]),
            item["categoria"],
            float(item["precio_promo_usd"] or 0),
            float(item["precio_regular_usd"] or 0),
            float(item["precio_regular_bs"]) if item["precio_regular_bs"] is not None else "",
        ]
        if incluir_costo:
            fila.append(
                float(item["costo_referencia_usd"])
                if item.get("costo_referencia_usd") is not None
                else ""
            )
        fila.append("Activo" if item["activo"] else "Inactivo")
        ws.append(fila)

    _autoajustar_xlsx(ws)
    buf = BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="Catalogo_Alfa_{hoy.isoformat()}.xlsx"'},
    )


@enrutador.patch("/catalogo/{articulo_id}")
def editar_articulo_catalogo(
    articulo_id: int,
    datos: ArticuloCatalogoEditarEntrada,
    usuario_actual: Usuario = Depends(
        requerir_roles(RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION, RolUsuario.LOGISTICA)
    ),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    art = (
        bd.query(CatalogoArticulo)
        .options(joinedload(CatalogoArticulo.precios))
        .filter(CatalogoArticulo.id == articulo_id)
        .first()
    )
    if art is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Artículo no encontrado en el catálogo.",
        )

    antes = {
        "sku": art.sku,
        "descripcion": art.descripcion,
        "tipo": art.tipo,
        "categoria": art.categoria,
        "activo": art.activo,
    }

    if datos.sku is not None:
        sku_norm = datos.sku.strip().upper().replace(" ", "-")
        if sku_norm != art.sku:
            dup = (
                bd.query(CatalogoArticulo)
                .filter(CatalogoArticulo.sku == sku_norm, CatalogoArticulo.id != art.id)
                .first()
            )
            if dup is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"El SKU '{sku_norm}' ya existe en otro artículo del catálogo.",
                )
            art.sku = sku_norm
    if datos.descripcion is not None:
        art.descripcion = datos.descripcion.strip()
    if datos.tipo is not None:
        art.tipo = datos.tipo.value
    if datos.categoria is not None:
        art.categoria = datos.categoria.strip() or "General"
    if datos.activo is not None:
        art.activo = datos.activo

    registrar_auditoria(
        bd,
        usuario_actual,
        "CATALOGO",
        "EDITAR_ARTICULO",
        art.sku,
        antes,
        {
            "sku": art.sku,
            "descripcion": art.descripcion,
            "tipo": art.tipo,
            "categoria": art.categoria,
            "activo": art.activo,
        },
    )
    bd.commit()
    bd.refresh(art)

    hoy = obtener_fecha_hoy()
    recargo_pct, tasa_bcv_hoy = obtener_contexto_tasa(bd, hoy)
    return construir_articulo_salida(
        articulo=art,
        precio=obtener_precio_vigente(art, hoy),
        recargo_pct=recargo_pct,
        tasa_bcv_hoy=tasa_bcv_hoy,
        incluir_costo=puede_ver_costos(usuario_actual.rol),
    )


# ==============================================================================
# 10. LIBRO DETALLADO DE BANCOS Y CAJAS (ENTRADAS Y SALIDAS CON BUSCADOR)
# ==============================================================================


@enrutador.get("/finanzas/tesoreria/libro-movimientos")
def libro_movimientos_bancos_y_cajas(
    instrumento_id: int | None = Query(default=None),
    tipo_movimiento: str | None = Query(default=None),
    tipo_documento: str | None = Query(default=None),
    fecha_desde: date | None = Query(default=None),
    fecha_hasta: date | None = Query(default=None),
    busqueda: str | None = Query(default=None),
    limite: int = Query(default=500, ge=1, le=2000),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Devuelve TODOS los movimientos (entradas y salidas) de bancos y cajas con todos sus detalles
    (cliente/proveedor, nro. venta, referencia, tasas, montos origen/USD, conciliación, nota)
    más los saldos actuales de cada banco/caja y los totales del filtro activo.
    """
    from app.servicios.instrumentos import es_instrumento_liquido

    hoy = obtener_fecha_hoy()
    bcv_hoy, usdt_hoy = _obtener_tasa_bcv_fecha(bd, hoy)
    tasa_conv = usdt_hoy if usdt_hoy > 0 else bcv_hoy

    instrumentos = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.activo.is_(True))
        .order_by(InstrumentoFinanciero.nombre.asc())
        .all()
    )
    insts_liquidos = [i for i in instrumentos if es_instrumento_liquido(i)]

    # Mapa de facturas/gastos por ID para enriquecer proveedor / categoría cuando origen_tipo == FACTURA_GASTO
    gastos_por_id: dict[int, FacturaGastoFiscal] = {
        g.id: g for g in bd.query(FacturaGastoFiscal).all()
    }

    pagos_todos = (
        bd.query(Pago)
        .options(
            joinedload(Pago.instrumento),
            joinedload(Pago.venta).joinedload(Venta.cliente),
            joinedload(Pago.venta).joinedload(Venta.asesor),
            joinedload(Pago.venta).joinedload(Venta.sucursal),
            joinedload(Pago.verificado_por),
        )
        .filter(
            Pago.anulado.is_(False),
            Pago.estado_verificacion != "ANULADO",
        )
        .order_by(Pago.fecha.desc(), Pago.id.desc())
        .all()
    )

    # 1) Saldos reales por instrumento (calculados sobre TODOS los pagos no anulados + saldo_inicial)
    saldos_orig_map: dict[int, Decimal] = {
        i.id: Decimal(str(getattr(i, "saldo_inicial", 0) or 0)) for i in insts_liquidos
    }
    conteo_inst_map: dict[int, int] = {i.id: 0 for i in insts_liquidos}
    for p in pagos_todos:
        if p.instrumento_id not in saldos_orig_map:
            continue
        signo = (
            Decimal("1")
            if p.tipo_movimiento == TipoMovimientoPago.INGRESO.value
            else Decimal("-1")
        )
        saldos_orig_map[p.instrumento_id] += signo * Decimal(str(p.monto_moneda_origen or 0))
        conteo_inst_map[p.instrumento_id] += 1

    saldos_cuentas: list[dict[str, Any]] = []
    for inst in insts_liquidos:
        s_orig = _r2(saldos_orig_map.get(inst.id, Decimal("0.00")))
        s_usd = (
            _r2(s_orig / tasa_conv)
            if inst.moneda == MonedaInstrumento.BS.value and tasa_conv > 0
            else s_orig
        )
        saldos_cuentas.append(
            {
                "id": inst.id,
                "nombre": inst.nombre,
                "moneda": inst.moneda,
                "tipo_instrumento": inst.tipo_instrumento or "",
                "sucursal_id": inst.sucursal_id,
                "saldo_moneda_origen": float(s_orig),
                "saldo_usd": float(s_usd),
                "cantidad_movimientos": conteo_inst_map.get(inst.id, 0),
            }
        )

    # 2) Enriquecer y filtrar movimientos
    tipo_mov_norm = (tipo_movimiento or "").strip().upper()
    tipo_doc_norm = (tipo_documento or "").strip().upper()
    q_norm = (busqueda or "").strip().lower()
    q_num = q_norm.replace("$", "").replace("bs", "").replace(" ", "").replace(",", ".")

    inst_liquidos_ids = {i.id for i in insts_liquidos}
    movimientos_out: list[dict[str, Any]] = []
    cant_ent = 0
    cant_sal = 0
    total_ent_usd = Decimal("0.00")
    total_sal_usd = Decimal("0.00")
    total_ent_bs = Decimal("0.00")
    total_sal_bs = Decimal("0.00")

    for p in pagos_todos:
        if p.instrumento_id not in inst_liquidos_ids:
            continue
        if instrumento_id is not None and p.instrumento_id != instrumento_id:
            continue
        if tipo_mov_norm and (p.tipo_movimiento or "").upper() != tipo_mov_norm:
            continue
        if tipo_doc_norm and (p.tipo_documento or "").upper() != tipo_doc_norm:
            continue
        if fecha_desde is not None and p.fecha < fecha_desde:
            continue
        if fecha_hasta is not None and p.fecha > fecha_hasta:
            continue

        inst_nom = p.instrumento.nombre if p.instrumento else f"Cuenta #{p.instrumento_id}"
        venta_num = p.venta.numero_venta if p.venta else None
        cliente_nom = p.venta.cliente.nombre if (p.venta and p.venta.cliente) else ""
        asesor_nom = p.venta.asesor.nombre if (p.venta and p.venta.asesor) else ""
        suc_nom = p.venta.sucursal.nombre if (p.venta and p.venta.sucursal) else ""
        gasto = (
            gastos_por_id.get(p.origen_id)
            if p.origen_tipo == "FACTURA_GASTO" and p.origen_id is not None
            else None
        )
        tercero_nom = cliente_nom or (gasto.razon_social if gasto and gasto.razon_social else "")
        categoria_gasto = (gasto.categoria if gasto and gasto.categoria else (p.categoria or ""))
        verif_nom = p.verificado_por.nombre if p.verificado_por else ""

        monto_orig = _r2(p.monto_moneda_origen)
        usd_nom = _r2(p.usd_nominal)
        usd_real = _r2(p.usd_real if p.usd_real and p.usd_real > 0 else p.usd_nominal)
        es_ingreso = p.tipo_movimiento == TipoMovimientoPago.INGRESO.value
        signo = Decimal("1") if es_ingreso else Decimal("-1")

        fecha_iso = p.fecha.isoformat()
        fecha_latam = p.fecha.strftime("%d/%m/%Y")

        if q_norm:
            haystack = " ".join(
                [
                    str(p.id),
                    fecha_iso,
                    fecha_latam,
                    inst_nom,
                    p.moneda or "",
                    p.tipo_movimiento or "",
                    "entrada ingreso" if es_ingreso else "salida egreso",
                    p.tipo_documento or "",
                    venta_num or "",
                    tercero_nom,
                    asesor_nom,
                    suc_nom,
                    categoria_gasto,
                    verif_nom,
                    p.referencia or "",
                    p.nota or "",
                    f"{float(monto_orig):.2f}",
                    f"{float(usd_real):.2f}",
                    f"{float(monto_orig):.2f}".replace(".", ","),
                    f"{float(usd_real):.2f}".replace(".", ","),
                ]
            ).lower()
            if q_norm not in haystack and (not q_num or q_num not in haystack):
                continue

        if es_ingreso:
            cant_ent += 1
            total_ent_usd += usd_real
            if p.moneda == MonedaInstrumento.BS.value:
                total_ent_bs += monto_orig
        else:
            cant_sal += 1
            total_sal_usd += usd_real
            if p.moneda == MonedaInstrumento.BS.value:
                total_sal_bs += monto_orig

        if len(movimientos_out) < limite:
            movimientos_out.append(
                {
                    "id": p.id,
                    "fecha": fecha_iso,
                    "tipo_movimiento": p.tipo_movimiento,
                    "tipo_documento": p.tipo_documento,
                    "instrumento_id": p.instrumento_id,
                    "instrumento": inst_nom,
                    "moneda": p.moneda,
                    "monto_moneda_origen": float(monto_orig),
                    "monto_firmado": float(_r2(signo * monto_orig)),
                    "usd_nominal": float(usd_nom),
                    "usd_real": float(usd_real),
                    "usd_firmado": float(_r2(signo * usd_real)),
                    "tasa_bcv_dia": float(_r2(p.tasa_bcv_dia)),
                    "tasa_usdt_dia": float(_r2(p.tasa_usdt_dia)),
                    "referencia": p.referencia or "",
                    "nota": p.nota or "",
                    "tercero_nombre": tercero_nom,
                    "venta_id": p.venta_id,
                    "numero_venta": venta_num,
                    "asesor": asesor_nom,
                    "sucursal": suc_nom,
                    "categoria_gasto": categoria_gasto,
                    "estado_verificacion": p.estado_verificacion,
                    "conciliado": bool(p.conciliado),
                    "verificado_por": verif_nom,
                }
            )

    return {
        "saldos_cuentas": saldos_cuentas,
        "movimientos": movimientos_out,
        "resumen": {
            "total_registros": cant_ent + cant_sal,
            "mostrados": len(movimientos_out),
            "cantidad_entradas": cant_ent,
            "cantidad_salidas": cant_sal,
            "total_entradas_usd": float(_r2(total_ent_usd)),
            "total_salidas_usd": float(_r2(total_sal_usd)),
            "neto_usd": float(_r2(total_ent_usd - total_sal_usd)),
            "total_entradas_bs": float(_r2(total_ent_bs)),
            "total_salidas_bs": float(_r2(total_sal_bs)),
            "neto_bs": float(_r2(total_ent_bs - total_sal_bs)),
        },
    }
