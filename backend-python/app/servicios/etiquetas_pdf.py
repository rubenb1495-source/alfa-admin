"""Generador de Etiquetas PDF por Serial (Code128 + QR) para Tekio Electronics.
Formatos soportados:
- termica: etiqueta adhesiva térmica 50x30mm horizontal (1 etiqueta por página)
- carta: hoja tamaño carta (Letter) con cuadrícula recortable/autoadhesiva de 2x4 (8 etiquetas por página)
"""
from __future__ import annotations

from io import BytesIO
import os
import re
from typing import Any, Literal
from urllib.parse import quote

from reportlab.graphics import renderPDF, renderSVG
from reportlab.graphics.barcode import code128, qr
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas


COLOR_ALFA_NARANJA = colors.HexColor("#003566")
COLOR_ALFA_CARBON = colors.HexColor("#001D3D")
COLOR_GRIS_TEXTO = colors.HexColor("#4B5563")
COLOR_BORDE = colors.HexColor("#D1D5DB")
COLOR_VERDE = colors.HexColor("#047857")
COLOR_AMBAR = colors.HexColor("#B45309")
COLOR_ROJO = colors.HexColor("#B91C1C")


def _truncar(texto: str, max_chars: int) -> str:
    limpio = " ".join(str(texto or "").split()).strip()
    if len(limpio) <= max_chars:
        return limpio
    return limpio[: max(1, max_chars - 1)].rstrip() + "…"


