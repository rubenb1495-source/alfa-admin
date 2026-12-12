from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from fastapi import Depends, HTTPException, status

from app.configuracion import configuracion
from app.modelos import RolUsuario, Usuario
from app.seguridad import obtener_usuario_actual


SUFIJO_EDITAR = ":editar"


def clave_editar(clave: str) -> str:
    return f"{clave}{SUFIJO_EDITAR}"


def _panel(
    clave: str,
    nombre: str,
    ruta: str,
    descripcion: str,
    soporta_edicion: bool = True,
) -> dict[str, Any]:
    return {
        "clave": clave,
        "nombre": nombre,
        "ruta": ruta,
        "descripcion": descripcion,
        "soporta_edicion": soporta_edicion,
    }


CATALOGO_GRUPOS_PERMISOS: list[dict[str, Any]] = [
    {
        "grupo": "operaciones",
        "titulo": "Operaciones y Comercial",
        "permisos": [
            _panel("ventas_pos", "POS · Nueva Venta", "/dashboard/ventas/nueva", "Registrar ventas nuevas, seleccionar pagos y emitir notas de entrega."),
            _panel("historial_ventas", "Historial de Ventas", "/dashboard/ventas", "Consultar notas emitidas, comprobantes, reimpresiones y estado de ventas."),
            _panel("ventas_en_vivo", "Pantalla de Ventas en Vivo", "/dashboard/ventas-en-vivo", "Tablero en tiempo real de metas, avance comercial y modo TV."),
            _panel("panel_lider", "Panel Líder de Ventas", "/dashboard/lider", "Seguimiento global multi-sede, comisiones por origen y ranking más vendidos."),
            _panel("cierre_diario_comercial", "Cierre Diario Comercial", "/dashboard/lider/cierre-diario", "Resumen diario de ventas para gerencia, WhatsApp, PDF y Excel."),
            _panel("demanda_sin_stock", "Demanda sin Stock", "/dashboard/lider/demanda", "Registrar equipos/productos solicitados sin stock y reporte de compras."),
            _panel("cotizaciones", "Cotizaciones", "/dashboard/cotizaciones", "Crear, consultar, imprimir y convertir cotizaciones a ventas."),
            _panel("garantias", "Devoluciones y Garantías", "/dashboard/ventas/devoluciones", "Gestionar devoluciones, cambios de equipos y garantías comerciales."),
            _panel("tasas_diarias", "Tasas Diarias (BCV / USDT)", "/dashboard/tasas", "Consultar tasa oficial BCV, USDT, recargo diario e historial de tasas."),
            _panel("cierre_diario", "Cierre Diario / Caja", "/dashboard/cierre-diario", "Arqueo diario de caja, efectivo, punto de venta y cuadre por sede."),
            _panel("catalogo_precios", "Catálogo y Precios", "/dashboard/catalogo", "Consultar y editar catálogo de equipos, componentes, precios y promociones."),
        ],
    },
    {
        "grupo": "logistica",
        "titulo": "Logística e Inventario",
        "permisos": [
            _panel("compras_logistica", "Ingresos y Compras", "/dashboard/logistica/compras", "Registrar compras, facturas de proveedores y lotes de ingreso."),
            _panel("guias_casillero", "Guías de Casillero", "/dashboard/logistica/guias", "Control de guías aéreas/marítimas, tracking y arribo de mercancía."),
            _panel("importaciones_costeo", "Importaciones y Costeo", "/dashboard/logistica/importaciones", "Trazabilidad internacional, lotes en tránsito y cálculo de costeo."),
            _panel("recepcion_serial", "Recepción por Serial", "/dashboard/logistica/recepcion", "Ingresar equipos y seriales al almacén desde compras o guías."),
            _panel("traslados", "Traslados (2 Pasos)", "/dashboard/logistica/traslados", "Enviar y confirmar recepción de inventario entre almacén y sedes."),
            _panel("inventario_equipos", "Inventario y Ajustes", "/dashboard/logistica/inventario", "Stock de equipos y componentes por sede, filtros y ajustes de inventario."),
            _panel("trazabilidad_serial", "Trazabilidad por Serial", "/dashboard/logistica/trazabilidad", "Historial completo de cada serial desde compra hasta venta o garantía."),
            _panel("auditoria_inventario", "Auditoría Semanal, Aging y Pareto 80/20", "/dashboard/logistica/auditoria-inventario", "Conteo físico semanal ciego, flujo entradas/salidas, antigüedad de stock y ranking Pareto 80/20."),
        ],
    },
    {
        "grupo": "taller",
        "titulo": "Taller y Servicio Técnico",
        "permisos": [
            _panel("taller_recepcion", "Recepción GT / ST", "/dashboard/taller/recepcion", "Recibir equipos de garantía o servicio técnico y generar ticket."),
            _panel("taller_preparaciones", "Preparaciones", "/dashboard/taller/preparaciones", "Alistamiento, formateo, upgrades y control de calidad de equipos."),
            _panel("taller_servicio", "Casos GT / ST", "/dashboard/taller/casos", "Seguimiento, diagnóstico, avances y entrega de casos de taller."),
            _panel("taller_repuestos", "Repuestos Solicitados", "/dashboard/taller/repuestos", "Solicitar, aprobar y descontar repuestos utilizados en reparaciones."),
            _panel("taller_resumen", "Mi Resumen Técnico", "/dashboard/taller/mi-resumen", "Productividad, casos atendidos y métricas del técnico."),
        ],
    },
    {
        "grupo": "finanzas",
        "titulo": "Finanzas y Tesorería",
        "permisos": [
            _panel("panel_direccion", "Panel Ejecutivo / Dirección", "/dashboard/direccion", "KPIs ejecutivos consolidados, ventas, márgenes y caja global."),
            _panel("tesoreria", "Tesorería y Divisas", "/dashboard/finanzas/tesoreria", "Saldos de cajas/bancos, transferencias y cambios de divisa."),
            _panel("vueltos_pago_movil", "Vueltos Pago Móvil", "/dashboard/finanzas/vueltos", "Solicitud, aprobación y liquidación de vueltos por Pago Móvil."),
            _panel("apertura_saldos", "Apertura y Saldos Iniciales", "/dashboard/finanzas/apertura", "Carga y ajuste de saldos iniciales de cajas, bancos e inventario."),
            _panel("gastos", "Gastos y Administración", "/dashboard/administracion", "Registro de gastos operativos, facturas fiscales, CxP y resultados."),
            _panel("estados_financieros", "Estados Financieros", "/dashboard/finanzas/estados-financieros", "Balance General cuadrado y Estado de Resultados (P&L)."),
            _panel("prestamos", "Préstamos", "/dashboard/finanzas/prestamos", "Control de préstamos, cuotas, intereses y abonos."),
            _panel("reparto_utilidades", "Reparto de Utilidades", "/dashboard/finanzas/utilidades", "Cálculo y distribución de utilidades por período."),
            _panel("activos_fijos", "Activos Fijos", "/dashboard/finanzas/activos-fijos", "Inventario de mobiliario, equipos internos y depreciación por sede."),
            _panel("clientes", "Pagos y CxC (Clientes)", "/dashboard/finanzas/pagos", "Gestión de cuentas por cobrar, abonos y pagos pendientes."),
            _panel("cashea", "Conciliación Cashea", "/dashboard/finanzas/cashea", "Control 1:1 de órdenes Cashea, deducciones fiscales y liquidaciones."),
            _panel("conciliacion_bancaria", "Conciliación Bancaria", "/dashboard/finanzas/conciliacion", "Cotejo de movimientos bancarios contra ingresos y egresos del sistema."),
            _panel("comisiones", "Comisiones y Cierre", "/dashboard/finanzas/comisiones", "Cálculo, revisión y liquidación de comisiones (Pasillo y Leads)."),
        ],
    },
    {
        "grupo": "gestion",
        "titulo": "Gestión Administrativa",
        "permisos": [
            _panel("gestion_fiscal", "Gestión Fiscal / SENIAT", "/dashboard/fiscal", "Libros IVA/ISLR/IGTF, retenciones, obligaciones y reportes SENIAT."),
            _panel("gestion_laboral", "Gestión Laboral / Nómina", "/dashboard/laboral", "Fichas de empleados, sueldos, comisiones, nómina quincenal y adelantos."),
            _panel("gestion_contable", "Gestión Contable", "/dashboard/contable", "Plan de cuentas, libro diario, Balance General, P&L y Activos Fijos."),
            _panel("auditoria", "Auditoría y Respaldos", "/dashboard/auditoria", "Bitácora inmutable de seguridad/operaciones y descarga de respaldos BD."),
            _panel("usuarios_permisos", "Personal, Usuarios y Permisos", "/dashboard/usuarios", "Alta de usuarios, accesos, desbloqueos y panel de Control de Accesos."),
        ],
    },
    {
        "grupo": "sensibles",
        "titulo": "Acciones Sensibles",
        "permisos": [
            _panel("ver_costos_margenes", "Ver Costos de Compra y Márgenes", "", "Visualizar costos unitarios, márgenes netos y precios de proveedor.", soporta_edicion=False),
            _panel("editar_precios", "Modificar Precios de Venta", "", "Editar precios de catálogo, descuentos especiales y tasas manuales.", soporta_edicion=False),
            _panel("anular_operaciones", "Anular Ventas o Movimientos", "", "Anular notas de venta, liquidaciones o movimientos financieros.", soporta_edicion=False),
            _panel("exportar_reportes", "Exportar PDF / Excel", "", "Descargar reportes gerenciales, cierres y libros en PDF y Excel.", soporta_edicion=False),
        ],
    },
]

