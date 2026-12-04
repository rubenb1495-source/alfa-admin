"use client";

import { useMemo } from "react";
import { usarSesion } from "@/contexto/SesionContexto";
import type { RolUsuario } from "@/tipos/dominio";

export interface PermisosUsuario {
  rol: RolUsuario | null;
  esAdmin: boolean;
  esDireccion: boolean;
  esDirector: boolean;
  esEncargado: boolean;
  puedeAnular: boolean;
  puedeAutorizarReembolso: boolean;
  puedeVerCostos: boolean;
  puedeGestionarCatalogo: boolean;
  puedeGestionarCompras: boolean;
  puedeRegistrarTraslados: boolean;
  puedeLiquidar: boolean;
  puedeVerComisiones: boolean;
  puedeVerFinanzasGlobales: boolean;
  puedeGestionarUsuarios: boolean;
  puedeEditarTasasManual: boolean;
  puedeTaller: boolean;
  sucursalRestringidaId: number | null;
}

export function claveEditar(clave: string): string {
  return `${clave}:editar`;
}

export function obtenerPermisos(
  rol: RolUsuario | null | undefined,
  sucursalId?: number | null,
  permisosEfectivos?: string[] | null
): PermisosUsuario {
  const r = rol ?? null;
  const esAdmin = r === "DIRECCION" || r === "ADMINISTRACION";
  const esDireccion = r === "DIRECCION";
  const esDirector = r === "DIRECTOR";
  const esEncargado = r === "ENCARGADO_TIENDA";
  const esLiderVentas = r === "LIDER_VENTAS";
  const esLogistica = esAdmin || r === "LOGISTICA";
  const ef = Array.isArray(permisosEfectivos) ? permisosEfectivos : null;

  const puedeVerCostos = tienePermisoModulo(
    ef,
    "ver_costos_margenes",
    esLogistica || esDirector
  );
  const puedeGestionarCatalogo =
    puedeEditarModulo(ef, "catalogo_precios", esLogistica) ||
    tienePermisoModulo(ef, "editar_precios", false);
  const puedeGestionarCompras =
    puedeEditarModulo(ef, "compras_logistica", esAdmin) ||
    puedeEditarModulo(ef, "guias_casillero", false) ||
    puedeEditarModulo(ef, "recepcion_serial", false) ||
    puedeEditarModulo(ef, "inventario_equipos", false);
  const puedeRegistrarTraslados = puedeEditarModulo(
    ef,
    "traslados",
    esLogistica || esEncargado || r === "LIDER" || esLiderVentas
  );
  const puedeAnular = tienePermisoModulo(ef, "anular_operaciones", esAdmin);
  const puedeLiquidar =
    puedeEditarModulo(ef, "comisiones", esAdmin) ||
    puedeEditarModulo(ef, "gestion_laboral", false);
  const puedeVerComisiones =
    tienePermisoModulo(
      ef,
      "comisiones",
      esAdmin || esDirector || esEncargado || r === "LIDER" || esLiderVentas || r === "ASESORA"
    ) || tienePermisoModulo(ef, "panel_lider", false);
  const puedeVerFinanzasGlobales =
    esAdmin ||
    esDirector ||
    Boolean(
      ef &&
        [
          "panel_direccion",
          "tesoreria",
          "gastos",
          "cashea",
          "conciliacion_bancaria",
          "estados_financieros",
          "prestamos",
          "reparto_utilidades",
          "activos_fijos",
          "apertura_saldos",
          "gestion_fiscal",
          "gestion_laboral",
          "gestion_contable",
          "auditoria",
        ].some((k) => tienePermisoModulo(ef, k, false))
    );
  const puedeGestionarUsuarios = puedeEditarModulo(
    ef,
    "usuarios_permisos",
    esAdmin
  );
  const puedeEditarTasasManual =
    puedeEditarModulo(ef, "tasas_diarias", esAdmin) ||
    tienePermisoModulo(ef, "editar_precios", false);
  const puedeTaller =
    tienePermisoModulo(
      ef,
      "taller_servicio",
      esLogistica || r === "TECNICO" || esEncargado || esLiderVentas
    ) ||
    tienePermisoModulo(ef, "taller_preparaciones", false) ||
    tienePermisoModulo(ef, "taller_repuestos", false) ||
    tienePermisoModulo(ef, "taller_recepcion", false);

  return {
    rol: r,
    esAdmin,
    esDireccion,
    esDirector,
    esEncargado,
    puedeAnular,
    puedeAutorizarReembolso: puedeAnular,
    puedeVerCostos,
    puedeGestionarCatalogo,
    puedeGestionarCompras,
    puedeRegistrarTraslados,
    puedeLiquidar,
    puedeVerComisiones,
    puedeVerFinanzasGlobales,
    puedeGestionarUsuarios,
    puedeEditarTasasManual,
    puedeTaller,
    sucursalRestringidaId:
      esAdmin || esDirector || esLiderVentas ? null : (sucursalId ?? null),
  };
}

