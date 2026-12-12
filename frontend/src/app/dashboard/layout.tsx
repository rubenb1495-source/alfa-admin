"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  AlertTriangle,
  ArrowLeftRight,
  Award,
  BarChart3,
  Boxes,
  Building2,
  CheckSquare,
  ClipboardList,
  Cpu,
  CreditCard,
  Eye,
  FileSpreadsheet,
  Fingerprint,
  KeyRound,
  LogOut,
  Menu,
  Package,
  PanelLeftClose,
  PanelLeftOpen,
  Plane,
  Plus,
  Receipt,
  RefreshCw,
  RotateCcw,
  ScanBarcode,
  Shield,
  ShoppingBag,
  ShoppingCart,
  SlidersHorizontal,
  TrendingUp,
  Truck,
  Users,
  Wallet,
  Wrench,
  X,
} from "lucide-react";
import BotonInstalarPWA from "@/components/BotonInstalarPWA";
import EscanerGlobalTopbar from "@/components/EscanerGlobalTopbar";
import CampanaAlertas from "@/components/CampanaAlertas";
import LogoAlfa from "@/components/LogoAlfa";
import ModalAperturaDiaria from "@/components/ModalAperturaDiaria";
import ModalCambiarClave from "@/components/ModalCambiarClave";
import ModalDispositivosPasskey from "@/components/ModalDispositivosPasskey";
import PantallaCambioClaveObligatorio from "@/components/PantallaCambioClaveObligatorio";
import { usarSesion } from "@/contexto/SesionContexto";
import {
  EVENTO_SYNC_GLOBAL,
  inicializarPuenteSync,
  procesarVersionServidor,
  type DetalleSyncGlobal,
} from "@/lib/autoSync";
import {
  puedeAccederRuta,
  puedeEditarRuta,
  tienePermisoModulo,
} from "@/lib/permisos";
import {
  esRolAdministrativo,
  formatearBs,
  formatearPorcentaje,
  puedeGestionarCatalogo,
  solicitarApi,
} from "@/servicios/api";

interface EnlaceNav {
  href: string;
  etiqueta: string;
  icono: React.ReactNode;
  visible: boolean;
}

interface GrupoNav {
  titulo: string;
  enlaces: EnlaceNav[];
}