_CLAVES_LEGACY_ALIAS: dict[str, str] = {
    "inventario_componentes": "inventario_equipos",
}

CLAVES_CON_EDICION: frozenset[str] = frozenset(
    p["clave"]
    for grupo in CATALOGO_GRUPOS_PERMISOS
    for p in grupo["permisos"]
    if p.get("soporta_edicion", True)
)

TODAS_CLAVES_BASE: list[str] = [
    p["clave"]
    for grupo in CATALOGO_GRUPOS_PERMISOS
    for p in grupo["permisos"]
]

TODAS_CLAVES_PERMISOS: list[str] = []
for _g in CATALOGO_GRUPOS_PERMISOS:
    for _p in _g["permisos"]:
        TODAS_CLAVES_PERMISOS.append(_p["clave"])
        if _p.get("soporta_edicion", True):
            TODAS_CLAVES_PERMISOS.append(clave_editar(_p["clave"]))

CONJUNTO_CLAVES_VALIDAS: frozenset[str] = frozenset(
    TODAS_CLAVES_PERMISOS
    + list(_CLAVES_LEGACY_ALIAS.keys())
    + [clave_editar(k) for k in _CLAVES_LEGACY_ALIAS.keys()]
)


def _con_edicion(claves_editar: list[str], solo_ver: list[str] | None = None) -> list[str]:
    """Construye una lista de permisos con Ver+Editar para `claves_editar` y Solo Ver para `solo_ver`."""
    res: list[str] = []
    for c in claves_editar:
        if c not in res:
            res.append(c)
        if c in CLAVES_CON_EDICION:
            ce = clave_editar(c)
            if ce not in res:
                res.append(ce)
    for c in solo_ver or []:
        if c not in res:
            res.append(c)
    return res


