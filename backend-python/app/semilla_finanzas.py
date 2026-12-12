from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

_RAIZ_BACKEND = Path(__file__).resolve().parent.parent
if str(_RAIZ_BACKEND) not in sys.path:
    sys.path.insert(0, str(_RAIZ_BACKEND))

from sqlalchemy.orm import Session

from app.modelos import Sucursal
from app.modelos_finanzas import (
    InstrumentoFinanciero,
    MonedaInstrumento,
    TipoPrecioInstrumento,
)


# Renombres seguros de nombres anteriores -> nombres oficiales (solo si aplica sin colisión)
RENOMBRES_INSTRUMENTOS: dict[str, str] = {
    "PayPal": "PAYPAL",
}

# Catálogo oficial de las 21 Cajas y Bancos reales de Alfa Importaciones (16 USD + 5 BS)
# Formato: (codigo, nombre, moneda, tipo_precio, tipo_instrumento, sede_clave, req_verif, liq_bs)
CAJAS_Y_BANCOS_OFICIALES_ALFA: list[tuple[str, str, str, str, str, str, bool, bool]] = [
    # 16 Cuentas en USD (PROMO, liquida_en_bs=False)
    ("CASH-USD-VAL", "CASH USD VALENCIA", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, "EFECTIVO_USD", "ADMIN-GEN", False, False),
    ("BINANCE-DIST", "BINANCE DISTRIBUIDORA", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, "USDT", "ADMIN-GEN", True, False),
    ("BINANCE-JOSNI", "BINANCE JOSNI BONITO", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, "USDT", "ADMIN-GEN", True, False),
    ("PAYPAL", "PAYPAL", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, "OTRO", "ADMIN-GEN", True, False),
    ("BINANCE-CGARCIA", "BINANCE CARLOS GARCIA", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, "USDT", "ADMIN-GEN", True, False),
    ("ZELLE-BASIK", "ZELLE BASIK", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, "ZELLE", "ADMIN-GEN", True, False),
    ("ZELLE-CHASE-5933", "ZELLE CHASEBANK *5933", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, "ZELLE", "ADMIN-GEN", True, False),
    ("ZELLE-CHASE-5932", "ZELLE CHASEBANK *5932", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, "ZELLE", "ADMIN-GEN", True, False),
    ("ZELLE-CITIZ-2486", "ZELLE CITIZENS *2486", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, "ZELLE", "ADMIN-GEN", True, False),
    ("ZELLE-CITIZ-5788", "ZELLE CITIZENS *5788", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, "ZELLE", "ADMIN-GEN", True, False),
    ("ZELLE-CITIZ-9892", "ZELLE CITIZENS *9892", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, "ZELLE", "ADMIN-GEN", True, False),
    ("ZELLE-CITIBANK", "ZELLE CITIBANK", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, "ZELLE", "ADMIN-GEN", True, False),
    ("BANCAMIGA-ALFA-DIV", "ALFA BANCAMIGA DIVISA", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, "BANCO_USD", "ADMIN-GEN", True, False),
    ("BANCAMIGA-RUB-DIV", "RUBEN BANCAMIGA DIVISA", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, "BANCO_USD", "ADMIN-GEN", True, False),
    ("CAJA-CHICA-TDA", "CAJA CHICA TIENDA", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, "CAJA_CHICA", "SEDE-01", False, False),
    ("BANESCO-PA", "DISPONIBLE BANESCO PANAMA", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, "BANCO_USD", "ADMIN-GEN", True, False),
    # 5 Cuentas en Bolívares — BS (REGULAR, liquida_en_bs=True, habilitadas para Vueltos en Bs por Pago Móvil)
    ("BDV-YEREMY", "BANCO VENEZUELA YEREMY", MonedaInstrumento.BS.value, TipoPrecioInstrumento.REGULAR.value, "BANCO_BS", "ADMIN-GEN", True, True),
    ("BDV-RUBEN", "BANCO VENEZUELA RUBEN", MonedaInstrumento.BS.value, TipoPrecioInstrumento.REGULAR.value, "BANCO_BS", "ADMIN-GEN", True, True),
    ("BANCAMIGA-JUR", "BANCAMIGA ALFA JURIDICO", MonedaInstrumento.BS.value, TipoPrecioInstrumento.REGULAR.value, "BANCO_BS", "ADMIN-GEN", True, True),
    ("BANCAMIGA-RUBEN", "RUBEN B BANCO BANCAMIGA", MonedaInstrumento.BS.value, TipoPrecioInstrumento.REGULAR.value, "BANCO_BS", "ADMIN-GEN", True, True),
    ("BANCAMIGA-MIRLEN", "MIRLEN QUERALES BANCO BANCAMIGA", MonedaInstrumento.BS.value, TipoPrecioInstrumento.REGULAR.value, "BANCO_BS", "ADMIN-GEN", True, True),
]

