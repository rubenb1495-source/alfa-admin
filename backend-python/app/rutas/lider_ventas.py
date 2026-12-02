"""
Panel Integral del Líder de Ventas (LIDER_VENTAS / DIRECCION / ADMINISTRACION):
- Historial de comisiones por asesor con filtro por origen_venta (LEAD, PASILLO, etc.).
- Cierre Diario Comercial de todos los asesores (JSON, PDF, Excel y texto WhatsApp).
- Ranking de equipos y productos más vendidos con alerta de stock actual + Excel.
- Registro de Demanda Insatisfecha (demanda_sin_stock) y Reporte de Compras Futuras (JSON, PDF, Excel).
- RBAC estricto: jamás expone costos de compra, márgenes internos ni tesorería bancaria.
"""
from __future__ import annotations

import io
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import BaseModel, Field
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.configuracion import configuracion
from app.core.brand import dibujar_encabezado_y_marca_agua_alfa
from app.modelos import CatalogoArticulo, EstadoSucursal, RolUsuario, Sucursal, Usuario
from app.modelos_finanzas import (
    DemandaSinStock,
    EstadoVenta,
    Pago,
    Venta,
    VentaDetalle,
)
from app.modelos_logistica import Equipo, EstadoEquipo, MovimientoInventario
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import requerir_roles

enrutador = APIRouter(prefix="/api/ventas", tags=["Panel Integral del Líder de Ventas"])

ROLES_LIDER_COMERCIAL: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.LIDER_VENTAS.value,
    RolUsuario.DIRECTOR.value,
)

ROLES_REGISTRO_DEMANDA: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.LIDER_VENTAS.value,
    RolUsuario.ASESORA.value,
    RolUsuario.ENCARGADO_TIENDA.value,
    RolUsuario.LIDER.value,
)

ORIGENES_VENTA_VALIDOS = [
    "LEAD",
    "PASILLO",
    "REFERIDO",
    "INSTAGRAM",
    "WHATSAPP",
    "RECOMPRA",
    "OTRO",
]

CATEGORIAS_DEMANDA = [
    "LAPTOP",
    "IPAD_TABLET",
    "COMPONENTE",
    "ACCESORIO",
    "OTRO",
]

MEDIOS_CONTACTO_DEMANDA = [
    "WHATSAPP",
    "INSTAGRAM",
    "PASILLO_TIENDA",
    "TIKTOK",
    "FACEBOOK",
    "LLAMADA",
    "REFERIDO",
    "OTRO",
]


def _q2(v: Decimal | float | int | str) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _r2(v: Decimal | float | int | str) -> float:
    return float(_q2(v))


def _ahora_caracas() -> datetime:
    return datetime.now(ZoneInfo(configuracion.ZONA_HORARIA))


def _normalizar_origen(origen: str | None) -> str:
    raw = (origen or "PASILLO").strip().upper()
    if raw in ORIGENES_VENTA_VALIDOS:
        return raw
    if "LEAD" in raw:
        return "LEAD"
    if "PASILLO" in raw or "TIENDA" in raw:
        return "PASILLO"
    if "IG" in raw or "INSTA" in raw:
        return "INSTAGRAM"
    if "WA" in raw or "WHATS" in raw:
        return "WHATSAPP"
    if "REF" in raw:
        return "REFERIDO"
    if "RECOMP" in raw:
        return "RECOMPRA"
    return "OTRO"


def _porcentaje_comision_venta(asesor: Usuario | None, origen: str) -> Decimal:
    if asesor is None:
        return Decimal("0.00")
    rol = (asesor.rol or "").upper()
    if rol in (RolUsuario.DIRECCION.value, RolUsuario.ADMINISTRACION.value, RolUsuario.DIRECTOR.value):
        return Decimal("0.00")
    if origen == "LEAD":
        return Decimal("8.00")
    if rol in (RolUsuario.ENCARGADO_TIENDA.value, RolUsuario.LIDER.value):
        return Decimal("5.00")
    if rol in (RolUsuario.ASESORA.value, RolUsuario.LIDER_VENTAS.value):
        return Decimal("1.00")
    pct_custom = Decimal(str(getattr(asesor, "porcentaje_comision", 0) or 0))
    return pct_custom if pct_custom > Decimal("0") else Decimal("1.00")


def _resolver_sucursal_id(bd: Session, sucursal_id: int | None, sucursal: str | None) -> int | None:
    if sucursal_id:
        return sucursal_id
    if sucursal and sucursal.strip():
        s = (
            bd.query(Sucursal)
            .filter(func.lower(Sucursal.nombre) == sucursal.strip().lower())
            .first()
        )
        return s.id if s else -1
    return None


def _descripcion_item_venta(det: VentaDetalle) -> tuple[str, str, str]:
    """Retorna (producto_etiqueta, serial, tipo_item)."""
    if det.equipo is not None:
        eq = det.equipo
        partes = [eq.modelo or ""]
        if eq.configuracion:
            partes.append(eq.configuracion[:60])
        elif eq.ram_detectada or eq.disco_detectado:
            partes.append(f"{eq.ram_detectada or ''} {eq.disco_detectado or ''}".strip())
        nombre = " ".join(p.strip() for p in partes if p and p.strip()) or f"Equipo #{eq.id}"
        return nombre, eq.serial or "", "EQUIPO"
    if det.articulo is not None:
        art = det.articulo
        nombre = f"{art.nombre} ({art.sku})" if art.sku else art.nombre
        return nombre, art.sku or "", (art.tipo or "ACCESORIO")
    return (det.descripcion_servicio or "Servicio / Producto").strip(), "", "SERVICIO"


# =============================================================================
# 1. HISTORIAL DE COMISIONES POR ASESOR CON FILTRO POR ORIGEN DE VENTA
# =============================================================================


