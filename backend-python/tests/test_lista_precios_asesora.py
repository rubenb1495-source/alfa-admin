from __future__ import annotations

import base64
import re
import zlib
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import RolUsuario, Sucursal, Usuario
from app.modelos_logistica import Equipo, EstadoEquipo
from app.seguridad import generar_hash_clave


def _extraer_texto_pdf(pdf_bytes: bytes) -> str:
    """Extrae texto legible de un PDF generado con ReportLab (ASCII85Decode + FlateDecode)."""
    partes: list[str] = [pdf_bytes.decode("latin-1", errors="ignore")]
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\n?endstream", pdf_bytes, re.DOTALL):
        bloque = match.group(1).strip()
        for candidato in (bloque,):
            try:
                partes.append(zlib.decompress(candidato).decode("latin-1", errors="ignore"))
                continue
            except Exception:
                pass
            try:
                sin_fin = candidato[:-2] if candidato.endswith(b"~>") else candidato
                a85 = base64.a85decode(re.sub(rb"\s+", b"", sin_fin))
                partes.append(zlib.decompress(a85).decode("latin-1", errors="ignore"))
            except Exception:
                pass
    return "\n".join(partes)


@pytest.fixture()
def entorno():
    motor = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=motor)
    Sesion = sessionmaker(autocommit=False, autoflush=False, bind=motor)

    bd = Sesion()
    s1 = Sucursal(nombre="Local T38", direccion="C.C. Free Market")
    bd.add(s1)
    bd.flush()

    admin = Usuario(
        nombre="Yarbelis Pinto",
        usuario="yarbelis_admin",
        correo="admin@alfa.test",
        clave_hash=generar_hash_clave("Alfa1234!"),
        rol=RolUsuario.ADMINISTRACION.value,
        telefono="0424-4257314",
        sucursal_id=s1.id,
        tiene_acceso=True,
        activo=True,
    )
    asesora = Usuario(
        nombre="Michelle Bizamon",
        usuario="michellbizamon",
        correo="michelle@alfa.test",
        clave_hash=generar_hash_clave("Alfa1234!"),
        rol=RolUsuario.ASESORA.value,
        telefono="0414-6855453",
        sucursal_id=s1.id,
        tiene_acceso=True,
        activo=True,
    )
    eq = Equipo(
        serial="ALFA-LP-001",
        modelo="Dell Latitude 5420",
        configuracion="i5 11va / 16GB / 256GB SSD",
        ubicacion_id=s1.id,
        estado=EstadoEquipo.LISTO.value,
        costo_compra_usd=Decimal("200.00"),
        precio_promo_usd=Decimal("320.00"),
    )
    bd.add_all([admin, asesora, eq])
    bd.commit()
    asesora_id = asesora.id
    bd.close()

    def override_bd():
        s = Sesion()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[obtener_bd] = override_bd
    client = TestClient(app)
    yield client, asesora_id
    app.dependency_overrides.clear()


def _login(client: TestClient, usuario: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"usuario": usuario, "clave": "Alfa1234!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_pdf_lista_precios_asesora_usa_su_telefono_y_no_administracion(entorno):
    client, _asesora_id = entorno
    headers = _login(client, "michellbizamon")

    r_json = client.get("/api/catalogo/lista-precios?tipo_precio=PROMO", headers=headers)
    assert r_json.status_code == 200
    contacto = r_json.json()["contacto_asesora"]
    assert contacto["modo"] == "ASESORA"
    assert contacto["nombre"] == "Michelle Bizamon"
    assert contacto["telefono"] == "0414-6855453"

    r_pdf = client.get("/api/catalogo/lista-precios-pdf?tipo_precio=PROMO", headers=headers)
    assert r_pdf.status_code == 200
    assert r_pdf.content.startswith(b"%PDF")
    texto_pdf = _extraer_texto_pdf(r_pdf.content)
    assert "0414-6855453" in texto_pdf
    assert "Michelle Bizamon" in texto_pdf
    assert "0424-4257314" not in texto_pdf
    assert "Refurbished" in texto_pdf


def test_admin_puede_elegir_asesora_o_ver_sede_sin_telefono_administracion(entorno):
    client, asesora_id = entorno
    headers = _login(client, "yarbelis_admin")

    # Selector de asesoras excluye ADMINISTRACION
    r_as = client.get("/api/catalogo/asesoras-contacto", headers=headers)
    assert r_as.status_code == 200
    nombres = [a["nombre"] for a in r_as.json()]
    assert "Michelle Bizamon" in nombres
    assert "Yarbelis Pinto" not in nombres

    # Sin asesora_id -> modo SEDE con asesoras comerciales (nunca teléfono de Administración)
    r_sede = client.get("/api/catalogo/lista-precios", headers=headers)
    assert r_sede.status_code == 200
    c_sede = r_sede.json()["contacto_asesora"]
    assert c_sede["modo"] == "SEDE"
    assert "0414-6855453" in c_sede["etiqueta_contacto"]
    assert "0424-4257314" not in c_sede["etiqueta_contacto"]

    # Con asesora_id explícito -> PDF lleva el teléfono de esa asesora
    r_pdf = client.get(f"/api/catalogo/lista-precios-pdf?asesora_id={asesora_id}", headers=headers)
    assert r_pdf.status_code == 200
    texto_pdf = _extraer_texto_pdf(r_pdf.content)
    assert "0414-6855453" in texto_pdf
    assert "0424-4257314" not in texto_pdf
