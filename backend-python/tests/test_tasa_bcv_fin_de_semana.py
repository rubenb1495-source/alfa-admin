from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import OrigenTasa, Sucursal, TasaDiaria
from app.modelos_finanzas import InstrumentoFinanciero, MonedaInstrumento
from app.rutas import tasas as rutas_tasas
from app.semilla import ejecutar_semilla
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.semilla_finanzas import ejecutar_semilla_finanzas
from app.servicios import tasas_externas
from app.servicios.tasas_externas import (
    calcular_fecha_valor_bcv,
    formatear_etiqueta_vigencia_bcv,
)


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
    ejecutar_semilla(bd)
    ejecutar_semilla_finanzas(bd)
    ejecutar_semilla_contabilidad(bd)
    bd.close()

    def override_bd():
        s = Sesion()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[obtener_bd] = override_bd
    client = TestClient(app)
    yield client, Sesion
    app.dependency_overrides.clear()


def _login(client: TestClient, usuario: str, clave: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"usuario": usuario, "clave": clave})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_regla_dias_habiles_viernes_sabado_domingo_y_lunes_feriado():
    viernes = date(2026, 12, 4)   # Viernes
    sabado = date(2026, 12, 5)    # Sábado
    domingo = date(2026, 12, 6)   # Domingo
    lunes = date(2026, 12, 7)     # Lunes
    martes = date(2026, 12, 8)    # Martes

    # Viernes -> viernes
    assert calcular_fecha_valor_bcv(viernes) == viernes
    assert formatear_etiqueta_vigencia_bcv(viernes, viernes) is None

    # Sábado y Domingo -> Lunes
    assert calcular_fecha_valor_bcv(sabado) == lunes
    assert calcular_fecha_valor_bcv(domingo) == lunes
    assert formatear_etiqueta_vigencia_bcv(sabado, lunes) == "Próximo día hábil: Lun 07/12"
    assert formatear_etiqueta_vigencia_bcv(domingo, lunes) == "Próximo día hábil: Lun 07/12"

    # Lunes feriado -> Martes
    feriados = {lunes}
    assert calcular_fecha_valor_bcv(sabado, feriados=feriados) == martes
    assert calcular_fecha_valor_bcv(domingo, feriados=feriados) == martes
    assert formatear_etiqueta_vigencia_bcv(sabado, martes) == "Próximo día hábil: Mar 08/12"


