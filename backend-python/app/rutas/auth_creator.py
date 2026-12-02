"""
Acceso Seguro de Propietario / Creador sin Contraseña:
- Método principal: Passkey Biométrico (FaceID / Huella / Windows Hello — WebAuthn)
- Respaldo 2: Magic Link de 1 solo uso (SHA-256, expiración 5 minutos, restringido a CREATOR_EMAIL)

Sin puertas traseras ni claves quemadas: todo depende de CREATOR_EMAIL en variables de entorno.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any
from zoneinfo import ZoneInfo

import jwt
import urllib.request
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.configuracion import configuracion
from app.esquemas import LoginSalida, UsuarioSalida
from app.modelos import AuthMagicLink, RolUsuario, Usuario, UsuarioPasskey
from app.modelos_admin import AuditLog
from app.seguridad import (
    crear_token_acceso,
    obtener_permisos_rol,
    obtener_usuario_actual,
)

enrutador = APIRouter(prefix="/api/auth", tags=["Autenticación sin Contraseña (Passkey / Magic Link)"])

# Caché en memoria como respaldo además del challenge_token JWT efímero (serverless-safe)
_CHALLENGES_MEM: dict[str, tuple[bytes, datetime]] = {}


def _ahora_caracas() -> datetime:
    return datetime.now(ZoneInfo(configuracion.ZONA_HORARIA))


def _ahora_utc() -> datetime:
    return datetime.now(timezone.utc)


def _es_creador(email: str | None) -> bool:
    creator = configuracion.creator_email_efectivo
    if not creator or not email:
        return False
    return email.strip().lower() == creator


def _serializar_usuario(usuario: Usuario) -> UsuarioSalida:
    salida = UsuarioSalida.model_validate(usuario)
    salida.permisos = obtener_permisos_rol(usuario.rol)
    return salida


def _emitir_token_challenge(challenge_bytes: bytes, proposito: str, usuario_id: int | None = None) -> str:
    b64_ch = base64.urlsafe_b64encode(challenge_bytes).decode("ascii").rstrip("=")
    exp = _ahora_utc() + timedelta(minutes=5)
    payload: dict[str, Any] = {
        "ch": b64_ch,
        "prp": proposito,
        "exp": exp,
    }
    if usuario_id is not None:
        payload["uid"] = usuario_id
    token = jwt.encode(payload, configuracion.secreto_jwt_efectivo, algorithm=configuracion.ALGORITMO_JWT)
    _CHALLENGES_MEM[token] = (challenge_bytes, exp)
    return token


def _validar_token_challenge(challenge_token: str, proposito: str, usuario_id: int | None = None) -> bytes:
    if not challenge_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Falta el token de desafío WebAuthn (challenge_token).",
        )
    try:
        payload = jwt.decode(
            challenge_token,
            configuracion.secreto_jwt_efectivo,
            algorithms=[configuracion.ALGORITMO_JWT],
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="El desafío biométrico expiró. Intenta nuevamente.",
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Token de desafío WebAuthn inválido.",
        )
    if payload.get("prp") != proposito:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Propósito de desafío inválido.")
    if usuario_id is not None and payload.get("uid") != usuario_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="El desafío no pertenece a este usuario.")

    b64_ch = str(payload.get("ch") or "")
    pad = "=" * (-len(b64_ch) % 4)
    return base64.urlsafe_b64decode(b64_ch + pad)


def _aplicar_acceso_y_auditoria(
    bd: Session,
    usuario: Usuario,
    accion: str,
    detalles_extra: dict[str, Any] | None = None,
) -> LoginSalida:
    ahora = _ahora_caracas()
    es_creator = _es_creador(usuario.correo)

    if es_creator:
        usuario.rol = RolUsuario.DIRECCION.value
        usuario.intentos_fallidos = 0
        usuario.cuenta_bloqueada = False
        usuario.fecha_bloqueo = None
        usuario.debe_cambiar_clave = False
        usuario.activo = True
        usuario.tiene_acceso = True
    else:
        if not getattr(usuario, "tiene_acceso", True) or not usuario.activo:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Tu cuenta se encuentra desactivada o sin acceso habilitado.",
            )
        if getattr(usuario, "cuenta_bloqueada", False):
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail="Cuenta bloqueada. Contacta a Dirección o Administración.",
            )
        usuario.intentos_fallidos = 0

    usuario.ultimo_acceso_en = ahora
    datos_log = {
        "correo": usuario.correo or "",
        "es_creator": es_creator,
        "ultimo_acceso_en": ahora.isoformat(),
    }
    if detalles_extra:
        datos_log.update(detalles_extra)

    bd.add(
        AuditLog(
            usuario_id=usuario.id,
            usuario_nombre=usuario.nombre,
            rol=usuario.rol,
            modulo="SEGURIDAD",
            accion=accion[:30],
            entidad_id=str(usuario.id),
            datos_anteriores_json="{}",
            datos_nuevos_json=json.dumps(datos_log, ensure_ascii=False),
        )
    )
    bd.commit()
    bd.refresh(usuario)

    token = crear_token_acceso(usuario)
    return LoginSalida(
        token=token,
        access_token=token,
        token_type="bearer",
        debe_cambiar_clave=False if es_creator else bool(getattr(usuario, "debe_cambiar_clave", False)),
        usuario=_serializar_usuario(usuario),
    )


def _obtener_o_crear_usuario_creador(bd: Session, email: str) -> Usuario:
    email_l = email.strip().lower()
    usuario = (
        bd.query(Usuario)
        .options(joinedload(Usuario.sucursal))
        .filter(func.lower(Usuario.correo) == email_l)
        .first()
    )
    if usuario is not None:
        return usuario

    # Crear cuenta de creador automáticamente si CREATOR_EMAIL está autorizado
    usuario = Usuario(
        nombre="Propietario / Dirección",
        usuario=email_l,
        correo=email_l,
        clave_hash=None,
        rol=RolUsuario.DIRECCION.value,
        tiene_acceso=True,
        debe_cambiar_clave=False,
        activo=True,
    )
    bd.add(usuario)
    bd.flush()
    return usuario


# =============================================================================
# 1. PASSKEY BIOMÉTRICO (WebAuthn — FaceID / Huella / Windows Hello)
# =============================================================================


def _exigir_permiso_registro_passkey(usuario: Usuario) -> None:
    if _es_creador(usuario.correo) or usuario.rol == RolUsuario.DIRECCION.value:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Solo el propietario (CREATOR_EMAIL) o Dirección puede registrar dispositivos Passkey.",
    )


class PasskeyRegisterVerifyEntrada(BaseModel):
    challenge_token: str
    credential: dict[str, Any]
    nombre_dispositivo: str = Field(default="Dispositivo Biométrico", max_length=140)


class PasskeyLoginOptionsEntrada(BaseModel):
    email: str | None = None


class PasskeyLoginVerifyEntrada(BaseModel):
    challenge_token: str
    credential: dict[str, Any]


@enrutador.post("/passkey/register/options")
def obtener_opciones_registro_passkey(
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Genera las opciones WebAuthn para registrar un nuevo dispositivo Passkey."""
    from webauthn import generate_registration_options, options_to_json
    from webauthn.helpers import base64url_to_bytes
    from webauthn.helpers.structs import (
        AuthenticatorSelectionCriteria,
        PublicKeyCredentialDescriptor,
        ResidentKeyRequirement,
        UserVerificationRequirement,
    )

    _exigir_permiso_registro_passkey(usuario_actual)

    existentes = (
        bd.query(UsuarioPasskey)
        .filter(UsuarioPasskey.usuario_id == usuario_actual.id)
        .all()
    )
    exclude_creds = []
    for pk in existentes:
        try:
            exclude_creds.append(PublicKeyCredentialDescriptor(id=base64url_to_bytes(pk.credential_id)))
        except Exception:
            continue

    user_name = usuario_actual.correo or usuario_actual.usuario or f"user-{usuario_actual.id}"
    options = generate_registration_options(
        rp_id=configuracion.rp_id_efectivo,
        rp_name="Alfa Importaciones",
        user_id=str(usuario_actual.id).encode("utf-8"),
        user_name=user_name,
        user_display_name=usuario_actual.nombre,
        exclude_credentials=exclude_creds,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.PREFERRED,
            user_verification=UserVerificationRequirement.PREFERRED,
        ),
    )
    challenge_token = _emitir_token_challenge(options.challenge, "PASSKEY_REG", usuario_actual.id)
    return {
        "options": json.loads(options_to_json(options)),
        "challenge_token": challenge_token,
    }


