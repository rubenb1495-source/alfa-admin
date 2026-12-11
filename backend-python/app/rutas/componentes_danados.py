from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, Usuario
from app.modelos_logistica import (
    ComponenteDanado,
    Equipo,
    EstadoComponenteDanado,
    MovimientoInventario,
    OrigenComponenteDanado,
    TipoMovimientoInventario,
)
def sanear_respuesta_costos(data, _rol=None): return data
from app.rutas.logistica import calcular_stock_componente
from app.rutas.tasas import obtener_fecha_hoy
from app.rutas.ventas import generar_correlativo_corto, obtener_precio_y_costo_articulo
from app.seguridad import obtener_usuario_actual, puede_ver_costos
from app.rutas.administracion import registrar_auditoria as _reg_aud_base
def registrar_auditoria(bd, usuario, modulo, accion, entidad_id, detalle_anterior=None, detalle_nuevo=None):
    _reg_aud_base(bd, usuario, modulo, accion, entidad_id, detalle_anterior or {}, detalle_nuevo or {})

enrutador = APIRouter(prefix="/api/inventario/componentes-danados", tags=["Componentes Dañados"])

ROLES_GESTION_DANADOS: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.LOGISTICA.value,
)

ORIGENES_VALIDOS = {e.value for e in OrigenComponenteDanado}
ESTADOS_VALIDOS = {e.value for e in EstadoComponenteDanado}


class ComponenteDanadoCrearEntrada(BaseModel):
    articulo_id: int | None = None
    descripcion: str = Field(default="", max_length=255)
    sucursal_id: int | None = None
    cantidad: int = Field(default=1, ge=1, le=500)
    origen: str = Field(default=OrigenComponenteDanado.STOCK_DANADO.value)
    estado: str = Field(default=EstadoComponenteDanado.PENDIENTE_REVISION.value)
    motivo_falla: str = Field(min_length=3, max_length=500)
    serial_equipo: str = Field(default="", max_length=100)
    documento_ref: str = Field(default="", max_length=80)
    descontar_stock: bool = False
    costo_unitario_usd: Decimal | None = Field(default=None, ge=Decimal("0"))


class ComponenteDanadoActualizarEntrada(BaseModel):
    estado: str | None = None
    observacion_resolucion: str | None = Field(default=None, max_length=500)
    motivo_falla: str | None = Field(default=None, max_length=500)