def _limpiar_cpu_corto(cpu_raw: str) -> str:
    txt = " ".join(str(cpu_raw or "").split()).strip()
    if not txt:
        return ""
    txt = re.sub(r"\(R\)|\(TM\)|CPU\s*@.*$|@\s*\d+(?:\.\d+)?\s*GHz", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bIntel\s+Core\b", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bAMD\b", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bProcessor\b", "", txt, flags=re.IGNORECASE)
    return " ".join(txt.split()).strip()


def _formatear_ram_etiqueta(ram_raw: str, config_raw: str = "") -> str:
    """Extrae y formatea la capacidad de RAM (ej. '16GB RAM') o devuelve 'Sin RAM' si está vacía/0."""
    txt = " ".join(str(ram_raw or "").split()).strip()
    if not txt and config_raw:
        # Buscar mención explícita de RAM en configuracion
        m_cfg = re.search(
            r"(\d+)\s*GB\s*(?:DDR\d[A-Z]?|LPDDR\d[A-Z]?|RAM|TOTAL)",
            config_raw,
            flags=re.IGNORECASE,
        )
        if not m_cfg:
            # Si hay patrón "8GB / 256GB" o "16GB / 512GB"
            m_cfg = re.search(r"\b(4|8|12|16|20|24|32|48|64)\s*GB\b", config_raw, flags=re.IGNORECASE)
        if m_cfg:
            txt = f"{m_cfg.group(1)}GB"

    low = txt.lower().strip()
    if not low or low in ("0", "0gb", "0 gb", "sin ram", "no", "none", "n/a", "-", "pendiente"):
        return "Sin RAM"

    # Detectar "(8 GB Total)" o "16GB"
    m_tot = re.search(r"(\d+)\s*GB\s*total", txt, flags=re.IGNORECASE)
    if m_tot:
        gb = int(m_tot.group(1))
        return "Sin RAM" if gb <= 0 else f"{gb}GB RAM"

    m_gb = re.search(r"(\d+)\s*GB", txt, flags=re.IGNORECASE)
    if m_gb:
        gb = int(m_gb.group(1))
        return "Sin RAM" if gb <= 0 else f"{gb}GB RAM"

    if txt.isdigit():
        gb = int(txt)
        return "Sin RAM" if gb <= 0 else f"{gb}GB RAM"

    return txt if "ram" in low else f"{txt} RAM"


def _formatear_disco_etiqueta(disco_raw: str, config_raw: str = "") -> str:
    """Extrae y formatea la capacidad de disco (ej. '512GB SSD') o devuelve 'Sin Disco' si está vacía/0."""
    txt = " ".join(str(disco_raw or "").split()).strip()
    if not txt and config_raw:
        m_cfg = re.search(
            r"(\d+(?:\.\d+)?)\s*(TB|GB)\s*(?:NVME|SSD|M\.2|HDD|SATA)?",
            config_raw,
            flags=re.IGNORECASE,
        )
        # Evitar confundir la RAM con el disco si hay varios GB
        matches = list(
            re.finditer(
                r"(\d+(?:\.\d+)?)\s*(TB|GB)(?:\s*(NVME|SSD|M\.2|HDD|SATA))?",
                config_raw,
                flags=re.IGNORECASE,
            )
        )
        for m in matches:
            val_num = float(m.group(1))
            unidad = m.group(2).upper()
            tipo_d = (m.group(3) or "").upper()
            if unidad == "TB" or val_num >= 100 or tipo_d in ("NVME", "SSD", "M.2", "HDD", "SATA"):
                txt = f"{m.group(1)}{unidad} {tipo_d}".strip()
                break
        else:
            if m_cfg and (m_cfg.group(2).upper() == "TB" or float(m_cfg.group(1)) >= 100):
                txt = m_cfg.group(0).strip()

    low = txt.lower().strip()
    if not low or low in ("0", "0gb", "0 gb", "sin disco", "no", "none", "n/a", "-", "pendiente"):
        return "Sin Disco"

    tipo_suf = "NVMe" if "nvme" in low else ("HDD" if "hdd" in low else "SSD")
    m_tb = re.search(r"(\d+(?:\.\d+)?)\s*TB", txt, flags=re.IGNORECASE)
    if m_tb:
        val_f = float(m_tb.group(1))
        if val_f <= 0:
            return "Sin Disco"
        val_s = str(int(val_f)) if val_f.is_integer() else m_tb.group(1)
        return f"{val_s}TB {tipo_suf}"

    m_gb = re.search(r"(\d+)\s*GB", txt, flags=re.IGNORECASE)
    if m_gb:
        gb = int(m_gb.group(1))
        if gb <= 0:
            return "Sin Disco"
        # Normalizar capacidades reales de SSD (119GB->128GB, 238GB->256GB, 476GB->512GB)
        if 110 <= gb <= 130:
            gb = 128
        elif 220 <= gb <= 260:
            gb = 256
        elif 460 <= gb <= 520:
            gb = 512
        elif 900 <= gb <= 1024:
            return f"1TB {tipo_suf}"
        return f"{gb}GB {tipo_suf}"

    if txt.isdigit():
        gb = int(txt)
        return "Sin Disco" if gb <= 0 else f"{gb}GB {tipo_suf}"

    return txt


def _extraer_specs_etiqueta(datos: dict[str, Any]) -> tuple[str, str, str, str]:
    """Retorna (cpu_corto, ram_fmt, disco_fmt, franja_hardware)."""
    config = str(datos.get("configuracion") or "").strip()
    cpu_raw = str(datos.get("procesador") or "").strip()
    if not cpu_raw and config:
        # Tomar el primer segmento antes de "/" si parece CPU
        primero = config.split("/")[0].strip()
        if re.search(r"(i[3579]|ryzen|celeron|pentium|xeon|athlon|m[1234]|core)", primero, flags=re.IGNORECASE):
            cpu_raw = primero

    ram_raw = (
        datos.get("ram")
        or datos.get("memoria_ram")
        or datos.get("ram_detectada")
        or ""
    )
    disco_raw = (
        datos.get("almacenamiento")
        or datos.get("disco")
        or datos.get("capacidad_disco")
        or datos.get("disco_detectado")
        or ""
    )

    cpu_corto = _limpiar_cpu_corto(cpu_raw)
    ram_fmt = _formatear_ram_etiqueta(str(ram_raw or ""), config)
    disco_fmt = _formatear_disco_etiqueta(str(disco_raw or ""), config)

    partes_hw = [p for p in [cpu_corto, ram_fmt, disco_fmt] if p]
    franja_hw = " | ".join(partes_hw)
    return cpu_corto, ram_fmt, disco_fmt, franja_hw


def _resolver_tipo_etiqueta(
    datos: dict[str, Any],
    tipo: Literal["auto", "recepcion", "final"] = "auto",
) -> Literal["recepcion", "final"]:
    t = (tipo or "auto").strip().lower()
    if t == "recepcion":
        return "recepcion"
    if t == "final":
        return "final"
    verificado = bool(datos.get("especificaciones_verificadas"))
    estado = str(datos.get("estado") or "").upper()
    return "final" if (verificado or estado == "LISTO") else "recepcion"


def _dibujar_etiqueta(
    c: canvas.Canvas,
    x: float,
    y: float,
    w: float,
    h: float,
    datos: dict[str, Any],
    nombre_tienda: str = "ALFA IMPORTACIONES",
    dibujar_borde: bool = True,
    tipo: Literal["auto", "recepcion", "final"] = "auto",
) -> None:
    """Dibuja una etiqueta completa (Carta 2x4) en modo 'recepcion' o 'final'."""
    pad = 2.6 * mm
    serial = str(datos.get("serial") or "").strip().upper()
    verificado = bool(datos.get("especificaciones_verificadas"))
    provisional = bool(datos.get("serial_provisional"))
    estado = str(datos.get("estado") or "").upper()
    version = int(datos.get("version_etiqueta") or 1)
    marca = str(datos.get("marca") or "").strip()
    modelo = str(datos.get("modelo") or "").strip()
    lote = str(datos.get("numero_compra") or "").strip()
    fecha_ing = str(datos.get("fecha_recepcion") or "").strip()
    cargador = bool(datos.get("incluye_cargador", True))
    tipo_efectivo = _resolver_tipo_etiqueta(datos, tipo)
    cpu_corto, ram_fmt, disco_fmt, franja_hw = _extraer_specs_etiqueta(datos)

    c.saveState()

    if dibujar_borde:
        c.setStrokeColor(COLOR_BORDE)
        c.setLineWidth(0.6)
        c.roundRect(x, y, w, h, 2.2 * mm, stroke=1, fill=0)

    # Franja superior oscura de marca
    header_h = 6.0 * mm
    c.setFillColor(COLOR_ALFA_CARBON)
    c.roundRect(x, y + h - header_h, w, header_h, 2.0 * mm, stroke=0, fill=1)
    c.rect(x, y + h - header_h, w, 2.0 * mm, stroke=0, fill=1)

    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 7.2)
    c.drawString(x + pad, y + h - header_h + 1.9 * mm, _truncar(f"{nombre_tienda} v{version}", 24))

    # Badge de estado en cabecera derecha
    if provisional:
        badge_txt = "PROVISIONAL"
        badge_bg = COLOR_ROJO
    elif estado == "HOSPITAL":
        badge_txt = "HOSPITAL"
        badge_bg = COLOR_ROJO
    elif tipo_efectivo == "final":
        badge_txt = "LISTO" if estado == "LISTO" else "VERIFICADO"
        badge_bg = COLOR_VERDE
    else:
        badge_txt = "RECEPCIÓN"
        badge_bg = COLOR_AMBAR

    badge_w = 22.5 * mm if len(badge_txt) > 8 else 18.5 * mm
    badge_h = 4.0 * mm
    bx = x + w - pad - badge_w
    by = y + h - header_h + 1.0 * mm
    c.setFillColor(badge_bg)
    c.roundRect(bx, by, badge_w, badge_h, 1.1 * mm, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 5.6)
    c.drawCentredString(bx + badge_w / 2, by + 1.2 * mm, badge_txt)

    # Área de contenido
    top_y = y + h - header_h - 1.5 * mm
    qr_size = 15.0 * mm
    qr_x = x + w - pad - qr_size
    qr_y = y + pad + 3.2 * mm

    # QR inteligente del serial
    try:
        frontend_url = (
            os.getenv("FRONTEND_URL")
            or "https://alfa-admin-web.vercel.app"
        ).rstrip("/")
        qr_payload = (
            f"{frontend_url}/escaner?serial={quote(serial)}"
            if serial
            else "SIN-SERIAL"
        )
        qr_widget = qr.QrCodeWidget(qr_payload)
        bounds = qr_widget.getBounds()
        bw = max(1.0, bounds[2] - bounds[0])
        bh = max(1.0, bounds[3] - bounds[1])
        d_qr = Drawing(qr_size, qr_size, transform=[qr_size / bw, 0, 0, qr_size / bh, 0, 0])
        d_qr.add(qr_widget)
        renderPDF.draw(d_qr, c, qr_x, qr_y)
    except Exception:
        pass

    # Marca y Modelo exacto (sin alterar)
    info_x = x + pad
    titulo_eq = (
        modelo
        if (marca and modelo.lower().startswith(marca.lower()))
        else f"{marca} {modelo}".strip()
    ) or "Equipo sin modelo"
    c.setFillColor(COLOR_ALFA_CARBON)
    c.setFont("Helvetica-Bold", 8.2)
    c.drawString(info_x, top_y - 2.6 * mm, _truncar(titulo_eq, 42))

    # Franja destacada de Hardware o nota de Recepción
    hw_y = top_y - 7.8 * mm
    hw_w = w - 2 * pad
    if tipo_efectivo == "final":
        c.setFillColor(colors.HexColor("#FDF0EB"))
        c.setStrokeColor(COLOR_ALFA_NARANJA)
        c.setLineWidth(0.5)
        c.roundRect(info_x, hw_y - 1.0 * mm, hw_w, 4.6 * mm, 1.0 * mm, stroke=1, fill=1)
        c.setFillColor(COLOR_ALFA_CARBON)
        c.setFont("Helvetica-Bold", 6.6)
        c.drawString(info_x + 1.5 * mm, hw_y + 0.5 * mm, _truncar(franja_hw, 50))
    else:
        c.setFillColor(colors.HexColor("#FEF3C7"))
        c.setStrokeColor(COLOR_AMBAR)
        c.setLineWidth(0.4)
        c.roundRect(info_x, hw_y - 1.0 * mm, hw_w, 4.6 * mm, 1.0 * mm, stroke=1, fill=1)
        c.setFillColor(COLOR_ALFA_CARBON)
        c.setFont("Helvetica-Bold", 6.2)
        if ram_fmt == "Sin RAM" and disco_fmt == "Sin Disco":
            txt_rec = f"Specs pendientes | {ram_fmt} | {disco_fmt}"
        else:
            txt_rec = franja_hw
        c.drawString(info_x + 1.5 * mm, hw_y + 0.5 * mm, _truncar(txt_rec, 50))

    # S/N en negrita + Código de barras Code128
    sn_y = hw_y - 4.6 * mm
    c.setFillColor(COLOR_ALFA_CARBON)
    serial_font = 9.2 if len(serial) <= 16 else 7.6
    c.setFont("Helvetica-Bold", serial_font)
    c.drawString(info_x, sn_y, _truncar(f"S/N: {serial or 'SIN SERIAL'}", 30))

    bc_y = sn_y - 8.0 * mm
    bc_max_w = w - 2 * pad - qr_size - 2.0 * mm
    try:
        bar_w = 0.26 * mm if len(serial) <= 14 else (0.20 * mm if len(serial) <= 20 else 0.16 * mm)
        bc = code128.Code128(
            serial or "SIN-SERIAL",
            barHeight=6.8 * mm,
            barWidth=bar_w,
            quiet=False,
        )
        if bc.width > bc_max_w and bc.width > 0:
            scale = bc_max_w / bc.width
            c.saveState()
            c.translate(info_x, bc_y)
            c.scale(scale, 1.0)
            bc.drawOn(c, 0, 0)
            c.restoreState()
        else:
            bc.drawOn(c, info_x, bc_y)
    except Exception:
        pass

    # Pie compacto
    pie_y = y + 1.8 * mm
    c.setFillColor(COLOR_GRIS_TEXTO)
    c.setFont("Helvetica-Bold" if tipo_efectivo == "final" else "Helvetica", 5.6)
    if tipo_efectivo == "final":
        c.drawString(info_x, pie_y, "Garantía 6 meses | Batería mín. 2h")
    else:
        lote_txt = f"Lote: {lote}" if lote else "Recepción"
        c.drawString(
            info_x,
            pie_y,
            _truncar(f"{lote_txt} | Ingreso: {fecha_ing or '—'} | Cargador: {'Sí' if cargador else 'No'}", 54),
        )

    c.restoreState()


