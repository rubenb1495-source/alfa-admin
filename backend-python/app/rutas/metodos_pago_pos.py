"""Panel de Configuración de Métodos de Pago para POS (Admin + POS + Validación de Ventas)."""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.base_datos import obtener_bd
from app.modelos import RolUsuario, Sucursal, Usuario
from app.modelos_admin import AuditLog
from app.modelos_finanzas import InstrumentoFinanciero
from app.seguridad import ROLES_ADMINISTRATIVOS, obtener_usuario_actual, requerir_roles
from app.semilla_finanzas import CAJAS_Y_BANCOS_OFICIALES_ALFA


enrutador = APIRouter(prefix="/api", tags=["Métodos de Pago POS"])

_CODIGO_POR_NOMBRE: dict[str, str] = {
    nombre.upper(): cod for (cod, nombre, *_rest) in CAJAS_Y_BANCOS_OFICIALES_ALFA
}

ROLES_POS_FACTURACION = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.DIRECTOR,
    RolUsuario.LIDER_VENTAS,
    RolUsuario.ENCARGADO_TIENDA,
    RolUsuario.LIDER,
    RolUsuario.ASESORA,
    RolUsuario.TECNICO,
)


def _codigo_cuenta_inst(inst: InstrumentoFinanciero) -> str:
    nom = (inst.nombre or "").strip().upper()
    if nom in _CODIGO_POR_NOMBRE:
        return _CODIGO_POR_NOMBRE[nom]
    if "CASHEA" in nom:
        return "CASHEA"
    if "PARTE DE PAGO" in nom:
        return "PARTE-PAGO"
    if "CUENTA POR COBRAR" in nom:
        return "CXC"
    return f"INST-{inst.id}"


def _normalizar_sedes_permitidas(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        txt = raw.strip()
        if not txt:
            return []
        try:
            parsed = json.loads(txt)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()]
        except Exception:
            return [x.strip() for x in txt.split(",") if x.strip()]
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    return []


def sede_permitida_en_pos(
    sedes_permitidas: list[str],
    sucursal_id: int | None,
    sucursales_map: dict[int, Sucursal],
) -> bool:
    """Devuelve True si el instrumento está habilitado para la sucursal dada.
    Si sedes_permitidas está vacío/None, aplica a TODAS las sedes."""
    if not sedes_permitidas:
        return True
    if sucursal_id is None:
        return True
    suc = sucursales_map.get(sucursal_id)
    claves_sede: set[str] = {str(sucursal_id), f"SEDE-{sucursal_id:02d}"}
    if suc is not None:
        claves_sede.add((suc.nombre or "").strip().upper())
        # Compatibilidad con alias SEDE-01 (Local T38), SEDE-02 (Local V30-V31), etc.
        nom_up = (suc.nombre or "").strip().upper()
        if "T38" in nom_up:
            claves_sede.add("SEDE-01")
        if "V30" in nom_up or "V31" in nom_up:
            claves_sede.add("SEDE-02")
        if "GUAPARO" in nom_up or "ALMAC" in nom_up:
            claves_sede.add("ALMACEN")
            claves_sede.add("SEDE-00")

    sedes_norm = {s.strip().upper() for s in sedes_permitidas if s and s.strip()}
    if "TODAS" in sedes_norm or "ALL" in sedes_norm or "*" in sedes_norm:
        return True
    return bool(claves_sede & sedes_norm)


def _serializar_admin(inst: InstrumentoFinanciero) -> dict[str, Any]:
    sedes = _normalizar_sedes_permitidas(getattr(inst, "sedes_permitidas_pos", None))
    return {
        "id": inst.id,
        "codigo_cuenta": _codigo_cuenta_inst(inst),
        "nombre": inst.nombre,
        "nombre_pos": inst.nombre_pos or inst.nombre,
        "nombre_pos_custom": inst.nombre_pos,
        "moneda": inst.moneda,
        "tipo_precio": inst.tipo_precio,
        "tipo_instrumento": inst.tipo_instrumento or "",
        "cuenta_contable": inst.cuenta_contable or "",
        "sucursal_id": inst.sucursal_id,
        "activo": bool(inst.activo),
        "visible_en_pos": bool(getattr(inst, "visible_en_pos", True)),
        "orden_pos": int(getattr(inst, "orden_pos", 100) or 100),
        "sedes_permitidas_pos": sedes,
        "requiere_verificacion": bool(inst.requiere_verificacion),
        "liquida_en_bs": bool(inst.liquida_en_bs),
        "requiere_referencia": bool(getattr(inst, "requiere_referencia", False)),
        "requiere_titular": bool(getattr(inst, "requiere_titular", False)),
        "requiere_orden_cashea": bool(getattr(inst, "requiere_orden_cashea", False)),
        "permite_vuelto_bs": bool(getattr(inst, "permite_vuelto_bs", False)),
        "datos_pago_cliente": getattr(inst, "datos_pago_cliente", None) or "",
    }


