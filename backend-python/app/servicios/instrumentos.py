"""
Utilidades centrales para clasificación y validación de instrumentos financieros líquidos.
Garantiza que CASHEA, CXC (Cuenta por Cobrar) y Equipo como parte de pago
NUNCA se operen como dinero líquido en tesorería, egresos, nómina, compras,
comisiones, préstamos o reparto de utilidades.
"""
from __future__ import annotations

from typing import Any

from fastapi import HTTPException, status


NOMBRES_NO_LIQUIDOS = (
    "cashea",
    "cuenta por cobrar",
    "cxc",
    "equipo como parte de pago",
)

TIPOS_NO_LIQUIDOS = {"CASHEA", "CXC", "PARTE_PAGO"}


def es_instrumento_no_liquido(inst: Any) -> bool:
    if inst is None:
        return False
    nombre = (getattr(inst, "nombre", "") or "").strip().lower()
    tipo = (getattr(inst, "tipo_instrumento", "") or "").strip().upper()
    if tipo in TIPOS_NO_LIQUIDOS:
        return True
    return any(tok in nombre for tok in NOMBRES_NO_LIQUIDOS)


def es_instrumento_liquido(inst: Any) -> bool:
    return not es_instrumento_no_liquido(inst)


def exigir_instrumento_liquido(inst: Any, contexto: str = "esta operación") -> None:
    if es_instrumento_no_liquido(inst):
        nombre = getattr(inst, "nombre", "Instrumento")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"El instrumento '{nombre}' no representa dinero líquido (es una cuenta por cobrar / financiamiento) "
                f"y no puede utilizarse en {contexto}."
            ),
        )