def _envolver_lineas(texto: str, max_chars: int, max_lineas: int = 2) -> list[str]:
    """Divide un texto en hasta `max_lineas` líneas respetando palabras cuando es posible."""
    palabras = " ".join(str(texto or "").split()).split()
    if not palabras:
        return []
    lineas: list[str] = []
    actual = ""
    for pal in palabras:
        candidato = f"{actual} {pal}".strip() if actual else pal
        if len(candidato) <= max_chars:
            actual = candidato
        else:
            if actual:
                lineas.append(actual)
                if len(lineas) >= max_lineas:
                    break
            actual = pal[:max_chars]
    if actual and len(lineas) < max_lineas:
        lineas.append(actual)
    if len(lineas) == max_lineas and len(" ".join(palabras)) > sum(len(l) for l in lineas) + max_lineas - 1:
        lineas[-1] = _truncar(lineas[-1], max_chars)
    return lineas


def _dibujar_etiqueta_50x30(
    c: canvas.Canvas,
    w: float,
    h: float,
    datos: dict[str, Any],
    nombre_tienda: str = "ALFA",
    tipo: Literal["auto", "recepcion", "final"] = "auto",
) -> None:
    """Layout horizontal 50x30mm (NIIMBOT B1) 50/50 SIN código de barras:
    - Mitad izquierda: texto grande y legible (Modelo, CPU, RAM/Disco en recuadro, S/N y pie)
    - Mitad derecha: código QR grande (22.8x22.8mm) para escaneo instantáneo.
    """
    pad = 1.2 * mm
    serial = str(datos.get("serial") or "").strip().upper()
    provisional = bool(datos.get("serial_provisional"))
    estado = str(datos.get("estado") or "").upper()
    version = int(datos.get("version_etiqueta") or 1)
    marca = str(datos.get("marca") or "").strip()
    modelo = str(datos.get("modelo") or "").strip()
    lote = str(datos.get("numero_compra") or "").strip()
    fecha_ing = str(datos.get("fecha_recepcion") or "").strip()
    tipo_efectivo = _resolver_tipo_etiqueta(datos, tipo)
    cpu_corto, ram_fmt, disco_fmt, _ = _extraer_specs_etiqueta(datos)

    c.saveState()

    # 1. Barra superior compacta (3.2mm)
    header_h = 3.2 * mm
    c.setFillColor(colors.black)
    c.rect(0.8 * mm, h - header_h - 0.5 * mm, w - 1.6 * mm, header_h, stroke=0, fill=1)

    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 5.8)
    c.drawString(pad + 0.3 * mm, h - header_h + 0.4 * mm, f"{_truncar(nombre_tienda, 12)} v{version}")

    if provisional:
        badge_txt = "PROVISIONAL"
    elif estado == "HOSPITAL":
        badge_txt = "HOSPITAL"
    elif tipo_efectivo == "final":
        badge_txt = "LISTO" if estado == "LISTO" else "VERIFICADO"
    else:
        badge_txt = "RECEPCION"

    c.setFont("Helvetica-Bold", 5.4)
    c.drawRightString(w - pad - 0.3 * mm, h - header_h + 0.4 * mm, badge_txt)

    # 2. QR GRANDE ocupando toda la mitad derecha (22.8 x 22.8 mm)
    qr_size = 22.8 * mm
    qr_x = w - pad - qr_size
    cuerpo_h = h - header_h - 1.2 * mm
    qr_y = max(0.8 * mm, (cuerpo_h - qr_size) / 2.0 + 0.4 * mm)
    try:
        frontend_url = (
            os.getenv("FRONTEND_URL")
            or "https://alfa-admin-web.vercel.app"
        ).rstrip("/")
        qr_payload = (
            f"{frontend_url}/escaner?serial={quote(serial)}"
            if serial
            else "SIN-SERIAL"
        )
        qr_widget = qr.QrCodeWidget(qr_payload)
        bounds = qr_widget.getBounds()
        bw = max(1.0, bounds[2] - bounds[0])
        bh = max(1.0, bounds[3] - bounds[1])
        d_qr = Drawing(qr_size, qr_size, transform=[qr_size / bw, 0, 0, qr_size / bh, 0, 0])
        d_qr.add(qr_widget)
        renderPDF.draw(d_qr, c, qr_x, qr_y)
    except Exception:
        pass

    # 3. Mitad izquierda (x = 1.2mm .. 25.2mm, ancho útil = 24.0mm)
    col_w = qr_x - pad - 0.8 * mm
    top_y = h - header_h - 1.4 * mm
    titulo_eq = (
        modelo
        if (marca and modelo.lower().startswith(marca.lower()))
        else f"{marca} {modelo}".strip()
    ) or "Equipo"

    c.setFillColor(colors.black)
    lineas_mod = _envolver_lineas(titulo_eq, 16, max_lineas=2)
    c.setFont("Helvetica-Bold", 6.8 if len(lineas_mod) == 1 else 6.2)
    cur_y = top_y - 2.0 * mm
    for idx_m, lm in enumerate(lineas_mod):
        c.drawString(pad, cur_y, lm)
        cur_y -= 2.6 * mm if idx_m == 0 and len(lineas_mod) > 1 else 0

    if tipo_efectivo == "final":
        # CPU arriba del recuadro de RAM/Disco
        cpu_y = cur_y - 2.6 * mm
        c.setFont("Helvetica-Bold", 5.3)
        c.drawString(pad, cpu_y, _truncar(cpu_corto or "CPU Verificado", 20))

        # Recuadro destacado con RAM (línea 1) y Disco (línea 2) en grande
        box_h = 6.0 * mm
        box_y = cpu_y - box_h - 1.0 * mm
        c.setStrokeColor(colors.black)
        c.setLineWidth(0.55)
        c.rect(pad, box_y, col_w, box_h, stroke=1, fill=0)
        c.setFont("Helvetica-Bold", 6.2)
        c.drawString(pad + 0.9 * mm, box_y + 3.4 * mm, _truncar(ram_fmt, 18))
        c.drawString(pad + 0.9 * mm, box_y + 0.9 * mm, _truncar(disco_fmt, 18))

        # S/N en negrita
        sn_txt = f"S/N: {serial or 'SIN SERIAL'}"
        sn_font = 6.2 if len(sn_txt) <= 16 else (5.4 if len(sn_txt) <= 20 else 4.7)
        c.setFont("Helvetica-Bold", sn_font)
        c.drawString(pad, box_y - 3.0 * mm, _truncar(sn_txt, 24))

        # Pie de garantía y batería en la parte inferior izquierda
        c.setFont("Helvetica-Bold", 4.5)
        c.drawString(pad, 3.3 * mm, "Garantia 6 meses")
        c.setFont("Helvetica", 4.4)
        c.drawString(pad, 1.3 * mm, "Bateria min. 2h")
    else:
        # Etiqueta de Recepción en mitad izquierda
        rec_y = cur_y - 3.2 * mm
        box_h = 6.0 * mm
        box_y = rec_y - box_h + 1.4 * mm
        c.setStrokeColor(colors.black)
        c.setLineWidth(0.45)
        c.rect(pad, box_y, col_w, box_h, stroke=1, fill=0)
        c.setFont("Helvetica-Bold", 5.8)
        c.drawString(pad + 0.9 * mm, box_y + 3.4 * mm, _truncar(ram_fmt, 18))
        c.drawString(pad + 0.9 * mm, box_y + 0.9 * mm, _truncar(disco_fmt, 18))

        c.setFont("Helvetica", 4.8)
        meta1 = _truncar(lote or "Por preparar", 21)
        meta2 = _truncar(f"Ing: {fecha_ing}" if fecha_ing else "Specs pendientes", 21)
        c.drawString(pad, box_y - 2.6 * mm, meta1)
        c.drawString(pad, box_y - 4.8 * mm, meta2)

        sn_txt = f"S/N: {serial or 'SIN SERIAL'}"
        sn_font = 6.2 if len(sn_txt) <= 16 else (5.4 if len(sn_txt) <= 20 else 4.7)
        c.setFont("Helvetica-Bold", sn_font)
        c.drawString(pad, 2.0 * mm, _truncar(sn_txt, 24))

    c.restoreState()