PERMISOS_POR_ROL: dict[str, list[str]] = {
    RolUsuario.DIRECCION.value: list(TODAS_CLAVES_PERMISOS),
    RolUsuario.ADMINISTRACION.value: list(TODAS_CLAVES_PERMISOS),
    # DIRECTOR en Alfa: rol ejecutivo de solo lectura
    RolUsuario.DIRECTOR.value: _con_edicion(
        claves_editar=[
            "ver_costos_margenes",
            "exportar_reportes",
        ],
        solo_ver=[
            "panel_direccion",
            "ventas_en_vivo",
            "panel_lider",
            "cierre_diario_comercial",
            "demanda_sin_stock",
            "historial_ventas",
            "catalogo_precios",
            "trazabilidad_serial",
            "traslados",
            "inventario_equipos",
            "auditoria_inventario",
            "taller_recepcion",
            "taller_servicio",
            "tesoreria",
            "vueltos_pago_movil",
            "gastos",
            "estados_financieros",
            "prestamos",
            "reparto_utilidades",
            "cashea",
            "comisiones",
            "cierre_diario",
            "gestion_fiscal",
            "gestion_laboral",
            "gestion_contable",
            "auditoria",
        ],
    ),
    RolUsuario.LOGISTICA.value: _con_edicion(
        claves_editar=[
            "ventas_pos",
            "catalogo_precios",
            "guias_casillero",
            "importaciones_costeo",
            "recepcion_serial",
            "traslados",
            "inventario_equipos",
            "auditoria_inventario",
            "taller_recepcion",
            "taller_preparaciones",
            "taller_servicio",
            "taller_repuestos",
            "garantias",
            "ver_costos_margenes",
            "editar_precios",
            "exportar_reportes",
        ],
        solo_ver=[
            "historial_ventas",
            "cotizaciones",
            "tasas_diarias",
            "trazabilidad_serial",
            "taller_resumen",
        ],
    ),
    RolUsuario.LIDER_VENTAS.value: _con_edicion(
        claves_editar=[
            "ventas_pos",
            "panel_lider",
            "cierre_diario_comercial",
            "demanda_sin_stock",
            "cotizaciones",
            "garantias",
            "traslados",
            "importaciones_costeo",
            "auditoria_inventario",
            "taller_recepcion",
            "taller_preparaciones",
            "taller_repuestos",
            "vueltos_pago_movil",
            "exportar_reportes",
        ],
        solo_ver=[
            "historial_ventas",
            "ventas_en_vivo",
            "tasas_diarias",
            "catalogo_precios",
            "inventario_equipos",
            "trazabilidad_serial",
            "taller_servicio",
            "taller_resumen",
            "comisiones",
        ],
    ),
    RolUsuario.LIDER.value: _con_edicion(
        claves_editar=[
            "ventas_pos",
            "demanda_sin_stock",
            "cotizaciones",
            "garantias",
            "traslados",
            "auditoria_inventario",
            "taller_recepcion",
            "vueltos_pago_movil",
            "cierre_diario",
        ],
        solo_ver=[
            "historial_ventas",
            "tasas_diarias",
            "catalogo_precios",
            "inventario_equipos",
            "trazabilidad_serial",
            "taller_servicio",
            "comisiones",
        ],
    ),
    RolUsuario.ENCARGADO_TIENDA.value: _con_edicion(
        claves_editar=[
            "ventas_pos",
            "demanda_sin_stock",
            "cotizaciones",
            "garantias",
            "traslados",
            "importaciones_costeo",
            "auditoria_inventario",
            "taller_recepcion",
            "taller_preparaciones",
            "taller_repuestos",
            "vueltos_pago_movil",
            "cierre_diario",
        ],
        solo_ver=[
            "historial_ventas",
            "tasas_diarias",
            "catalogo_precios",
            "inventario_equipos",
            "trazabilidad_serial",
            "taller_servicio",
            "taller_resumen",
            "comisiones",
        ],
    ),
    RolUsuario.ASESORA.value: _con_edicion(
        claves_editar=[
            "ventas_pos",
            "demanda_sin_stock",
            "cotizaciones",
            "garantias",
            "taller_recepcion",
        ],
        solo_ver=[
            "historial_ventas",
            "tasas_diarias",
            "catalogo_precios",
            "traslados",
            "inventario_equipos",
            "trazabilidad_serial",
            "taller_servicio",
            "comisiones",
        ],
    ),
    RolUsuario.TECNICO.value: _con_edicion(
        claves_editar=[
            "taller_recepcion",
            "taller_preparaciones",
            "taller_servicio",
            "taller_repuestos",
            "garantias",
            "importaciones_costeo",
        ],
        solo_ver=[
            "taller_resumen",
            "ventas_pos",
            "historial_ventas",
            "cotizaciones",
            "traslados",
            "inventario_equipos",
            "trazabilidad_serial",
            "tasas_diarias",
            "catalogo_precios",
        ],
    ),
    RolUsuario.OTRO.value: _con_edicion(
        claves_editar=[],
        solo_ver=[
            "historial_ventas",
            "catalogo_precios",
            "tasas_diarias",
            "inventario_equipos",
            "trazabilidad_serial",
        ],
    ),
}


