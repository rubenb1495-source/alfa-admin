from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.esquemas import (
    SucursalSalida,
    UsuarioActualizarEntrada,
    UsuarioCrearEntrada,
    UsuarioEstadoEntrada,
    UsuarioSalida,
)
from app.modelos import RolUsuario, Sucursal, Usuario
from app.seguridad import (
    ROLES_ADMINISTRATIVOS,
    generar_hash_clave,
    obtener_usuario_actual,
    requerir_roles,
)


enrutador = APIRouter(prefix="/api", tags=["Usuarios y Sucursales"])


@enrutador.get("/sucursales", response_model=list[SucursalSalida])
def listar_sucursales(
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[SucursalSalida]:
    sucursales = bd.query(Sucursal).order_by(Sucursal.id.asc()).all()
    return [SucursalSalida.model_validate(s) for s in sucursales]


@enrutador.get("/usuarios/operativos")
def listar_usuarios_operativos(
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, object]]:
    """Lista todo el personal activo (con o sin acceso al sistema) para selectores del POS y cotizaciones."""
    usuarios = (
        bd.query(Usuario)
        .filter(Usuario.activo.is_(True))
        .order_by(Usuario.nombre.asc(), Usuario.id.asc())
        .all()
    )
    return [
        {
            "id": u.id,
            "nombre": u.nombre,
            "rol": u.rol,
            "modalidad": getattr(u, "modalidad", "PRESENCIAL") or "PRESENCIAL",
            "telefono": getattr(u, "telefono", "") or "",
            "tiene_acceso": bool(getattr(u, "tiene_acceso", True)),
            "es_lider": u.rol == RolUsuario.LIDER.value,
            "es_encargado": u.rol in (RolUsuario.ENCARGADO_TIENDA.value, RolUsuario.LIDER.value),
            "sucursal_id": u.sucursal_id,
        }
        for u in usuarios
    ]