export default function DisenoDashboard({
  children,
}: {
  children: React.ReactNode;
}) {
  const {
    usuario,
    cargandoSesion,
    tasaHoy,
    cargandoTasa,
    cerrarSesion,
    recargarTasaHoy,
    actualizarTasaHoyLocal,
  } = usarSesion();
  const router = useRouter();
  const rutaActual = usePathname();
  const [menuMovilAbierto, setMenuMovilAbierto] = useState(false);
  const [sidebarColapsado, setSidebarColapsado] = useState(false);
  const [modalTasasAbierto, setModalTasasAbierto] = useState(false);
  const [modalClaveAbierto, setModalClaveAbierto] = useState(false);
  const [menuRapidoAbierto, setMenuRapidoAbierto] = useState(false);
  const [modalPasskeyAbierto, setModalPasskeyAbierto] = useState(false);
  const [menuPerfilAbierto, setMenuPerfilAbierto] = useState(false);
  const [avisoPermiso, setAvisoPermiso] = useState<string | null>(null);
  const [syncReciente, setSyncReciente] = useState(false);

  // Sincronización automática en tiempo real entre módulos, pestañas y dispositivos
  useEffect(() => {
    if (!usuario) return;
    const limpiarPuente = inicializarPuenteSync();
    let activo = true;
    let timerFlash: ReturnType<typeof setTimeout> | null = null;

    const verificarVersionServidor = async () => {
      if (!activo || document.visibilityState === "hidden") return;
      try {
        const res = await solicitarApi<{
          version: number;
          ultimo_modulo: string;
        }>("/api/sistema/sync-version");
        procesarVersionServidor(res.version, res.ultimo_modulo);
      } catch {
        // Silencioso si hay corte temporal de red
      }
    };

    const manejarEventoSync = (ev: Event) => {
      const detalle = (ev as CustomEvent<DetalleSyncGlobal>).detail;
      setSyncReciente(true);
      if (timerFlash) clearTimeout(timerFlash);
      timerFlash = setTimeout(() => setSyncReciente(false), 2500);
      if (detalle?.modulo?.startsWith("tasas")) {
        void recargarTasaHoy();
      }
    };

    const manejarFoco = () => {
      if (document.visibilityState === "visible") {
        void verificarVersionServidor();
      }
    };

    void verificarVersionServidor();
    const intervalo = setInterval(() => {
      void verificarVersionServidor();
    }, 10000);

    window.addEventListener(EVENTO_SYNC_GLOBAL, manejarEventoSync);
    window.addEventListener("focus", manejarFoco);
    document.addEventListener("visibilitychange", manejarFoco);

    return () => {
      activo = false;
      clearInterval(intervalo);
      if (timerFlash) clearTimeout(timerFlash);
      window.removeEventListener(EVENTO_SYNC_GLOBAL, manejarEventoSync);
      window.removeEventListener("focus", manejarFoco);
      document.removeEventListener("visibilitychange", manejarFoco);
      limpiarPuente();
    };
  }, [usuario, recargarTasaHoy]);

  useEffect(() => {
    if (!cargandoSesion && !usuario) {
      router.replace("/login");
    }
  }, [usuario, cargandoSesion, router]);

  const rutaAutorizada = usuario
    ? puedeAccederRuta(rutaActual, usuario.rol, usuario.permisos_efectivos)
    : true;
  const puedeEditarActual = usuario
    ? puedeEditarRuta(rutaActual, usuario.rol, usuario.permisos_efectivos)
    : true;

  if (cargandoSesion || !usuario) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="space-y-3 text-center">
          <LogoAlfa variante="isotipo" tema="claro" tamano="md" />
          <p className="text-xs font-medium text-neutral-500">
            Verificando sesión...
          </p>
        </div>
      </div>
    );
  }

  if (usuario.debe_cambiar_clave) {
    return <PantallaCambioClaveObligatorio />;
  }

  const esAdmin = esRolAdministrativo(usuario.rol);
  const esDirector = usuario.rol === "DIRECTOR";
  const esLiderVentas = usuario.rol === "LIDER_VENTAS";
  const esLogistica = puedeGestionarCatalogo(usuario.rol);
  const esTallerOAdmin =
    esLogistica ||
    usuario.rol === "TECNICO" ||
    usuario.rol === "ENCARGADO_TIENDA" ||
    esLiderVentas;
  const tieneMod = (clave: string, fallback: boolean) =>
    tienePermisoModulo(usuario.permisos_efectivos, clave, fallback);

  const grupos: GrupoNav[] = [
    {
      titulo: "Administración Ejecutiva",
      enlaces: [
        {
          href: "/dashboard/fiscal",
          etiqueta: "Gestión Fiscal",
          icono: <Receipt className="w-4 h-4 shrink-0" />,
          visible: tieneMod("gestion_fiscal", esAdmin || esDirector),
        },
        {
          href: "/dashboard/laboral",
          etiqueta: "Gestión Laboral",
          icono: <Users className="w-4 h-4 shrink-0" />,
          visible: tieneMod("gestion_laboral", esAdmin || esDirector),
        },
        {
          href: "/dashboard/contable",
          etiqueta: "Gestión Contable",
          icono: <FileSpreadsheet className="w-4 h-4 shrink-0" />,
          visible: tieneMod("gestion_contable", esAdmin || esDirector),
        },
        {
          href: "/dashboard/auditoria",
          etiqueta: "Auditoría",
          icono: <Shield className="w-4 h-4 shrink-0" />,
          visible: tieneMod("auditoria", esAdmin || esDirector),
        },
        {
          href: "/dashboard/configuracion/metodos-pago-pos",
          etiqueta: "Métodos de Pago POS",
          icono: <SlidersHorizontal className="w-4 h-4 shrink-0" />,
          visible: esAdmin,
        },
      ],
    },
    {
      titulo: "Dirección",
      enlaces: [
        {
          href: "/dashboard/direccion",
          etiqueta: "Panel Ejecutivo",
          icono: <TrendingUp className="w-4 h-4 shrink-0" />,
          visible: tieneMod("panel_direccion", esAdmin || esDirector),
        },
        {
          href: "/dashboard/ventas-en-vivo",
          etiqueta: "Pantalla de Ventas en Vivo",
          icono: <BarChart3 className="w-4 h-4 shrink-0" />,
          visible: tieneMod("ventas_en_vivo", esAdmin || esDirector || esLiderVentas),
        },
        {
          href: "/dashboard/lider",
          etiqueta: "Panel Líder de Ventas",
          icono: <Award className="w-4 h-4 shrink-0" />,
          visible: tieneMod("panel_lider", esAdmin || esDirector || esLiderVentas),
        },
        {
          href: "/dashboard/lider/cierre-diario",
          etiqueta: "Cierre Diario Comercial",
          icono: <ClipboardList className="w-4 h-4 shrink-0" />,
          visible: tieneMod("cierre_diario_comercial", esAdmin || esDirector || esLiderVentas),
        },
        {
          href: "/dashboard/lider/demanda",
          etiqueta: "Demanda sin Stock",
          icono: <AlertTriangle className="w-4 h-4 shrink-0" />,
          visible: tieneMod(
            "demanda_sin_stock",
            esAdmin ||
              esDirector ||
              esLiderVentas ||
              usuario.rol === "ASESORA" ||
              usuario.rol === "ENCARGADO_TIENDA" ||
              usuario.rol === "LIDER"
          ),
        },
      ],
    },
    {
      titulo: "Operaciones",
      enlaces: [
        {
          href: "/escaner",
          etiqueta: "Escáner QR (Cámara)",
          icono: <ScanBarcode className="w-4 h-4 shrink-0 text-[#003566]" />,
          visible: true,
        },
        {
          href: "/dashboard/ventas/nueva",
          etiqueta: "POS · Nueva Venta",
          icono: <ShoppingCart className="w-4 h-4 shrink-0" />,
          visible: tieneMod("ventas_pos", !esDirector),
        },
        {
          href: "/dashboard/ventas",
          etiqueta: "Historial de Ventas",
          icono: <Receipt className="w-4 h-4 shrink-0" />,
          visible: tieneMod("historial_ventas", true),
        },
        {
          href: "/dashboard/cotizaciones",
          etiqueta: "Cotizaciones",
          icono: <ClipboardList className="w-4 h-4 shrink-0" />,
          visible: tieneMod("cotizaciones", !esDirector),
        },
        {
          href: "/dashboard/ventas/devoluciones",
          etiqueta: "Devoluciones y Garantías",
          icono: <RotateCcw className="w-4 h-4 shrink-0" />,
          visible: tieneMod("garantias", !esDirector),
        },
        {
          href: "/dashboard/tasas",
          etiqueta: "Tasas Diarias",
          icono: <ArrowLeftRight className="w-4 h-4 shrink-0" />,
          visible: tieneMod("tasas_diarias", !esDirector),
        },
        {
          href: "/dashboard/cierre-diario",
          etiqueta: "Cierre Diario",
          icono: <CheckSquare className="w-4 h-4 shrink-0" />,
          visible: tieneMod(
            "cierre_diario",
            esAdmin ||
              usuario.rol === "ENCARGADO_TIENDA" ||
              usuario.rol === "LIDER"
          ),
        },
        {
          href: "/dashboard/catalogo",
          etiqueta: "Catálogo y Precios",
          icono: <Package className="w-4 h-4 shrink-0" />,
          visible: tieneMod("catalogo_precios", true),
        },
      ],
    },
    {
      titulo: "Logística",
      enlaces: [
        {
          href: "/dashboard/logistica/compras",
          etiqueta: "Ingresos y Compras",
          icono: <ShoppingBag className="w-4 h-4 shrink-0" />,
          visible: tieneMod("compras_logistica", esAdmin),
        },
        {
          href: "/dashboard/logistica/guias",
          etiqueta: "Guías de Casillero",
          icono: <Plane className="w-4 h-4 shrink-0" />,
          visible: tieneMod("guias_casillero", esLogistica),
        },
        {
          href: "/dashboard/logistica/importaciones",
          etiqueta: "Importaciones y Costeo",
          icono: <Plane className="w-4 h-4 shrink-0" />,
          visible: tieneMod("importaciones_costeo", esTallerOAdmin),
        },
        {
          href: "/dashboard/logistica/trazabilidad",
          etiqueta: "Trazabilidad por Serial",
          icono: <ScanBarcode className="w-4 h-4 shrink-0" />,
          visible: tieneMod("trazabilidad_serial", true),
        },
        {
          href: "/dashboard/logistica/recepcion",
          etiqueta: "Recepción por Serial",
          icono: <ScanBarcode className="w-4 h-4 shrink-0" />,
          visible: tieneMod("recepcion_serial", esLogistica),
        },
        {
          href: "/dashboard/logistica/traslados",
          etiqueta: "Traslados (2 Pasos)",
          icono: <Truck className="w-4 h-4 shrink-0" />,
          visible: tieneMod("traslados", true),
        },
        {
          href: "/dashboard/logistica/inventario",
          etiqueta: "Inventario y Ajustes",
          icono: <Boxes className="w-4 h-4 shrink-0" />,
          visible: tieneMod("inventario_equipos", true),
        },
        {
          href: "/dashboard/logistica/auditoria-inventario",
          etiqueta: "Auditoría Semanal y 80/20",
          icono: <CheckSquare className="w-4 h-4 shrink-0" />,
          visible: tieneMod(
            "auditoria_inventario",
            esLogistica ||
              esDirector ||
              usuario.rol === "ENCARGADO_TIENDA" ||
              usuario.rol === "LIDER" ||
              usuario.rol === "LIDER_VENTAS"
          ),
        },
      ],
    },
    {
      titulo: "Taller",
      enlaces: [
        {
          href: "/dashboard/taller/recepcion",
          etiqueta: "Recepción GT / ST",
          icono: <Shield className="w-4 h-4 shrink-0" />,
          visible: tieneMod(
            "taller_recepcion",
            esAdmin ||
              esDirector ||
              usuario.rol === "ENCARGADO_TIENDA" ||
              usuario.rol === "LIDER" ||
              usuario.rol === "LIDER_VENTAS" ||
              usuario.rol === "ASESORA" ||
              usuario.rol === "TECNICO"
          ),
        },
        {
          href: "/dashboard/taller/preparaciones",
          etiqueta: "Preparaciones",
          icono: <Wrench className="w-4 h-4 shrink-0" />,
          visible: tieneMod("taller_preparaciones", esTallerOAdmin),
        },
        {
          href: "/dashboard/taller/casos",
          etiqueta: "Casos GT / ST",
          icono: <ClipboardList className="w-4 h-4 shrink-0" />,
          visible: tieneMod("taller_servicio", true),
        },
        {
          href: "/dashboard/taller/repuestos",
          etiqueta: "Repuestos Solicitados",
          icono: <Cpu className="w-4 h-4 shrink-0" />,
          visible: tieneMod("taller_repuestos", esTallerOAdmin),
        },
        {
          href: "/dashboard/taller/mi-resumen",
          etiqueta: "Mi Resumen Técnico",
          icono: <Award className="w-4 h-4 shrink-0" />,
          visible: tieneMod("taller_resumen", esTallerOAdmin),
        },
      ],
    },
    {
      titulo: "Finanzas",
      enlaces: [
        {
          href: "/dashboard/finanzas/tesoreria",
          etiqueta: "Tesorería y Divisas",
          icono: <ArrowLeftRight className="w-4 h-4 shrink-0" />,
          visible: tieneMod("tesoreria", esAdmin || esDirector),
        },
        {
          href: "/dashboard/finanzas/vueltos",
          etiqueta: "Vueltos Pago Móvil",
          icono: <Wallet className="w-4 h-4 shrink-0" />,
          visible: tieneMod(
            "vueltos_pago_movil",
            esAdmin ||
              esDirector ||
              ["ENCARGADO_TIENDA", "LIDER", "LIDER_VENTAS"].includes(usuario.rol)
          ),
        },
        {
          href: "/dashboard/finanzas/apertura",
          etiqueta: "Apertura 01/12/2026",
          icono: <RefreshCw className="w-4 h-4 shrink-0" />,
          visible: tieneMod("apertura_saldos", esAdmin),
        },
        {
          href: "/dashboard/finanzas/prestamos",
          etiqueta: "Préstamos",
          icono: <CreditCard className="w-4 h-4 shrink-0" />,
          visible: tieneMod("prestamos", esAdmin || esDirector),
        },
        {
          href: "/dashboard/finanzas/utilidades",
          etiqueta: "Reparto Utilidades",
          icono: <Award className="w-4 h-4 shrink-0" />,
          visible: tieneMod("reparto_utilidades", esAdmin || esDirector),
        },
        {
          href: "/dashboard/finanzas/activos-fijos",
          etiqueta: "Activos Fijos",
          icono: <Building2 className="w-4 h-4 shrink-0" />,
          visible: tieneMod("activos_fijos", esAdmin),
        },
        {
          href: "/dashboard/finanzas/pagos",
          etiqueta: "Pagos y CxC",
          icono: <CheckSquare className="w-4 h-4 shrink-0" />,
          visible: tieneMod("clientes", esAdmin),
        },
        {
          href: "/dashboard/finanzas/cashea",
          etiqueta: "Cashea",
          icono: <CreditCard className="w-4 h-4 shrink-0" />,
          visible: tieneMod("cashea", esAdmin || esDirector),
        },
        {
          href: "/dashboard/finanzas/conciliacion",
          etiqueta: "Conciliación",
          icono: <FileSpreadsheet className="w-4 h-4 shrink-0" />,
          visible: tieneMod("conciliacion_bancaria", esAdmin),
        },
        {
          href: "/dashboard/finanzas/comisiones",
          etiqueta: esAdmin ? "Comisiones y Cierre" : "Mis Comisiones",
          icono: <BarChart3 className="w-4 h-4 shrink-0" />,
          visible: tieneMod(
            "comisiones",
            esAdmin ||
              esDirector ||
              ["ASESORA", "ENCARGADO_TIENDA", "LIDER", "LIDER_VENTAS"].includes(usuario.rol)
          ),
        },
        {
          href: "/dashboard/cierre-diario",
          etiqueta: "Cierre de Caja",
          icono: <Receipt className="w-4 h-4 shrink-0" />,
          visible: tieneMod(
            "cierre_diario",
            esAdmin ||
              esDirector ||
              usuario.rol === "ENCARGADO_TIENDA" ||
              usuario.rol === "LIDER"
          ),
        },
      ],
    },
    {
      titulo: "Administración",
      enlaces: [
        {
          href: "/dashboard/usuarios",
          etiqueta: "Personal y Usuarios",
          icono: <Users className="w-4 h-4 shrink-0" />,
          visible: tieneMod("usuarios_permisos", esAdmin),
        },
        {
          href: "/dashboard/usuarios/permisos",
          etiqueta: "Control de Accesos",
          icono: <Shield className="w-4 h-4 shrink-0 text-[#003566]" />,
          visible: usuario.rol === "DIRECCION",
        },
      ],
    },
  ]
    .map((g) => ({
      ...g,
      enlaces: g.enlaces.filter((e) => e.visible),
    }))
    .filter((g) => g.enlaces.length > 0);

  const manejarSalir = () => {
    cerrarSesion();
    router.replace("/login");
  };

  return (
    <div className="min-h-screen flex text-[#000814] relative isolate">
      {/* Sidebar escritorio claro translúcido (glassmorphism) */}
      <aside
        className={`hidden lg:flex lg:flex-col bg-white/80 backdrop-blur-lg border-r border-gray-200/70 shadow-[0_8px_30px_rgb(0,0,0,0.04)] shrink-0 z-20 transition-all duration-200 ${
          sidebarColapsado ? "w-[74px]" : "w-64"
        }`}
      >
        {/* Cabecera del Sidebar */}
        <div
          className={`h-16 px-3.5 border-b border-gray-200/70 flex items-center ${
            sidebarColapsado ? "justify-center" : "justify-between"
          }`}
        >
          {sidebarColapsado ? (
            <button
              type="button"
              onClick={() => setSidebarColapsado(false)}
              title="Expandir menú"
              className="cursor-pointer"
            >
              <LogoAlfa variante="isotipo" tema="claro" tamano="sm" />
            </button>
          ) : (
            <>
              <LogoAlfa variante="horizontal" tema="claro" tamano="sm" />
              <button
                type="button"
                onClick={() => setSidebarColapsado(true)}
                title="Colapsar menú"
                aria-label="Colapsar menú"
                className="p-1.5 rounded-lg text-gray-400 hover:text-[#000814] hover:bg-gray-100/80 transition-colors cursor-pointer"
              >
                <PanelLeftClose className="w-4 h-4" />
              </button>
            </>
          )}
        </div>

        {/* Navegación agrupada por módulos */}
        <nav className="flex-1 overflow-y-auto px-2.5 py-4 space-y-5">
          {grupos.map((grupo) => (
            <div key={grupo.titulo} className="space-y-1">
              {!sidebarColapsado && (
                <p className="px-3 pb-1 text-[10px] font-bold uppercase tracking-[0.14em] text-gray-400">
                  {grupo.titulo}
                </p>
              )}
              {grupo.enlaces.map((enlace) => {
                const activo = rutaActual === enlace.href;
                return (
                  <Link
                    key={enlace.href}
                    href={enlace.href}
                    title={sidebarColapsado ? enlace.etiqueta : undefined}
                    className={`flex items-center rounded-xl text-[13px] transition-colors ${
                      sidebarColapsado
                        ? "justify-center px-2 py-2.5"
                        : "gap-2.5 px-3 py-2"
                    } ${
                      activo
                        ? "bg-[#EDF3FA] text-[#003566] font-bold border-l-[3px] border-[#003566]"
                        : "text-[#4B5563] font-medium hover:bg-gray-100/80 hover:text-[#000814]"
                    }`}
                  >
                    {enlace.icono}
                    {!sidebarColapsado && (
                      <span className="truncate">{enlace.etiqueta}</span>
                    )}
                  </Link>
                );
              })}
            </div>
          ))}
        </nav>

        {/* Pie del Sidebar */}
        <div className="p-3 border-t border-gray-200/70 bg-white/50 space-y-2.5">
          {sidebarColapsado ? (
            <div className="flex flex-col items-center gap-2">
              <button
                type="button"
                onClick={() => setSidebarColapsado(false)}
                title="Expandir menú"
                className="p-2 rounded-lg text-gray-500 hover:text-[#000814] hover:bg-gray-100 cursor-pointer"
              >
                <PanelLeftOpen className="w-4 h-4" />
              </button>
              <button
                type="button"
                onClick={manejarSalir}
                title="Cerrar sesión"
                className="p-2 rounded-lg text-gray-500 hover:text-[#003566] hover:bg-[#EDF3FA] cursor-pointer"
              >
                <LogOut className="w-4 h-4" />
              </button>
            </div>
          ) : (
            <>
              <div className="text-xs px-1">
                <p className="font-bold text-[#000814] truncate">
                  {usuario.nombre}
                </p>
                <p className="text-[11px] text-gray-500 truncate">
                  {usuario.correo}
                </p>
              </div>
              <button
                type="button"
                onClick={manejarSalir}
                className="w-full flex items-center justify-center gap-2 px-3 py-2 rounded-xl text-xs font-semibold text-[#4B5563] bg-white/80 border border-gray-200 hover:border-[#003566] hover:text-[#003566] hover:bg-[#EDF3FA]/60 transition-colors cursor-pointer"
              >
                <LogOut className="w-3.5 h-3.5" />
                Cerrar sesión
              </button>
            </>
          )}
        </div>
      </aside>

      {/* Menú móvil claro translúcido */}
      {menuMovilAbierto && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div
            className="fixed inset-0 bg-black/30 backdrop-blur-xs"
            onClick={() => setMenuMovilAbierto(false)}
          />
          <div className="relative w-72 bg-white/95 backdrop-blur-xl text-[#000814] flex flex-col z-10 shadow-2xl border-r border-gray-200">
            <div className="h-16 px-4 border-b border-gray-200/80 flex items-center justify-between">
              <LogoAlfa variante="horizontal" tema="claro" tamano="sm" />
              <button
                type="button"
                onClick={() => setMenuMovilAbierto(false)}
                className="p-1.5 rounded-lg text-gray-500 hover:text-[#000814] hover:bg-gray-100"
              >
                <X className="w-5 h-5" />
              </button>
            </div>
            <nav className="flex-1 overflow-y-auto p-3 space-y-4">
              {grupos.map((grupo) => (
                <div key={grupo.titulo} className="space-y-1">
                  <p className="px-3 pb-1 text-[10px] font-bold uppercase tracking-[0.14em] text-gray-400">
                    {grupo.titulo}
                  </p>
                  {grupo.enlaces.map((enlace) => (
                    <Link
                      key={enlace.href}
                      href={enlace.href}
                      onClick={() => setMenuMovilAbierto(false)}
                      className={`flex items-center gap-2.5 px-3 py-2 rounded-xl text-sm ${
                        rutaActual === enlace.href
                          ? "bg-[#EDF3FA] text-[#003566] font-bold border-l-[3px] border-[#003566]"
                          : "text-[#4B5563] font-medium hover:bg-gray-100 hover:text-[#000814]"
                      }`}
                    >
                      {enlace.icono}
                      <span>{enlace.etiqueta}</span>
                    </Link>
                  ))}
                </div>
              ))}
            </nav>
            <div className="p-4 border-t border-gray-200/80">
              <button
                type="button"
                onClick={manejarSalir}
                className="w-full flex items-center justify-center gap-2 px-3 py-2.5 rounded-xl text-xs font-bold text-white bg-[#003566] hover:bg-[#001D3D]"
              >
                <LogOut className="w-3.5 h-3.5" />
                Cerrar sesión
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Área principal + Topbar translúcida + Marca de agua fija */}
      <div className="flex-1 flex flex-col min-w-0 relative">
        {/* Marca de agua sutil fija detrás del contenido del dashboard */}
        <div
          aria-hidden="true"
          className="marca-agua-alfa pointer-events-none select-none fixed inset-0 lg:left-64 -z-10 flex items-center justify-center opacity-[0.04]"
        >
          <img
            src="/brand/alfa-isotipo.png"
            alt=""
            className="w-[420px] h-[420px] object-contain"
          />
        </div>

        <header className="sticky top-0 z-30 bg-white/75 backdrop-blur-md border-b border-white/60 shadow-[0_4px_20px_rgb(0,0,0,0.03)] px-4 lg:px-6 py-2.5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            {/* Izquierda: botón móvil + píldoras de tasas */}
            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                onClick={() => setMenuMovilAbierto(true)}
                aria-label="Abrir menú"
                className="lg:hidden p-2 rounded-xl border border-gray-200/80 bg-white/80 text-[#000814] hover:bg-gray-50"
              >
                <Menu className="w-5 h-5" />
              </button>

              {cargandoTasa ? (
                <div className="h-7 w-72 rounded-lg bg-gray-200/70 animate-pulse" />
              ) : tasaHoy && tasaHoy.permite_bolivares ? (
                <div className="flex flex-wrap items-center gap-1.5 text-xs cifra-tabular">
                  <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white/80 border border-gray-200/80 text-[#000814] font-bold">
                    <span className="text-gray-500 font-medium">BCV</span>
                    {formatearBs(tasaHoy.tasa_bcv)}
                    {tasaHoy.etiqueta_vigencia_bcv && (
                      <span className="text-[10px] font-bold text-[#003566] bg-[#EDF3FA] px-1.5 py-0.5 rounded-md">
                        ({tasaHoy.etiqueta_vigencia_bcv})
                      </span>
                    )}
                  </span>
                  <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white/80 border border-gray-200/80 text-[#000814] font-bold">
                    <span className="text-gray-500 font-medium">USDT</span>
                    {formatearBs(tasaHoy.tasa_usdt)}
                  </span>
                  <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#EDF3FA] border border-[#003566]/25 text-[#003566] font-bold">
                    Recargo {formatearPorcentaje(tasaHoy.recargo_porcentaje)}
                  </span>
                </div>
              ) : (
                <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-red-600 text-white text-xs font-bold">
                  <AlertTriangle className="w-4 h-4 shrink-0" />
                  <span>
                    {tasaHoy?.alerta ||
                      "Sin tasa del día — Cobros en Bs bloqueados"}
                  </span>
                </div>
              )}

              <button
                type="button"
                onClick={() => setModalTasasAbierto(true)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-bold text-[#003566] bg-[#EDF3FA]/80 hover:bg-[#EDF3FA] border border-[#003566]/20 transition-colors cursor-pointer"
                title="Ajustar tasas BCV/USDT o porcentaje de recargo del día"
              >
                <SlidersHorizontal className="w-3.5 h-3.5" />
                <span className="hidden sm:inline">Ajustar</span>
              </button>

              <button
                type="button"
                onClick={() => void recargarTasaHoy()}
                className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-xs font-medium text-gray-500 hover:text-[#000814] hover:bg-white/80 transition-colors cursor-pointer"
                title="Actualizar tasas del día"
              >
                <RefreshCw className="w-3.5 h-3.5" />
              </button>
            </div>

            {/* Derecha: Acción Rápida + En vivo + Instalar PWA + Sucursal + Perfil + Campana Alertas al extremo derecho */}
            <div className="flex items-center gap-2 text-xs ml-auto">
              <div className="relative">
                <button
                  type="button"
                  onClick={() => setMenuRapidoAbierto((prev) => !prev)}
                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold shadow-xs transition-colors cursor-pointer"
                  title="Accesos rápidos para registrar movimientos o ver reportes"
                >
                  <Plus className="w-3.5 h-3.5" />
                  <span className="hidden sm:inline">Acción Rápida</span>
                </button>
                {menuRapidoAbierto && (
                  <>
                    <div
                      className="fixed inset-0 z-40"
                      onClick={() => setMenuRapidoAbierto(false)}
                    />
                    <div className="absolute right-0 mt-2 w-64 z-50 bg-white rounded-2xl border border-slate-200 shadow-xl py-2 overflow-hidden">
                      <p className="px-3.5 py-1.5 text-[10px] font-black uppercase tracking-wider text-slate-400">
                        Registrar movimiento
                      </p>
                      {[
                        { href: "/dashboard/ventas/nueva", label: "Nueva Venta (POS)", perm: "ventas_pos", fb: true },
                        { href: "/dashboard/administracion", label: "Nuevo Gasto Operativo", perm: "gastos", fb: esAdmin },
                        { href: "/dashboard/finanzas/tesoreria", label: "Tesorería (Ingreso / Egreso / Cambio)", perm: "tesoreria", fb: esAdmin },
                        { href: "/dashboard/finanzas/pagos", label: "Pagos y Nueva CxC", perm: "clientes", fb: esAdmin },
                        { href: "/dashboard/logistica/traslados", label: "Nuevo Traslado de Inventario", perm: "traslados", fb: true },
                        { href: "/dashboard/cierre-diario", label: "Cierre Diario de Tienda", perm: "cierre_diario", fb: true },
                        { href: "/dashboard/finanzas/conciliacion", label: "Conciliación Bancaria", perm: "conciliacion_bancaria", fb: esAdmin },
                        { href: "/dashboard/logistica/auditoria-inventario", label: "Auditoría Semanal y 80/20", perm: "auditoria_inventario", fb: true },
                      ]
                        .filter((item) => tieneMod(item.perm, item.fb))
                        .map((item) => (
                          <Link
                            key={item.href}
                            href={item.href}
                            onClick={() => setMenuRapidoAbierto(false)}
                            className="flex items-center gap-2 px-3.5 py-2 text-xs font-semibold text-[#000814] hover:bg-[#EDF3FA] hover:text-[#003566] transition-colors"
                          >
                            <Plus className="w-3.5 h-3.5 text-[#003566] shrink-0" />
                            <span className="truncate">{item.label}</span>
                          </Link>
                        ))}
                    </div>
                  </>
                )}
              </div>
              <span
                title="Sincronización automática activa: cualquier traslado o movimiento actualiza el sistema sin reiniciar"
                className={`hidden sm:inline-flex items-center gap-1.5 px-2 py-1 rounded-lg border text-[11px] font-semibold transition-colors ${
                  syncReciente
                    ? "bg-emerald-50 border-emerald-300 text-emerald-800"
                    : "bg-white/80 border-gray-200/80 text-gray-600"
                }`}
              >
                <span
                  className={`w-2 h-2 rounded-full ${
                    syncReciente ? "bg-emerald-500 animate-ping" : "bg-emerald-500"
                  }`}
                />
                {syncReciente ? "Actualizado" : "En vivo"}
              </span>
              <EscanerGlobalTopbar />
              <BotonInstalarPWA compacto />
              {usuario.sucursal && (
                <span className="hidden md:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white/80 border border-gray-200/80 text-[#000814] font-semibold">
                  <Building2 className="w-3.5 h-3.5 text-[#003566]" />
                  {usuario.sucursal.nombre}
                </span>
              )}
              <div className="relative">
                <button
                  type="button"
                  onClick={() => setMenuPerfilAbierto((v) => !v)}
                  className="inline-flex items-center gap-2 px-2.5 py-1 rounded-lg bg-white/80 hover:bg-white border border-gray-200/80 cursor-pointer"
                >
                  <span className="font-bold text-[#000814] max-w-[140px] truncate">
                    {usuario.nombre}
                  </span>
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[#EDF3FA] text-[#003566] font-bold text-[10px] tracking-wide">
                    <Shield className="w-2.5 h-2.5" />
                    {usuario.rol}
                  </span>
                </button>
                {menuPerfilAbierto && (
                  <div className="absolute right-0 mt-1.5 w-52 rounded-xl bg-white border border-slate-200 shadow-xl py-1.5 z-50">
                    <div className="px-3 py-1.5 border-b border-slate-100">
                      <p className="text-xs font-bold text-slate-900 truncate">{usuario.nombre}</p>
                      <p className="text-[11px] text-slate-500 truncate">
                        Usuario: {usuario.usuario || usuario.nombre}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        setMenuPerfilAbierto(false);
                        setModalClaveAbierto(true);
                      }}
                      className="w-full px-3 py-2 text-left text-xs font-semibold text-slate-700 hover:bg-slate-50 flex items-center gap-2 cursor-pointer"
                    >
                      <KeyRound className="w-3.5 h-3.5 text-[#003566]" />
                      Cambiar mi clave
                    </button>
                    {usuario.rol === "DIRECCION" && (
                      <button
                        type="button"
                        onClick={() => {
                          setMenuPerfilAbierto(false);
                          setModalPasskeyAbierto(true);
                        }}
                        className="w-full px-3 py-2 text-left text-xs font-semibold text-slate-700 hover:bg-slate-50 flex items-center gap-2 cursor-pointer"
                      >
                        <Fingerprint className="w-3.5 h-3.5 text-[#003566]" />
                        Mis Dispositivos Passkey
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => {
                        setMenuPerfilAbierto(false);
                        cerrarSesion();
                        router.replace("/login");
                      }}
                      className="w-full px-3 py-2 text-left text-xs font-semibold text-red-600 hover:bg-red-50 flex items-center gap-2 cursor-pointer"
                    >
                      <LogOut className="w-3.5 h-3.5" />
                      Cerrar sesión
                    </button>
                  </div>
                )}
              </div>
              {(esAdmin || esDirector) && <CampanaAlertas />}
            </div>
          </div>
        </header>

        <ModalCambiarClave
          abierto={modalClaveAbierto}
          alCerrar={() => setModalClaveAbierto(false)}
        />
        <ModalDispositivosPasskey
          abierto={modalPasskeyAbierto}
          alCerrar={() => setModalPasskeyAbierto(false)}
        />

        <main className="flex-1 p-4 sm:p-5 lg:p-7 max-w-[1480px] w-full mx-auto min-w-0">
          {avisoPermiso && (
            <div className="mb-4 flex items-center justify-between gap-3 px-4 py-3 rounded-xl bg-amber-50 border border-amber-200 text-xs font-bold text-amber-900">
              <span className="flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
                {avisoPermiso}
              </span>
              <button
                type="button"
                onClick={() => setAvisoPermiso(null)}
                className="text-amber-700 hover:text-amber-950 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          )}
          {rutaAutorizada ? (
            <>
              {!puedeEditarActual && (
                <div className="mb-4 px-4 py-2.5 rounded-xl bg-sky-50 border border-sky-200 text-sky-900 text-xs font-medium flex items-center gap-2">
                  <Eye className="w-4 h-4 text-sky-600 shrink-0" />
                  <span>
                    <strong>Modo Solo Lectura:</strong> tienes permiso para <strong>VER</strong> este panel, pero la edición está deshabilitada por Dirección.
                  </span>
                </div>
              )}
              {children}
            </>
          ) : (
            <div className="max-w-lg mx-auto my-12 bg-white rounded-2xl border border-red-200 p-8 text-center shadow-sm space-y-4">
              <div className="w-14 h-14 mx-auto rounded-2xl bg-red-50 flex items-center justify-center text-red-600">
                <Shield className="w-7 h-7" />
              </div>
              <div className="space-y-1">
                <p className="text-[11px] font-black uppercase tracking-widest text-red-600">
                  Error 403 · Acceso Restringido
                </p>
                <h1 className="text-lg font-black text-[#000814]">
                  No tienes permisos para acceder a este módulo
                </h1>
                <p className="text-xs text-slate-500">
                  Si necesitas acceso a esta sección, solicítalo a Dirección desde el panel de Control de Accesos.
                </p>
              </div>
              <div className="pt-2">
                <Link
                  href={esDirector ? "/dashboard/direccion" : "/dashboard/ventas/nueva"}
                  className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold shadow-sm transition-colors"
                >
                  Volver a mi inicio
                </Link>
              </div>
            </div>
          )}
        </main>
      </div>

      {/* Modal obligatorio de apertura diaria (bloqueante si recargo_confirmado === false) o edición manual */}
      {!esDirector && tasaHoy && (!tasaHoy.recargo_confirmado || modalTasasAbierto) && (
        <ModalAperturaDiaria
          tasaHoy={tasaHoy}
          bloqueante={!tasaHoy.recargo_confirmado}
          alCerrar={
            tasaHoy.recargo_confirmado
              ? () => setModalTasasAbierto(false)
              : undefined
          }
          alConfirmar={(tasaConfirmada) => {
            actualizarTasaHoyLocal(tasaConfirmada);
            setModalTasasAbierto(false);
          }}
        />
      )}
    </div>
  );
}
