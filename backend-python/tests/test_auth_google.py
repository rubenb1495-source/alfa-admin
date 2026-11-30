from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.configuracion import configuracion
from app.main import app
from app.modelos import RolUsuario, Usuario
from app.modelos_admin import AuditLog
from app.rutas import autenticacion as auth_mod
from app.seguridad import generar_hash_clave
from app.semilla import ejecutar_semilla
from app.semilla_finanzas import ejecutar_semilla_finanzas


@pytest.fixture()
def entorno(monkeypatch: pytest.MonkeyPatch):
    motor = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=motor)
    Sesion = sessionmaker(autocommit=False, autoflush=False, bind=motor)

    bd = Sesion()
    ejecutar_semilla(bd)
    ejecutar_semilla_finanzas(bd)
    usr_dir = bd.query(Usuario).filter(Usuario.correo.isnot(None)).first()
    assert usr_dir is not None
    usr_dir.debe_cambiar_clave = False
    correo_admin = usr_dir.correo
    bd.commit()
    bd.close()

    def _override_bd():
        s = Sesion()
        try:
            yield s
        finally:
            s.close()

    monkeypatch.setattr(
        configuracion,
        "GOOGLE_CLIENT_ID",
        "test-alfa-google-client-id.apps.googleusercontent.com",
    )
    app.dependency_overrides[obtener_bd] = _override_bd
    client = TestClient(app)
    yield client, Sesion, correo_admin
    app.dependency_overrides.clear()


def test_login_google_exitoso_actualiza_sub_ultimo_acceso_y_auditoria(entorno, monkeypatch):
    client, Sesion, correo_admin = entorno

    monkeypatch.setattr(
        auth_mod,
        "verificar_id_token_google",
        lambda cred, cid: {
            "email": correo_admin.upper(),
            "email_verified": True,
            "sub": "google-sub-alfa-001",
            "aud": cid,
        },
    )

    resp = client.post("/api/auth/google", json={"credential": "fake-valid-google-token-alfa-123"})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["token"]
    assert data["access_token"] == data["token"]
    assert data["token_type"] == "bearer"
    assert data["usuario"]["correo"].lower() == correo_admin.lower()
    assert data["usuario"]["ultimo_acceso_en"] is not None

    r_me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {data['token']}"})
    assert r_me.status_code == 200, r_me.text

    bd = Sesion()
    usr = bd.query(Usuario).filter(Usuario.correo == correo_admin).first()
    assert usr is not None
    assert usr.google_sub == "google-sub-alfa-001"
    assert usr.intentos_fallidos == 0
    assert usr.ultimo_acceso_en is not None
    audit = (
        bd.query(AuditLog)
        .filter(AuditLog.modulo == "SEGURIDAD", AuditLog.accion == "LOGIN_GOOGLE")
        .first()
    )
    assert audit is not None
    bd.close()


def test_login_google_rechaza_403_si_correo_no_registrado(entorno, monkeypatch):
    client, Sesion, _correo = entorno

    monkeypatch.setattr(
        auth_mod,
        "verificar_id_token_google",
        lambda cred, cid: {
            "email": "noexiste@gmail.com",
            "email_verified": True,
            "sub": "google-sub-ext",
        },
    )

    resp = client.post("/api/auth/google", json={"credential": "fake-valid-google-token-ext"})
    assert resp.status_code == 403, resp.text
    assert "no está registrado" in resp.json()["detail"]

    bd = Sesion()
    assert bd.query(Usuario).filter(Usuario.correo == "noexiste@gmail.com").first() is None
    bd.close()


def test_login_google_rechaza_403_inactivo_y_423_bloqueado(entorno, monkeypatch):
    client, Sesion, _correo = entorno

    bd = Sesion()
    bd.add(
        Usuario(
            nombre="Asesora Inactiva",
            usuario="inactiva_g",
            correo="inactiva@alfa.com",
            clave_hash=generar_hash_clave("Clave1234!"),
            rol=RolUsuario.ASESORA.value,
            tiene_acceso=False,
            activo=True,
        )
    )
    bd.add(
        Usuario(
            nombre="Asesora Bloqueada",
            usuario="bloqueada_g",
            correo="bloqueada@alfa.com",
            clave_hash=generar_hash_clave("Clave1234!"),
            rol=RolUsuario.ASESORA.value,
            tiene_acceso=True,
            activo=True,
            cuenta_bloqueada=True,
        )
    )
    bd.commit()
    bd.close()

    monkeypatch.setattr(
        auth_mod,
        "verificar_id_token_google",
        lambda cred, cid: {"email": "inactiva@alfa.com", "email_verified": True, "sub": "sub-in"},
    )
    assert client.post("/api/auth/google", json={"credential": "token-inactiva-12345"}).status_code == 403

    monkeypatch.setattr(
        auth_mod,
        "verificar_id_token_google",
        lambda cred, cid: {"email": "bloqueada@alfa.com", "email_verified": True, "sub": "sub-bl"},
    )
    r_bl = client.post("/api/auth/google", json={"credential": "token-bloqueada-12345"})
    assert r_bl.status_code == 423, r_bl.text


def test_login_google_rechaza_401_si_token_invalido_o_no_verificado(entorno, monkeypatch):
    client, _Sesion, correo_admin = entorno

    def _fallar(_cred, _cid):
        raise ValueError("Invalid token")

    monkeypatch.setattr(auth_mod, "verificar_id_token_google", _fallar)
    assert client.post("/api/auth/google", json={"credential": "token-invalido-12345"}).status_code == 401

    monkeypatch.setattr(
        auth_mod,
        "verificar_id_token_google",
        lambda cred, cid: {"email": correo_admin, "email_verified": False, "sub": "sub-unv"},
    )
    assert client.post("/api/auth/google", json={"credential": "token-unverified-12345"}).status_code == 401
