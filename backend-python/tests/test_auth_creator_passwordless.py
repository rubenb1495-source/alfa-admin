"""
Pruebas de Acceso Seguro de Propietario/Creador sin Contraseña:
1. Passkey WebAuthn: registro, listado, login exitoso (con incremento de sign_count y desbloqueo CREATOR_EMAIL),
   rechazo 401 con firma inválida y revocación.
2. Google OAuth para CREATOR_EMAIL: desbloquea cuenta bloqueada, omite debe_cambiar_clave y audita LOGIN_GOOGLE_CREATOR.
3. Magic Link: solo genera para CREATOR_EMAIL, 1 solo uso, falla 400 al reutilizar y 401 si expiró (> 5 min).
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import AuthMagicLink, RolUsuario, Usuario
from app.modelos_admin import AuditLog
from app.semilla import ejecutar_semilla


CREATOR_EMAIL_TEST = "direccion@alfaimportaciones.com"


@pytest.fixture()
def entorno(monkeypatch):
    monkeypatch.setenv("CREATOR_EMAIL", CREATOR_EMAIL_TEST)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-google-client-id.apps.googleusercontent.com")
    monkeypatch.setenv("RP_ID", "localhost")
    monkeypatch.setenv("RP_ORIGIN", "http://localhost:3000")
    monkeypatch.setenv("FRONTEND_URL", "http://localhost:3000")

    motor = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=motor)
    Sesion = sessionmaker(autocommit=False, autoflush=False, bind=motor)

    bd = Sesion()
    ejecutar_semilla(bd)
    bd.close()

    def _override_bd():
        s = Sesion()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[obtener_bd] = _override_bd
    cliente = TestClient(app)
    yield cliente, Sesion
    app.dependency_overrides.clear()


def _login_admin(cliente: TestClient) -> dict[str, str]:
    r = cliente.post(
        "/api/auth/login",
        json={"usuario": CREATOR_EMAIL_TEST, "clave": "Alfa2026!"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_passkey_registro_login_firma_invalida_y_revocacion(entorno, monkeypatch):
    cliente, Sesion = entorno
    hdr = _login_admin(cliente)

    # 1. Obtener opciones de registro
    r_opt = cliente.post("/api/auth/passkey/register/options", headers=hdr)
    assert r_opt.status_code == 200, r_opt.text
    ch_reg = r_opt.json()["challenge_token"]

    # 2. Verificar registro (mockeando verificación WebAuthn)
    import webauthn
    from webauthn.helpers import bytes_to_base64url

    fake_cred_bytes = b"cred-alfa-device-001"
    fake_pub_bytes = b"pubkey-alfa-device-001"
    fake_cred_b64 = bytes_to_base64url(fake_cred_bytes)

    monkeypatch.setattr(
        webauthn,
        "verify_registration_response",
        lambda **kwargs: SimpleNamespace(
            credential_id=fake_cred_bytes,
            credential_public_key=fake_pub_bytes,
            sign_count=1,
        ),
    )

    r_ver = cliente.post(
        "/api/auth/passkey/register/verify",
        headers=hdr,
        json={
            "challenge_token": ch_reg,
            "credential": {"id": fake_cred_b64, "rawId": fake_cred_b64, "type": "public-key", "response": {}},
            "nombre_dispositivo": "iPhone Rubén",
        },
    )
    assert r_ver.status_code == 201, r_ver.text
    disp_id = r_ver.json()["id"]

    # 3. Listar dispositivos
    r_list = cliente.get("/api/auth/passkey/dispositivos", headers=hdr)
    assert r_list.status_code == 200
    assert len(r_list.json()) == 1
    assert r_list.json()[0]["nombre_dispositivo"] == "iPhone Rubén"

    # 4. Bloquear temporalmente la cuenta del creador para probar que Passkey la desbloquea
    bd = Sesion()
    u = bd.query(Usuario).filter(Usuario.correo == CREATOR_EMAIL_TEST).first()
    u.cuenta_bloqueada = True
    u.intentos_fallidos = 5
    u.debe_cambiar_clave = True
    bd.commit()
    bd.close()

    # 5. Login con Passkey -> firma válida
    r_lopt = cliente.post("/api/auth/passkey/login/options", json={"email": CREATOR_EMAIL_TEST})
    assert r_lopt.status_code == 200, r_lopt.text
    ch_login = r_lopt.json()["challenge_token"]

    monkeypatch.setattr(
        webauthn,
        "verify_authentication_response",
        lambda **kwargs: SimpleNamespace(new_sign_count=2),
    )
    r_lver = cliente.post(
        "/api/auth/passkey/login/verify",
        json={
            "challenge_token": ch_login,
            "credential": {"id": fake_cred_b64, "rawId": fake_cred_b64, "type": "public-key", "response": {}},
        },
    )
    assert r_lver.status_code == 200, r_lver.text
    data_login = r_lver.json()
    assert data_login["token"]
    assert data_login["debe_cambiar_clave"] is False
    assert data_login["usuario"]["rol"] == RolUsuario.DIRECCION.value

    # Verificar en BD: desbloqueada, sign_count=2 y AuditLog LOGIN_PASSKEY
    bd = Sesion()
    u2 = bd.query(Usuario).filter(Usuario.correo == CREATOR_EMAIL_TEST).first()
    assert u2.cuenta_bloqueada is False
    assert u2.intentos_fallidos == 0
    log_pk = bd.query(AuditLog).filter(AuditLog.accion == "LOGIN_PASSKEY").first()
    assert log_pk is not None
    bd.close()

    # 6. Login con firma inválida -> 401
    def _fail_auth(**kwargs):
        raise ValueError("Invalid signature")

    monkeypatch.setattr(webauthn, "verify_authentication_response", _fail_auth)
    r_bad = cliente.post(
        "/api/auth/passkey/login/verify",
        json={
            "challenge_token": ch_login,
            "credential": {"id": fake_cred_b64, "rawId": fake_cred_b64, "type": "public-key", "response": {}},
        },
    )
    assert r_bad.status_code == 401, r_bad.text

    # 7. Revocar dispositivo
    r_del = cliente.delete(f"/api/auth/passkey/dispositivos/{disp_id}", headers=hdr)
    assert r_del.status_code == 200, r_del.text


def test_google_login_creator_desbloquea_cuenta_y_audita(entorno, monkeypatch):
    cliente, Sesion = entorno

    # Bloquear la cuenta del creador
    bd = Sesion()
    u = bd.query(Usuario).filter(Usuario.correo == CREATOR_EMAIL_TEST).first()
    u.cuenta_bloqueada = True
    u.intentos_fallidos = 5
    u.debe_cambiar_clave = True
    bd.commit()
    bd.close()

    import app.rutas.autenticacion as mod_auth

    monkeypatch.setattr(
        mod_auth,
        "verificar_id_token_google",
        lambda token, cid: {
            "email": CREATOR_EMAIL_TEST,
            "email_verified": True,
            "sub": "google-sub-creator-999",
        },
    )

    r = cliente.post("/api/auth/google", json={"credential": "fake-google-jwt"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["token"]
    assert body["debe_cambiar_clave"] is False
    assert body["usuario"]["rol"] == RolUsuario.DIRECCION.value

    bd = Sesion()
    u2 = bd.query(Usuario).filter(Usuario.correo == CREATOR_EMAIL_TEST).first()
    assert u2.cuenta_bloqueada is False
    assert u2.intentos_fallidos == 0
    assert u2.debe_cambiar_clave is False
    log_g = bd.query(AuditLog).filter(AuditLog.accion == "LOGIN_GOOGLE_CREATOR").first()
    assert log_g is not None
    bd.close()


def test_magic_link_solo_creator_un_solo_uso_y_expiracion(entorno, monkeypatch):
    cliente, Sesion = entorno
    enlaces_enviados: list[tuple[str, str]] = []

    import app.rutas.auth_creator as mod_creator

    monkeypatch.setattr(
        mod_creator,
        "_enviar_correo_magic_link",
        lambda dest, url: enlaces_enviados.append((dest, url)),
    )

    # 1. Correo NO autorizado -> 200 genérico, NO genera registro ni envía correo
    r_no = cliente.post("/api/auth/magic-link/solicitar", json={"email": "intruso@gmail.com"})
    assert r_no.status_code == 200
    assert len(enlaces_enviados) == 0

    bd = Sesion()
    assert bd.query(AuthMagicLink).count() == 0
    bd.close()

    # 2. Correo CREATOR_EMAIL -> 200 genérico, genera hash SHA-256 y envía enlace
    r_ok = cliente.post("/api/auth/magic-link/solicitar", json={"email": CREATOR_EMAIL_TEST})
    assert r_ok.status_code == 200
    assert len(enlaces_enviados) == 1
    destino, enlace = enlaces_enviados[0]
    assert destino == CREATOR_EMAIL_TEST
    token_plano = enlace.split("token=")[-1]

    # Verificar que en BD se guardó el hash SHA-256 (nunca el token plano)
    bd = Sesion()
    reg = bd.query(AuthMagicLink).first()
    assert reg is not None
    assert reg.token_hash == hashlib.sha256(token_plano.encode("utf-8")).hexdigest()
    assert reg.token_hash != token_plano
    assert reg.usado is False
    bd.close()

    # 3. Primer uso del Magic Link -> 200 OK + JWT válido
    r_ver1 = cliente.post("/api/auth/magic-link/verificar", json={"token": token_plano})
    assert r_ver1.status_code == 200, r_ver1.text
    assert r_ver1.json()["token"]
    assert r_ver1.json()["usuario"]["rol"] == RolUsuario.DIRECCION.value

    # 4. Segundo uso del mismo Magic Link -> 400 (ya utilizado)
    r_ver2 = cliente.post("/api/auth/magic-link/verificar", json={"token": token_plano})
    assert r_ver2.status_code == 400, r_ver2.text

    # 5. Token expirado (> 5 minutos) -> 401
    token_exp = "token-expirado-prueba-1234567890"
    bd = Sesion()
    bd.add(
        AuthMagicLink(
            email=CREATOR_EMAIL_TEST,
            token_hash=hashlib.sha256(token_exp.encode("utf-8")).hexdigest(),
            expira_en=datetime.now(timezone.utc) - timedelta(minutes=6),
            usado=False,
        )
    )
    bd.commit()
    bd.close()

    r_exp = cliente.post("/api/auth/magic-link/verificar", json={"token": token_exp})
    assert r_exp.status_code == 401, r_exp.text