def generar_etiquetas_pdf(
    equipos_datos: list[dict[str, Any]],
    formato: Literal["termica", "carta"] = "termica",
    nombre_tienda: str = "ALFA IMPORTACIONES",
    tipo: Literal["auto", "recepcion", "final"] = "auto",
) -> bytes:
    """Genera el PDF con una o varias etiquetas de equipos (tipo: auto | recepcion | final)."""
    buf = BytesIO()
    fmt = (formato or "termica").strip().lower()

    if fmt == "carta":
        page_w, page_h = letter
        c = canvas.Canvas(buf, pagesize=letter)
        margin_x = 12 * mm
        margin_y = 14 * mm
        cols = 2
        rows = 4
        gap_x = 6 * mm
        gap_y = 5 * mm
        cell_w = (page_w - 2 * margin_x - (cols - 1) * gap_x) / cols
        cell_h = (page_h - 2 * margin_y - (rows - 1) * gap_y) / rows

        for idx, eq_d in enumerate(equipos_datos):
            pos = idx % (cols * rows)
            if idx > 0 and pos == 0:
                c.showPage()
            col_i = pos % cols
            row_i = pos // cols
            x = margin_x + col_i * (cell_w + gap_x)
            y = page_h - margin_y - (row_i + 1) * cell_h - row_i * gap_y
            _dibujar_etiqueta(
                c,
                x,
                y,
                cell_w,
                cell_h,
                eq_d,
                nombre_tienda=nombre_tienda,
                dibujar_borde=True,
                tipo=tipo,
            )
        c.save()
        return buf.getvalue()

    # Formato térmica adhesiva 50x30mm horizontal (1 etiqueta por página)
    et_w, et_h = 50 * mm, 30 * mm
    c = canvas.Canvas(buf, pagesize=(et_w, et_h))
    for idx, eq_d in enumerate(equipos_datos):
        if idx > 0:
            c.showPage()
        _dibujar_etiqueta_50x30(
            c,
            et_w,
            et_h,
            eq_d,
            nombre_tienda="ALFA",
            tipo=tipo,
        )
    c.save()
    return buf.getvalue()