@enrutador.get("/usuarios", response_model=list[UsuarioSalida])
def listar_usuarios(
    rol: RolUsuario | None = Query(default=None),
    activo: bool | None = Query(default=None),
    tiene_acceso: bool | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> list[UsuarioSalida]:
    consulta = bd.query(Usuario).options(joinedload(Usuario.sucursal))
    if rol is not None:
        consulta = consulta.filter(Usuario.rol == rol.value)
    if activo is not None:
        consulta = consulta.filter(Usuario.activo == activo)
    if tiene_acceso is not None:
        consulta = consulta.filter(Usuario.tiene_acceso == tiene_acceso)
    usuarios = consulta.order_by(Usuario.id.asc()).all()
    return [UsuarioSalida.model_validate(u) for u in usuarios]


@enrutador.post("/usuarios", response_model=UsuarioSalida, status_code=status.HTTP_201_CREATED)
def crear_usuario(
    datos: UsuarioCrearEntrada,
    _usuario: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> UsuarioSalida:
    tiene_acceso = bool(datos.tiene_acceso)
    usuario_acceso: str | None = None
    correo_normalizado: str | None = None
    clave_hash: str | None = None

    if tiene_acceso:
        if not datos.clave:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="La contraseña es obligatoria al dar acceso al sistema.",
            )
        usuario_acceso = " ".join((datos.usuario or datos.nombre).split())
        from sqlalchemy import func as sqla_func

        dup_usr = (
            bd.query(Usuario)
            .filter(sqla_func.lower(Usuario.usuario) == usuario_acceso.lower())
            .first()
        )
        if dup_usr is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Ya existe un usuario de acceso con el nombre '{usuario_acceso}'. Elige uno distinto.",
            )
        if datos.correo:
            correo_normalizado = str(datos.correo).strip().lower()
            existente = bd.query(Usuario).filter(Usuario.correo == correo_normalizado).first()
            if existente is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Ya existe un usuario registrado con el correo '{correo_normalizado}'.",
                )
        clave_hash = generar_hash_clave(datos.clave)

    if datos.sucursal_id is not None:
        sucursal = bd.query(Sucursal).filter(Sucursal.id == datos.sucursal_id).first()
        if sucursal is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="La sucursal indicada no existe.",
            )

    debe_cambiar_inicial = (
        bool(datos.debe_cambiar_clave)
        if datos.debe_cambiar_clave is not None
        else tiene_acceso
    )
    from app.servicios.nomina_calculo import (
        normalizar_tasa_liderazgo_entrada,
        tasas_comision_defecto_por_rol,
    )

    def_pasillo, def_leads = tasas_comision_defecto_por_rol(datos.rol.value)
    pasillo_final = datos.comision_pasillo_pct if datos.comision_pasillo_pct is not None else def_pasillo
    leads_final = datos.comision_leads_pct if datos.comision_leads_pct is not None else def_leads
    liderazgo_final = normalizar_tasa_liderazgo_entrada(datos.comision_liderazgo_pct)

    nuevo = Usuario(
        nombre=datos.nombre,
        usuario=usuario_acceso,
        correo=correo_normalizado,
        clave_hash=clave_hash,
        rol=datos.rol.value,
        modalidad=datos.modalidad.value,
        telefono=datos.telefono.strip(),
        cedula=datos.cedula.strip(),
        tiene_acceso=tiene_acceso,
        debe_cambiar_clave=debe_cambiar_inicial,
        sucursal_id=datos.sucursal_id,
        equipo_venta_id=datos.equipo_venta_id,
        meta_mensual_usd=datos.meta_mensual_usd,
        cargo=datos.cargo.strip(),
        salario_base_usd=datos.salario_base_usd,
        bono_alimentacion_usd=datos.bono_alimentacion_usd,
        bonos_fijos_usd=datos.bonos_fijos_usd,
        comision_pasillo_pct=pasillo_final,
        comision_leads_pct=leads_final,
        comision_liderazgo_pct=liderazgo_final,
        activo=True,
    )
    bd.add(nuevo)
    bd.commit()
    bd.refresh(nuevo)

    usuario_completo = (
        bd.query(Usuario)
        .options(joinedload(Usuario.sucursal))
        .filter(Usuario.id == nuevo.id)
        .first()
    )
    return UsuarioSalida.model_validate(usuario_completo)