def _redondear_usd(valor: Decimal | float | int | None) -> float:
    d = Decimal(str(valor or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return float(d)


def _serializar_danado(item: ComponenteDanado, incluir_costos: bool) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": item.id,
        "codigo": item.codigo,
        "articulo_id": item.articulo_id,
        "descripcion": item.descripcion,
        "sku": item.sku,
        "sucursal_id": item.sucursal_id,
        "sucursal_nombre": item.sucursal.nombre if item.sucursal else f"Sucursal #{item.sucursal_id}",
        "cantidad": item.cantidad,
        "origen": item.origen,
        "estado": item.estado,
        "motivo_falla": item.motivo_falla,
        "observacion_resolucion": item.observacion_resolucion,
        "equipo_id": item.equipo_id,
        "serial_equipo": item.serial_equipo,
        "devolucion_id": item.devolucion_id,
        "documento_ref": item.documento_ref,
        "descontado_stock": bool(item.descontado_stock),
        "registrado_por": item.registrado_por.nombre if item.registrado_por else None,
        "actualizado_por": item.actualizado_por.nombre if item.actualizado_por else None,
        "fecha_registro": item.fecha_registro.isoformat() if item.fecha_registro else None,
        "creado_en": item.creado_en.isoformat() if item.creado_en else None,
        "actualizado_en": item.actualizado_en.isoformat() if item.actualizado_en else None,
    }
    if incluir_costos:
        data["costo_unitario_usd"] = _redondear_usd(item.costo_unitario_usd)
        data["costo_total_usd"] = _redondear_usd(item.costo_total_usd)
    return data


def registrar_componente_danado_interno(
    bd: Session,
    *,
    usuario_id: int,
    sucursal_id: int,
    descripcion: str,
    cantidad: int = 1,
    origen: str = OrigenComponenteDanado.GARANTIA.value,
    estado: str = EstadoComponenteDanado.PENDIENTE_REVISION.value,
    motivo_falla: str = "",
    articulo_id: int | None = None,
    sku: str = "",
    equipo_id: int | None = None,
    serial_equipo: str = "",
    devolucion_id: int | None = None,
    documento_ref: str = "",
    descontado_stock: bool = False,
    costo_unitario_usd: Decimal | None = None,
) -> ComponenteDanado:
    """Crea un registro de ComponenteDanado (usable desde Garantías, Taller o Inventario)."""
    fecha_hoy = obtener_fecha_hoy()
    codigo = generar_correlativo_corto(bd, ComponenteDanado, ComponenteDanado.codigo, "DAN")

    desc_final = (descripcion or "").strip()
    sku_final = (sku or "").strip()
    costo_unit = costo_unitario_usd

    if articulo_id is not None:
        art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == articulo_id).first()
        if art is not None:
            if not desc_final:
                desc_final = art.descripcion
            if not sku_final:
                sku_final = art.sku or ""
            if costo_unit is None:
                _, _, costo_ref = obtener_precio_y_costo_articulo(bd, art.id, fecha_hoy)
                costo_unit = Decimal(str(costo_ref or 0))

    if not desc_final:
        desc_final = "Componente / Accesorio Dañado"

    costo_unit_dec = Decimal(str(costo_unit or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    costo_tot_dec = (costo_unit_dec * Decimal(int(cantidad))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    registro = ComponenteDanado(
        codigo=codigo,
        articulo_id=articulo_id,
        descripcion=desc_final,
        sku=sku_final,
        sucursal_id=sucursal_id,
        cantidad=int(cantidad),
        origen=origen if origen in ORIGENES_VALIDOS else OrigenComponenteDanado.STOCK_DANADO.value,
        estado=estado if estado in ESTADOS_VALIDOS else EstadoComponenteDanado.PENDIENTE_REVISION.value,
        motivo_falla=(motivo_falla or "").strip(),
        observacion_resolucion="",
        equipo_id=equipo_id,
        serial_equipo=(serial_equipo or "").strip().upper(),
        devolucion_id=devolucion_id,
        documento_ref=(documento_ref or "").strip(),
        descontado_stock=bool(descontado_stock),
        costo_unitario_usd=costo_unit_dec,
        costo_total_usd=costo_tot_dec,
        registrado_por_id=usuario_id,
        fecha_registro=fecha_hoy,
    )
    bd.add(registro)
    bd.flush()
    return registro


@enrutador.get("")
def listar_componentes_danados(
    origen: str | None = Query(default=None),
    estado: str | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    buscar: str | None = Query(default=None),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    q = (
        bd.query(ComponenteDanado)
        .options(
            joinedload(ComponenteDanado.sucursal),
            joinedload(ComponenteDanado.registrado_por),
            joinedload(ComponenteDanado.actualizado_por),
        )
        .order_by(ComponenteDanado.id.desc())
    )
    if origen and origen in ORIGENES_VALIDOS:
        q = q.filter(ComponenteDanado.origen == origen)
    if estado and estado in ESTADOS_VALIDOS:
        q = q.filter(ComponenteDanado.estado == estado)
    if sucursal_id is not None:
        q = q.filter(ComponenteDanado.sucursal_id == sucursal_id)
    if buscar and buscar.strip():
        pat = f"%{buscar.strip()}%"
        q = q.filter(
            or_(
                ComponenteDanado.codigo.ilike(pat),
                ComponenteDanado.descripcion.ilike(pat),
                ComponenteDanado.sku.ilike(pat),
                ComponenteDanado.serial_equipo.ilike(pat),
                ComponenteDanado.documento_ref.ilike(pat),
                ComponenteDanado.motivo_falla.ilike(pat),
            )
        )

    filas = q.limit(300).all()
    incluir_costos = puede_ver_costos(usuario_actual.rol)

    por_estado: dict[str, int] = {e.value: 0 for e in EstadoComponenteDanado}
    por_origen: dict[str, int] = {o.value: 0 for o in OrigenComponenteDanado}
    total_unidades = 0
    costo_total = Decimal("0")

    for f in filas:
        total_unidades += int(f.cantidad or 0)
        por_estado[f.estado] = por_estado.get(f.estado, 0) + int(f.cantidad or 0)
        por_origen[f.origen] = por_origen.get(f.origen, 0) + int(f.cantidad or 0)
        if f.estado != EstadoComponenteDanado.RESUELTO_PROVEEDOR.value:
            costo_total += Decimal(str(f.costo_total_usd or 0))

    resumen: dict[str, Any] = {
        "total_registros": len(filas),
        "total_unidades": total_unidades,
        "por_estado": por_estado,
        "por_origen": por_origen,
    }
    if incluir_costos:
        resumen["costo_total_activo_usd"] = _redondear_usd(costo_total)

    respuesta = {
        "resumen": resumen,
        "items": [_serializar_danado(f, incluir_costos) for f in filas],
    }
    return sanear_respuesta_costos(respuesta, usuario_actual.rol)


@enrutador.post("", status_code=status.HTTP_201_CREATED)
def crear_componente_danado(
    datos: ComponenteDanadoCrearEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if datos.origen not in ORIGENES_VALIDOS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Origen inválido. Usa: {', '.join(sorted(ORIGENES_VALIDOS))}.",
        )
    if datos.estado not in ESTADOS_VALIDOS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Estado inválido. Usa: {', '.join(sorted(ESTADOS_VALIDOS))}.",
        )

    sucursal_id = datos.sucursal_id or usuario_actual.sucursal_id
    if not sucursal_id:
        primera_suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
        if not primera_suc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Debe especificar una sucursal.")
        sucursal_id = primera_suc.id

    articulo: CatalogoArticulo | None = None
    if datos.articulo_id is not None:
        articulo = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == datos.articulo_id).first()
        if articulo is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artículo de catálogo no encontrado.")
    elif not datos.descripcion.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Debes seleccionar un componente del catálogo o escribir una descripción.",
        )

    equipo_id: int | None = None
    serial_norm = datos.serial_equipo.strip().upper()
    if serial_norm:
        eq = bd.query(Equipo).filter(Equipo.serial == serial_norm).first()
        if eq is not None:
            equipo_id = eq.id

    # Si se descuenta de stock, validar disponibilidad
    descontado = False
    costo_manual = datos.costo_unitario_usd if puede_ver_costos(usuario_actual.rol) else None

    if datos.descontar_stock and articulo is not None:
        stock_disp = calcular_stock_componente(bd, articulo.id, sucursal_id)
        if stock_disp < datos.cantidad:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Stock insuficiente de '{articulo.descripcion}' en esta sucursal (disponible: {stock_disp}).",
            )
        descontado = True

    registro = registrar_componente_danado_interno(
        bd,
        usuario_id=usuario_actual.id,
        sucursal_id=sucursal_id,
        descripcion=datos.descripcion.strip() or (articulo.descripcion if articulo else ""),
        cantidad=datos.cantidad,
        origen=datos.origen,
        estado=datos.estado,
        motivo_falla=datos.motivo_falla,
        articulo_id=articulo.id if articulo else None,
        sku=articulo.sku if articulo else "",
        equipo_id=equipo_id,
        serial_equipo=serial_norm,
        documento_ref=datos.documento_ref,
        descontado_stock=descontado,
        costo_unitario_usd=costo_manual,
    )

    if descontado and articulo is not None:
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.BAJA.value,
                articulo_id=articulo.id,
                equipo_id=equipo_id,
                sucursal_id=sucursal_id,
                cantidad=-datos.cantidad,
                costo_unitario_usd=registro.costo_unitario_usd,
                documento_ref=registro.codigo,
                motivo=f"Baja a Componentes Dañados ({registro.codigo}): {datos.motivo_falla.strip()}",
                usuario_id=usuario_actual.id,
            )
        )

    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="INVENTARIO",
        accion="COMPONENTE_DANADO_CREAR",
        entidad_id=registro.id,
        detalle_nuevo={
            "codigo": registro.codigo,
            "descripcion": registro.descripcion,
            "cantidad": registro.cantidad,
            "origen": registro.origen,
            "estado": registro.estado,
        },
    )
    bd.commit()
    bd.refresh(registro)
    item = (
        bd.query(ComponenteDanado)
        .options(
            joinedload(ComponenteDanado.sucursal),
            joinedload(ComponenteDanado.registrado_por),
            joinedload(ComponenteDanado.actualizado_por),
        )
        .filter(ComponenteDanado.id == registro.id)
        .first()
    )
    incluir_costos = puede_ver_costos(usuario_actual.rol)
    return sanear_respuesta_costos(_serializar_danado(item or registro, incluir_costos), usuario_actual.rol)


