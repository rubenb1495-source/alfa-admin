"""Generador de Etiquetas PDF por Serial (Code128 + QR) para ALFA IMPORTACIONES.
Formatos soportados:
- termica: etiqueta adhesiva térmica 50x30mm horizontal (1 etiqueta por página)
- carta: hoja tamaño carta (Letter) con cuadrícula recortable/autoadhesiva de 2x4 (8 etiquetas por página)
"""
from __future__ import annotations

from io import BytesIO
import os
from typing import Any, Literal
from urllib.parse import quote

from reportlab.graphics import renderPDF, renderSVG
from reportlab.graphics.barcode import code128, qr
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas


COLOR_TEKIO_NARANJA = colors.HexColor("#003566")
COLOR_TEKIO_CARBON = colors.HexColor("#001D3D")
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


def _dibujar_etiqueta(
    c: canvas.Canvas,
    x: float,
    y: float,
    w: float,
    h: float,
    datos: dict[str, Any],
    nombre_tienda: str = "ALFA IMPORTACIONES",
    dibujar_borde: bool = True,
) -> None:
    """Dibuja una etiqueta completa dentro del rectángulo (x, y, w, h)."""
    pad = 2.6 * mm
    serial = str(datos.get("serial") or "").strip().upper()
    verificado = bool(datos.get("especificaciones_verificadas"))
    provisional = bool(datos.get("serial_provisional"))
    estado = str(datos.get("estado") or "").upper()
    version = int(datos.get("version_etiqueta") or 1)
    marca = str(datos.get("marca") or "").strip()
    modelo = str(datos.get("modelo") or "").strip()
    procesador = str(datos.get("procesador") or "").strip()
    ram = str(datos.get("ram_detectada") or "").strip()
    disco = str(datos.get("disco_detectado") or "").strip()
    config = str(datos.get("configuracion") or "").strip()
    lote = str(datos.get("numero_compra") or "").strip()
    fecha_ing = str(datos.get("fecha_recepcion") or "").strip()
    cargador = bool(datos.get("incluye_cargador", True))

    c.saveState()

    if dibujar_borde:
        c.setStrokeColor(COLOR_BORDE)
        c.setLineWidth(0.6)
        c.roundRect(x, y, w, h, 2.2 * mm, stroke=1, fill=0)

    # Franja superior oscura de marca
    header_h = 6.2 * mm
    c.setFillColor(COLOR_TEKIO_CARBON)
    c.roundRect(x, y + h - header_h, w, header_h, 2.0 * mm, stroke=0, fill=1)
    c.rect(x, y + h - header_h, w, 2.0 * mm, stroke=0, fill=1)

    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 7.2)
    c.drawString(x + pad, y + h - header_h + 2.0 * mm, _truncar(nombre_tienda, 22))

    # Badge de estado en cabecera derecha
    if provisional:
        badge_txt = "PROVISIONAL"
        badge_bg = COLOR_ROJO
    elif estado == "HOSPITAL":
        badge_txt = "HOSPITAL"
        badge_bg = COLOR_ROJO
    elif verificado:
        badge_txt = "VERIFICADO"
        badge_bg = COLOR_VERDE
    else:
        badge_txt = "POR VERIFICAR"
        badge_bg = COLOR_AMBAR

    badge_w = 22.5 * mm if len(badge_txt) > 10 else 18.5 * mm
    badge_h = 4.2 * mm
    bx = x + w - pad - badge_w
    by = y + h - header_h + 1.0 * mm
    c.setFillColor(badge_bg)
    c.roundRect(bx, by, badge_w, badge_h, 1.1 * mm, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 5.6)
    c.drawCentredString(bx + badge_w / 2, by + 1.3 * mm, badge_txt)

    # Área de contenido
    top_y = y + h - header_h - 1.6 * mm
    qr_size = 15.5 * mm
    qr_x = x + w - pad - qr_size
    qr_y = y + pad + 1.2 * mm

    # QR inteligente del serial (URL directa para cámara de móvil -> PC Windows / POS)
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

    # SERIAL en grande y negrita
    c.setFillColor(COLOR_TEKIO_NARANJA)
    c.setFont("Helvetica-Bold", 5.5)
    c.drawString(x + pad, top_y - 1.2 * mm, f"SERIAL ÚNICO (v{version})")

    c.setFillColor(COLOR_TEKIO_CARBON)
    serial_font = 11.0 if len(serial) <= 16 else (9.2 if len(serial) <= 22 else 7.8)
    c.setFont("Helvetica-Bold", serial_font)
    c.drawString(x + pad, top_y - 5.2 * mm, _truncar(serial or "SIN SERIAL", 28))

    # Código de barras Code128 del serial
    bc_y = top_y - 13.6 * mm
    bc_max_w = w - 2 * pad - qr_size - 2.0 * mm
    try:
        bar_w = 0.28 * mm if len(serial) <= 14 else (0.22 * mm if len(serial) <= 20 else 0.17 * mm)
        bc = code128.Code128(
            serial or "SIN-SERIAL",
            barHeight=7.2 * mm,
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

    # Bloque técnico inferior izquierdo
    info_x = x + pad
    info_max_chars = 36
    line_y = bc_y - 3.0 * mm
    c.setFillColor(COLOR_TEKIO_CARBON)
    c.setFont("Helvetica-Bold", 6.8)
    titulo_eq = f"{marca} {modelo}".strip() or "Equipo sin modelo"
    c.drawString(info_x, line_y, _truncar(titulo_eq, info_max_chars))

    line_y -= 3.2 * mm
    c.setFont("Helvetica", 6.0)
    c.setFillColor(COLOR_GRIS_TEXTO)

    if verificado or procesador or ram or disco or config:
        cpu_txt = procesador or "CPU por verificar"
        ram_txt = ram or "—"
        ssd_txt = disco or "—"
        if not procesador and not ram and not disco and config:
            c.drawString(info_x, line_y, _truncar(config, info_max_chars + 4))
        else:
            c.drawString(info_x, line_y, _truncar(f"CPU: {cpu_txt}", info_max_chars + 4))
            line_y -= 2.8 * mm
            c.drawString(info_x, line_y, _truncar(f"RAM: {ram_txt} · Disco: {ssd_txt}", info_max_chars + 4))
        line_y -= 2.8 * mm
        c.drawString(
            info_x,
            line_y,
            _truncar(f"Cargador: {'Sí' if cargador else 'No'} · Ing: {fecha_ing or '—'}", info_max_chars + 4),
        )
    else:
        c.drawString(
            info_x,
            line_y,
            _truncar(f"Lote: {lote or '—'} · Ingreso: {fecha_ing or '—'}", info_max_chars + 4),
        )
        line_y -= 2.9 * mm
        c.setFillColor(COLOR_AMBAR)
        c.setFont("Helvetica-Bold", 5.9)
        c.drawString(
            info_x,
            line_y,
            _truncar("CPU / RAM / Disco: [Por verificar]", info_max_chars + 4),
        )
        line_y -= 2.8 * mm
        c.setFillColor(COLOR_GRIS_TEXTO)
        c.setFont("Helvetica", 5.8)
        c.drawString(
            info_x,
            line_y,
            _truncar(f"Cargador: {'Sí' if cargador else 'No'} · Escanear al preparar", info_max_chars + 4),
        )

    c.restoreState()


def _dibujar_etiqueta_50x30(
    c: canvas.Canvas,
    w: float,
    h: float,
    datos: dict[str, Any],
    nombre_tienda: str = "TEKIO",
) -> None:
    """Layout horizontal de alta nitidez para rollo térmico adhesivo 50x30mm."""
    pad = 1.4 * mm
    serial = str(datos.get("serial") or "").strip().upper()
    verificado = bool(datos.get("especificaciones_verificadas"))
    provisional = bool(datos.get("serial_provisional"))
    estado = str(datos.get("estado") or "").upper()
    version = int(datos.get("version_etiqueta") or 1)
    marca = str(datos.get("marca") or "").strip()
    modelo = str(datos.get("modelo") or "").strip()
    procesador = str(datos.get("procesador") or "").strip()
    ram = str(datos.get("ram_detectada") or "").strip()
    disco = str(datos.get("disco_detectado") or "").strip()
    config = str(datos.get("configuracion") or "").strip()

    c.saveState()

    # Franja superior compacta (4.0mm)
    header_h = 4.0 * mm
    c.setFillColor(colors.black)
    c.rect(0.8 * mm, h - header_h - 0.6 * mm, w - 1.6 * mm, header_h, stroke=0, fill=1)

    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 6.2)
    c.drawString(pad + 0.3 * mm, h - header_h + 0.6 * mm, f"{_truncar(nombre_tienda, 14)} v{version}")

    if provisional:
        badge_txt = "PROVISIONAL"
    elif estado == "HOSPITAL":
        badge_txt = "HOSPITAL"
    elif verificado:
        badge_txt = "VERIFICADO"
    else:
        badge_txt = "POR VERIFICAR"

    c.setFont("Helvetica-Bold", 5.6)
    c.drawRightString(w - pad - 0.3 * mm, h - header_h + 0.7 * mm, badge_txt)

    # QR en la derecha (14.6x14.6mm) para escaneo rápido desde móvil
    qr_size = 14.6 * mm
    qr_x = w - pad - qr_size
    qr_y = 8.4 * mm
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

    # Bloque de texto a la izquierda del QR (~31mm de ancho útil)
    top_y = h - header_h - 1.4 * mm
    c.setFillColor(colors.black)
    serial_font = 8.5 if len(serial) <= 13 else (7.3 if len(serial) <= 17 else 6.2)
    c.setFont("Helvetica-Bold", serial_font)
    c.drawString(pad, top_y - 2.6 * mm, _truncar(serial or "SIN SERIAL", 24))

    c.setFont("Helvetica-Bold", 6.0)
    titulo_eq = f"{marca} {modelo}".strip() or "Equipo"
    c.drawString(pad, top_y - 5.6 * mm, _truncar(titulo_eq, 27))

    # Siempre mostrar Procesador y RAM/Disco si existen (aunque aún falte verificar)
    c.setFont("Helvetica-Bold", 5.2)
    if procesador:
        linea1 = f"CPU: {procesador}"
    elif config:
        linea1 = config
    else:
        linea1 = "CPU: [Por verificar]"

    c.drawString(pad, top_y - 8.4 * mm, _truncar(linea1, 29))

    c.setFont("Helvetica", 4.9)
    specs_mem = " · ".join(p for p in [ram, disco] if p)
    if specs_mem:
        linea2 = specs_mem
    elif verificado:
        linea2 = "Verificado"
    else:
        linea2 = "Escanear en preparacion"
    c.drawString(pad, top_y - 11.0 * mm, _truncar(linea2, 30))

    # Código de barras Code128 en toda la franja inferior (47.2mm x 5.8mm)
    bc_y = 1.4 * mm
    bc_max_w = w - 2 * pad
    try:
        bar_w = 0.25 * mm if len(serial) <= 14 else 0.19 * mm
        bc = code128.Code128(
            serial or "SIN-SERIAL",
            barHeight=5.8 * mm,
            barWidth=bar_w,
            quiet=False,
        )
        if bc.width > bc_max_w and bc.width > 0:
            scale = bc_max_w / bc.width
            c.saveState()
            c.translate(pad, bc_y)
            c.scale(scale, 1.0)
            bc.drawOn(c, 0, 0)
            c.restoreState()
        else:
            offset_x = pad + max(0.0, (bc_max_w - bc.width) / 2.0)
            bc.drawOn(c, offset_x, bc_y)
    except Exception:
        pass

    c.restoreState()


