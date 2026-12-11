"""Normalizador comercial de especificaciones de equipos para Lista de Precios y Precios por Modelo.

Agrupa equipos idénticos comercialmente ignorando variaciones irrelevantes de hardware
(marca de SSD, cantidad/MHz de módulos RAM, 119GB vs 128GB, gráficos integrados estándar),
pero separando siempre cuando difieren en:
- Modelo
- Procesador
- RAM total (GB)
- Almacenamiento comercial (GB/TB)
- Gráfica dedicada (NVIDIA / GTX / RTX / Quadro / Radeon RX / Pro / Arc)
- Pantalla táctil (Táctil / Touch)
"""
from __future__ import annotations

import re
from typing import Any


_RE_CPU_CORES = re.compile(
    r"(?:Intel\s*)?(?:Core\s*)?(i[3579][-\s]?\d{4,5}[A-Za-z0-9]*|Ultra\s*[579][-\s]?\d{3}[A-Za-z0-9]*|Ryzen\s*[3579](?:\s*PRO)?[-\s]?\d{4}[A-Za-z0-9]*|Celeron\s*[A-Za-z0-9-]+|Pentium\s*[A-Za-z0-9-]+|Xeon\s*[A-Za-z0-9-]+|Apple\s*M[1-5](?:\s*(?:Pro|Max|Ultra))?)",
    re.IGNORECASE,
)
_RE_RAM_TOTAL = re.compile(r"\((\d{1,3})\s*GB\s*Total\)", re.IGNORECASE)
_RE_RAM_GB = re.compile(r"\b(\d{1,3})\s*GB\b", re.IGNORECASE)
_RE_DISCO_TB = re.compile(r"\b(\d+(?:[.,]\d+)?)\s*TB\b", re.IGNORECASE)
_RE_DISCO_GB = re.compile(r"\b(\d{2,4})\s*GB\b", re.IGNORECASE)
_RE_GPU_DEDICADA = re.compile(
    r"(NVIDIA\s+(?:GeForce\s+)?(?:RTX|GTX|MX|Quadro|T\d{3,4}|A\d{3,4})[A-Za-z0-9\s-]{0,18}|(?:RTX|GTX|Quadro)\s*[A-Za-z0-9\s-]{1,14}|Radeon\s+(?:RX|Pro)\s*[A-Za-z0-9\s-]{1,14}|Intel\s+Arc\s*[A-Za-z0-9\s-]{1,12})",
    re.IGNORECASE,
)
_RE_TACTIL = re.compile(
    r"\b(t[aá]ctil|touchscreen|touch|2\s*en\s*1|2-in-1)\b",
    re.IGNORECASE,
)


def _limpiar_espacios(texto: str) -> str:
    return " ".join((texto or "").split()).strip()


def normalizar_procesador(procesador: str, configuracion: str = "") -> str:
    """Devuelve el nombre comercial limpio del procesador (ej. 'Core i5-8250U', 'Ryzen 5 PRO 4650U')."""
    fuente = _limpiar_espacios(procesador) or _limpiar_espacios(configuracion)
    if not fuente:
        return ""
    limpio = re.sub(r"\(R\)|\(TM\)|\bCPU\b|@\s*[\d.,]+\s*GHz", " ", fuente, flags=re.IGNORECASE)
    limpio = _limpiar_espacios(limpio)
    m = _RE_CPU_CORES.search(limpio)
    if m:
        val = _limpiar_espacios(m.group(1))
        if re.match(r"^i[3579]", val, re.IGNORECASE):
            return f"Core {val[0].lower()}{val[1:].upper()}"
        return val
    # Si hay texto en procesador pero no matcheó patrón conocido, devolver versión limpia corta
    if procesador.strip():
        return limpio[:40]
    return ""


def normalizar_ram(ram: str, configuracion: str = "") -> str:
    """Devuelve la RAM total comercial en GB (ej. '8GB RAM', '16GB RAM'), ignorando marcas/MHz/módulos."""
    for fuente in (ram, configuracion):
        txt = _limpiar_espacios(fuente)
        if not txt:
            continue
        m_tot = _RE_RAM_TOTAL.search(txt)
        if m_tot:
            gb = int(m_tot.group(1))
            if 1 <= gb <= 256:
                return f"{gb}GB RAM"
        # Si viene en campo dedicado `ram`, buscar cualquier número GB razonable de RAM
        if fuente is ram:
            nums = [int(x) for x in _RE_RAM_GB.findall(txt) if 2 <= int(x) <= 256]
            if nums:
                # Si aparecen varios módulos sin "(X GB Total)" (ej. 4GB + 4GB), sumar si hay "+"
                if "+" in txt and len(nums) >= 2:
                    return f"{sum(nums)}GB RAM"
                return f"{max(nums)}GB RAM"
        else:
            # En texto libre de configuración, buscar patrón "8GB RAM" o "16GB" pequeño (<=64)
            m_ram_cfg = re.search(r"\b(4|6|8|12|16|20|24|32|48|64)\s*GB(?:\s*(?:RAM|DDR\d?))?\b", txt, re.IGNORECASE)
            if m_ram_cfg:
                return f"{int(m_ram_cfg.group(1))}GB RAM"
    return ""