def _serializar_pos_seguro(inst: InstrumentoFinanciero) -> dict[str, Any]:
    """Payload seguro para el POS (sin saldos bancarios ni cuenta contable)."""
    return {
        "id": inst.id,
        "codigo_cuenta": _codigo_cuenta_inst(inst),
        "nombre": inst.nombre_pos or inst.nombre,
        "nombre_pos": inst.nombre_pos or inst.nombre,
        "moneda": inst.moneda,
        "tipo_precio": inst.tipo_precio,
        "tipo_instrumento": inst.tipo_instrumento or "",
        "requiere_verificacion": bool(inst.requiere_verificacion),
        "liquida_en_bs": bool(inst.liquida_en_bs),
        "orden_pos": int(getattr(inst, "orden_pos", 100) or 100),
        "requiere_referencia": bool(getattr(inst, "requiere_referencia", False)),
        "requiere_titular": bool(getattr(inst, "requiere_titular", False)),
        "requiere_orden_cashea": bool(getattr(inst, "requiere_orden_cashea", False)),
        "permite_vuelto_bs": bool(getattr(inst, "permite_vuelto_bs", False)),
        "datos_pago_cliente": getattr(inst, "datos_pago_cliente", None) or "",
        "activo": bool(inst.activo),
    }


class ConfigMetodoPagoPosEntrada(BaseModel):
    visible_en_pos: bool | None = None
    nombre_pos: str | None = Field(default=None, max_length=120)
    orden_pos: int | None = Field(default=None, ge=0, le=10000)
    sedes_permitidas_pos: list[str] | None = None
    requiere_referencia: bool | None = None
    requiere_titular: bool | None = None
    requiere_orden_cashea: bool | None = None
    permite_vuelto_bs: bool | None = None
    datos_pago_cliente: str | None = Field(default=None, max_length=2000)


class ReordenarMetodosPosEntrada(BaseModel):
    ids_ordenados: list[int] = Field(min_length=1)


@enrutador.get("/admin/metodos-pago-pos")
def listar_metodos_pago_pos_admin(
    _usuario: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Lista todas las cuentas activas de Tesorería + Cashea/POS con su configuración POS."""
    instrumentos = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.activo.is_(True))
        .order_by(InstrumentoFinanciero.orden_pos.asc(), InstrumentoFinanciero.id.asc())
        .all()
    )
    sucursales = bd.query(Sucursal).order_by(Sucursal.id.asc()).all()
    return {
        "total": len(instrumentos),
        "visibles_en_pos": sum(1 for i in instrumentos if bool(getattr(i, "visible_en_pos", True))),
        "sucursales": [{"id": s.id, "nombre": s.nombre} for s in sucursales],
        "metodos": [_serializar_admin(i) for i in instrumentos],
    }


@enrutador.patch("/admin/metodos-pago-pos/reordenar")
def reordenar_metodos_pago_pos(
    datos: ReordenarMetodosPosEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Actualiza orden_pos en bloque según el nuevo orden enviado por Administración."""
    instrumentos = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.id.in_(datos.ids_ordenados))
        .all()
    )
    inst_map = {i.id: i for i in instrumentos}
    actualizados = 0
    for idx, iid in enumerate(datos.ids_ordenados, start=1):
        inst = inst_map.get(iid)
        if inst is not None:
            inst.orden_pos = idx * 10
            actualizados += 1

    bd.add(
        AuditLog(
            usuario_id=usuario_actual.id,
            usuario_nombre=usuario_actual.nombre,
            rol=usuario_actual.rol,
            modulo="TESORERIA_POS",
            accion="CONFIG_METODO_PAGO_POS",
            entidad_id="REORDENAR",
            datos_nuevos_json=json.dumps(
                {"ids_ordenados": datos.ids_ordenados, "actualizados": actualizados},
                ensure_ascii=False,
            ),
        )
    )
    bd.commit()
    return {"ok": True, "actualizados": actualizados}