def normalizar_lista_permisos(claves: list[str]) -> list[str]:
    """
    Normaliza claves de permisos:
    - Mapea claves legacy (ej. inventario_componentes -> inventario_equipos).
    - Si incluye `<clave>:editar`, garantiza que también incluya `<clave>` (Ver).
    - Filtra claves inválidas y elimina duplicados preservando orden.
    """
    normalizadas: list[str] = []
    for raw in claves:
        c = str(raw).strip()
        if not c or c not in CONJUNTO_CLAVES_VALIDAS:
            continue
        if c.endswith(SUFIJO_EDITAR):
            base = c[: -len(SUFIJO_EDITAR)]
            base = _CLAVES_LEGACY_ALIAS.get(base, base)
            if base in CLAVES_CON_EDICION:
                if base not in normalizadas:
                    normalizadas.append(base)
                ce = clave_editar(base)
                if ce not in normalizadas:
                    normalizadas.append(ce)
        else:
            base = _CLAVES_LEGACY_ALIAS.get(c, c)
            if base in TODAS_CLAVES_BASE and base not in normalizadas:
                normalizadas.append(base)
    return normalizadas


def es_cuenta_protegida_direccion(usuario: Usuario) -> bool:
    """Anti-bloqueo: CREATOR_EMAIL y DIRECCION siempre conservan acceso a usuarios_permisos."""
    if usuario.rol == RolUsuario.DIRECCION.value:
        return True
    creator = configuracion.creator_email_efectivo
    if creator and usuario.correo and usuario.correo.strip().lower() == creator:
        return True
    return False