def generar_qr_svg(contenido: str, size_px: int = 220) -> str:
    """Genera un SVG limpio de código QR (usado para vincular escáner móvil con Windows)."""
    qr_widget = qr.QrCodeWidget(contenido or "ALFA")
    bounds = qr_widget.getBounds()
    bw = max(1.0, bounds[2] - bounds[0])
    bh = max(1.0, bounds[3] - bounds[1])
    drawing = Drawing(
        size_px,
        size_px,
        transform=[size_px / bw, 0, 0, size_px / bh, 0, 0],
    )
    drawing.add(qr_widget)
    return renderSVG.drawToString(drawing)


def _dibujar_etiqueta_articulo_50x30(
    c: canvas.Canvas,
    w: float,
    h: float,
    datos: dict[str, Any],
    nombre_tienda: str = "ALFA",
) -> None:
    """Etiqueta térmica horizontal 50x30mm 50/50 SIN código de barras para Componentes y Accesorios (por SKU)."""
    pad = 1.2 * mm
    sku = str(datos.get("sku") or "").strip().upper()
    descripcion = str(datos.get("descripcion") or "").strip() or "Componente / Accesorio"
    tipo = str(datos.get("tipo") or "COMPONENTE").strip().upper()
    categoria = str(datos.get("categoria") or "").strip()

    c.saveState()

    # Franja superior (3.2mm)
    header_h = 3.2 * mm
    c.setFillColor(colors.black)
    c.rect(0.8 * mm, h - header_h - 0.5 * mm, w - 1.6 * mm, header_h, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 5.8)
    c.drawString(pad + 0.3 * mm, h - header_h + 0.4 * mm, _truncar(nombre_tienda, 12))
    c.setFont("Helvetica-Bold", 5.4)
    c.drawRightString(w - pad - 0.3 * mm, h - header_h + 0.4 * mm, _truncar(tipo, 12))

    # QR GRANDE en la mitad derecha (22.8 x 22.8 mm) apuntando a /escaner?sku=<SKU>
    qr_size = 22.8 * mm
    qr_x = w - pad - qr_size
    cuerpo_h = h - header_h - 1.2 * mm
    qr_y = max(0.8 * mm, (cuerpo_h - qr_size) / 2.0 + 0.4 * mm)
    try:
        frontend_url = (
            os.getenv("FRONTEND_URL")
            or "https://alfa-admin-web.vercel.app"
        ).rstrip("/")
        qr_payload = f"{frontend_url}/escaner?sku={quote(sku)}" if sku else "SIN-SKU"
        qr_widget = qr.QrCodeWidget(qr_payload)
        bounds = qr_widget.getBounds()
        bw = max(1.0, bounds[2] - bounds[0])
        bh = max(1.0, bounds[3] - bounds[1])
        d_qr = Drawing(qr_size, qr_size, transform=[qr_size / bw, 0, 0, qr_size / bh, 0, 0])
        d_qr.add(qr_widget)
        renderPDF.draw(d_qr, c, qr_x, qr_y)
    except Exception:
        pass

    # Texto en la mitad izquierda (sin código de barras)
    top_y = h - header_h - 1.6 * mm
    c.setFillColor(colors.black)
    sku_font = 7.2 if len(sku) <= 13 else (6.0 if len(sku) <= 17 else 5.2)
    c.setFont("Helvetica-Bold", sku_font)
    c.drawString(pad, top_y - 2.4 * mm, _truncar(sku or "SIN SKU", 20))

    lineas_desc = _envolver_lineas(descripcion, 19, max_lineas=3)
    c.setFont("Helvetica-Bold", 5.6)
    cur_y = top_y - 6.2 * mm
    for ld in lineas_desc:
        c.drawString(pad, cur_y, ld)
        cur_y -= 2.8 * mm

    if categoria:
        c.setFont("Helvetica", 5.0)
        c.drawString(pad, 2.2 * mm, _truncar(f"Cat: {categoria}", 21))

    c.restoreState()