@enrutador.post("/passkey/register/verify", status_code=status.HTTP_201_CREATED)
def verificar_registro_passkey(
    datos: PasskeyRegisterVerifyEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Valida la respuesta WebAuthn del dispositivo y guarda la llave pública en usuario_passkeys."""
    from webauthn import verify_registration_response
    from webauthn.helpers import bytes_to_base64url

    _exigir_permiso_registro_passkey(usuario_actual)
    challenge = _validar_token_challenge(datos.challenge_token, "PASSKEY_REG", usuario_actual.id)

    try:
        verif = verify_registration_response(
            credential=datos.credential,
            expected_challenge=challenge,
            expected_rp_id=configuracion.rp_id_efectivo,
            expected_origin=configuracion.rp_origin_efectivo,
            require_user_verification=False,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"No se pudo verificar el registro Passkey: {exc}",
        )

    cred_id_b64 = bytes_to_base64url(verif.credential_id)
    pub_key_b64 = bytes_to_base64url(verif.credential_public_key)

    duplicada = (
        bd.query(UsuarioPasskey)
        .filter(UsuarioPasskey.credential_id == cred_id_b64)
        .first()
    )
    if duplicada is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Este dispositivo Passkey ya se encuentra registrado.",
        )

    nuevo = UsuarioPasskey(
        usuario_id=usuario_actual.id,
        credential_id=cred_id_b64,
        public_key=pub_key_b64,
        sign_count=int(verif.sign_count or 0),
        nombre_dispositivo=(datos.nombre_dispositivo or "Dispositivo Biométrico").strip()[:140],
        ultimo_uso_en=_ahora_caracas(),
    )
    bd.add(nuevo)
    bd.add(
        AuditLog(
            usuario_id=usuario_actual.id,
            usuario_nombre=usuario_actual.nombre,
            rol=usuario_actual.rol,
            modulo="SEGURIDAD",
            accion="PASSKEY_REGISTRADO",
            entidad_id=str(usuario_actual.id),
            datos_anteriores_json="{}",
            datos_nuevos_json=json.dumps(
                {"nombre_dispositivo": nuevo.nombre_dispositivo, "credential_id": cred_id_b64[:24]},
                ensure_ascii=False,
            ),
        )
    )
    bd.commit()
    bd.refresh(nuevo)

    return {
        "id": nuevo.id,
        "nombre_dispositivo": nuevo.nombre_dispositivo,
        "creado_en": nuevo.creado_en.isoformat() if nuevo.creado_en else None,
        "mensaje": f"Dispositivo '{nuevo.nombre_dispositivo}' registrado correctamente.",
    }


@enrutador.get("/passkey/dispositivos")
def listar_dispositivos_passkey(
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    _exigir_permiso_registro_passkey(usuario_actual)
    filas = (
        bd.query(UsuarioPasskey)
        .filter(UsuarioPasskey.usuario_id == usuario_actual.id)
        .order_by(UsuarioPasskey.id.desc())
        .all()
    )
    return [
        {
            "id": p.id,
            "nombre_dispositivo": p.nombre_dispositivo,
            "sign_count": p.sign_count,
            "creado_en": p.creado_en.isoformat() if p.creado_en else None,
            "ultimo_uso_en": p.ultimo_uso_en.isoformat() if p.ultimo_uso_en else None,
        }
        for p in filas
    ]


@enrutador.delete("/passkey/dispositivos/{dispositivo_id}")
def revocar_dispositivo_passkey(
    dispositivo_id: int,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    _exigir_permiso_registro_passkey(usuario_actual)
    pk = (
        bd.query(UsuarioPasskey)
        .filter(
            UsuarioPasskey.id == dispositivo_id,
            UsuarioPasskey.usuario_id == usuario_actual.id,
        )
        .first()
    )
    if pk is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dispositivo Passkey no encontrado.")

    nombre_disp = pk.nombre_dispositivo
    bd.delete(pk)
    bd.add(
        AuditLog(
            usuario_id=usuario_actual.id,
            usuario_nombre=usuario_actual.nombre,
            rol=usuario_actual.rol,
            modulo="SEGURIDAD",
            accion="PASSKEY_REVOCADO",
            entidad_id=str(dispositivo_id),
            datos_anteriores_json=json.dumps({"nombre_dispositivo": nombre_disp}, ensure_ascii=False),
            datos_nuevos_json="{}",
        )
    )
    bd.commit()
    return {"mensaje": f"Dispositivo '{nombre_disp}' revocado correctamente."}


@enrutador.post("/passkey/login/options")
def obtener_opciones_login_passkey(
    datos: PasskeyLoginOptionsEntrada | None = None,
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Genera las opciones públicas WebAuthn para autenticación biométrica en 1 toque."""
    from webauthn import generate_authentication_options, options_to_json
    from webauthn.helpers import base64url_to_bytes
    from webauthn.helpers.structs import PublicKeyCredentialDescriptor, UserVerificationRequirement

    allow_creds = None
    email_in = (datos.email or "").strip().lower() if datos and datos.email else ""
    if email_in:
        u = bd.query(Usuario).filter(func.lower(Usuario.correo) == email_in).first()
        if u is not None:
            pks = bd.query(UsuarioPasskey).filter(UsuarioPasskey.usuario_id == u.id).all()
            if pks:
                allow_creds = [
                    PublicKeyCredentialDescriptor(id=base64url_to_bytes(p.credential_id))
                    for p in pks
                ]

    options = generate_authentication_options(
        rp_id=configuracion.rp_id_efectivo,
        allow_credentials=allow_creds,
        user_verification=UserVerificationRequirement.PREFERRED,
    )
    challenge_token = _emitir_token_challenge(options.challenge, "PASSKEY_LOGIN")
    return {
        "options": json.loads(options_to_json(options)),
        "challenge_token": challenge_token,
    }


@enrutador.post("/passkey/login/verify", response_model=LoginSalida)
def verificar_login_passkey(
    datos: PasskeyLoginVerifyEntrada,
    bd: Session = Depends(obtener_bd),
):
    """Verifica la firma criptográfica WebAuthn, actualiza sign_count y emite el JWT."""
    from webauthn import verify_authentication_response
    from webauthn.helpers import base64url_to_bytes

    challenge = _validar_token_challenge(datos.challenge_token, "PASSKEY_LOGIN")
    raw_cred_id = str(datos.credential.get("id") or datos.credential.get("rawId") or "").strip()
    if not raw_cred_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credencial Passkey inválida (falta id).",
        )

    passkey = (
        bd.query(UsuarioPasskey)
        .options(joinedload(UsuarioPasskey.usuario).joinedload(Usuario.sucursal))
        .filter(UsuarioPasskey.credential_id == raw_cred_id)
        .first()
    )
    if passkey is None or passkey.usuario is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Dispositivo Passkey no reconocido o revocado.",
        )

    try:
        verif = verify_authentication_response(
            credential=datos.credential,
            expected_challenge=challenge,
            expected_rp_id=configuracion.rp_id_efectivo,
            expected_origin=configuracion.rp_origin_efectivo,
            credential_public_key=base64url_to_bytes(passkey.public_key),
            credential_current_sign_count=int(passkey.sign_count or 0),
            require_user_verification=False,
        )
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Firma biométrica WebAuthn inválida o rechazada.",
        )

    passkey.sign_count = int(verif.new_sign_count or passkey.sign_count)
    passkey.ultimo_uso_en = _ahora_caracas()

    return _aplicar_acceso_y_auditoria(
        bd=bd,
        usuario=passkey.usuario,
        accion="LOGIN_PASSKEY",
        detalles_extra={
            "metodo": "PASSKEY",
            "dispositivo": passkey.nombre_dispositivo,
            "sign_count": passkey.sign_count,
        },
    )