def test_tasa_bcv_viernes_vs_sabado_domingo_y_lunes_feriado_api(entorno, monkeypatch):
    client, Sesion = entorno
    h_admin = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")

    viernes = date(2026, 12, 4)
    sabado = date(2026, 12, 5)
    domingo = date(2026, 12, 6)
    lunes = date(2026, 12, 7)
    martes = date(2026, 12, 8)

    # Sembrar tasa del viernes (54.00) y tasa precargada para el lunes (56.50) y martes (57.20)
    bd = Sesion()
    bd.add_all(
        [
            TasaDiaria(
                fecha=viernes,
                fecha_valor_bcv=viernes,
                tasa_bcv=Decimal("54.0000"),
                tasa_usdt=Decimal("58.0000"),
                recargo_porcentaje=Decimal("20.00"),
                recargo_confirmado=True,
                origen=OrigenTasa.MANUAL.value,
                fuente_tasa="MANUAL",
            ),
            TasaDiaria(
                fecha=lunes,
                fecha_valor_bcv=lunes,
                tasa_bcv=Decimal("56.5000"),
                tasa_usdt=Decimal("60.0000"),
                recargo_porcentaje=Decimal("20.00"),
                recargo_confirmado=True,
                origen=OrigenTasa.AUTOMATICO.value,
                fuente_tasa="API_VIVO",
            ),
            TasaDiaria(
                fecha=martes,
                fecha_valor_bcv=martes,
                tasa_bcv=Decimal("57.2000"),
                tasa_usdt=Decimal("61.0000"),
                recargo_porcentaje=Decimal("20.00"),
                recargo_confirmado=True,
                origen=OrigenTasa.AUTOMATICO.value,
                fuente_tasa="API_VIVO",
            ),
        ]
    )
    bd.commit()
    bd.close()

    # 1. Consulta en VIERNES -> devuelve tasa del viernes (54.00)
    monkeypatch.setattr(rutas_tasas, "obtener_fecha_hoy", lambda: viernes)
    r_vie = client.get("/api/tasas/hoy", headers=h_admin)
    assert r_vie.status_code == 200, r_vie.text
    d_vie = r_vie.json()
    assert d_vie["tasa_bcv"] == 54.0
    assert d_vie["fecha_valor_bcv"] == viernes.isoformat()
    assert d_vie["es_fin_de_semana"] is False
    assert d_vie["etiqueta_vigencia_bcv"] is None

    # 2. Consulta en SÁBADO -> activa automáticamente la tasa del LUNES (56.50), NO la del viernes
    monkeypatch.setattr(rutas_tasas, "obtener_fecha_hoy", lambda: sabado)
    r_sab = client.get("/api/tasas/hoy", headers=h_admin)
    assert r_sab.status_code == 200, r_sab.text
    d_sab = r_sab.json()
    assert d_sab["tasa_bcv"] == 56.5
    assert d_sab["fecha_operacion"] == sabado.isoformat()
    assert d_sab["fecha_valor_bcv"] == lunes.isoformat()
    assert d_sab["es_fin_de_semana"] is True
    assert d_sab["etiqueta_vigencia_bcv"] == "Próximo día hábil: Lun 07/12"

    # 3. Consulta en DOMINGO -> también usa la tasa del LUNES (56.50)
    monkeypatch.setattr(rutas_tasas, "obtener_fecha_hoy", lambda: domingo)
    r_dom = client.get("/api/tasas/hoy", headers=h_admin)
    assert r_dom.status_code == 200, r_dom.text
    d_dom = r_dom.json()
    assert d_dom["tasa_bcv"] == 56.5
    assert d_dom["fecha_valor_bcv"] == lunes.isoformat()
    assert d_dom["etiqueta_vigencia_bcv"] == "Próximo día hábil: Lun 07/12"

    # 4. Simular LUNES FERIADO en un nuevo sábado (borrar registro previo del domingo y marcar lunes feriado)
    bd = Sesion()
    bd.query(TasaDiaria).filter(TasaDiaria.fecha == domingo).delete()
    bd.commit()
    bd.close()

    monkeypatch.setattr(tasas_externas, "FERIADOS_BANCARIOS_ADICIONALES", {lunes})
    r_dom_fer = client.get("/api/tasas/hoy", headers=h_admin)
    assert r_dom_fer.status_code == 200, r_dom_fer.text
    d_fer = r_dom_fer.json()
    assert d_fer["tasa_bcv"] == 57.2
    assert d_fer["fecha_valor_bcv"] == martes.isoformat()
    assert d_fer["etiqueta_vigencia_bcv"] == "Próximo día hábil: Mar 08/12"


