from __future__ import annotations

import io
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.configuracion import configuracion
from app.modelos import EquipoVenta, EstadoSucursal, RolUsuario, Sucursal, TipoArticulo, Usuario
from app.modelos_finanzas import EstadoVenta, OrigenVenta, Pago, Venta, VentaDetalle
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import requerir_roles


enrutador = APIRouter(prefix="/api/ventas", tags=["Ventas en Vivo, Equipos y Metas"])

ROLES_VENTAS_VIVO = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.DIRECTOR.value,
    RolUsuario.LIDER_VENTAS.value,
)

ROLES_METAS_ESCRITURA = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.LIDER_VENTAS.value,
)


def _q2(val: Decimal | float | int) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _r2(val: Decimal | float | int) -> float:
    return float(_q2(val))


def _tz_caracas():
    try:
        return ZoneInfo(configuracion.ZONA_HORARIA)
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=-4))


def _ahora_caracas() -> datetime:
    return datetime.now(_tz_caracas())


def _asegurar_equipos_base(bd: Session) -> list[EquipoVenta]:
    """Garantiza idempotentemente que existan Equipo 1 y Equipo 2."""
    existentes = bd.query(EquipoVenta).order_by(EquipoVenta.id.asc()).all()
    if not existentes:
        for nombre in ("Equipo 1", "Equipo 2"):
            bd.add(
                EquipoVenta(
                    nombre=nombre,
                    meta_mensual_usd=Decimal("10000.00"),
                    meta_diaria_usd=Decimal("400.00"),
                    activo=True,
                )
            )
        bd.commit()
        existentes = bd.query(EquipoVenta).order_by(EquipoVenta.id.asc()).all()
    return existentes


def _porcentaje_comision_venta(asesor: Usuario | None, origen_venta: str) -> Decimal:
    if asesor is None:
        return Decimal("0")
    from app.servicios.nomina_calculo import obtener_porcentaje_comision_venta

    pct_100 = obtener_porcentaje_comision_venta(asesor, origen_venta)
    return (pct_100 / Decimal("100")).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _hora_caracas_dt(dt: datetime | None) -> tuple[str, str]:
    if dt is None:
        return "00:00", "00:00"
    tz = _tz_caracas()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    local = dt.astimezone(tz)
    return local.strftime("%H:%M"), f"{local.hour:02d}:00"


# =============================================================================
# 1. CRUD DE EQUIPOS DE VENTA Y METAS
# =============================================================================


class EquipoMetaEntrada(BaseModel):
    id: int | None = None
    nombre: str = Field(min_length=2, max_length=100)
    meta_mensual_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    meta_diaria_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    activo: bool = True


class AsesorMetaItemEntrada(BaseModel):
    usuario_id: int
    equipo_venta_id: int | None = None
    meta_mensual_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))


class EquiposMetasLoteEntrada(BaseModel):
    equipos: list[EquipoMetaEntrada] = Field(default_factory=list)
    asesores: list[AsesorMetaItemEntrada] = Field(default_factory=list)