export function tienePermisoModulo(
  permisosEfectivos: string[] | undefined | null,
  clave: string,
  fallback: boolean
): boolean {
  if (Array.isArray(permisosEfectivos)) {
    return (
      permisosEfectivos.includes(clave) ||
      permisosEfectivos.includes(claveEditar(clave))
    );
  }
  return fallback;
}

export function puedeEditarModulo(
  permisosEfectivos: string[] | undefined | null,
  clave: string,
  fallback: boolean
): boolean {
  if (Array.isArray(permisosEfectivos)) {
    return permisosEfectivos.includes(claveEditar(clave));
  }
  return fallback;
}

const RUTAS_A_PERMISO: ReadonlyArray<{ prefijo: string; clave: string }> = [
  // Operaciones y Comercial (prefijos más específicos primero)
  { prefijo: "/dashboard/ventas/nueva", clave: "ventas_pos" },
  { prefijo: "/dashboard/ventas/devoluciones", clave: "garantias" },
  { prefijo: "/dashboard/devoluciones", clave: "garantias" },
  { prefijo: "/dashboard/ventas-en-vivo", clave: "ventas_en_vivo" },
  { prefijo: "/dashboard/ventas", clave: "historial_ventas" },
  { prefijo: "/dashboard/lider/cierre-diario", clave: "cierre_diario_comercial" },
  { prefijo: "/dashboard/lider/demanda", clave: "demanda_sin_stock" },
  { prefijo: "/dashboard/lider", clave: "panel_lider" },
  { prefijo: "/dashboard/cotizaciones", clave: "cotizaciones" },
  { prefijo: "/dashboard/tasas", clave: "tasas_diarias" },
  { prefijo: "/dashboard/cierre-diario", clave: "cierre_diario" },
  { prefijo: "/dashboard/catalogo", clave: "catalogo_precios" },

  // Logística e Inventario
  { prefijo: "/dashboard/logistica/compras", clave: "compras_logistica" },
  { prefijo: "/dashboard/logistica/guias", clave: "guias_casillero" },
  { prefijo: "/dashboard/logistica/importaciones", clave: "importaciones_costeo" },
  { prefijo: "/dashboard/logistica/recepcion", clave: "recepcion_serial" },
  { prefijo: "/dashboard/logistica/traslados", clave: "traslados" },
  { prefijo: "/dashboard/logistica/inventario", clave: "inventario_equipos" },
  { prefijo: "/dashboard/logistica/trazabilidad", clave: "trazabilidad_serial" },
  { prefijo: "/dashboard/logistica/auditoria-inventario", clave: "auditoria_inventario" },

  // Taller y Servicio Técnico
  { prefijo: "/dashboard/taller/recepcion", clave: "taller_recepcion" },
  { prefijo: "/dashboard/taller/preparaciones", clave: "taller_preparaciones" },
  { prefijo: "/dashboard/taller/casos", clave: "taller_servicio" },
  { prefijo: "/dashboard/taller/repuestos", clave: "taller_repuestos" },
  { prefijo: "/dashboard/taller/mi-resumen", clave: "taller_resumen" },

  // Gestión Administrativa
  { prefijo: "/dashboard/fiscal", clave: "gestion_fiscal" },
  { prefijo: "/dashboard/finanzas/fiscal", clave: "gestion_fiscal" },
  { prefijo: "/dashboard/laboral", clave: "gestion_laboral" },
  { prefijo: "/dashboard/finanzas/nomina", clave: "gestion_laboral" },
  { prefijo: "/dashboard/contable", clave: "gestion_contable" },
  { prefijo: "/dashboard/auditoria", clave: "auditoria" },
  { prefijo: "/dashboard/finanzas/auditoria", clave: "auditoria" },
  { prefijo: "/dashboard/usuarios", clave: "usuarios_permisos" },

  // Finanzas y Tesorería
  { prefijo: "/dashboard/direccion", clave: "panel_direccion" },
  { prefijo: "/dashboard/administracion", clave: "gastos" },
  { prefijo: "/dashboard/contabilidad", clave: "gastos" },
  { prefijo: "/dashboard/finanzas/tesoreria", clave: "tesoreria" },
  { prefijo: "/dashboard/finanzas/vueltos", clave: "vueltos_pago_movil" },
  { prefijo: "/dashboard/finanzas/apertura", clave: "apertura_saldos" },
  { prefijo: "/dashboard/finanzas/estados-financieros", clave: "estados_financieros" },
  { prefijo: "/dashboard/finanzas/prestamos", clave: "prestamos" },
  { prefijo: "/dashboard/finanzas/utilidades", clave: "reparto_utilidades" },
  { prefijo: "/dashboard/finanzas/activos-fijos", clave: "activos_fijos" },
  { prefijo: "/dashboard/finanzas/pagos", clave: "clientes" },
  { prefijo: "/dashboard/finanzas/cashea", clave: "cashea" },
  { prefijo: "/dashboard/finanzas/conciliacion", clave: "conciliacion_bancaria" },
  { prefijo: "/dashboard/finanzas/comisiones", clave: "comisiones" },
];