@enrutador.patch("/{danado_id}")
def actualizar_componente_danado(
    danado_id: int,
    datos: ComponenteDanadoActualizarEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if usuario_actual.rol not in ROLES_GESTION_DANADOS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo Dirección, Administración o Logística pueden cambiar el estado/destino de un componente dañado.",
        )

    registro = (
        bd.query(ComponenteDanado)
        .options(
            joinedload(ComponenteDanado.sucursal),
            joinedload(ComponenteDanado.registrado_por),
            joinedload(ComponenteDanado.actualizado_por),
        )
        .filter(ComponenteDanado.id == danado_id)
        .first()
    )
    if registro is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Registro no encontrado.")

    estado_anterior = registro.estado
    if datos.estado is not None:
        if datos.estado not in ESTADOS_VALIDOS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Estado inválido. Usa: {', '.join(sorted(ESTADOS_VALIDOS))}.",
            )
        registro.estado = datos.estado

    if datos.observacion_resolucion is not None:
        registro.observacion_resolucion = datos.observacion_resolucion.strip()
    if datos.motivo_falla is not None and datos.motivo_falla.strip():
        registro.motivo_falla = datos.motivo_falla.strip()

    registro.actualizado_por_id = usuario_actual.id
    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="INVENTARIO",
        accion="COMPONENTE_DANADO_ACTUALIZAR",
        entidad_id=registro.id,
        detalle_anterior={"estado": estado_anterior},
        detalle_nuevo={
            "codigo": registro.codigo,
            "estado": registro.estado,
            "observacion_resolucion": registro.observacion_resolucion,
        },
    )
    bd.commit()
    bd.refresh(registro)
    incluir_costos = puede_ver_costos(usuario_actual.rol)
    return sanear_respuesta_costos(_serializar_danado(registro, incluir_costos), usuario_actual.rol)