def _redondear_capacidad_disco_gb(gb: int) -> str:
    """Normaliza capacidades binarias reportadas por Windows (119GB->128GB, 238GB->256GB, 476GB->512GB, 953GB->1TB)."""
    if 100 <= gb <= 140:
        return "128GB"
    if 141 <= gb <= 200:
        return "180GB"
    if 210 <= gb <= 270:
        return "256GB"
    if 440 <= gb <= 530:
        return "512GB"
    if 880 <= gb <= 1100:
        return "1TB"
    if 1750 <= gb <= 2150:
        return "2TB"
    if gb >= 1000:
        return f"{round(gb / 1000)}TB"
    return f"{gb}GB"


def normalizar_disco(disco: str, configuracion: str = "") -> str:
    """Devuelve la capacidad comercial de almacenamiento (ej. '128GB SSD', '256GB SSD', '512GB SSD', '1TB SSD')."""
    for fuente in (disco, configuracion):
        txt = _limpiar_espacios(fuente)
        if not txt:
            continue
        tipo_alm = "HDD" if re.search(r"\bHDD\b", txt, re.IGNORECASE) else "SSD"
        m_tb = _RE_DISCO_TB.search(txt)
        if m_tb:
            val_tb = m_tb.group(1).replace(",", ".")
            val_tb = val_tb.rstrip("0").rstrip(".") if "." in val_tb else val_tb
            return f"{val_tb}TB {tipo_alm}"
        nums = [int(x) for x in _RE_DISCO_GB.findall(txt) if int(x) >= 60]
        if nums:
            # Si hay múltiples particiones/discos pequeños, tomar el mayor
            cap = _redondear_capacidad_disco_gb(max(nums))
            return f"{cap} {tipo_alm}"
    return ""


def normalizar_grafica_dedicada(gpu: str, configuracion: str = "") -> str:
    """Solo devuelve gráfica si es dedicada (NVIDIA/GTX/RTX/Quadro/Radeon RX/Pro/Arc); ignora integradas estándar."""
    for fuente in (gpu, configuracion):
        txt = _limpiar_espacios(fuente)
        if not txt:
            continue
        m = _RE_GPU_DEDICADA.search(txt)
        if m:
            return _limpiar_espacios(m.group(1))
    return ""


def es_pantalla_tactil(*textos: str) -> bool:
    combinado = " ".join(_limpiar_espacios(t) for t in textos if t)
    return bool(_RE_TACTIL.search(combinado))


def perfil_comercial_equipo(eq: Any) -> dict[str, Any]:
    """Construye la clave comercial normalizada y la descripción limpia de un equipo."""
    marca = _limpiar_espacios(getattr(eq, "marca", None) or "")
    modelo_raw = _limpiar_espacios(getattr(eq, "modelo", None) or "")
    if marca and modelo_raw and not modelo_raw.lower().startswith(marca.lower()):
        modelo_mostrar = f"{marca} {modelo_raw}"
    else:
        modelo_mostrar = modelo_raw or marca or "Equipo"

    cpu_raw = getattr(eq, "procesador", None) or ""
    ram_raw = getattr(eq, "ram_detectada", None) or ""
    disco_raw = getattr(eq, "disco_detectado", None) or ""
    gpu_raw = getattr(eq, "gpu_video", None) or ""
    config_raw = getattr(eq, "configuracion", None) or ""
    nota_raw = getattr(eq, "nota", None) or ""
    obs_raw = getattr(eq, "observaciones_tecnico", None) or ""

    cpu = normalizar_procesador(cpu_raw, config_raw)
    ram = normalizar_ram(ram_raw, config_raw)
    disco = normalizar_disco(disco_raw, config_raw)
    gpu = normalizar_grafica_dedicada(gpu_raw, config_raw)
    tactil = es_pantalla_tactil(modelo_mostrar, config_raw, obs_raw, nota_raw)

    partes_caract = [p for p in [cpu, ram, disco, gpu, ("Táctil" if tactil else "")] if p]
    caracteristicas = " · ".join(partes_caract) if partes_caract else _limpiar_espacios(config_raw)

    clave = (
        modelo_mostrar.upper(),
        cpu.upper(),
        ram.upper(),
        disco.upper(),
        gpu.upper(),
        "TACTIL" if tactil else "",
    )
    return {
        "clave": clave,
        "clave_str": "|".join(clave),
        "marca": marca,
        "modelo": modelo_mostrar,
        "procesador": cpu,
        "ram": ram,
        "almacenamiento": disco,
        "grafica": gpu,
        "tactil": tactil,
        "caracteristicas": caracteristicas,
    }