@enrutador.get("/lider/comisiones")
def listar_comisiones_lider(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    asesor_id: int | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    equipo_venta_id: int | None = Query(default=None),
    origen_venta: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER_COMERCIAL)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    f_desde = desde or hoy.replace(day=1)
    f_hasta = hasta or hoy
    suc_id = _resolver_sucursal_id(bd, sucursal_id, sucursal)

    consulta = (
        bd.query(Venta)
        .options(
            joinedload(Venta.asesor).joinedload(Usuario.sucursal),
            joinedload(Venta.sucursal),
            joinedload(Venta.cliente),
            joinedload(Venta.detalles).joinedload(VentaDetalle.equipo),
            joinedload(Venta.detalles).joinedload(VentaDetalle.articulo),
        )
        .filter(
            Venta.estado != EstadoVenta.ANULADA.value,
            Venta.fecha >= f_desde,
            Venta.fecha <= f_hasta,
        )
    )
    if asesor_id:
        consulta = consulta.filter(Venta.asesor_id == asesor_id)
    if suc_id is not None:
        consulta = consulta.filter(Venta.sucursal_id == suc_id)
    if equipo_venta_id:
        consulta = consulta.join(Usuario, Usuario.id == Venta.asesor_id).filter(
            Usuario.equipo_venta_id == equipo_venta_id
        )

    ventas = consulta.order_by(Venta.fecha.desc(), Venta.id.desc()).all()

    origen_filtro = _normalizar_origen(origen_venta) if (origen_venta and origen_venta.strip()) else None

    por_asesor: dict[int, dict[str, Any]] = {}
    detalle: list[dict[str, Any]] = []
    tot_monto = Decimal("0")
    tot_com = Decimal("0")
    tot_liq = Decimal("0")
    tot_pend = Decimal("0")
    desglose_origen: dict[str, dict[str, Any]] = defaultdict(lambda: {"cantidad": 0, "monto_usd": Decimal("0")})

    for v in ventas:
        orig = _normalizar_origen(v.origen_venta)
        if origen_filtro and orig != origen_filtro:
            continue

        monto = _q2(v.total_promo_usd or 0)
        pct = _porcentaje_comision_venta(v.asesor, orig)
        comision = _q2(monto * pct / Decimal("100"))
        est_com = (v.estado_comision or "PENDIENTE").upper()
        es_liq = est_com in ("LIQUIDADA", "PAGADA")

        tot_monto += monto
        tot_com += comision
        if es_liq:
            tot_liq += comision
        else:
            tot_pend += comision

        desglose_origen[orig]["cantidad"] += 1
        desglose_origen[orig]["monto_usd"] += monto

        aid = v.asesor_id or 0
        if aid not in por_asesor:
            por_asesor[aid] = {
                "asesor_id": aid,
                "nombre": v.asesor.nombre if v.asesor else "Sin asesor",
                "rol": v.asesor.rol if v.asesor else "—",
                "sucursal": v.sucursal.nombre if v.sucursal else "General",
                "cantidad_ventas": 0,
                "monto_total_usd": Decimal("0"),
                "ventas_lead": 0,
                "monto_lead_usd": Decimal("0"),
                "ventas_pasillo": 0,
                "monto_pasillo_usd": Decimal("0"),
                "ventas_otros": 0,
                "monto_otros_usd": Decimal("0"),
                "comision_acumulada_usd": Decimal("0"),
                "comision_liquidada_usd": Decimal("0"),
                "comision_pendiente_usd": Decimal("0"),
            }
        pa = por_asesor[aid]
        pa["cantidad_ventas"] += 1
        pa["monto_total_usd"] += monto
        pa["comision_acumulada_usd"] += comision
        if es_liq:
            pa["comision_liquidada_usd"] += comision
        else:
            pa["comision_pendiente_usd"] += comision

        if orig == "LEAD":
            pa["ventas_lead"] += 1
            pa["monto_lead_usd"] += monto
        elif orig == "PASILLO":
            pa["ventas_pasillo"] += 1
            pa["monto_pasillo_usd"] += monto
        else:
            pa["ventas_otros"] += 1
            pa["monto_otros_usd"] += monto

        equipos_txt = ", ".join(_descripcion_item_venta(d)[0] for d in v.detalles[:3]) or "Venta general"
        detalle.append(
            {
                "venta_id": v.id,
                "numero_venta": v.numero_venta,
                "fecha": v.fecha.isoformat(),
                "asesor_id": aid,
                "asesor": pa["nombre"],
                "cliente": v.cliente.nombre if v.cliente else "Cliente general",
                "sucursal": v.sucursal.nombre if v.sucursal else "General",
                "equipos": equipos_txt,
                "origen_venta": orig,
                "monto_usd": _r2(monto),
                "porcentaje_aplicado": float(pct),
                "comision_usd": _r2(comision),
                "estado_comision": est_com,
            }
        )

    resumen_asesores = [
        {
            **r,
            "monto_total_usd": _r2(r["monto_total_usd"]),
            "monto_lead_usd": _r2(r["monto_lead_usd"]),
            "monto_pasillo_usd": _r2(r["monto_pasillo_usd"]),
            "monto_otros_usd": _r2(r["monto_otros_usd"]),
            "comision_acumulada_usd": _r2(r["comision_acumulada_usd"]),
            "comision_liquidada_usd": _r2(r["comision_liquidada_usd"]),
            "comision_pendiente_usd": _r2(r["comision_pendiente_usd"]),
        }
        for r in sorted(por_asesor.values(), key=lambda x: x["monto_total_usd"], reverse=True)
    ]

    sucursales = (
        bd.query(Sucursal)
        .filter(Sucursal.estado == EstadoSucursal.ACTIVA.value)
        .order_by(Sucursal.id.asc())
        .all()
    )
    asesores = (
        bd.query(Usuario)
        .filter(Usuario.activo.is_(True))
        .order_by(Usuario.nombre.asc())
        .all()
    )

    return {
        "desde": f_desde.isoformat(),
        "hasta": f_hasta.isoformat(),
        "totales": {
            "cantidad_ventas": len(detalle),
            "monto_total_usd": _r2(tot_monto),
            "comision_total_usd": _r2(tot_com),
            "comision_liquidada_usd": _r2(tot_liq),
            "comision_pendiente_usd": _r2(tot_pend),
            "desglose_origen": {
                k: {"cantidad": v["cantidad"], "monto_usd": _r2(v["monto_usd"])}
                for k, v in desglose_origen.items()
            },
        },
        "por_asesor": resumen_asesores,
        "detalle": detalle,
        "origenes_disponibles": ORIGENES_VENTA_VALIDOS,
        "sucursales": [{"id": s.id, "nombre": s.nombre} for s in sucursales],
        "asesores": [{"id": a.id, "nombre": a.nombre, "rol": a.rol} for a in asesores],
    }