def _dibujar_etiqueta_articulo_carta(
    c: canvas.Canvas,
    x: float,
    y: float,
    w: float,
    h: float,
    datos: dict[str, Any],
    nombre_tienda: str = "ALFA IMPORTACIONES",
) -> None:
    """Dibuja una etiqueta de componente/accesorio (SKU + QR + Code128) en hoja carta 2x4."""
    pad = 2.6 * mm
    sku = str(datos.get("sku") or "").strip().upper()
    descripcion = str(datos.get("descripcion") or "").strip() or "Componente / Accesorio"
    tipo = str(datos.get("tipo") or "COMPONENTE").strip().upper()
    categoria = str(datos.get("categoria") or "").strip()

    c.saveState()
    c.setStrokeColor(COLOR_BORDE)
    c.setLineWidth(0.6)
    c.roundRect(x, y, w, h, 2.2 * mm, stroke=1, fill=0)

    header_h = 6.2 * mm
    c.setFillColor(COLOR_ALFA_CARBON)
    c.roundRect(x, y + h - header_h, w, header_h, 2.0 * mm, stroke=0, fill=1)
    c.rect(x, y + h - header_h, w, 2.0 * mm, stroke=0, fill=1)

    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 7.2)
    c.drawString(x + pad, y + h - header_h + 2.0 * mm, _truncar(nombre_tienda, 22))

    badge_w = 22.0 * mm
    badge_h = 4.2 * mm
    bx = x + w - pad - badge_w
    by = y + h - header_h + 1.0 * mm
    c.setFillColor(COLOR_ALFA_NARANJA)
    c.roundRect(bx, by, badge_w, badge_h, 1.1 * mm, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 5.6)
    c.drawCentredString(bx + badge_w / 2, by + 1.3 * mm, _truncar(tipo, 12))

    qr_size = 16.5 * mm
    qr_x = x + w - pad - qr_size
    qr_y = y + pad + 1.2 * mm
    try:
        frontend_url = (
            os.getenv("FRONTEND_URL")
            or "https://alfa-admin-web.vercel.app"
        ).rstrip("/")
        qr_payload = f"{frontend_url}/escaner?sku={quote(sku)}" if sku else "SIN-SKU"
        qr_widget = qr.QrCodeWidget(qr_payload)
        bounds = qr_widget.getBounds()
        bw = max(1.0, bounds[2] - bounds[0])
        bh = max(1.0, bounds[3] - bounds[1])
        d_qr = Drawing(qr_size, qr_size, transform=[qr_size / bw, 0, 0, qr_size / bh, 0, 0])
        d_qr.add(qr_widget)
        renderPDF.draw(d_qr, c, qr_x, qr_y)
    except Exception:
        pass

    top_y = y + h - header_h - 2.2 * mm
    c.setFillColor(COLOR_ALFA_CARBON)
    c.setFont("Helvetica-Bold", 11.5 if len(sku) <= 16 else 9.5)
    c.drawString(x + pad, top_y - 3.6 * mm, _truncar(sku or "SIN SKU", 26))

    c.setFont("Helvetica-Bold", 8.2)
    c.drawString(x + pad, top_y - 8.5 * mm, _truncar(descripcion, 34))

    c.setFillColor(COLOR_GRIS_TEXTO)
    c.setFont("Helvetica", 7.2)
    c.drawString(x + pad, top_y - 13.0 * mm, _truncar(f"Categoría: {categoria or 'General'}", 34))

    # Código de barras Code128 en la esquina inferior izquierda
    bc_y = y + pad + 2.0 * mm
    bc_max_w = max(25 * mm, w - qr_size - 3.5 * pad)
    try:
        bar_w = 0.28 * mm if len(sku) <= 14 else 0.21 * mm
        bc = code128.Code128(
            sku or "SIN-SKU",
            barHeight=8.5 * mm,
            barWidth=bar_w,
            quiet=False,
        )
        if bc.width > bc_max_w and bc.width > 0:
            scale = bc_max_w / bc.width
            c.saveState()
            c.translate(x + pad, bc_y)
            c.scale(scale, 1.0)
            bc.drawOn(c, 0, 0)
            c.restoreState()
        else:
            bc.drawOn(c, x + pad, bc_y)
    except Exception:
        pass

    c.restoreState()