@enrutador.put("/usuarios/{usuario_id}", response_model=UsuarioSalida)
def actualizar_usuario(
    usuario_id: int,
    datos: UsuarioActualizarEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> UsuarioSalida:
    usuario = (
        bd.query(Usuario)
        .options(joinedload(Usuario.sucursal))
        .filter(Usuario.id == usuario_id)
        .first()
    )
    if usuario is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Colaborador no encontrado.",
        )

    if usuario.id == usuario_actual.id and not datos.tiene_acceso:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No puedes quitar el acceso al sistema a tu propia cuenta activa.",
        )

    if datos.sucursal_id is not None:
        sucursal = bd.query(Sucursal).filter(Sucursal.id == datos.sucursal_id).first()
        if sucursal is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="La sucursal indicada no existe.",
            )

    usuario.nombre = datos.nombre
    usuario.rol = datos.rol.value
    usuario.modalidad = datos.modalidad.value
    usuario.telefono = datos.telefono.strip()
    usuario.cedula = datos.cedula.strip()
    usuario.sucursal_id = datos.sucursal_id
    usuario.equipo_venta_id = datos.equipo_venta_id
    usuario.meta_mensual_usd = datos.meta_mensual_usd
    usuario.tiene_acceso = datos.tiene_acceso
    usuario.cargo = datos.cargo.strip()
    usuario.salario_base_usd = datos.salario_base_usd
    usuario.bono_alimentacion_usd = datos.bono_alimentacion_usd
    usuario.bonos_fijos_usd = datos.bonos_fijos_usd
    from app.servicios.nomina_calculo import normalizar_tasa_liderazgo_entrada

    if datos.comision_pasillo_pct is not None:
        usuario.comision_pasillo_pct = datos.comision_pasillo_pct
    if datos.comision_leads_pct is not None:
        usuario.comision_leads_pct = datos.comision_leads_pct
    usuario.comision_liderazgo_pct = normalizar_tasa_liderazgo_entrada(datos.comision_liderazgo_pct)

    if datos.tiene_acceso:
        from sqlalchemy import func as sqla_func

        usuario_acceso = " ".join((datos.usuario or datos.nombre).split())
        dup_usr = (
            bd.query(Usuario)
            .filter(sqla_func.lower(Usuario.usuario) == usuario_acceso.lower(), Usuario.id != usuario.id)
            .first()
        )
        if dup_usr is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Ya existe otro usuario de acceso con el nombre '{usuario_acceso}'.",
            )
        usuario.usuario = usuario_acceso

        if datos.correo:
            correo_norm = str(datos.correo).strip().lower()
            duplicado = (
                bd.query(Usuario)
                .filter(Usuario.correo == correo_norm, Usuario.id != usuario.id)
                .first()
            )
            if duplicado is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Ya existe otro usuario con el correo '{correo_norm}'.",
                )
            usuario.correo = correo_norm
        else:
            usuario.correo = None

        if datos.clave:
            usuario.clave_hash = generar_hash_clave(datos.clave)
            if usuario.id != usuario_actual.id:
                usuario.debe_cambiar_clave = True
        elif not usuario.clave_hash:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Debes asignar una contraseña inicial (mín. 6 caracteres) al habilitar el acceso por primera vez.",
            )
    else:
        usuario.usuario = None
        usuario.correo = None
        usuario.clave_hash = None

    bd.commit()
    bd.refresh(usuario)
    usuario_actualizado = (
        bd.query(Usuario)
        .options(joinedload(Usuario.sucursal))
        .filter(Usuario.id == usuario.id)
        .first()
    )
    return UsuarioSalida.model_validate(usuario_actualizado)


@enrutador.patch("/usuarios/{usuario_id}/estado", response_model=UsuarioSalida)
def cambiar_estado_usuario(
    usuario_id: int,
    datos: UsuarioEstadoEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> UsuarioSalida:
    usuario = (
        bd.query(Usuario)
        .options(joinedload(Usuario.sucursal))
        .filter(Usuario.id == usuario_id)
        .first()
    )
    if usuario is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Usuario no encontrado.",
        )

    if usuario.id == usuario_actual.id and not datos.activo:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No puedes desactivar tu propia cuenta mientras tienes sesión activa.",
        )

    usuario.activo = datos.activo
    usuario.motivo_estado = datos.motivo
    bd.commit()
    bd.refresh(usuario)
    return UsuarioSalida.model_validate(usuario)