def test_venta_en_sabado_usa_tasa_lunes_y_balance_cuadra_en_cero(entorno, monkeypatch):
    client, Sesion = entorno
    h_admin = _login(client, "direccion@alfaimportaciones.com", "Alfa2026!")

    viernes = date(2026, 12, 4)
    sabado = date(2026, 12, 5)
    lunes = date(2026, 12, 7)

    bd = Sesion()
    suc = bd.query(Sucursal).filter(Sucursal.nombre == "Local T38").first()
    inst_bs = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.moneda == MonedaInstrumento.BS.value)
        .first()
    )
    assert suc is not None and inst_bs is not None
    suc_id = suc.id
    inst_bs_id = inst_bs.id

    # Tasa viernes = 50.00; Tasa lunes = 60.00 (20% recargo)
    bd.add_all(
        [
            TasaDiaria(
                fecha=viernes,
                fecha_valor_bcv=viernes,
                tasa_bcv=Decimal("50.0000"),
                tasa_usdt=Decimal("55.0000"),
                recargo_porcentaje=Decimal("20.00"),
                recargo_confirmado=True,
                origen=OrigenTasa.MANUAL.value,
                fuente_tasa="MANUAL",
            ),
            TasaDiaria(
                fecha=lunes,
                fecha_valor_bcv=lunes,
                tasa_bcv=Decimal("60.0000"),
                tasa_usdt=Decimal("64.0000"),
                recargo_porcentaje=Decimal("20.00"),
                recargo_confirmado=True,
                origen=OrigenTasa.AUTOMATICO.value,
                fuente_tasa="API_VIVO",
            ),
        ]
    )
    bd.commit()
    bd.close()

    # Crear accesorio de $100 Promo -> $120 Regular -> en Bs con tasa lunes (60.00) = Bs 7,200.00
    r_art = client.post(
        "/api/catalogo",
        headers=h_admin,
        json={
            "sku": "AC-SAB-100",
            "descripcion": "Audífono Bluetooth Pro",
            "tipo": "ACCESORIO",
            "categoria": "Audio",
            "costo_referencia_usd": 50.0,
            "precio_promo_usd": 100.0,
        },
    )
    assert r_art.status_code == 201, r_art.text
    art_id = r_art.json()["id"]

    r_ing = client.post(
        "/api/logistica/ingresos",
        headers=h_admin,
        json={
            "tipo_ingreso": "COMPRA_NACIONAL",
            "proveedor_nombre": "Proveedor Audio",
            "almacen_destino_id": suc_id,
            "fecha": sabado.isoformat(),
            "items": [
                {
                    "tipo_item": "ACCESORIO",
                    "sku": "AC-SAB-100",
                    "descripcion": "Audífono Bluetooth Pro",
                    "cantidad": 3,
                    "costo_unitario_usd": 50.0,
                    "precio_promo_usd": 100.0,
                }
            ],
        },
    )
    assert r_ing.status_code == 201, r_ing.text

    # Venta en SÁBADO pagada en Bs usando la tasa del LUNES (60.00 * 120 Regular = Bs 7,200.00)
    r_vta = client.post(
        "/api/ventas",
        headers=h_admin,
        json={
            "sucursal_id": suc_id,
            "fecha": sabado.isoformat(),
            "origen_venta": "PASILLO",
            "items": [{"articulo_id": art_id, "cantidad": 1}],
            "pagos": [
                {
                    "instrumento_id": inst_bs_id,
                    "monto_moneda_origen": 7200.0,
                    "referencia": "PM-SAB-01",
                }
            ],
        },
    )
    assert r_vta.status_code == 201, r_vta.text
    vta = r_vta.json()
    assert vta["estado"] == "CUADRADA"
    assert vta["tasa_bcv_snapshot"] == 60.0
    assert vta["total_regular_usd"] == 120.0

    # Verificar Balance General cuadrado en $0.00
    r_bal = client.get("/api/contabilidad/balance-general", headers=h_admin)
    assert r_bal.status_code == 200, r_bal.text
    bal = r_bal.json()
    assert bal["ecuacion_cuadrada"] is True
    assert bal["diferencia_cuadre_usd"] == 0.0

    # Verificar fallback en sábado cuando falla API externa sin tasa del lunes -> alerta visible
    sabado_sin_tasa = date(2026, 12, 12)
    monkeypatch.setattr(rutas_tasas, "obtener_fecha_hoy", lambda: sabado_sin_tasa)
    monkeypatch.setattr(rutas_tasas, "consultar_tasas_automaticas", lambda timeout_segundos=5.0: None)
    r_fb = client.get("/api/tasas/hoy", headers=h_admin)
    assert r_fb.status_code == 200, r_fb.text
    d_fb = r_fb.json()
    assert d_fb["requiere_verificacion_bcv"] is True
    assert "Verificar tasa BCV del próximo día hábil" in (d_fb["alerta"] or "")