# =============================================================================
# 2. CIERRE DIARIO COMERCIAL (JSON, PDF Y EXCEL)
# =============================================================================


def _construir_cierre_diario_comercial(
    bd: Session,
    fecha_op: date,
    sucursal_id: int | None = None,
    sucursal: str | None = None,
) -> dict[str, Any]:
    suc_id = _resolver_sucursal_id(bd, sucursal_id, sucursal)
    suc_nombre = "Todas las sedes"
    if suc_id and suc_id > 0:
        s_obj = bd.query(Sucursal).filter(Sucursal.id == suc_id).first()
        if s_obj:
            suc_nombre = s_obj.nombre

    consulta = (
        bd.query(Venta)
        .options(
            joinedload(Venta.asesor),
            joinedload(Venta.sucursal),
            joinedload(Venta.cliente),
            joinedload(Venta.detalles).joinedload(VentaDetalle.equipo),
            joinedload(Venta.detalles).joinedload(VentaDetalle.articulo),
            joinedload(Venta.pagos).joinedload(Pago.instrumento),
        )
        .filter(
            Venta.estado != EstadoVenta.ANULADA.value,
            Venta.fecha == fecha_op,
        )
    )
    if suc_id is not None:
        consulta = consulta.filter(Venta.sucursal_id == suc_id)

    ventas = consulta.order_by(Venta.id.asc()).all()

    total_unidades = 0
    total_monto = Decimal("0")
    por_origen: dict[str, dict[str, Any]] = defaultdict(lambda: {"cantidad": 0, "monto_usd": Decimal("0")})
    por_metodo: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    por_asesor: dict[int, dict[str, Any]] = {}
    detalle_lineas: list[dict[str, Any]] = []

    for v in ventas:
        orig = _normalizar_origen(v.origen_venta)
        monto_v = _q2(v.total_promo_usd or 0)
        total_monto += monto_v
        por_origen[orig]["cantidad"] += 1
        por_origen[orig]["monto_usd"] += monto_v

        metodos_v: list[str] = []
        if v.es_cashea and Decimal(v.cashea_financiado_usd or 0) > Decimal("0"):
            por_metodo["Cashea (Financiado)"] += _q2(v.cashea_financiado_usd)
            metodos_v.append("Cashea")
        for p in v.pagos:
            if p.anulado:
                continue
            nom_m = p.instrumento.nombre if p.instrumento else "Pago"
            por_metodo[nom_m] += _q2(p.usd_nominal or p.usd_real or 0)
            if nom_m not in metodos_v:
                metodos_v.append(nom_m)
        metodo_txt = ", ".join(metodos_v) or "Contado"

        aid = v.asesor_id or 0
        if aid not in por_asesor:
            meta_mensual = Decimal(getattr(v.asesor, "meta_mensual_usd", 0) or 0) if v.asesor else Decimal("0")
            meta_diaria = _q2(meta_mensual / Decimal("26")) if meta_mensual > 0 else Decimal("0")
            por_asesor[aid] = {
                "asesor_id": aid,
                "nombre": v.asesor.nombre if v.asesor else "Sin asesor",
                "sucursal": v.sucursal.nombre if v.sucursal else "General",
                "cantidad_ventas": 0,
                "unidades_vendidas": 0,
                "monto_total_usd": Decimal("0"),
                "ventas_lead": 0,
                "ventas_pasillo": 0,
                "ventas_otros": 0,
                "meta_diaria_usd": meta_diaria,
            }
        pa = por_asesor[aid]
        pa["cantidad_ventas"] += 1
        pa["monto_total_usd"] += monto_v
        if orig == "LEAD":
            pa["ventas_lead"] += 1
        elif orig == "PASILLO":
            pa["ventas_pasillo"] += 1
        else:
            pa["ventas_otros"] += 1

        if not v.detalles:
            total_unidades += 1
            pa["unidades_vendidas"] += 1
            detalle_lineas.append(
                {
                    "venta_id": v.id,
                    "numero_venta": v.numero_venta,
                    "asesor": pa["nombre"],
                    "cliente": v.cliente.nombre if v.cliente else "Cliente general",
                    "sucursal": v.sucursal.nombre if v.sucursal else "General",
                    "producto": "Venta general",
                    "serial": "",
                    "cantidad": 1,
                    "origen_venta": orig,
                    "metodo_pago": metodo_txt,
                    "monto_usd": _r2(monto_v),
                }
            )
        else:
            for d in v.detalles:
                cant = int(d.cantidad or 1)
                total_unidades += cant
                pa["unidades_vendidas"] += cant
                prod, ser, _tipo = _descripcion_item_venta(d)
                sub = _q2(Decimal(d.precio_promo_usd or 0) * Decimal(cant))
                detalle_lineas.append(
                    {
                        "venta_id": v.id,
                        "numero_venta": v.numero_venta,
                        "asesor": pa["nombre"],
                        "cliente": v.cliente.nombre if v.cliente else "Cliente general",
                        "sucursal": v.sucursal.nombre if v.sucursal else "General",
                        "producto": prod,
                        "serial": ser,
                        "cantidad": cant,
                        "origen_venta": orig,
                        "metodo_pago": metodo_txt,
                        "monto_usd": _r2(sub),
                    }
                )

    resumen_asesores = [
        {
            **r,
            "monto_total_usd": _r2(r["monto_total_usd"]),
            "meta_diaria_usd": _r2(r["meta_diaria_usd"]),
        }
        for r in sorted(por_asesor.values(), key=lambda x: x["monto_total_usd"], reverse=True)
    ]

    # Formato WhatsApp listo para Gerencia
    lineas_wa = [
        f"*CIERRE DIARIO COMERCIAL — ALFA IMPORTACIONES*",
        f"Fecha: {fecha_op.strftime('%d/%m/%Y')} | Sede: {suc_nombre}",
        f"Ventas: {len(ventas)} notas | Unidades: {total_unidades} | Total: ${_r2(total_monto):,.2f} USD",
        "",
        "*Por Origen:*",
    ]
    for orig_k, orig_v in por_origen.items():
        lineas_wa.append(f"• {orig_k}: {orig_v['cantidad']} ventas (${_r2(orig_v['monto_usd']):,.2f})")
    if resumen_asesores:
        lineas_wa.append("")
        lineas_wa.append("*Resumen por Asesor:*")
        for a in resumen_asesores:
            lineas_wa.append(
                f"• {a['nombre']}: {a['unidades_vendidas']} unds | ${a['monto_total_usd']:,.2f} "
                f"(Lead: {a['ventas_lead']} / Pasillo: {a['ventas_pasillo']})"
            )
    if por_metodo:
        lineas_wa.append("")
        lineas_wa.append("*Métodos de Pago:*")
        for mk, mv in sorted(por_metodo.items(), key=lambda x: x[1], reverse=True):
            lineas_wa.append(f"• {mk}: ${_r2(mv):,.2f}")

    sucursales = (
        bd.query(Sucursal)
        .filter(Sucursal.estado == EstadoSucursal.ACTIVA.value)
        .order_by(Sucursal.id.asc())
        .all()
    )

    return {
        "fecha": fecha_op.isoformat(),
        "sucursal": suc_nombre,
        "totales": {
            "cantidad_ventas": len(ventas),
            "unidades_vendidas": total_unidades,
            "monto_total_usd": _r2(total_monto),
            "desglose_origen": {
                k: {"cantidad": v["cantidad"], "monto_usd": _r2(v["monto_usd"])}
                for k, v in por_origen.items()
            },
            "desglose_metodo_pago": [
                {"metodo": k, "monto_usd": _r2(v)}
                for k, v in sorted(por_metodo.items(), key=lambda x: x[1], reverse=True)
            ],
        },
        "por_asesor": resumen_asesores,
        "detalle": detalle_lineas,
        "texto_whatsapp": "\n".join(lineas_wa),
        "sucursales": [{"id": s.id, "nombre": s.nombre} for s in sucursales],
    }