def parsear_permisos_personalizados(valor: Any) -> list[str] | None:
    """Devuelve lista de claves válidas si está personalizado, o None si hereda del rol."""
    if valor is None:
        return None
    if isinstance(valor, list):
        return normalizar_lista_permisos([str(c) for c in valor])
    if isinstance(valor, str):
        txt = valor.strip()
        if not txt:
            return None
        try:
            parsed = json.loads(txt)
            if isinstance(parsed, list):
                return normalizar_lista_permisos([str(c) for c in parsed])
        except Exception:
            return None
    return None


def obtener_permisos_por_defecto_rol(rol: str) -> list[str]:
    return list(PERMISOS_POR_ROL.get((rol or "").upper(), []))


def obtener_permisos_efectivos(usuario: Usuario) -> list[str]:
    """
    Calcula la lista efectiva de claves de permisos de un usuario:
    - Si `permisos_personalizados` es None -> hereda la plantilla de su `rol`.
    - Si está configurado -> aplica exactamente las claves guardadas (Ver y/o Editar).
    - Anti-bloqueo: DIRECCION y CREATOR_EMAIL siempre incluyen `usuarios_permisos` y `usuarios_permisos:editar`.
    """
    personalizados = parsear_permisos_personalizados(
        getattr(usuario, "permisos_personalizados", None)
    )
    if personalizados is None:
        resultado = obtener_permisos_por_defecto_rol(usuario.rol)
    else:
        resultado = list(dict.fromkeys(personalizados))

    if es_cuenta_protegida_direccion(usuario):
        if "usuarios_permisos" not in resultado:
            resultado.append("usuarios_permisos")
        if clave_editar("usuarios_permisos") not in resultado:
            resultado.append(clave_editar("usuarios_permisos"))

    return resultado


def usuario_tiene_permiso(usuario: Usuario, clave: str, modo: str = "ver") -> bool:
    efectivos = obtener_permisos_efectivos(usuario)
    if modo == "editar":
        return clave_editar(clave) in efectivos
    return clave in efectivos or clave_editar(clave) in efectivos


# Rutas GET de consulta compartida que cualquier usuario autenticado necesita
# para poblar selectores (sucursales, asesores/técnicos, métodos de pago, tasas).
RUTAS_API_LECTURA_COMPARTIDA: tuple[str, ...] = (
    "/api/sucursales",
    "/api/usuarios/operativos",
    "/api/finanzas/instrumentos",
    "/api/finanzas/tasas/hoy",
    "/api/tasas/hoy",
    "/api/alertas",
    "/api/logistica/verificadores",
)