# =============================================================================
# 2. MAGIC LINK DE 1 SOLO USO (Restringido estrictamente a CREATOR_EMAIL)
# =============================================================================


class MagicLinkSolicitarEntrada(BaseModel):
    email: str = Field(min_length=5, max_length=180)


class MagicLinkVerificarEntrada(BaseModel):
    token: str = Field(min_length=16, max_length=512)


def _enviar_correo_magic_link(destino: str, enlace: str) -> None:
    """Envía el enlace mágico usando Resend (RESEND_API_KEY) o SMTP si está configurado."""
    resend_key = (os.getenv("RESEND_API_KEY") or configuracion.RESEND_API_KEY or "").strip()
    remitente = (
        os.getenv("SMTP_FROM")
        or configuracion.SMTP_FROM
        or os.getenv("SMTP_USER")
        or configuracion.SMTP_USER
        or "no-reply@alfaimportaciones.com"
    ).strip()

    asunto = "Enlace de acceso seguro — Alfa Importaciones (expira en 5 min)"
    html = (
        f"<div style='font-family:Arial,sans-serif;max-width:520px;margin:auto;padding:24px;border:1px solid #e2e8f0;border-radius:12px'>"
        f"<h2 style='color:#003566;margin-top:0'>Acceso Seguro sin Contraseña</h2>"
        f"<p style='color:#334155;font-size:14px'>Haz clic en el siguiente botón para ingresar a <b>Alfa Importaciones</b>. "
        f"Este enlace es de <b>un solo uso</b> y expira en <b>5 minutos</b>.</p>"
        f"<p style='margin:24px 0'><a href='{enlace}' style='background:#003566;color:#ffffff;padding:12px 22px;"
        f"border-radius:8px;text-decoration:none;font-weight:bold'>Ingresar a Alfa Importaciones</a></p>"
        f"<p style='color:#64748b;font-size:12px'>Si no solicitaste este enlace, puedes ignorar este correo.</p>"
        f"</div>"
    )

    if resend_key:
        cuerpo = json.dumps(
            {
                "from": remitente,
                "to": [destino],
                "subject": asunto,
                "html": html,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            "https://api.resend.com/emails",
            data=cuerpo,
            headers={
                "Authorization": f"Bearer {resend_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10):
            pass
        return

    smtp_host = (os.getenv("SMTP_HOST") or configuracion.SMTP_HOST or "").strip()
    smtp_user = (os.getenv("SMTP_USER") or configuracion.SMTP_USER or "").strip()
    smtp_pass = (os.getenv("SMTP_PASS") or configuracion.SMTP_PASS or "").strip()
    smtp_port = int(os.getenv("SMTP_PORT") or configuracion.SMTP_PORT or 587)
    if smtp_host and smtp_user and smtp_pass:
        msg = EmailMessage()
        msg["Subject"] = asunto
        msg["From"] = remitente
        msg["To"] = destino
        msg.set_content(f"Tu enlace de acceso (expira en 5 minutos): {enlace}")
        msg.add_alternative(html, subtype="html")
        with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as srv:
            srv.starttls()
            srv.login(smtp_user, smtp_pass)
            srv.send_message(msg)


@enrutador.post("/magic-link/solicitar")
def solicitar_magic_link(
    datos: MagicLinkSolicitarEntrada,
    bd: Session = Depends(obtener_bd),
) -> dict[str, str]:
    """
    Responde siempre 200 OK con mensaje genérico.
    Solo genera token SHA-256 (5 min) y envía correo si email == CREATOR_EMAIL.
    """
    respuesta_generica = {
        "mensaje": "Si el correo está autorizado, recibirás un enlace de acceso en breve."
    }
    email_norm = datos.email.strip().lower()
    if not _es_creador(email_norm):
        return respuesta_generica

    token_plano = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token_plano.encode("utf-8")).hexdigest()
    expira = _ahora_utc() + timedelta(minutes=5)

    bd.add(
        AuthMagicLink(
            email=email_norm,
            token_hash=token_hash,
            expira_en=expira,
            usado=False,
        )
    )
    bd.commit()

    enlace = f"{configuracion.frontend_url_efectivo}/login/magic?token={token_plano}"
    try:
        _enviar_correo_magic_link(email_norm, enlace)
    except Exception:
        # No exponer errores de correo al cliente público
        pass

    return respuesta_generica


@enrutador.post("/magic-link/verificar", response_model=LoginSalida)
def verificar_magic_link(
    datos: MagicLinkVerificarEntrada,
    bd: Session = Depends(obtener_bd),
):
    """Valida el token Magic Link (1 solo uso, <= 5 min), lo marca usado y devuelve JWT."""
    token_hash = hashlib.sha256(datos.token.strip().encode("utf-8")).hexdigest()
    reg = (
        bd.query(AuthMagicLink)
        .filter(AuthMagicLink.token_hash == token_hash)
        .first()
    )
    if reg is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="El enlace mágico es inválido o no existe.",
        )
    if reg.usado:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Este enlace mágico ya fue utilizado. Solicita uno nuevo.",
        )

    ahora_utc = _ahora_utc()
    expira = reg.expira_en
    if expira.tzinfo is None:
        expira = expira.replace(tzinfo=timezone.utc)
    if ahora_utc > expira:
        reg.usado = True
        bd.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="El enlace mágico ha expirado (validez máxima: 5 minutos). Solicita uno nuevo.",
        )

    if not _es_creador(reg.email):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="El correo del enlace mágico no está autorizado como propietario.",
        )

    # Marcar como usado inmediatamente para impedir reutilización
    reg.usado = True
    bd.flush()

    usuario = _obtener_o_crear_usuario_creador(bd, reg.email)
    return _aplicar_acceso_y_auditoria(
        bd=bd,
        usuario=usuario,
        accion="LOGIN_MAGIC_LINK",
        detalles_extra={"metodo": "MAGIC_LINK"},
    )