@enrutador.get("/lider/cierre-diario")
def obtener_cierre_diario_comercial(
    fecha: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER_COMERCIAL)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _construir_cierre_diario_comercial(
        bd, fecha or obtener_fecha_hoy(), sucursal_id=sucursal_id, sucursal=sucursal
    )


@enrutador.get("/lider/cierre-diario/pdf")
def descargar_cierre_diario_comercial_pdf(
    fecha: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER_COMERCIAL)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    fecha_op = fecha or obtener_fecha_hoy()
    data = _construir_cierre_diario_comercial(bd, fecha_op, sucursal_id=sucursal_id, sucursal=sucursal)

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = dibujar_encabezado_y_marca_agua_alfa(
        c,
        "CIERRE DIARIO COMERCIAL — LÍDER DE VENTAS",
        f"Fecha: {fecha_op.strftime('%d/%m/%Y')}  |  Sede: {data['sucursal']}  |  Total: ${data['totales']['monto_total_usd']:,.2f} USD",
    )

    c.setFont("Helvetica-Bold", 10)
    c.setFillColor(colors.HexColor("#001D3D"))
    c.drawString(
        40,
        y,
        f"Resumen Global: {data['totales']['cantidad_ventas']} ventas  ·  "
        f"{data['totales']['unidades_vendidas']} unidades  ·  "
        f"${data['totales']['monto_total_usd']:,.2f} USD",
    )
    y -= 22

    # Resumen por Asesor
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(40, y, "RESUMEN POR ASESOR")
    y -= 15
    c.setFont("Helvetica-Bold", 8)
    c.drawString(40, y, "Asesor")
    c.drawString(200, y, "Sede")
    c.drawString(305, y, "Unds")
    c.drawString(350, y, "Lead / Pasillo")
    c.drawRightString(565, y, "Total USD")
    y -= 6
    c.line(40, y, 565, y)
    y -= 12

    c.setFont("Helvetica", 8)
    for a in data["por_asesor"]:
        if y < 90:
            c.showPage()
            y = dibujar_encabezado_y_marca_agua_alfa(c, "CIERRE DIARIO COMERCIAL (CONT.)", f"Fecha: {fecha_op}")
            c.setFont("Helvetica", 8)
        c.drawString(40, y, str(a["nombre"])[:28])
        c.drawString(200, y, str(a["sucursal"])[:18])
        c.drawString(305, y, str(a["unidades_vendidas"]))
        c.drawString(350, y, f"{a['ventas_lead']} / {a['ventas_pasillo']} (Otros: {a['ventas_otros']})")
        c.drawRightString(565, y, f"${a['monto_total_usd']:,.2f}")
        y -= 14

    y -= 12
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(40, y, "DETALLE DE VENTAS Y EQUIPOS")
    y -= 15
    c.setFont("Helvetica-Bold", 7.5)
    c.drawString(40, y, "Nota")
    c.drawString(105, y, "Asesor")
    c.drawString(195, y, "Producto / Equipo")
    c.drawString(410, y, "Origen")
    c.drawRightString(565, y, "Monto USD")
    y -= 5
    c.line(40, y, 565, y)
    y -= 12

    c.setFont("Helvetica", 7.5)
    for d in data["detalle"]:
        if y < 65:
            c.showPage()
            y = dibujar_encabezado_y_marca_agua_alfa(c, "CIERRE DIARIO COMERCIAL (DETALLE)", f"Fecha: {fecha_op}")
            c.setFont("Helvetica", 7.5)
        c.drawString(40, y, str(d["numero_venta"])[:12])
        c.drawString(105, y, str(d["asesor"])[:16])
        c.drawString(195, y, f"{d['producto']} {d['serial']}".strip()[:42])
        c.drawString(410, y, str(d["origen_venta"])[:12])
        c.drawRightString(565, y, f"${d['monto_usd']:,.2f}")
        y -= 13

    c.showPage()
    c.save()
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="cierre_comercial_{fecha_op.isoformat()}.pdf"'},
    )