# Cada prefijo apunta a una clave de permiso o a una tupla de claves alternativas
# (basta con tener cualquiera de ellas). Prefijos más específicos van primero.
RUTAS_API_A_PERMISO: tuple[tuple[str, str | tuple[str, ...]], ...] = (
    # Operaciones y Comercial (prefijos más específicos primero)
    ("/api/ventas/devoluciones", "garantias"),
    ("/api/devoluciones-garantias", "garantias"),
    ("/api/devoluciones", "garantias"),
    ("/api/ventas/lider/cierre-diario", "cierre_diario_comercial"),
    ("/api/lider/cierre-diario", "cierre_diario_comercial"),
    ("/api/ventas/lider", "panel_lider"),
    ("/api/lider", "panel_lider"),
    ("/api/ventas/demanda-sin-stock", "demanda_sin_stock"),
    ("/api/lider/demanda", "demanda_sin_stock"),
    ("/api/ventas/dashboard-vivo", "ventas_en_vivo"),
    ("/api/ventas/equipos-metas", "ventas_en_vivo"),
    ("/api/ventas-en-vivo", "ventas_en_vivo"),
    ("/api/ventas/reporte-excel", ("historial_ventas", "ventas_pos", "exportar_reportes", "ventas_en_vivo")),
    ("/api/ventas/simular", "ventas_pos"),
    ("/api/pos/metodos-pago", ("ventas_pos", "historial_ventas", "cotizaciones")),
    ("/api/admin/metodos-pago-pos", "tesoreria"),
    ("/api/ventas", ("ventas_pos", "historial_ventas")),
    ("/api/clientes", ("clientes", "ventas_pos", "cotizaciones")),
    ("/api/terceros", ("clientes", "compras_logistica", "ventas_pos", "cotizaciones")),
    ("/api/cotizaciones", "cotizaciones"),
    ("/api/finanzas/tasas", "tasas_diarias"),
    ("/api/tasas", "tasas_diarias"),
    ("/api/cierre-diario", "cierre_diario"),
    ("/api/catalogo", "catalogo_precios"),
    # Logística e Inventario
    ("/api/logistica/compras", "compras_logistica"),
    ("/api/logistica/importaciones", "compras_logistica"),
    ("/api/logistica/proveedores", "compras_logistica"),
    ("/api/logistica/terceros", ("compras_logistica", "clientes", "ventas_pos", "cotizaciones")),
    ("/api/logistica/guias", "guias_casillero"),
    ("/api/logistica/trackings", "guias_casillero"),
    ("/api/logistica/transito", "recepcion_serial"),
    ("/api/logistica/recepcion", "recepcion_serial"),
    ("/api/recepcion-compras", "recepcion_serial"),
    ("/api/logistica/traslados", "traslados"),
    ("/api/logistica/trazabilidad", "trazabilidad_serial"),
    ("/api/inventario/trazabilidad", "trazabilidad_serial"),
    ("/api/importaciones", "importaciones_costeo"),
    ("/api/logistica/auditoria-inventario", "auditoria_inventario"),
    ("/api/logistica/inventario", "inventario_equipos"),
    ("/api/logistica/ingresos", "inventario_equipos"),
    ("/api/logistica/ajustes", "inventario_equipos"),
    ("/api/logistica/equipos", "inventario_equipos"),
    ("/api/logistica/componentes", "inventario_equipos"),
    ("/api/logistica/carga-masiva", "inventario_equipos"),
    ("/api/logistica/masivo", "inventario_equipos"),
    ("/api/logistica/importar", ("inventario_equipos", "compras_logistica")),
    ("/api/logistica/plantillas", ("inventario_equipos", "compras_logistica")),
    ("/api/logistica/plantilla", ("inventario_equipos", "compras_logistica")),
    ("/api/inventario/componentes-danados", ("inventario_equipos", "taller_preparaciones", "garantias")),
    ("/api/inventario/articulos", ("inventario_equipos", "catalogo_precios", "taller_preparaciones", "ventas_pos")),
    ("/api/inventario/equipos/grupos-precio", ("catalogo_precios", "inventario_equipos", "ventas_pos")),
    ("/api/inventario/equipos/reporte-diario", ("inventario_equipos", "taller_preparaciones", "recepcion_serial", "ventas_pos")),
    ("/api/inventario/equipos", ("inventario_equipos", "taller_preparaciones", "recepcion_serial")),
    ("/api/inventario", "inventario_equipos"),
    ("/api/preparaciones", "taller_preparaciones"),
    ("/api/preparacion/carga-masiva", "taller_preparaciones"),
    # Taller y Servicio Técnico
    ("/api/compras/requisiciones-repuestos", ("taller_repuestos", "compras_logistica")),
    ("/api/compras", ("compras_logistica", "recepcion_serial", "inventario_equipos")),
    ("/api/recepcion-tecnica", "taller_recepcion"),
    ("/api/taller/recepciones", "taller_recepcion"),
    ("/api/taller/recepcion", "taller_recepcion"),
    ("/api/taller/preparaciones", "taller_preparaciones"),
    ("/api/taller/preparacion-masiva", "taller_preparaciones"),
    ("/api/taller/cola", ("taller_preparaciones", "taller_servicio")),
    ("/api/taller/repuestos-solicitados", "taller_repuestos"),
    ("/api/taller/repuestos", "taller_repuestos"),
    ("/api/taller/requisiciones", "taller_repuestos"),
    ("/api/taller/resumen-tecnico", "taller_resumen"),
    ("/api/taller/mi-resumen", "taller_resumen"),
    ("/api/taller", "taller_servicio"),
    # Finanzas y Gestión Administrativa
    ("/api/direccion", "panel_direccion"),
    ("/api/finanzas/tablero", "panel_direccion"),
    ("/api/tesoreria", "tesoreria"),
    ("/api/finanzas/tesoreria", "tesoreria"),
    ("/api/finanzas/instrumentos", ("tesoreria", "apertura_saldos")),
    ("/api/administracion/vueltos", "vueltos_pago_movil"),
    ("/api/finanzas/vueltos", "vueltos_pago_movil"),
    ("/api/apertura", "apertura_saldos"),
    ("/api/finanzas/apertura", "apertura_saldos"),
    ("/api/activos-fijos", "activos_fijos"),
    ("/api/finanzas/activos-fijos", "activos_fijos"),
    ("/api/finanzas/cierre-caja", "cierre_diario"),
    ("/api/finanzas/cashea", "cashea"),
    ("/api/finanzas/conciliacion", "conciliacion_bancaria"),
    ("/api/finanzas/comisiones", "comisiones"),
    ("/api/finanzas/liquidaciones", "comisiones"),
    ("/api/comisiones", "comisiones"),
    ("/api/finanzas/pagos", ("clientes", "ventas_pos", "cierre_diario")),
    ("/api/finanzas/cuentas-por-cobrar", ("clientes", "ventas_pos")),
    ("/api/finanzas/cxc", ("clientes", "ventas_pos")),
    ("/api/finanzas/cierres-mensuales", ("reparto_utilidades", "gestion_contable")),
    ("/api/finanzas/socios", "reparto_utilidades"),
    ("/api/finanzas/utilidades", "reparto_utilidades"),
    ("/api/finanzas/prestamos", "prestamos"),
    ("/api/finanzas/gastos", "gastos"),
    ("/api/finanzas/contabilidad", ("gestion_contable", "gastos")),
    ("/api/finanzas/estado-resultados", ("estados_financieros", "gestion_contable", "gastos")),
    ("/api/finanzas/estados", ("estados_financieros", "gestion_contable")),
    ("/api/finanzas/fiscal", "gestion_fiscal"),
    ("/api/finanzas/nomina", "gestion_laboral"),
    ("/api/finanzas/auditoria", "auditoria"),
    ("/api/finanzas/admin-importar", ("gastos", "gestion_contable", "gestion_fiscal", "gestion_laboral")),
    ("/api/finanzas/admin-plantillas", ("gastos", "gestion_contable", "gestion_fiscal", "gestion_laboral")),
    ("/api/contabilidad/balance-general", ("estados_financieros", "gestion_contable")),
    ("/api/contabilidad/estado-resultados", ("estados_financieros", "gestion_contable")),
    ("/api/contabilidad/rentabilidad-ventas", ("estados_financieros", "gestion_contable")),
    ("/api/contabilidad/prestamos", "prestamos"),
    ("/api/contabilidad/utilidades", "reparto_utilidades"),
    ("/api/contabilidad", "gestion_contable"),
    ("/api/admin/fiscal", "gestion_fiscal"),
    ("/api/admin/nominas", "gestion_laboral"),
    ("/api/admin/gastos", "gastos"),
    ("/api/admin/cxp", "gastos"),
    ("/api/admin/auditoria", "auditoria"),
    ("/api/admin/respaldo", "auditoria"),
    ("/api/admin/reset-apertura", "apertura_saldos"),
    ("/api/respaldo", "auditoria"),
    ("/api/admin", "gastos"),
    ("/api/usuarios", "usuarios_permisos"),
    ("/api/personal", "usuarios_permisos"),
)