@enrutador.patch("/admin/metodos-pago-pos/{instrumento_id}")
def actualizar_metodo_pago_pos(
    instrumento_id: int,
    datos: ConfigMetodoPagoPosEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Actualiza configuración POS de una caja/banco sin afectar Tesorería, Contabilidad ni historial."""
    inst = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.id == instrumento_id).first()
    if inst is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Instrumento financiero no encontrado.",
        )

    anterior = _serializar_admin(inst)

    if datos.visible_en_pos is not None:
        inst.visible_en_pos = bool(datos.visible_en_pos)
    if datos.nombre_pos is not None:
        limpio = datos.nombre_pos.strip()
        inst.nombre_pos = limpio if limpio else None
    if datos.orden_pos is not None:
        inst.orden_pos = int(datos.orden_pos)
    if datos.sedes_permitidas_pos is not None:
        sedes_limpias = [s.strip() for s in datos.sedes_permitidas_pos if s and s.strip()]
        inst.sedes_permitidas_pos = sedes_limpias if sedes_limpias else None
    if datos.requiere_referencia is not None:
        inst.requiere_referencia = bool(datos.requiere_referencia)
    if datos.requiere_titular is not None:
        inst.requiere_titular = bool(datos.requiere_titular)
    if datos.requiere_orden_cashea is not None:
        inst.requiere_orden_cashea = bool(datos.requiere_orden_cashea)
    if datos.permite_vuelto_bs is not None:
        inst.permite_vuelto_bs = bool(datos.permite_vuelto_bs)
    if datos.datos_pago_cliente is not None:
        txt_datos = datos.datos_pago_cliente.strip()
        inst.datos_pago_cliente = txt_datos if txt_datos else None

    nuevo = _serializar_admin(inst)
    bd.add(
        AuditLog(
            usuario_id=usuario_actual.id,
            usuario_nombre=usuario_actual.nombre,
            rol=usuario_actual.rol,
            modulo="TESORERIA_POS",
            accion="CONFIG_METODO_PAGO_POS",
            entidad_id=str(inst.id),
            datos_anteriores_json=json.dumps(anterior, ensure_ascii=False),
            datos_nuevos_json=json.dumps(nuevo, ensure_ascii=False),
        )
    )
    bd.commit()
    bd.refresh(inst)
    return _serializar_admin(inst)


@enrutador.get("/pos/metodos-pago")
def listar_metodos_pago_para_pos(
    sucursal_id: int | None = Query(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_POS_FACTURACION)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    """Devuelve únicamente los métodos habilitados en POS para la sede seleccionada (sin saldos bancarios)."""
    sede_obj = sucursal_id if sucursal_id is not None else usuario_actual.sucursal_id
    sucursales_map = {s.id: s for s in bd.query(Sucursal).all()}

    instrumentos = (
        bd.query(InstrumentoFinanciero)
        .filter(
            InstrumentoFinanciero.activo.is_(True),
            InstrumentoFinanciero.visible_en_pos.is_(True),
        )
        .order_by(InstrumentoFinanciero.orden_pos.asc(), InstrumentoFinanciero.id.asc())
        .all()
    )
    resultado = []
    for inst in instrumentos:
        sedes = _normalizar_sedes_permitidas(getattr(inst, "sedes_permitidas_pos", None))
        if sede_permitida_en_pos(sedes, sede_obj, sucursales_map):
            resultado.append(_serializar_pos_seguro(inst))
    return resultado


def validar_pagos_contra_config_pos(
    bd: Session,
    sucursal_id: int,
    pagos: list[Any],
    numero_orden_cashea: str | None,
    solicita_vuelto_bs: bool,
) -> None:
    """Validación estricta en POST /api/ventas según configuración POS de cada instrumento."""
    if not pagos:
        return

    ids = [p.instrumento_id for p in pagos]
    instrumentos = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.id.in_(ids))
        .all()
    )
    inst_map = {i.id: i for i in instrumentos}
    sucursales_map = {s.id: s for s in bd.query(Sucursal).all()}

    alguno_permite_vuelto = False
    for p in pagos:
        inst = inst_map.get(p.instrumento_id)
        if inst is None:
            continue
        if not bool(getattr(inst, "visible_en_pos", True)):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="El método de pago seleccionado no está habilitado actualmente para esta tienda",
            )
        sedes = _normalizar_sedes_permitidas(getattr(inst, "sedes_permitidas_pos", None))
        if not sede_permitida_en_pos(sedes, sucursal_id, sucursales_map):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="El método de pago seleccionado no está habilitado actualmente para esta tienda",
            )
        if bool(getattr(inst, "requiere_referencia", False)) and not (getattr(p, "referencia", "") or "").strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"El método de pago '{inst.nombre_pos or inst.nombre}' requiere ingresar el número de referencia.",
            )
        if bool(getattr(inst, "requiere_titular", False)) and not (getattr(p, "titular", "") or "").strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"El método de pago '{inst.nombre_pos or inst.nombre}' requiere ingresar el nombre del titular.",
            )
        if bool(getattr(inst, "requiere_orden_cashea", False)) and not (numero_orden_cashea or "").strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"El método de pago '{inst.nombre_pos or inst.nombre}' requiere el N° de Orden Cashea.",
            )
        if bool(getattr(inst, "permite_vuelto_bs", False)):
            alguno_permite_vuelto = True

    if solicita_vuelto_bs and not alguno_permite_vuelto:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Ninguno de los métodos de pago seleccionados tiene habilitado el Vuelto en Bs.",
        )