@enrutador.get("/lider/cierre-diario/excel")
def descargar_cierre_diario_comercial_excel(
    fecha: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER_COMERCIAL)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    fecha_op = fecha or obtener_fecha_hoy()
    data = _construir_cierre_diario_comercial(bd, fecha_op, sucursal_id=sucursal_id, sucursal=sucursal)

    wb = Workbook()
    fill_hdr = PatternFill("solid", fgColor="003566")
    font_hdr = Font(bold=True, color="FFFFFF", size=10)

    ws1 = wb.active
    ws1.title = "Resumen_por_Asesor"
    cols1 = ["Asesor", "Sede", "Notas", "Unidades", "Lead", "Pasillo", "Otros", "Meta Diaria USD", "Total USD"]
    ws1.append(cols1)
    for col_i in range(1, len(cols1) + 1):
        cell = ws1.cell(row=1, column=col_i)
        cell.fill = fill_hdr
        cell.font = font_hdr
        cell.alignment = Alignment(horizontal="center")
    for a in data["por_asesor"]:
        ws1.append([
            a["nombre"], a["sucursal"], a["cantidad_ventas"], a["unidades_vendidas"],
            a["ventas_lead"], a["ventas_pasillo"], a["ventas_otros"],
            a["meta_diaria_usd"], a["monto_total_usd"],
        ])

    ws2 = wb.create_sheet("Detalle_Ventas_Equipos")
    cols2 = ["N° Nota", "Asesor", "Cliente", "Sede", "Producto / Equipo", "Serial / SKU", "Cant.", "Origen", "Método Pago", "Monto USD"]
    ws2.append(cols2)
    for col_i in range(1, len(cols2) + 1):
        cell = ws2.cell(row=1, column=col_i)
        cell.fill = fill_hdr
        cell.font = font_hdr
        cell.alignment = Alignment(horizontal="center")
    for d in data["detalle"]:
        ws2.append([
            d["numero_venta"], d["asesor"], d["cliente"], d["sucursal"],
            d["producto"], d["serial"], d["cantidad"], d["origen_venta"],
            d["metodo_pago"], d["monto_usd"],
        ])

    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="cierre_comercial_{fecha_op.isoformat()}.xlsx"'},
    )


# =============================================================================
# 3. RANKING DE EQUIPOS Y PRODUCTOS MÁS VENDIDOS
# =============================================================================