def resolver_claves_modulo_api(ruta: str, metodo: str = "GET") -> tuple[str, ...] | None:
    ruta_l = (ruta or "").strip().lower()
    metodo_u = (metodo or "GET").upper()

    # Acciones especiales de anulación
    if ruta_l.startswith("/api/ventas/") and ruta_l.endswith("/anular"):
        return ("anular_operaciones",)

    # Consultas GET compartidas (dropdowns / topbar): no bloquear por módulo
    if metodo_u in {"GET", "HEAD", "OPTIONS"}:
        for pref in RUTAS_API_LECTURA_COMPARTIDA:
            if ruta_l == pref or ruta_l.startswith(f"{pref}/"):
                return None

    for prefijo, claves in RUTAS_API_A_PERMISO:
        if ruta_l == prefijo or ruta_l.startswith(f"{prefijo}/"):
            if isinstance(claves, tuple):
                return claves
            return (claves,)
    return None


def resolver_clave_modulo_api(ruta: str) -> str | None:
    claves = resolver_claves_modulo_api(ruta, "GET")
    if claves:
        return claves[0]
    # Si es una ruta de lectura compartida, intentar resolver con método POST para diagnóstico
    claves_w = resolver_claves_modulo_api(ruta, "POST")
    return claves_w[0] if claves_w else None