@enrutador.get("/equipos-metas")
def obtener_equipos_y_metas(
    _usuario: Usuario = Depends(requerir_roles(*ROLES_VENTAS_VIVO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Devuelve los equipos de venta (Equipo 1, Equipo 2...) y las metas individuales de los asesores."""
    equipos = _asegurar_equipos_base(bd)
    usuarios = (
        bd.query(Usuario)
        .options(joinedload(Usuario.sucursal), joinedload(Usuario.equipo_venta))
        .filter(Usuario.activo.is_(True))
        .order_by(Usuario.nombre.asc())
        .all()
    )
    conteo_miembros: dict[int, int] = defaultdict(int)
    for u in usuarios:
        if u.equipo_venta_id:
            conteo_miembros[u.equipo_venta_id] += 1

    return {
        "equipos": [
            {
                "id": eq.id,
                "nombre": eq.nombre,
                "meta_mensual_usd": _r2(eq.meta_mensual_usd),
                "meta_diaria_usd": _r2(eq.meta_diaria_usd),
                "activo": bool(eq.activo),
                "miembros_count": conteo_miembros.get(eq.id, 0),
            }
            for eq in equipos
        ],
        "asesores": [
            {
                "usuario_id": u.id,
                "nombre": u.nombre,
                "rol": u.rol,
                "sucursal_id": u.sucursal_id,
                "sucursal_nombre": u.sucursal.nombre if u.sucursal else "Multi-sede",
                "equipo_venta_id": u.equipo_venta_id,
                "equipo_venta_nombre": u.equipo_venta.nombre if u.equipo_venta else None,
                "meta_mensual_usd": _r2(getattr(u, "meta_mensual_usd", 0) or 0),
            }
            for u in usuarios
            if u.rol
            in (
                RolUsuario.ASESORA.value,
                RolUsuario.ENCARGADO_TIENDA.value,
                RolUsuario.LIDER.value,
                RolUsuario.LIDER_VENTAS.value,
            )
        ],
    }


@enrutador.post("/equipos-metas", status_code=status.HTTP_201_CREATED)
def crear_equipo_venta(
    datos: EquipoMetaEntrada,
    _usuario: Usuario = Depends(requerir_roles(*ROLES_METAS_ESCRITURA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Crea un nuevo equipo de venta con sus metas diaria y mensual."""
    nombre_limpio = datos.nombre.strip()
    dup = bd.query(EquipoVenta).filter(EquipoVenta.nombre == nombre_limpio).first()
    if dup is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Ya existe un equipo de venta llamado '{nombre_limpio}'.",
        )
    nuevo = EquipoVenta(
        nombre=nombre_limpio,
        meta_mensual_usd=_q2(datos.meta_mensual_usd),
        meta_diaria_usd=_q2(datos.meta_diaria_usd),
        activo=bool(datos.activo),
    )
    bd.add(nuevo)
    bd.commit()
    bd.refresh(nuevo)
    return {
        "id": nuevo.id,
        "nombre": nuevo.nombre,
        "meta_mensual_usd": _r2(nuevo.meta_mensual_usd),
        "meta_diaria_usd": _r2(nuevo.meta_diaria_usd),
        "activo": nuevo.activo,
    }


@enrutador.put("/equipos-metas")
def actualizar_equipos_y_metas(
    datos: EquiposMetasLoteEntrada,
    _usuario: Usuario = Depends(requerir_roles(*ROLES_METAS_ESCRITURA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Actualiza en lote nombres/metas de equipos y la asignación/meta mensual de asesores."""
    _asegurar_equipos_base(bd)

    equipos_actualizados = 0
    for eq_in in datos.equipos:
        if eq_in.id is not None:
            eq = bd.query(EquipoVenta).filter(EquipoVenta.id == eq_in.id).first()
            if eq is None:
                continue
            eq.nombre = eq_in.nombre.strip()
            eq.meta_mensual_usd = _q2(eq_in.meta_mensual_usd)
            eq.meta_diaria_usd = _q2(eq_in.meta_diaria_usd)
            eq.activo = bool(eq_in.activo)
            equipos_actualizados += 1
        else:
            bd.add(
                EquipoVenta(
                    nombre=eq_in.nombre.strip(),
                    meta_mensual_usd=_q2(eq_in.meta_mensual_usd),
                    meta_diaria_usd=_q2(eq_in.meta_diaria_usd),
                    activo=bool(eq_in.activo),
                )
            )
            equipos_actualizados += 1

    asesores_actualizados = 0
    for as_in in datos.asesores:
        u = bd.query(Usuario).filter(Usuario.id == as_in.usuario_id).first()
        if u is None:
            continue
        if as_in.equipo_venta_id is not None:
            eq_exists = bd.query(EquipoVenta.id).filter(EquipoVenta.id == as_in.equipo_venta_id).first()
            if eq_exists is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Equipo de venta ID {as_in.equipo_venta_id} no encontrado.",
                )
        u.equipo_venta_id = as_in.equipo_venta_id
        u.meta_mensual_usd = _q2(as_in.meta_mensual_usd)
        asesores_actualizados += 1

    bd.commit()
    return {
        "mensaje": "Equipos y metas actualizados correctamente.",
        "equipos_actualizados": equipos_actualizados,
        "asesores_actualizados": asesores_actualizados,
    }


# =============================================================================
# 2. CÁLCULO UNIFICADO PARA DASHBOARD EN VIVO Y EXCEL DETALLADO
# =============================================================================


def _calcular_datos_ventas_vivo(
    bd: Session,
    fecha_inicio: date | None,
    fecha_fin: date | None,
    equipo_id: int | None,
    sucursal_id: int | None,
    asesor_id: int | None,
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    f_ini = fecha_inicio or hoy.replace(day=1)
    f_fin = fecha_fin or hoy
    if f_fin < f_ini:
        f_ini, f_fin = f_fin, f_ini

    es_vista_hoy = f_ini == f_fin
    equipos_lista = _asegurar_equipos_base(bd)
    equipos_map = {e.id: e for e in equipos_lista}

    sucursales = (
        bd.query(Sucursal)
        .filter(Sucursal.estado == EstadoSucursal.ACTIVA.value)
        .order_by(Sucursal.id.asc())
        .all()
    )

    asesores_q = (
        bd.query(Usuario)
        .options(joinedload(Usuario.sucursal), joinedload(Usuario.equipo_venta))
        .filter(
            Usuario.activo.is_(True),
            Usuario.rol.in_(
                [
                    RolUsuario.ASESORA.value,
                    RolUsuario.ENCARGADO_TIENDA.value,
                    RolUsuario.LIDER.value,
                    RolUsuario.LIDER_VENTAS.value,
                ]
            ),
        )
        .order_by(Usuario.nombre.asc())
        .all()
    )

    # Consultar ventas no anuladas en el rango
    q_ventas = (
        bd.query(Venta)
        .options(
            joinedload(Venta.sucursal),
            joinedload(Venta.cliente),
            joinedload(Venta.asesor).joinedload(Usuario.equipo_venta),
            joinedload(Venta.detalles).joinedload(VentaDetalle.equipo),
            joinedload(Venta.detalles).joinedload(VentaDetalle.articulo),
            joinedload(Venta.pagos).joinedload(Pago.instrumento),
        )
        .filter(
            Venta.fecha >= f_ini,
            Venta.fecha <= f_fin,
            Venta.estado != EstadoVenta.ANULADA.value,
        )
        .order_by(Venta.fecha.asc(), Venta.id.asc())
    )
    if sucursal_id is not None:
        q_ventas = q_ventas.filter(Venta.sucursal_id == sucursal_id)
    if asesor_id is not None:
        q_ventas = q_ventas.filter(Venta.asesor_id == asesor_id)

    ventas_raw = q_ventas.all()
    ventas_filtradas: list[Venta] = []
    for v in ventas_raw:
        eq_id_v = v.asesor.equipo_venta_id if v.asesor else None
        if equipo_id is not None and eq_id_v != equipo_id:
            continue
        ventas_filtradas.append(v)

    # Inicializar acumulador de asesores (incluyendo los que tienen 0 ventas si cumplen filtros)
    asesor_stats: dict[int, dict[str, Any]] = {}
    for u in asesores_q:
        if equipo_id is not None and u.equipo_venta_id != equipo_id:
            continue
        if sucursal_id is not None and u.sucursal_id != sucursal_id:
            continue
        if asesor_id is not None and u.id != asesor_id:
            continue
        meta_base = Decimal(getattr(u, "meta_mensual_usd", 0) or 0)
        # Si es vista de 1 solo día, prorratear meta mensual / 25 días hábiles si no hay meta diaria individual
        meta_periodo = (meta_base / Decimal("25")).quantize(Decimal("0.01"), ROUND_HALF_UP) if es_vista_hoy else meta_base
        asesor_stats[u.id] = {
            "asesor_id": u.id,
            "nombre": u.nombre,
            "rol": u.rol,
            "equipo_id": u.equipo_venta_id,
            "equipo_nombre": u.equipo_venta.nombre if u.equipo_venta else "Sin Equipo",
            "sucursal_id": u.sucursal_id,
            "sucursal_nombre": u.sucursal.nombre if u.sucursal else "Multi-sede",
            "cantidad_ventas": 0,
            "unidades": 0,
            "vendido_usd": Decimal("0"),
            "meta_usd": meta_periodo,
            "comision_usd": Decimal("0"),
            "ventas_pasillo": 0,
            "ventas_lead": 0,
        }

    # Inicializar acumulador de equipos
    equipo_stats: dict[int, dict[str, Any]] = {}
    for eq in equipos_lista:
        if equipo_id is not None and eq.id != equipo_id:
            continue
        meta_eq = Decimal(eq.meta_diaria_usd or 0) if es_vista_hoy else Decimal(eq.meta_mensual_usd or 0)
        miembros_cnt = sum(1 for u in asesores_q if u.equipo_venta_id == eq.id)
        equipo_stats[eq.id] = {
            "equipo_id": eq.id,
            "nombre": eq.nombre,
            "vendido_usd": Decimal("0"),
            "meta_usd": meta_eq,
            "cantidad_ventas": 0,
            "unidades": 0,
            "cantidad_asesores": miembros_cnt,
            "comisiones_usd": Decimal("0"),
        }

    # Serie temporal + filas detalladas para Excel
    serie_map: dict[str, dict[str, Any]] = {}
    filas_excel_detalladas: list[dict[str, Any]] = []

    total_vendido = Decimal("0")
    total_unidades = 0
    total_comisiones = Decimal("0")

    for v in ventas_filtradas:
        v_promo = _q2(v.total_promo_usd or 0)
        v_regular = _q2(v.total_regular_usd or 0)
        origen_v = (getattr(v, "origen_venta", OrigenVenta.PASILLO.value) or OrigenVenta.PASILLO.value).upper()
        pct_com = _porcentaje_comision_venta(v.asesor, origen_v)

        # Base comisionable excluyendo SERVICIO
        base_comisionable = Decimal("0")
        unids_vta = 0
        for d in v.detalles:
            es_serv = d.articulo is not None and d.articulo.tipo == TipoArticulo.SERVICIO.value
            unids_vta += int(d.cantidad or 1)
            if not es_serv:
                p_u = Decimal(d.precio_pactado_usd) if d.precio_pactado_usd is not None else Decimal(d.precio_promo_usd or 0)
                base_comisionable += p_u * int(d.cantidad or 1)
        if base_comisionable == Decimal("0") and v_promo > 0:
            base_comisionable = v_promo
        comision_vta = _q2(base_comisionable * pct_com)

        total_vendido += v_promo
        total_unidades += unids_vta
        total_comisiones += comision_vta

        # Acumular por asesor
        aid = v.asesor_id or 0
        if aid not in asesor_stats:
            asesor_stats[aid] = {
                "asesor_id": aid,
                "nombre": v.asesor.nombre if v.asesor else "Tienda (Sin Asesor)",
                "rol": v.asesor.rol if v.asesor else "TIENDA",
                "equipo_id": v.asesor.equipo_venta_id if v.asesor else None,
                "equipo_nombre": (
                    v.asesor.equipo_venta.nombre
                    if v.asesor and v.asesor.equipo_venta
                    else "Sin Equipo"
                ),
                "sucursal_id": v.sucursal_id,
                "sucursal_nombre": v.sucursal.nombre if v.sucursal else "Tienda",
                "cantidad_ventas": 0,
                "unidades": 0,
                "vendido_usd": Decimal("0"),
                "meta_usd": (
                    Decimal(getattr(v.asesor, "meta_mensual_usd", 0) or 0)
                    if v.asesor and not es_vista_hoy
                    else Decimal("0")
                ),
                "comision_usd": Decimal("0"),
                "ventas_pasillo": 0,
                "ventas_lead": 0,
            }
        st_a = asesor_stats[aid]
        st_a["cantidad_ventas"] += 1
        st_a["unidades"] += unids_vta
        st_a["vendido_usd"] += v_promo
        st_a["comision_usd"] += comision_vta
        if origen_v == OrigenVenta.LEAD.value:
            st_a["ventas_lead"] += 1
        else:
            st_a["ventas_pasillo"] += 1

        # Acumular por equipo
        eq_id_v = v.asesor.equipo_venta_id if v.asesor else None
        if eq_id_v is not None and eq_id_v in equipo_stats:
            st_e = equipo_stats[eq_id_v]
            st_e["vendido_usd"] += v_promo
            st_e["cantidad_ventas"] += 1
            st_e["unidades"] += unids_vta
            st_e["comisiones_usd"] += comision_vta

        # Serie temporal
        hora_exacta, hora_bucket = _hora_caracas_dt(v.creado_en)
        clave_serie = hora_bucket if es_vista_hoy else v.fecha.isoformat()
        if clave_serie not in serie_map:
            serie_map[clave_serie] = {"etiqueta": clave_serie, "vendido_usd": Decimal("0"), "cantidad_ventas": 0}
        serie_map[clave_serie]["vendido_usd"] += v_promo
        serie_map[clave_serie]["cantidad_ventas"] += 1

        # Filas detalladas para Excel
        metodos_pago = ", ".join(
            dict.fromkeys(
                p.instrumento.nombre for p in v.pagos if not p.anulado and p.instrumento is not None
            )
        ) or "—"
        eq_nom_v = (
            v.asesor.equipo_venta.nombre
            if v.asesor and v.asesor.equipo_venta
            else "Sin Equipo"
        )
        for d in v.detalles:
            sku_o_desc = d.descripcion or (d.equipo.modelo if d.equipo else "Producto")
            if d.articulo and d.articulo.sku:
                sku_o_desc = f"{d.articulo.sku} · {sku_o_desc}"
            p_promo_item = _q2(
                (Decimal(d.precio_pactado_usd) if d.precio_pactado_usd is not None else Decimal(d.precio_promo_usd or 0))
                * int(d.cantidad or 1)
            )
            p_reg_item = _q2(Decimal(d.precio_regular_usd or 0) * int(d.cantidad or 1))
            es_serv = d.articulo is not None and d.articulo.tipo == TipoArticulo.SERVICIO.value
            pct_item = Decimal("0") if es_serv else pct_com
            com_item = _q2(p_promo_item * pct_item)
            filas_excel_detalladas.append(
                {
                    "fecha": v.fecha.isoformat(),
                    "hora": hora_exacta,
                    "sede": v.sucursal.nombre if v.sucursal else "Tienda",
                    "numero_nota": v.numero_venta,
                    "equipo": eq_nom_v,
                    "asesor": v.asesor.nombre if v.asesor else "Tienda",
                    "cliente": v.cliente.nombre if v.cliente else "Cliente general",
                    "producto_sku": sku_o_desc,
                    "serial": d.equipo.serial if d.equipo else "—",
                    "tipo_venta": "Lead" if origen_v == OrigenVenta.LEAD.value else "Pasillo",
                    "precio_venta_usd": _r2(p_reg_item if v.es_cashea else p_promo_item),
                    "precio_promo_usd": _r2(p_promo_item),
                    "pct_comision": float(pct_item),
                    "comision_usd": _r2(com_item),
                    "metodo_pago": metodos_pago,
                    "estado": v.estado,
                }
            )

    # Construir salidas ordenadas
    equipos_out: list[dict[str, Any]] = []
    meta_global = Decimal("0")
    for eq_id, st_e in sorted(equipo_stats.items(), key=lambda x: x[0]):
        meta_e = st_e["meta_usd"]
        vend_e = st_e["vendido_usd"]
        meta_global += meta_e
        cump = float(_q2((vend_e / meta_e) * Decimal("100"))) if meta_e > 0 else 0.0
        falt = max(Decimal("0"), meta_e - vend_e)
        equipos_out.append(
            {
                "equipo_id": eq_id,
                "nombre": st_e["nombre"],
                "vendido_usd": _r2(vend_e),
                "meta_usd": _r2(meta_e),
                "cumplimiento_pct": cump,
                "faltante_usd": _r2(falt),
                "cantidad_ventas": st_e["cantidad_ventas"],
                "unidades": st_e["unidades"],
                "cantidad_asesores": st_e["cantidad_asesores"],
                "comisiones_usd": _r2(st_e["comisiones_usd"]),
            }
        )

    # Calcular Comisión de Liderazgo (ej. 2% sobre ventas de los demás asesores, sin duplicar sobre ventas propias)
    from app.servicios.nomina_calculo import obtener_tasa_liderazgo_empleado

    lideres_activos = [
        u
        for u in bd.query(Usuario).options(joinedload(Usuario.equipo_venta), joinedload(Usuario.sucursal)).filter(Usuario.activo.is_(True)).all()
        if obtener_tasa_liderazgo_empleado(u) > Decimal("0")
    ]
    base_com_por_asesor: dict[int, Decimal] = {}
    for v in ventas_filtradas:
        if v.asesor_id is None:
            continue
        v_p = _q2(v.total_promo_usd or 0)
        b_c = Decimal("0")
        for d in v.detalles:
            es_s = d.articulo is not None and d.articulo.tipo == TipoArticulo.SERVICIO.value
            if not es_s:
                p_u = Decimal(d.precio_pactado_usd) if d.precio_pactado_usd is not None else Decimal(d.precio_promo_usd or 0)
                b_c += p_u * int(d.cantidad or 1)
        if b_c == Decimal("0") and v_p > 0:
            b_c = v_p
        if b_c > 0:
            base_com_por_asesor[v.asesor_id] = base_com_por_asesor.get(v.asesor_id, Decimal("0")) + b_c

    liderazgo_por_uid: dict[int, tuple[Decimal, Decimal, Decimal]] = {}
    for lid in lideres_activos:
        tasa_lid = obtener_tasa_liderazgo_empleado(lid)
        base_lid = sum(
            (val for aid_o, val in base_com_por_asesor.items() if aid_o != lid.id),
            Decimal("0"),
        )
        com_lid = _q2(base_lid * tasa_lid) if base_lid > 0 else Decimal("0")
        liderazgo_por_uid[lid.id] = (tasa_lid, base_lid, com_lid)
        if com_lid > 0:
            total_comisiones += com_lid
            if lid.id not in asesor_stats:
                asesor_stats[lid.id] = {
                    "asesor_id": lid.id,
                    "nombre": lid.nombre,
                    "rol": lid.rol,
                    "equipo_id": lid.equipo_venta_id,
                    "equipo_nombre": lid.equipo_venta.nombre if lid.equipo_venta else "Sin Equipo",
                    "sucursal_id": lid.sucursal_id,
                    "sucursal_nombre": lid.sucursal.nombre if lid.sucursal else "Tienda",
                    "cantidad_ventas": 0,
                    "unidades": 0,
                    "vendido_usd": Decimal("0"),
                    "meta_usd": Decimal(getattr(lid, "meta_mensual_usd", 0) or 0) if not es_vista_hoy else Decimal("0"),
                    "comision_usd": Decimal("0"),
                    "ventas_pasillo": 0,
                    "ventas_lead": 0,
                }

    asesores_out: list[dict[str, Any]] = []
    for st_a in sorted(asesor_stats.values(), key=lambda x: (-float(x["vendido_usd"]), x["nombre"])):
        meta_a = st_a["meta_usd"]
        vend_a = st_a["vendido_usd"]
        cump_a = float(_q2((vend_a / meta_a) * Decimal("100"))) if meta_a > 0 else 0.0
        falt_a = max(Decimal("0"), meta_a - vend_a)
        tasa_l, base_l, com_l = liderazgo_por_uid.get(st_a["asesor_id"], (Decimal("0"), Decimal("0"), Decimal("0")))
        com_propia = st_a["comision_usd"]
        com_total_a = com_propia + com_l
        asesores_out.append(
            {
                "asesor_id": st_a["asesor_id"],
                "nombre": st_a["nombre"],
                "rol": st_a["rol"],
                "equipo_id": st_a["equipo_id"],
                "equipo_nombre": st_a["equipo_nombre"],
                "sucursal_id": st_a["sucursal_id"],
                "sucursal_nombre": st_a["sucursal_nombre"],
                "cantidad_ventas": st_a["cantidad_ventas"],
                "unidades": st_a["unidades"],
                "vendido_usd": _r2(vend_a),
                "meta_usd": _r2(meta_a),
                "cumplimiento_pct": cump_a,
                "faltante_usd": _r2(falt_a),
                "comision_propia_usd": _r2(com_propia),
                "porcentaje_liderazgo": float((tasa_l * Decimal("100")).quantize(Decimal("0.01"))),
                "base_liderazgo_usd": _r2(base_l),
                "comision_liderazgo_usd": _r2(com_l),
                "comision_usd": _r2(com_total_a),
                "ventas_pasillo": st_a["ventas_pasillo"],
                "ventas_lead": st_a["ventas_lead"],
            }
        )

    cant_v = len(ventas_filtradas)
    ticket_prom = _q2(total_vendido / Decimal(cant_v)) if cant_v > 0 else Decimal("0")
    cump_global = float(_q2((total_vendido / meta_global) * Decimal("100"))) if meta_global > 0 else 0.0

    serie_out = [
        {
            "etiqueta": k,
            "vendido_usd": _r2(v["vendido_usd"]),
            "cantidad_ventas": v["cantidad_ventas"],
        }
        for k, v in sorted(serie_map.items(), key=lambda x: x[0])
    ]

    return {
        "kpis": {
            "total_vendido_usd": _r2(total_vendido),
            "meta_global_usd": _r2(meta_global),
            "cumplimiento_pct": cump_global,
            "faltante_usd": _r2(max(Decimal("0"), meta_global - total_vendido)),
            "cantidad_ventas": cant_v,
            "unidades_vendidas": total_unidades,
            "ticket_promedio_usd": _r2(ticket_prom),
            "comisiones_totales_usd": _r2(total_comisiones),
            "actualizado_a": _ahora_caracas().isoformat(),
            "fecha_inicio": f_ini.isoformat(),
            "fecha_fin": f_fin.isoformat(),
            "es_vista_hoy": es_vista_hoy,
        },
        "equipos": equipos_out,
        "asesores": asesores_out,
        "serie_temporal": serie_out,
        "filtros_disponibles": {
            "equipos": [{"id": e.id, "nombre": e.nombre} for e in equipos_lista],
            "sucursales": [{"id": s.id, "nombre": s.nombre} for s in sucursales],
            "asesores": [{"id": u.id, "nombre": u.nombre} for u in asesores_q],
        },
        "_filas_excel_detalladas": filas_excel_detalladas,
    }


@enrutador.get("/dashboard-vivo")
def obtener_dashboard_ventas_vivo(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    equipo_id: int | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    asesor_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_VENTAS_VIVO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Devuelve KPIs globales, comparativa de Equipos, Tabla Dinámica por Asesor y serie temporal en vivo."""
    datos = _calcular_datos_ventas_vivo(bd, fecha_inicio, fecha_fin, equipo_id, sucursal_id, asesor_id)
    datos.pop("_filas_excel_detalladas", None)
    return datos


# =============================================================================
# 3. REPORTE EXCEL DETALLADO DE VENTAS Y COMISIONES (.xlsx)
# =============================================================================


def _estilizar_hoja(ws: Any, anchos: list[int]) -> None:
    fill_hdr = PatternFill(start_color="003566", end_color="003566", fill_type="solid")
    font_hdr = Font(color="FFFFFF", bold=True, size=10)
    for col_idx, cell in enumerate(ws[1], start=1):
        cell.fill = fill_hdr
        cell.font = font_hdr
        cell.alignment = Alignment(horizontal="center", vertical="center")
        if col_idx <= len(anchos):
            ws.column_dimensions[get_column_letter(col_idx)].width = anchos[col_idx - 1]
    ws.auto_filter.ref = ws.dimensions
    ws.freeze_panes = "A2"


@enrutador.get("/reporte-excel")
def descargar_reporte_excel_ventas_comisiones(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    equipo_id: int | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    asesor_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_VENTAS_VIVO)),
    bd: Session = Depends(obtener_bd),
) -> StreamingResponse:
    """Genera reporte_ventas_comisiones_AAAA-MM-DD.xlsx con 3 pestañas: Ventas_Detalladas, Resumen_Asesores, Resumen_Equipos."""
    datos = _calcular_datos_ventas_vivo(bd, fecha_inicio, fecha_fin, equipo_id, sucursal_id, asesor_id)
    filas_det = datos["_filas_excel_detalladas"]
    asesores = datos["asesores"]
    equipos = datos["equipos"]

    wb = Workbook()

    # Pestaña 1: Ventas_Detalladas
    ws1 = wb.active
    ws1.title = "Ventas_Detalladas"
    ws1.append(
        [
            "Fecha",
            "Hora",
            "Sede",
            "# Nota",
            "Equipo",
            "Asesor",
            "Cliente",
            "Producto / SKU",
            "Serial",
            "Tipo Venta",
            "Precio Venta USD",
            "Precio Promo USD",
            "% Comisión",
            "Monto Comisión USD",
            "Método de Pago",
            "Estado",
        ]
    )
    for f in filas_det:
        ws1.append(
            [
                f["fecha"],
                f["hora"],
                f["sede"],
                f["numero_nota"],
                f["equipo"],
                f["asesor"],
                f["cliente"],
                f["producto_sku"],
                f["serial"],
                f["tipo_venta"],
                f["precio_venta_usd"],
                f["precio_promo_usd"],
                f["pct_comision"],
                f["comision_usd"],
                f["metodo_pago"],
                f["estado"],
            ]
        )
    for row in ws1.iter_rows(min_row=2):
        row[10].number_format = "$#,##0.00"
        row[11].number_format = "$#,##0.00"
        row[12].number_format = "0.0%"
        row[13].number_format = "$#,##0.00"
    _estilizar_hoja(ws1, [12, 8, 18, 12, 14, 22, 22, 32, 18, 12, 16, 16, 12, 18, 22, 12])

    # Pestaña 2: Resumen_Asesores
    ws2 = wb.create_sheet("Resumen_Asesores")
    ws2.append(
        [
            "Asesor",
            "Equipo",
            "Sede",
            "Ventas",
            "Unidades",
            "Vendido USD",
            "Meta USD",
            "% Cumplimiento",
            "Comisión Propia USD",
            "Comisión Liderazgo USD",
            "Total Comisiones USD",
        ]
    )
    for a in asesores:
        ws2.append(
            [
                a["nombre"],
                a["equipo_nombre"],
                a["sucursal_nombre"],
                a["cantidad_ventas"],
                a["unidades"],
                a["vendido_usd"],
                a["meta_usd"],
                round(a["cumplimiento_pct"] / 100.0, 4),
                a.get("comision_propia_usd", a["comision_usd"]),
                a.get("comision_liderazgo_usd", 0.0),
                a["comision_usd"],
            ]
        )
    for row in ws2.iter_rows(min_row=2):
        row[5].number_format = "$#,##0.00"
        row[6].number_format = "$#,##0.00"
        row[7].number_format = "0.0%"
        row[8].number_format = "$#,##0.00"
        row[9].number_format = "$#,##0.00"
        row[10].number_format = "$#,##0.00"
    _estilizar_hoja(ws2, [24, 16, 18, 10, 10, 16, 16, 16, 18, 20, 20])

    # Pestaña 3: Resumen_Equipos
    ws3 = wb.create_sheet("Resumen_Equipos")
    ws3.append(
        [
            "Equipo",
            "Asesores",
            "Ventas",
            "Unidades",
            "Vendido USD",
            "Meta USD",
            "% Cumplimiento",
            "Faltante USD",
            "Total Comisiones USD",
        ]
    )
    for e in equipos:
        ws3.append(
            [
                e["nombre"],
                e["cantidad_asesores"],
                e["cantidad_ventas"],
                e["unidades"],
                e["vendido_usd"],
                e["meta_usd"],
                round(e["cumplimiento_pct"] / 100.0, 4),
                e["faltante_usd"],
                e["comisiones_usd"],
            ]
        )
    for row in ws3.iter_rows(min_row=2):
        row[4].number_format = "$#,##0.00"
        row[5].number_format = "$#,##0.00"
        row[6].number_format = "0.0%"
        row[7].number_format = "$#,##0.00"
        row[8].number_format = "$#,##0.00"
    _estilizar_hoja(ws3, [18, 12, 10, 10, 16, 16, 16, 16, 20])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    fecha_etiqueta = obtener_fecha_hoy().isoformat()
    filename = f"reporte_ventas_comisiones_{fecha_etiqueta}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