@enrutador.delete("/{danado_id}")
def eliminar_componente_danado(
    danado_id: int,
    revertir_stock: bool = Query(default=False),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if usuario_actual.rol not in (RolUsuario.DIRECCION.value, RolUsuario.ADMINISTRACION.value):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo Dirección o Administración pueden eliminar registros de componentes dañados.",
        )

    registro = bd.query(ComponenteDanado).filter(ComponenteDanado.id == danado_id).first()
    if registro is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Registro no encontrado.")

    if revertir_stock and registro.descontado_stock and registro.articulo_id is not None:
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                articulo_id=registro.articulo_id,
                equipo_id=registro.equipo_id,
                sucursal_id=registro.sucursal_id,
                cantidad=registro.cantidad,
                costo_unitario_usd=registro.costo_unitario_usd,
                documento_ref=registro.codigo,
                motivo=f"Reversión por eliminación de componente dañado ({registro.codigo})",
                usuario_id=usuario_actual.id,
            )
        )

    codigo = registro.codigo
    bd.delete(registro)
    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="INVENTARIO",
        accion="COMPONENTE_DANADO_ELIMINAR",
        entidad_id=danado_id,
        detalle_anterior={"codigo": codigo, "revertir_stock": revertir_stock},
    )
    bd.commit()
    return {"ok": True, "codigo": codigo}