def generar_etiquetas_articulos_pdf(
    articulos_datos: list[dict[str, Any]],
    formato: Literal["termica", "carta"] = "termica",
    nombre_tienda: str = "ALFA IMPORTACIONES",
) -> bytes:
    """Genera PDF con una o varias etiquetas QR + Code128 por SKU para componentes y accesorios."""
    buf = BytesIO()
    fmt = (formato or "termica").strip().lower()

    if fmt == "carta":
        page_w, page_h = letter
        c = canvas.Canvas(buf, pagesize=letter)
        margin_x = 12 * mm
        margin_y = 14 * mm
        cols = 2
        rows = 4
        gap_x = 6 * mm
        gap_y = 5 * mm
        cell_w = (page_w - 2 * margin_x - (cols - 1) * gap_x) / cols
        cell_h = (page_h - 2 * margin_y - (rows - 1) * gap_y) / rows

        for idx, art_d in enumerate(articulos_datos):
            pos = idx % (cols * rows)
            if idx > 0 and pos == 0:
                c.showPage()
            col_i = pos % cols
            row_i = pos // cols
            x = margin_x + col_i * (cell_w + gap_x)
            y = page_h - margin_y - (row_i + 1) * cell_h - row_i * gap_y
            _dibujar_etiqueta_articulo_carta(c, x, y, cell_w, cell_h, art_d, nombre_tienda=nombre_tienda)
        c.save()
        return buf.getvalue()

    et_w, et_h = 50 * mm, 30 * mm
    c = canvas.Canvas(buf, pagesize=(et_w, et_h))
    for idx, art_d in enumerate(articulos_datos):
        if idx > 0:
            c.showPage()
        _dibujar_etiqueta_articulo_50x30(c, et_w, et_h, art_d, nombre_tienda="ALFA")
    c.save()
    return buf.getvalue()