export function obtenerClaveModuloDeRuta(ruta: string): string | null {
  for (const item of RUTAS_A_PERMISO) {
    if (ruta === item.prefijo || ruta.startsWith(`${item.prefijo}/`)) {
      return item.clave;
    }
  }
  return null;
}

/**
 * Guardia centralizada de rutas del dashboard.
 * Retorna false si el rol/permisos del usuario autenticado no autorizan VER la ruta.
 */
export function puedeAccederRuta(
  ruta: string,
  rol: RolUsuario | null | undefined,
  permisosEfectivos?: string[] | null
): boolean {
  if (!rol) return false;
  if (ruta === "/dashboard") return true;

  // Control de Accesos y Permisos (exclusivo DIRECCION)
  if (ruta.startsWith("/dashboard/usuarios/permisos")) {
    return rol === "DIRECCION";
  }

  const clave = obtenerClaveModuloDeRuta(ruta);
  if (clave && Array.isArray(permisosEfectivos)) {
    return tienePermisoModulo(permisosEfectivos, clave, false);
  }

  // Fallback por rol si permisos_efectivos aún no viene en sesión antigua
  const p = obtenerPermisos(rol);
  if (ruta.startsWith("/dashboard/usuarios")) return p.puedeGestionarUsuarios;
  if (ruta.startsWith("/dashboard/direccion")) return p.esAdmin || p.esDirector;
  if (ruta.startsWith("/dashboard/ventas-en-vivo") || ruta.startsWith("/dashboard/lider")) {
    return p.esAdmin || p.esDirector || rol === "LIDER_VENTAS";
  }
  if (
    ruta.startsWith("/dashboard/fiscal") ||
    ruta.startsWith("/dashboard/laboral") ||
    ruta.startsWith("/dashboard/contable") ||
    ruta.startsWith("/dashboard/auditoria") ||
    ruta.startsWith("/dashboard/administracion") ||
    ruta.startsWith("/dashboard/contabilidad")
  ) {
    return p.puedeVerFinanzasGlobales;
  }
  if (ruta.startsWith("/dashboard/finanzas/comisiones")) return p.puedeVerComisiones;
  if (ruta.startsWith("/dashboard/finanzas/vueltos")) {
    return (
      p.esAdmin ||
      p.esDirector ||
      rol === "ENCARGADO_TIENDA" ||
      rol === "LIDER" ||
      rol === "LIDER_VENTAS"
    );
  }
  if (ruta.startsWith("/dashboard/finanzas")) return p.puedeVerFinanzasGlobales;
  if (ruta.startsWith("/dashboard/logistica/compras")) return p.puedeGestionarCompras;
  if (
    ruta.startsWith("/dashboard/logistica/guias") ||
    ruta.startsWith("/dashboard/logistica/recepcion")
  ) {
    return p.puedeGestionarCatalogo;
  }
  if (
    ruta.startsWith("/dashboard/taller/preparaciones") ||
    ruta.startsWith("/dashboard/taller/repuestos") ||
    ruta.startsWith("/dashboard/taller/mi-resumen")
  ) {
    return p.puedeTaller;
  }
  return true;
}

/**
 * Indica si el usuario autenticado tiene permiso de EDICIÓN en la ruta actual.
 */
export function puedeEditarRuta(
  ruta: string,
  rol: RolUsuario | null | undefined,
  permisosEfectivos?: string[] | null
): boolean {
  if (!rol) return false;
  if (rol === "DIRECCION") return true;
  if (ruta === "/dashboard") return true;
  const clave = obtenerClaveModuloDeRuta(ruta);
  if (!clave) return true;
  if (Array.isArray(permisosEfectivos)) {
    return puedeEditarModulo(permisosEfectivos, clave, false);
  }
  return rol !== "DIRECTOR";
}

export function usePermisos(): PermisosUsuario {
  const { usuario } = usarSesion();
  return useMemo(
    () =>
      obtenerPermisos(
        usuario?.rol,
        usuario?.sucursal?.id ?? null,
        usuario?.permisos_efectivos ?? null
      ),
    [usuario?.rol, usuario?.sucursal?.id, usuario?.permisos_efectivos]
  );
}