# Instrumentos no líquidos del POS (financiamiento, parte de pago, crédito — excluidos de Tesorería)
INSTRUMENTOS_NO_LIQUIDOS_POS: list[tuple[str, str, str, str, bool, bool]] = [
    ("Cashea · financiado", MonedaInstrumento.BS.value, TipoPrecioInstrumento.REGULAR.value, "CASHEA", True, True),
    ("Equipo como parte de pago", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, "PARTE_PAGO", False, False),
    ("Cuenta por cobrar", MonedaInstrumento.USD.value, TipoPrecioInstrumento.PROMO.value, "CXC", False, False),
]

# Compatibilidad hacia atrás para imports existentes
INSTRUMENTOS_INICIALES = [
    (nombre, moneda, tipo_precio, req_verif, liq_bs)
    for (_cod, nombre, moneda, tipo_precio, _ti, _sede, req_verif, liq_bs) in CAJAS_Y_BANCOS_OFICIALES_ALFA
] + [
    (nombre, moneda, tipo_precio, req_verif, liq_bs)
    for (nombre, moneda, tipo_precio, _ti, req_verif, liq_bs) in INSTRUMENTOS_NO_LIQUIDOS_POS
]


def _resolver_sucursal_sede01(bd: Session) -> int | None:
    """Resuelve la sede principal de tienda (Local T38 o primera sucursal no almacén)."""
    suc = bd.query(Sucursal).filter(Sucursal.nombre.ilike("%T38%")).first()
    if suc is not None:
        return suc.id
    suc = bd.query(Sucursal).filter(~Sucursal.nombre.ilike("%almac%")).order_by(Sucursal.id.asc()).first()
    if suc is not None:
        return suc.id
    suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
    return suc.id if suc is not None else None