def _calcular_ranking_mas_vendidos(
    bd: Session,
    desde: date,
    hasta: date,
    sucursal_id: int | None = None,
    sucursal: str | None = None,
) -> dict[str, Any]:
    suc_id = _resolver_sucursal_id(bd, sucursal_id, sucursal)

    consulta = (
        bd.query(VentaDetalle)
        .join(Venta, Venta.id == VentaDetalle.venta_id)
        .options(
            joinedload(VentaDetalle.equipo),
            joinedload(VentaDetalle.articulo),
        )
        .filter(
            Venta.estado != EstadoVenta.ANULADA.value,
            Venta.fecha >= desde,
            Venta.fecha <= hasta,
        )
    )
    if suc_id is not None:
        consulta = consulta.filter(Venta.sucursal_id == suc_id)

    detalles = consulta.all()

    # Stock disponible actual de equipos (LISTO) agrupado por clave de modelo
    eq_disponibles = (
        bd.query(Equipo)
        .filter(Equipo.estado == EstadoEquipo.LISTO.value)
        .all()
    )
    stock_equipos_por_clave: dict[str, int] = defaultdict(int)
    for eq in eq_disponibles:
        partes = [eq.modelo or "", (eq.configuracion or "")[:60]]
        clave = " ".join(p.strip() for p in partes if p and p.strip()).upper()
        if clave:
            stock_equipos_por_clave[clave] += 1

    # Stock disponible actual de artículos (componentes/accesorios)
    movs_art = (
        bd.query(MovimientoInventario.articulo_id, func.coalesce(func.sum(MovimientoInventario.cantidad), 0))
        .filter(MovimientoInventario.articulo_id.isnot(None))
        .group_by(MovimientoInventario.articulo_id)
        .all()
    )
    stock_art_map: dict[int, int] = {int(aid): max(0, int(cant or 0)) for aid, cant in movs_art}

    agrupado: dict[str, dict[str, Any]] = {}
    total_unidades = 0
    total_facturado = Decimal("0")

    for d in detalles:
        cant = int(d.cantidad or 1)
        monto = _q2(Decimal(d.precio_promo_usd or 0) * Decimal(cant))
        prod, _ser, tipo = _descripcion_item_venta(d)
        clave_norm = prod.strip().upper()
        total_unidades += cant
        total_facturado += monto

        if clave_norm not in agrupado:
            if d.equipo is not None:
                stock_act = stock_equipos_por_clave.get(clave_norm, 0)
            elif d.articulo_id is not None:
                stock_act = stock_art_map.get(d.articulo_id, 0)
            else:
                stock_act = -1  # servicio sin stock físico
            agrupado[clave_norm] = {
                "producto": prod,
                "tipo": tipo,
                "unidades_vendidas": 0,
                "total_facturado_usd": Decimal("0"),
                "stock_actual": stock_act,
            }
        agrupado[clave_norm]["unidades_vendidas"] += cant
        agrupado[clave_norm]["total_facturado_usd"] += monto

    ordenados = sorted(
        agrupado.values(),
        key=lambda x: (x["unidades_vendidas"], x["total_facturado_usd"]),
        reverse=True,
    )
    items: list[dict[str, Any]] = []
    for idx, r in enumerate(ordenados, start=1):
        part_pct = round((r["unidades_vendidas"] / total_unidades) * 100, 1) if total_unidades > 0 else 0.0
        st = r["stock_actual"]
        alerta = "N/A" if st < 0 else ("AGOTADO" if st == 0 else ("BAJO" if st <= 2 else "OK"))
        items.append(
            {
                "ranking": idx,
                "producto": r["producto"],
                "tipo": r["tipo"],
                "unidades_vendidas": r["unidades_vendidas"],
                "participacion_pct": part_pct,
                "total_facturado_usd": _r2(r["total_facturado_usd"]),
                "stock_actual": max(0, st) if st >= 0 else None,
                "alerta_stock": alerta,
            }
        )

    return {
        "desde": desde.isoformat(),
        "hasta": hasta.isoformat(),
        "total_unidades": total_unidades,
        "total_facturado_usd": _r2(total_facturado),
        "items": items,
    }


@enrutador.get("/lider/mas-vendidos")
def obtener_ranking_mas_vendidos(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER_COMERCIAL)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    f_desde = desde or (hoy - timedelta(days=30))
    f_hasta = hasta or hoy
    return _calcular_ranking_mas_vendidos(bd, f_desde, f_hasta, sucursal_id=sucursal_id, sucursal=sucursal)


@enrutador.get("/lider/mas-vendidos/excel")
def descargar_ranking_mas_vendidos_excel(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER_COMERCIAL)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    hoy = obtener_fecha_hoy()
    f_desde = desde or (hoy - timedelta(days=30))
    f_hasta = hasta or hoy
    data = _calcular_ranking_mas_vendidos(bd, f_desde, f_hasta, sucursal_id=sucursal_id, sucursal=sucursal)

    wb = Workbook()
    ws = wb.active
    ws.title = "Ranking_Mas_Vendidos"
    cols = ["Ranking", "Producto / Modelo", "Tipo", "Unidades", "% Participación", "Total Facturado USD", "Stock Actual", "Alerta Stock"]
    ws.append(cols)
    fill_hdr = PatternFill("solid", fgColor="003566")
    font_hdr = Font(bold=True, color="FFFFFF", size=10)
    for col_i in range(1, len(cols) + 1):
        cell = ws.cell(row=1, column=col_i)
        cell.fill = fill_hdr
        cell.font = font_hdr
    for it in data["items"]:
        ws.append([
            it["ranking"], it["producto"], it["tipo"], it["unidades_vendidas"],
            it["participacion_pct"], it["total_facturado_usd"],
            it["stock_actual"] if it["stock_actual"] is not None else "N/A",
            it["alerta_stock"],
        ])
    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="ranking_mas_vendidos_{f_desde}_{f_hasta}.xlsx"'},
    )


# =============================================================================
# 4. REGISTRO DE DEMANDA INSATISFECHA (PRODUCTOS MÁS PEDIDOS SIN STOCK)
# =============================================================================


class DemandaSinStockCrearEntrada(BaseModel):
    sucursal_id: int | None = None
    sucursal: str = Field(default="", max_length=120)
    categoria: str = Field(default="LAPTOP", max_length=30)
    producto_solicitado: str = Field(min_length=2, max_length=200)
    especificaciones_o_nota: str = Field(default="", max_length=500)
    cantidad_solicitada: int = Field(default=1, ge=1, le=500)
    medio_contacto: str = Field(default="WHATSAPP", max_length=30)
    telefono_cliente: str = Field(default="", max_length=40)