@enrutador.delete("/usuarios/{usuario_id}")
def eliminar_colaborador(
    usuario_id: int,
    motivo: str = Query(default="Eliminado / Baja definitiva", max_length=240),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, object]:
    """Elimina a un colaborador cuando ya no trabaja en la empresa.
    Si no tiene movimientos históricos, lo borra físicamente; si tiene historial (ventas, nómina, auditoría),
    aplica baja definitiva (activo=False, tiene_acceso=False, sin credenciales y fuera de POS/nómina)."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from sqlalchemy.exc import IntegrityError

    usuario = bd.query(Usuario).filter(Usuario.id == usuario_id).first()
    if usuario is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Colaborador no encontrado.",
        )

    if usuario.id == usuario_actual.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No puedes eliminar tu propia cuenta mientras tienes sesión activa.",
        )

    if usuario.rol == RolUsuario.DIRECCION.value and usuario.activo:
        otros_dir = (
            bd.query(Usuario)
            .filter(
                Usuario.rol == RolUsuario.DIRECCION.value,
                Usuario.activo.is_(True),
                Usuario.id != usuario.id,
            )
            .count()
        )
        if otros_dir == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No puedes eliminar la única cuenta activa de Dirección.",
            )

    nombre_colab = usuario.nombre
    try:
        bd.delete(usuario)
        bd.commit()
        return {
            "ok": True,
            "modo": "ELIMINADO_FISICO",
            "usuario_id": usuario_id,
            "mensaje": f"{nombre_colab} fue eliminado permanentemente del sistema.",
        }
    except IntegrityError:
        bd.rollback()
        usuario = bd.query(Usuario).filter(Usuario.id == usuario_id).first()
        if usuario is not None:
            usuario.activo = False
            usuario.tiene_acceso = False
            usuario.clave_hash = None
            usuario.usuario = None
            usuario.correo = None
            if getattr(usuario, "fecha_egreso", None) is None:
                usuario.fecha_egreso = datetime.now(ZoneInfo("America/Caracas")).date()
            usuario.motivo_estado = (motivo or "Eliminado / Baja definitiva").strip()[:240]
            bd.commit()
        return {
            "ok": True,
            "modo": "BAJA_DEFINITIVA",
            "usuario_id": usuario_id,
            "mensaje": (
                f"{nombre_colab} tenía historial registrado (ventas/nómina/auditoría), por lo que "
                "fue dado de baja definitiva: sin acceso al sistema y excluido de POS, metas y nómina."
            ),
        }


@enrutador.post("/usuarios/{usuario_id}/restablecer-clave")
@enrutador.post("/usuarios/{usuario_id}/regenerar-clave")
def restablecer_clave_usuario(
    usuario_id: int,
    payload: dict | None = None,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, object]:
    """Genera una contraseña temporal segura (12 caracteres), desbloquea la cuenta y exige cambio al iniciar sesión."""
    import json
    import secrets
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.modelos_admin import AuditLog
    from app.rutas.recuperacion_clave import SolicitudRecuperacionClave

    usuario = (
        bd.query(Usuario)
        .options(joinedload(Usuario.sucursal))
        .filter(Usuario.id == usuario_id)
        .first()
    )
    if usuario is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Usuario no encontrado.",
        )
    if not getattr(usuario, "tiene_acceso", True):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Este colaborador no tiene acceso al sistema habilitado. Habilita su acceso primero.",
        )

    clave_manual = (payload or {}).get("nueva_clave") if isinstance(payload, dict) else None
    if clave_manual and isinstance(clave_manual, str) and len(clave_manual.strip()) >= 6:
        clave_temporal = clave_manual.strip()
    else:
        alfabeto = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789"
        sufijo = "".join(secrets.choice(alfabeto) for _ in range(6))
        clave_temporal = f"Alfa-{sufijo}!"

    estaba_bloqueada = bool(getattr(usuario, "cuenta_bloqueada", False))
    usuario.clave_hash = generar_hash_clave(clave_temporal)
    usuario.debe_cambiar_clave = True
    usuario.cuenta_bloqueada = False
    usuario.intentos_fallidos = 0
    usuario.fecha_bloqueo = None

    bd.query(SolicitudRecuperacionClave).filter(
        SolicitudRecuperacionClave.usuario_id == usuario.id,
        SolicitudRecuperacionClave.atendida.is_(False),
    ).update({"atendida": True, "usado": True}, synchronize_session=False)

    bd.add(
        AuditLog(
            usuario_id=usuario_actual.id,
            usuario_nombre=usuario_actual.nombre,
            rol=usuario_actual.rol,
            modulo="SEGURIDAD",
            accion="REGENERAR_CLAVE_TEMPORAL",
            entidad_id=str(usuario.id),
            datos_anteriores_json=json.dumps({"cuenta_bloqueada": estaba_bloqueada}, ensure_ascii=False),
            datos_nuevos_json=json.dumps(
                {
                    "usuario_objetivo": usuario.usuario or usuario.nombre,
                    "cuenta_bloqueada": False,
                    "intentos_fallidos": 0,
                    "debe_cambiar_clave": True,
                },
                ensure_ascii=False,
            ),
        )
    )
    bd.commit()

    return {
        "usuario_id": usuario.id,
        "nombre": usuario.nombre,
        "usuario": usuario.usuario or usuario.nombre,
        "correo": usuario.correo,
        "rol": usuario.rol,
        "telefono": usuario.telefono or "",
        "clave_temporal": clave_temporal,
        "debe_cambiar_clave": True,
        "cuenta_bloqueada": False,
        "url_app": "https://alfa-admin-web.vercel.app",
    }


@enrutador.post("/personal/{usuario_id}/desbloquear")
@enrutador.post("/usuarios/{usuario_id}/desbloquear")
def desbloquear_acceso_usuario(
    usuario_id: int,
    payload: dict | None = None,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict:
    """Desbloquea una cuenta bloqueada tras 5 intentos fallidos y opcionalmente asigna clave temporal. Solo ADMIN."""
    import json
    from app.modelos_admin import AuditLog

    usuario = bd.query(Usuario).filter(Usuario.id == usuario_id).first()
    if usuario is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Usuario no encontrado.")

    usuario.cuenta_bloqueada = False
    usuario.intentos_fallidos = 0
    usuario.fecha_bloqueo = None

    clave_asignada: str | None = None
    nueva_clave = (payload or {}).get("nueva_clave_temporal") if isinstance(payload, dict) else None
    if not nueva_clave and isinstance(payload, dict):
        nueva_clave = payload.get("nueva_clave")
    if isinstance(nueva_clave, str) and len(nueva_clave.strip()) >= 6:
        clave_asignada = nueva_clave.strip()
        usuario.clave_hash = generar_hash_clave(clave_asignada)
        usuario.debe_cambiar_clave = True

    bd.add(
        AuditLog(
            usuario_id=usuario_actual.id,
            usuario_nombre=usuario_actual.nombre,
            modulo="SEGURIDAD",
            accion="DESBLOQUEO_ACCESO",
            entidad_id=str(usuario.id),
            datos_anteriores_json=json.dumps({"cuenta_bloqueada": True}, ensure_ascii=False),
            datos_nuevos_json=json.dumps(
                {
                    "cuenta_bloqueada": False,
                    "usuario_desbloqueado": usuario.usuario or usuario.nombre,
                    "clave_temporal_asignada": bool(clave_asignada),
                },
                ensure_ascii=False,
            ),
        )
    )
    bd.commit()

    return {
        "usuario_id": usuario.id,
        "nombre": usuario.nombre,
        "usuario": usuario.usuario or usuario.nombre,
        "cuenta_bloqueada": False,
        "intentos_fallidos": 0,
        "debe_cambiar_clave": bool(usuario.debe_cambiar_clave),
        "clave_temporal": clave_asignada,
        "mensaje": f"Acceso desbloqueado correctamente para {usuario.nombre}.",
    }


# =====================================================================
# CONTROL GRANULAR DE ACCESOS Y PERMISOS POR USUARIO (SOLO DIRECCION)
# =====================================================================

import json as _json_perm  # noqa: E402
from typing import Any as _AnyPerm  # noqa: E402
from pydantic import BaseModel as _BaseModelPerm  # noqa: E402
from app.modelos_admin import AuditLog as _AuditLogPerm  # noqa: E402
from app.utils.permisos import (  # noqa: E402
    CATALOGO_GRUPOS_PERMISOS,
    CONJUNTO_CLAVES_VALIDAS,
    PERMISOS_POR_ROL,
    clave_editar,
    es_cuenta_protegida_direccion,
    normalizar_lista_permisos,
    obtener_permisos_efectivos,
    obtener_permisos_por_defecto_rol,
    parsear_permisos_personalizados,
)


class UsuarioPermisosActualizarEntrada(_BaseModelPerm):
    permisos: list[str] | None = None
    restaurar_defecto: bool = False


@enrutador.get("/usuarios/permisos/catalogo")
def obtener_catalogo_permisos(
    _usuario: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION.value, RolUsuario.ADMINISTRACION.value)),
) -> dict[str, _AnyPerm]:
    return {
        "grupos": CATALOGO_GRUPOS_PERMISOS,
        "plantillas_por_rol": PERMISOS_POR_ROL,
    }


@enrutador.get("/usuarios/permisos")
def listar_permisos_usuarios(
    _usuario: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION.value)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, _AnyPerm]]:
    usuarios = (
        bd.query(Usuario)
        .options(joinedload(Usuario.sucursal))
        .filter(Usuario.activo.is_(True), Usuario.tiene_acceso.is_(True))
        .order_by(Usuario.nombre.asc())
        .all()
    )
    salida = []
    for u in usuarios:
        pers = parsear_permisos_personalizados(getattr(u, "permisos_personalizados", None))
        salida.append(
            {
                "id": u.id,
                "nombre": u.nombre,
                "username": u.usuario,
                "usuario": u.usuario,
                "correo": u.correo,
                "rol": u.rol,
                "sucursal": u.sucursal.nombre if u.sucursal else "Multi-tienda",
                "tiene_acceso_sistema": bool(u.tiene_acceso),
                "es_personalizado": pers is not None,
                "es_cuenta_protegida": es_cuenta_protegida_direccion(u),
                "permisos_rol_defecto": obtener_permisos_por_defecto_rol(u.rol),
                "permisos_efectivos": obtener_permisos_efectivos(u),
            }
        )
    return salida


@enrutador.put("/usuarios/{usuario_id}/permisos")
def actualizar_permisos_usuario(
    usuario_id: int,
    datos: UsuarioPermisosActualizarEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION.value)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, _AnyPerm]:
    usuario = (
        bd.query(Usuario)
        .options(joinedload(Usuario.sucursal))
        .filter(Usuario.id == usuario_id)
        .first()
    )
    if usuario is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Usuario no encontrado.",
        )

    anteriores = obtener_permisos_efectivos(usuario)

    if datos.restaurar_defecto or datos.permisos is None:
        usuario.permisos_personalizados = None
        es_personalizado = False
    else:
        invalidas = [c for c in datos.permisos if c not in CONJUNTO_CLAVES_VALIDAS]
        if invalidas:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Claves de permiso inválidas: {', '.join(invalidas)}",
            )
        limpias = normalizar_lista_permisos(datos.permisos)
        if es_cuenta_protegida_direccion(usuario):
            if "usuarios_permisos" not in limpias:
                limpias.append("usuarios_permisos")
            if clave_editar("usuarios_permisos") not in limpias:
                limpias.append(clave_editar("usuarios_permisos"))
        usuario.permisos_personalizados = limpias
        es_personalizado = True

    nuevos = obtener_permisos_efectivos(usuario)
    bd.add(
        _AuditLogPerm(
            usuario_id=usuario_actual.id,
            usuario_nombre=usuario_actual.nombre,
            rol=usuario_actual.rol,
            modulo="SEGURIDAD",
            accion="ACTUALIZAR_PERMISOS_USUARIO",
            entidad_id=usuario.usuario or usuario.correo or str(usuario.id),
            datos_anteriores_json=_json_perm.dumps({"permisos": anteriores}, ensure_ascii=False),
            datos_nuevos_json=_json_perm.dumps(
                {
                    "es_personalizado": es_personalizado,
                    "permisos": nuevos,
                },
                ensure_ascii=False,
            ),
        )
    )
    bd.commit()
    bd.refresh(usuario)

    return {
        "id": usuario.id,
        "nombre": usuario.nombre,
        "rol": usuario.rol,
        "es_personalizado": es_personalizado,
        "permisos_efectivos": nuevos,
        "mensaje": (
            f"Permisos de {usuario.nombre} restaurados al rol {usuario.rol}."
            if not es_personalizado
            else f"Permisos personalizados de {usuario.nombre} guardados ({len(nuevos)} activos)."
        ),
    }