def usuario_autorizado_por_permisos(
    usuario: Usuario,
    ruta: str,
    metodo: str = "GET",
) -> bool | None:
    """
    Evalúa permisos personalizados del usuario contra la ruta y método HTTP.
    - Retorna None si el usuario NO tiene permisos personalizados (hereda del rol),
      o si la ruta es de consulta compartida.
    - Para GET/HEAD/OPTIONS exige permiso de Ver (`clave` o `clave:editar`) en cualquiera de las claves aplicables.
    - Para POST/PUT/PATCH/DELETE exige permiso de Editar (`clave:editar`) en cualquiera de las claves aplicables.
    """
    if parsear_permisos_personalizados(getattr(usuario, "permisos_personalizados", None)) is None:
        return None
    claves = resolver_claves_modulo_api(ruta, metodo)
    if not claves:
        return None
    es_lectura = (metodo or "GET").upper() in {"GET", "HEAD", "OPTIONS"}
    for clave in claves:
        if es_lectura or clave not in CLAVES_CON_EDICION:
            if usuario_tiene_permiso(usuario, clave, modo="ver"):
                return True
        else:
            if usuario_tiene_permiso(usuario, clave, modo="editar"):
                return True
    return False


def require_permission(
    clave: str,
    mensaje: str | None = None,
    modo: str = "ver",
) -> Callable[[Usuario], Usuario]:
    """
    Dependencia reutilizable de FastAPI que valida un permiso granular por usuario.
    - modo='ver': permite leer/ver el módulo (`clave` o `clave:editar`).
    - modo='editar': exige permiso explícito de edición (`clave:editar`).
    """
    accion_txt = "editar en" if modo == "editar" else "acceder a"
    detalle = mensaje or f"Acceso restringido: no tienes permiso para {accion_txt} '{clave}'."

    def _validador(usuario_actual: Usuario = Depends(obtener_usuario_actual)) -> Usuario:
        if not usuario_tiene_permiso(usuario_actual, clave, modo=modo):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=detalle,
            )
        return usuario_actual

    return _validador