def generar_etiquetas_pdf(
    equipos_datos: list[dict[str, Any]],
    formato: Literal["termica", "carta"] = "termica",
    nombre_tienda: str = "ALFA IMPORTACIONES",
) -> bytes:
    """Genera el PDF con una o varias etiquetas de equipos."""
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
            _dibujar_etiqueta(c, x, y, cell_w, cell_h, eq_d, nombre_tienda=nombre_tienda, dibujar_borde=True)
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
    """Dibuja una etiqueta térmica horizontal 50x30mm para Componentes y Accesorios (por SKU)."""
    pad = 1.4 * mm
    sku = str(datos.get("sku") or "").strip().upper()
    descripcion = str(datos.get("descripcion") or "").strip() or "Componente / Accesorio"
    tipo = str(datos.get("tipo") or "COMPONENTE").strip().upper()
    categoria = str(datos.get("categoria") or "").strip()

    c.saveState()

    header_h = 3.4 * mm
    c.setFillColor(colors.black)
    c.rect(pad, h - header_h, w - 2 * pad, header_h, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 6.2)
    c.drawString(pad + 0.4 * mm, h - header_h + 0.6 * mm, _truncar(nombre_tienda, 14))
    c.setFont("Helvetica-Bold", 5.6)
    c.drawRightString(w - pad - 0.4 * mm, h - header_h + 0.7 * mm, _truncar(tipo, 12))

    qr_size = 14.6 * mm
    qr_x = w - pad - qr_size
    qr_y = 8.4 * mm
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

    top_y = h - header_h - 1.4 * mm
    c.setFillColor(colors.black)
    sku_font = 8.3 if len(sku) <= 13 else (7.0 if len(sku) <= 18 else 5.8)
    c.setFont("Helvetica-Bold", sku_font)
    c.drawString(pad, top_y - 2.6 * mm, _truncar(sku or "SIN SKU", 24))

    c.setFont("Helvetica-Bold", 5.8)
    desc_limpia = " ".join(descripcion.split())
    linea1 = desc_limpia[:26]
    resto = desc_limpia[26:].strip()
    if resto and len(desc_limpia) > 26:
        corte = desc_limpia.rfind(" ", 0, 27)
        if corte > 10:
            linea1 = desc_limpia[:corte]
            resto = desc_limpia[corte + 1 :].strip()
    c.drawString(pad, top_y - 5.8 * mm, _truncar(linea1, 27))
    if resto:
        c.setFont("Helvetica", 5.4)
        c.drawString(pad, top_y - 8.4 * mm, _truncar(resto, 29))

    if categoria:
        c.setFont("Helvetica", 4.9)
        c.drawString(pad, top_y - 11.1 * mm, _truncar(f"Cat: {categoria}", 29))

    bc_y = 1.4 * mm
    bc_max_w = w - 2 * pad
    try:
        bar_w = 0.25 * mm if len(sku) <= 14 else 0.19 * mm
        bc = code128.Code128(
            sku or "SIN-SKU",
            barHeight=5.8 * mm,
            barWidth=bar_w,
            quiet=False,
        )
        if bc.width > bc_max_w and bc.width > 0:
            scale = bc_max_w / bc.width
            c.saveState()
            c.translate(pad, bc_y)
            c.scale(scale, 1.0)
            bc.drawOn(c, 0, 0)
            c.restoreState()
        else:
            offset_x = pad + max(0.0, (bc_max_w - bc.width) / 2.0)
            bc.drawOn(c, offset_x, bc_y)
    except Exception:
        pass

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
    c.setLineWidth(0.5)
    c.roundRect(x, y, w, h, 2.0 * mm, stroke=1, fill=0)

    header_h = 6.2 * mm
    c.setFillColor(COLOR_TEKIO_CARBON)
    c.rect(x, y + h - header_h, w, header_h, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 7.2)
    c.drawString(x + pad, y + h - header_h + 2.0 * mm, _truncar(nombre_tienda, 22))

    badge_w = 22.0 * mm
    badge_h = 4.2 * mm
    bx = x + w - pad - badge_w
    by = y + h - header_h + 1.0 * mm
    c.setFillColor(COLOR_TEKIO_NARANJA)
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
    c.setFillColor(COLOR_TEKIO_CARBON)
    c.setFont("Helvetica-Bold", 11.5 if len(sku) <= 16 else 9.5)
    c.drawString(x + pad, top_y - 3.6 * mm, _truncar(sku or "SIN SKU", 26))

    c.setFont("Helvetica-Bold", 8.2)
    c.drawString(x + pad, top_y - 8.5 * mm, _truncar(descripcion, 34))

    c.setFillColor(COLOR_GRIS_TEXTO)
    c.setFont("Helvetica", 7.2)
    c.drawString(x + pad, top_y - 13.0 * mm, _truncar(f"Categoría: {categoria or 'General'}", 34))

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