@enrutador.post("/demanda-sin-stock", status_code=status.HTTP_201_CREATED)
def registrar_demanda_sin_stock(
    datos: DemandaSinStockCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_REGISTRO_DEMANDA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cat = datos.categoria.strip().upper()
    if cat not in CATEGORIAS_DEMANDA:
        raise HTTPException(status_code=400, detail=f"Categoría inválida. Permitidas: {', '.join(CATEGORIAS_DEMANDA)}.")
    medio = datos.medio_contacto.strip().upper()
    if medio not in MEDIOS_CONTACTO_DEMANDA:
        raise HTTPException(status_code=400, detail=f"Medio inválido. Permitidos: {', '.join(MEDIOS_CONTACTO_DEMANDA)}.")

    suc_id = datos.sucursal_id or usuario_actual.sucursal_id
    suc_nom = datos.sucursal.strip()
    if suc_id and not suc_nom:
        s_obj = bd.query(Sucursal).filter(Sucursal.id == suc_id).first()
        if s_obj:
            suc_nom = s_obj.nombre
    if not suc_nom:
        suc_nom = "General"

    prod_norm = " ".join(datos.producto_solicitado.strip().split())
    ahora = _ahora_caracas()

    reg = DemandaSinStock(
        fecha=ahora,
        sucursal_id=suc_id,
        sucursal=suc_nom,
        usuario_id=usuario_actual.id,
        categoria=cat,
        producto_solicitado=prod_norm,
        especificaciones_o_nota=datos.especificaciones_o_nota.strip(),
        cantidad_solicitada=datos.cantidad_solicitada,
        medio_contacto=medio,
        telefono_cliente=datos.telefono_cliente.strip(),
    )
    bd.add(reg)
    bd.commit()
    bd.refresh(reg)
    return {
        "id": reg.id,
        "fecha": reg.fecha.isoformat() if reg.fecha else ahora.isoformat(),
        "sucursal": reg.sucursal,
        "categoria": reg.categoria,
        "producto_solicitado": reg.producto_solicitado,
        "especificaciones_o_nota": reg.especificaciones_o_nota,
        "cantidad_solicitada": reg.cantidad_solicitada,
        "medio_contacto": reg.medio_contacto,
        "telefono_cliente": reg.telefono_cliente,
        "registrado_por": usuario_actual.nombre,
    }


@enrutador.get("/demanda-sin-stock")
def listar_demanda_sin_stock(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    categoria: str | None = Query(default=None),
    medio_contacto: str | None = Query(default=None),
    q: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_REGISTRO_DEMANDA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    consulta = bd.query(DemandaSinStock).options(joinedload(DemandaSinStock.usuario))
    if desde:
        consulta = consulta.filter(func.date(DemandaSinStock.fecha) >= desde)
    if hasta:
        consulta = consulta.filter(func.date(DemandaSinStock.fecha) <= hasta)
    if sucursal and sucursal.strip():
        consulta = consulta.filter(func.lower(DemandaSinStock.sucursal) == sucursal.strip().lower())
    if categoria and categoria.strip():
        consulta = consulta.filter(DemandaSinStock.categoria == categoria.strip().upper())
    if medio_contacto and medio_contacto.strip():
        consulta = consulta.filter(DemandaSinStock.medio_contacto == medio_contacto.strip().upper())
    if q and q.strip():
        patron = f"%{q.strip()}%"
        consulta = consulta.filter(
            DemandaSinStock.producto_solicitado.ilike(patron)
            | DemandaSinStock.especificaciones_o_nota.ilike(patron)
        )

    filas = consulta.order_by(DemandaSinStock.fecha.desc(), DemandaSinStock.id.desc()).limit(300).all()
    sugerencias = [
        r[0]
        for r in bd.query(DemandaSinStock.producto_solicitado)
        .distinct()
        .order_by(DemandaSinStock.producto_solicitado.asc())
        .limit(100)
        .all()
        if r[0]
    ]
    return {
        "total": len(filas),
        "sugerencias": sugerencias,
        "categorias": CATEGORIAS_DEMANDA,
        "medios_contacto": MEDIOS_CONTACTO_DEMANDA,
        "items": [
            {
                "id": f.id,
                "fecha": f.fecha.isoformat() if f.fecha else None,
                "sucursal": f.sucursal,
                "categoria": f.categoria,
                "producto_solicitado": f.producto_solicitado,
                "especificaciones_o_nota": f.especificaciones_o_nota,
                "cantidad_solicitada": f.cantidad_solicitada,
                "medio_contacto": f.medio_contacto,
                "telefono_cliente": f.telefono_cliente,
                "registrado_por": f.usuario.nombre if f.usuario else "Equipo Comercial",
            }
            for f in filas
        ],
    }


def _construir_reporte_demanda(
    bd: Session,
    desde: date | None = None,
    hasta: date | None = None,
    sucursal: str | None = None,
    categoria: str | None = None,
) -> dict[str, Any]:
    consulta = bd.query(DemandaSinStock)
    if desde:
        consulta = consulta.filter(func.date(DemandaSinStock.fecha) >= desde)
    if hasta:
        consulta = consulta.filter(func.date(DemandaSinStock.fecha) <= hasta)
    if sucursal and sucursal.strip():
        consulta = consulta.filter(func.lower(DemandaSinStock.sucursal) == sucursal.strip().lower())
    if categoria and categoria.strip():
        consulta = consulta.filter(DemandaSinStock.categoria == categoria.strip().upper())

    filas = consulta.order_by(DemandaSinStock.fecha.desc()).all()
    agrupado: dict[str, dict[str, Any]] = {}
    resumen_medios: dict[str, int] = defaultdict(int)
    total_unidades = 0

    for f in filas:
        clave = " ".join(f.producto_solicitado.strip().split()).lower()
        cant = int(f.cantidad_solicitada or 1)
        total_unidades += cant
        resumen_medios[f.medio_contacto] += 1

        if clave not in agrupado:
            agrupado[clave] = {
                "producto_solicitado": f.producto_solicitado,
                "categoria": f.categoria,
                "veces_pedido": 0,
                "unidades_totales": 0,
                "desglose_medios": defaultdict(int),
                "ultima_fecha": f.fecha.isoformat() if f.fecha else None,
                "sucursales": set(),
                "telefonos_interesados": [],
            }
        g = agrupado[clave]
        g["veces_pedido"] += 1
        g["unidades_totales"] += cant
        g["desglose_medios"][f.medio_contacto] += 1
        if f.sucursal:
            g["sucursales"].add(f.sucursal)
        if f.telefono_cliente and f.telefono_cliente not in g["telefonos_interesados"]:
            g["telefonos_interesados"].append(f.telefono_cliente)

    ordenados = sorted(
        agrupado.values(),
        key=lambda x: (x["veces_pedido"], x["unidades_totales"]),
        reverse=True,
    )
    items = [
        {
            "ranking": idx,
            "producto_solicitado": g["producto_solicitado"],
            "categoria": g["categoria"],
            "veces_pedido": g["veces_pedido"],
            "unidades_totales": g["unidades_totales"],
            "desglose_medios": dict(g["desglose_medios"]),
            "ultima_fecha": g["ultima_fecha"],
            "sucursales": sorted(g["sucursales"]),
            "telefonos_interesados": g["telefonos_interesados"][:5],
        }
        for idx, g in enumerate(ordenados, start=1)
    ]

    lineas_wa = [
        "*REPORTE DE DEMANDA INSATISFECHA (COMPRAS FUTURAS) — ALFA IMPORTACIONES*",
        f"Total solicitudes: {len(filas)} | Unidades pedidas: {total_unidades}",
        "",
        "*Top Productos Más Pedidos sin Stock:*",
    ]
    for it in items[:15]:
        medios_txt = ", ".join(f"{m}: {c}" for m, c in it["desglose_medios"].items())
        lineas_wa.append(
            f"{it['ranking']}. {it['producto_solicitado']} — {it['veces_pedido']} veces ({it['unidades_totales']} unds) [{medios_txt}]"
        )

    return {
        "total_solicitudes": len(filas),
        "total_unidades": total_unidades,
        "resumen_medios": dict(resumen_medios),
        "items": items,
        "texto_whatsapp": "\n".join(lineas_wa),
    }


@enrutador.get("/demanda-sin-stock/reporte")
def obtener_reporte_demanda_sin_stock(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    categoria: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER_COMERCIAL)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _construir_reporte_demanda(bd, desde=desde, hasta=hasta, sucursal=sucursal, categoria=categoria)


@enrutador.get("/demanda-sin-stock/reporte/excel")
def descargar_reporte_demanda_excel(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    categoria: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER_COMERCIAL)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    data = _construir_reporte_demanda(bd, desde=desde, hasta=hasta, sucursal=sucursal, categoria=categoria)
    wb = Workbook()
    ws = wb.active
    ws.title = "Demanda_Sin_Stock"
    cols = [
        "Ranking", "Producto Solicitado", "Categoría", "Veces Pedido", "Unidades Totales",
        "WhatsApp", "Instagram", "Pasillo Tienda", "TikTok", "Facebook", "Llamada", "Referido", "Otro",
        "Última Fecha", "Teléfonos Interesados",
    ]
    ws.append(cols)
    fill_hdr = PatternFill("solid", fgColor="003566")
    font_hdr = Font(bold=True, color="FFFFFF", size=10)
    for col_i in range(1, len(cols) + 1):
        cell = ws.cell(row=1, column=col_i)
        cell.fill = fill_hdr
        cell.font = font_hdr
    for it in data["items"]:
        dm = it["desglose_medios"]
        ws.append([
            it["ranking"], it["producto_solicitado"], it["categoria"],
            it["veces_pedido"], it["unidades_totales"],
            dm.get("WHATSAPP", 0), dm.get("INSTAGRAM", 0), dm.get("PASILLO_TIENDA", 0),
            dm.get("TIKTOK", 0), dm.get("FACEBOOK", 0), dm.get("LLAMADA", 0),
            dm.get("REFERIDO", 0), dm.get("OTRO", 0),
            (it["ultima_fecha"] or "")[:10],
            ", ".join(it["telefonos_interesados"]),
        ])
    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="reporte_demanda_sin_stock.xlsx"'},
    )


@enrutador.get("/demanda-sin-stock/reporte/pdf")
def descargar_reporte_demanda_pdf(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    categoria: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER_COMERCIAL)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    data = _construir_reporte_demanda(bd, desde=desde, hasta=hasta, sucursal=sucursal, categoria=categoria)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = dibujar_encabezado_y_marca_agua_alfa(
        c,
        "REPORTE DE DEMANDA INSATISFECHA (COMPRAS FUTURAS)",
        f"Solicitudes: {data['total_solicitudes']}  |  Unidades pedidas: {data['total_unidades']}",
    )
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(40, y, "#")
    c.drawString(62, y, "Producto Solicitado")
    c.drawString(265, y, "Veces")
    c.drawString(305, y, "Unds")
    c.drawString(345, y, "Desglose por Medio de Contacto")
    y -= 6
    c.line(40, y, 565, y)
    y -= 14

    c.setFont("Helvetica", 8)
    for it in data["items"]:
        if y < 65:
            c.showPage()
            y = dibujar_encabezado_y_marca_agua_alfa(c, "REPORTE DE DEMANDA INSATISFECHA (CONT.)", "")
            c.setFont("Helvetica", 8)
        medios_txt = ", ".join(f"{m}: {cnt}" for m, cnt in it["desglose_medios"].items())
        c.drawString(40, y, str(it["ranking"]))
        c.drawString(62, y, str(it["producto_solicitado"])[:38])
        c.drawString(265, y, str(it["veces_pedido"]))
        c.drawString(305, y, str(it["unidades_totales"]))
        c.drawString(345, y, medios_txt[:42])
        y -= 14

    c.showPage()
    c.save()
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="reporte_demanda_sin_stock.pdf"'},
    )
