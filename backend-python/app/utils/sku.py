from __future__ import annotations

import re
import unicodedata
from sqlalchemy.orm import Session

from app.modelos import CatalogoArticulo

PALABRAS_CONECTORAS: set[str] = {
    "DE",
    "DEL",
    "LA",
    "EL",
    "LOS",
    "LAS",
    "PARA",
    "CON",
    "EN",
    "Y",
    "A",
    "AL",
    "POR",
}

PREFIJOS_CATEGORIA: dict[str, str] = {
    "RAM": "RAM",
    "MEMORIA": "RAM",
    "MEMORIAS": "RAM",
    "SSD": "SSD",
    "DISCO": "SSD",
    "DISCOS": "SSD",
    "NVME": "SSD",
    "ALMACENAMIENTO": "SSD",
    "HDD": "HDD",
    "CARG": "CARG",
    "CARGADOR": "CARG",
    "CARGADORES": "CARG",
    "ADAPTADOR": "CARG",
    "BAT": "BAT",
    "BATERIA": "BAT",
    "BATERIAS": "BAT",
    "PANT": "PANT",
    "PANTALLA": "PANT",
    "PANTALLAS": "PANT",
    "DISPLAY": "PANT",
    "TEC": "TEC",
    "TECLADO": "TEC",
    "TECLADOS": "TEC",
    "REP": "REP",
    "REPUESTO": "REP",
    "REPUESTOS": "REP",
    "ACC": "ACC",
    "ACCESORIO": "ACC",
    "ACCESORIOS": "ACC",
    "COMP": "COMP",
    "COMPONENTE": "COMP",
    "COMPONENTES": "COMP",
}

SINONIMOS_INICIALES_POR_PREFIJO: dict[str, set[str]] = {
    "RAM": {"MEMORIA", "MEMORIAS", "RAM"},
    "SSD": {"DISCO", "DISCOS", "SOLIDO", "SSD", "UNIDAD"},
    "HDD": {"DISCO", "DISCOS", "DURO", "HDD"},
    "CARG": {"CARG", "CARGADOR", "CARGADORES", "ADAPTADOR"},
    "BAT": {"BAT", "BATERIA", "BATERIAS"},
    "PANT": {"PANT", "PANTALLA", "PANTALLAS", "DISPLAY"},
    "TEC": {"TEC", "TECLADO", "TECLADOS"},
    "REP": {"REP", "REPUESTO", "REPUESTOS"},
    "ACC": {"ACC", "ACCESORIO", "ACCESORIOS"},
    "COMP": {"COMP", "COMPONENTE", "COMPONENTES"},
}

MAX_LARGO_BASE = 30


def _quitar_acentos_y_mayus(texto: str) -> str:
    norm = unicodedata.normalize("NFKD", texto or "")
    sin_tildes = "".join(c for c in norm if not unicodedata.combining(c))
    return sin_tildes.upper()


def _resolver_prefijo_categoria(categoria: str | None) -> str | None:
    if not categoria:
        return None
    limpia = _quitar_acentos_y_mayus(categoria).strip()
    if not limpia or limpia in {"GENERAL", "OTRO", "OTROS", "SIN CATEGORIA"}:
        return None
    tokens = re.findall(r"[A-Z0-9]+", limpia)
    if not tokens:
        return None
    for tok in tokens:
        if tok in PREFIJOS_CATEGORIA:
            return PREFIJOS_CATEGORIA[tok]
    primero = tokens[0]
    return primero[:5] if len(primero) > 5 else primero


def construir_sku_base(descripcion: str, categoria: str | None = None) -> str:
    """
    Construye un código SKU limpio, legible y en mayúsculas a partir de la descripción
    y la categoría opcional.
    Ejemplos:
      - ("Batería Dell 3190 Original", None) -> "BAT-DELL-3190-ORIGINAL"
      - ("Memoria RAM DDR4 8GB Kingston", "RAM") -> "RAM-DDR4-8GB-KINGSTON"
      - ("Cargador Lenovo 65W Tipo C", "CARG") -> "CARG-LENOVO-65W-TIPO-C"
    """
    limpia = _quitar_acentos_y_mayus(descripcion)
    tokens_raw = re.findall(r"[A-Z0-9]+", limpia)
    tokens = [t for t in tokens_raw if t not in PALABRAS_CONECTORAS]
    if not tokens:
        tokens = tokens_raw

    prefijo = _resolver_prefijo_categoria(categoria)

    # Si no se pasó categoría explícita, inferir prefijo corto si el primer término es conocido
    if prefijo is None and tokens:
        if tokens[0] in PREFIJOS_CATEGORIA and PREFIJOS_CATEGORIA[tokens[0]] in {
            "RAM",
            "SSD",
            "HDD",
            "CARG",
            "BAT",
            "PANT",
            "TEC",
        }:
            prefijo = PREFIJOS_CATEGORIA[tokens[0]]

    if prefijo:
        sinonimos = SINONIMOS_INICIALES_POR_PREFIJO.get(prefijo, {prefijo})
        # Evitar redundancias iniciales como RAM-MEMORIA-RAM-... o BAT-BATERIA-...
        while tokens and tokens[0] in sinonimos:
            tokens = tokens[1:]
        partes = [prefijo, *tokens] if tokens else [prefijo]
    else:
        partes = tokens if tokens else ["ITEM"]

    codigo = "-".join(partes)
    codigo = re.sub(r"-{2,}", "-", codigo).strip("-")

    if len(codigo) > MAX_LARGO_BASE:
        recortado = codigo[:MAX_LARGO_BASE].rstrip("-")
        codigo = recortado or codigo[:MAX_LARGO_BASE]

    return codigo or "ITEM"


def generar_sku_desde_descripcion(
    db: Session,
    descripcion: str,
    categoria: str | None = None,
    reservados: set[str] | None = None,
) -> str:
    """
    Genera un SKU único consultando la tabla `catalogo_articulos` (y el set opcional
    `reservados` para cargas masivas). Si el código base ya existe, agrega sufijo
    correlativo -02, -03, etc.
    """
    base = construir_sku_base(descripcion, categoria)
    ocupados: set[str] = {s.upper() for s in (reservados or set())}

    # Consultar coincidencias existentes que empiecen por el prefijo base
    prefijo_consulta = base[: max(1, MAX_LARGO_BASE - 4)]
    existentes = (
        db.query(CatalogoArticulo.sku)
        .filter(CatalogoArticulo.sku.ilike(f"{prefijo_consulta}%"))
        .all()
    )
    ocupados.update(row[0].upper() for row in existentes if row[0])

    if base not in ocupados:
        if reservados is not None:
            reservados.add(base)
        return base

    correlativo = 2
    while True:
        sufijo = f"-{correlativo:02d}"
        base_rec = base[: MAX_LARGO_BASE - len(sufijo)].rstrip("-")
        candidato = f"{base_rec}{sufijo}"
        if candidato not in ocupados:
            # Doble verificación exacta por si el recorte acortó el prefijo
            existe_exacto = (
                db.query(CatalogoArticulo.id)
                .filter(CatalogoArticulo.sku == candidato)
                .first()
            )
            if existe_exacto is None:
                if reservados is not None:
                    reservados.add(candidato)
                return candidato
        correlativo += 1