def ejecutar_semilla_finanzas(bd: Session) -> None:
    """Sincroniza de forma idempotente las 21 cajas y bancos reales de Alfa + 3 instrumentos no líquidos POS."""
    sede_01_id = _resolver_sucursal_sede01(bd)

    # 1. Renombres seguros en sitio si aplica
    for nombre_viejo, nombre_nuevo in RENOMBRES_INSTRUMENTOS.items():
        viejo = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.nombre == nombre_viejo).first()
        nuevo = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.nombre == nombre_nuevo).first()
        if viejo is not None and nuevo is None:
            viejo.nombre = nombre_nuevo
    bd.flush()

    nombres_oficiales: set[str] = set()

    # 2. Crear o actualizar las 21 cajas y bancos oficiales (1.1.01 Cajas y Bancos)
    _CAJAS_INTERNAS_OCULTAS_POS = {"CAJA CHICA TIENDA", "DISPONIBLE BANESCO PANAMA"}
    for idx_ord, (_cod, nombre, moneda, tipo_precio, tipo_inst, sede_clave, req_verif, liq_bs) in enumerate(
        CAJAS_Y_BANCOS_OFICIALES_ALFA, start=1
    ):
        nombres_oficiales.add(nombre)
        suc_id = sede_01_id if sede_clave == "SEDE-01" else None
        es_interna = nombre in _CAJAS_INTERNAS_OCULTAS_POS
        permite_vuelto_def = tipo_inst == "EFECTIVO_USD"
        existente = (
            bd.query(InstrumentoFinanciero)
            .filter(InstrumentoFinanciero.nombre == nombre)
            .first()
        )
        if existente is None:
            bd.add(
                InstrumentoFinanciero(
                    nombre=nombre,
                    moneda=moneda,
                    tipo_precio=tipo_precio,
                    tipo_instrumento=tipo_inst,
                    cuenta_contable="1.1.01 Cajas y Bancos",
                    sucursal_id=suc_id,
                    requiere_verificacion=req_verif,
                    liquida_en_bs=liq_bs,
                    saldo_inicial=Decimal("0.00"),
                    activo=True,
                    visible_en_pos=not es_interna,
                    orden_pos=idx_ord * 10,
                    permite_vuelto_bs=permite_vuelto_def,
                )
            )
        else:
            existente.moneda = moneda
            existente.tipo_precio = tipo_precio
            existente.tipo_instrumento = tipo_inst
            existente.cuenta_contable = "1.1.01 Cajas y Bancos"
            existente.sucursal_id = suc_id
            existente.requiere_verificacion = req_verif
            existente.liquida_en_bs = liq_bs
            existente.activo = True

    # 3. Mantener activos los 3 instrumentos no líquidos de POS (Cashea, Parte de pago, CxC)
    for idx_nl, (nombre, moneda, tipo_precio, tipo_inst, req_verif, liq_bs) in enumerate(
        INSTRUMENTOS_NO_LIQUIDOS_POS, start=1
    ):
        nombres_oficiales.add(nombre)
        es_cashea = tipo_inst == "CASHEA"
        existente = (
            bd.query(InstrumentoFinanciero)
            .filter(InstrumentoFinanciero.nombre == nombre)
            .first()
        )
        if existente is None:
            bd.add(
                InstrumentoFinanciero(
                    nombre=nombre,
                    moneda=moneda,
                    tipo_precio=tipo_precio,
                    tipo_instrumento=tipo_inst,
                    cuenta_contable="",
                    sucursal_id=None,
                    requiere_verificacion=req_verif,
                    liquida_en_bs=liq_bs,
                    saldo_inicial=Decimal("0.00"),
                    activo=True,
                    visible_en_pos=True,
                    orden_pos=220 + idx_nl * 10,
                    requiere_orden_cashea=es_cashea,
                )
            )
        else:
            existente.moneda = moneda
            existente.tipo_precio = tipo_precio
            existente.tipo_instrumento = tipo_inst
            existente.requiere_verificacion = req_verif
            existente.liquida_en_bs = liq_bs
            existente.activo = True

    # 4. Desactivar lógicamente cualquier caja genérica heredada fuera del catálogo oficial
    for inst in bd.query(InstrumentoFinanciero).all():
        if inst.nombre not in nombres_oficiales and inst.activo:
            inst.activo = False

    bd.commit()


if __name__ == "__main__":
    import app.main  # noqa: F401 - registra todos los modelos ORM
    from app.base_datos import Base, SesionLocal, motor

    Base.metadata.create_all(bind=motor)
    bd = SesionLocal()
    try:
        ejecutar_semilla_finanzas(bd)
        activos = (
            bd.query(InstrumentoFinanciero)
            .filter(InstrumentoFinanciero.activo.is_(True))
            .order_by(InstrumentoFinanciero.id.asc())
            .all()
        )
        print(f"Semilla de instrumentos completada ({len(activos)} activos):")
        for idx, inst in enumerate(activos, 1):
            print(f"  {idx:2d}. {inst.nombre} ({inst.moneda} | {inst.tipo_instrumento} | {inst.cuenta_contable})")
    finally:
        bd.close()
