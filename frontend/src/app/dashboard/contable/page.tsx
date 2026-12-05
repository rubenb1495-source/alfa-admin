"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  BarChart3,
  BookOpen,
  Building2,
  CheckCircle2,
  Loader2,
  RefreshCw,
  Scale,
  ShieldAlert,
} from "lucide-react";
import ModulePanelLayout from "@/components/ModulePanelLayout";
import { usarSesion } from "@/contexto/SesionContexto";
import { usarAutoRefresco } from "@/lib/autoSync";
import {
  ErrorApi,
  esRolAdministrativo,
  fechaHoyCaracas,
  formatearUsd,
  obtenerToken,
  solicitarApi,
} from "@/servicios/api";

interface BalanceResp {
  ecuacion_cuadrada: boolean;
  diferencia_usd?: number;
  total_activos_usd: number;
  total_pasivos_usd: number;
  total_patrimonio_usd: number;
  activos?: Array<{ codigo: string; nombre: string; saldo_usd: number }>;
  pasivos?: Array<{ codigo: string; nombre: string; saldo_usd: number }>;
  patrimonio?: Array<{ codigo: string; nombre: string; saldo_usd: number }>;
}

interface PnlResp {
  ingresos_usd?: number;
  costo_ventas_usd?: number;
  utilidad_bruta_usd?: number;
  gastos_operativos_usd?: number;
  utilidad_neta_usd: number;
}

interface AsientoItem {
  id: number;
  numero: string;
  fecha: string;
  descripcion: string;
  origen_tipo: string;
  total_debe_usd: number;
  total_haber_usd: number;
}

interface ActivosResumen {
  totales?: {
    cantidad_registros: number;
    cantidad_unidades: number;
    valor_total_usd: number;
  };
}

const URL_BASE_API =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  process.env.NEXT_PUBLIC_URL_API_PYTHON?.replace(/\/+$/, "") ||
  "http://localhost:8000";

export default function PaginaGestionContable() {
  const { usuario } = usarSesion();
  const permitido = Boolean(usuario && (esRolAdministrativo(usuario.rol) || usuario.rol === "DIRECTOR"));

  const [tab, setTab] = useState("balance");

  useEffect(() => {
    if (typeof window === "undefined") return;
    const t = new URLSearchParams(window.location.search).get("tab");
    if (t && ["balance", "pnl", "diario", "activos"].includes(t)) {
      setTab(t);
    }
  }, []);
  const hoy = fechaHoyCaracas();
  const [desde, setDesde] = useState(`${hoy.slice(0, 7)}-01`);
  const [hasta, setHasta] = useState(hoy);

  const [balance, setBalance] = useState<BalanceResp | null>(null);
  const [pnl, setPnl] = useState<PnlResp | null>(null);
  const [asientos, setAsientos] = useState<AsientoItem[]>([]);
  const [activos, setActivos] = useState<ActivosResumen | null>(null);
  const [busqueda, setBusqueda] = useState("");
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    if (!permitido) return;
    setCargando(true);
    setError(null);
    try {
      const [rBg, rPnl, rAs, rAf] = await Promise.all([
        solicitarApi<BalanceResp>("/api/contabilidad/balance-general").catch(() => null),
        solicitarApi<PnlResp>(`/api/contabilidad/estado-resultados?desde=${desde}&hasta=${hasta}`).catch(() => null),
        solicitarApi<AsientoItem[]>("/api/contabilidad/asientos").catch(() => []),
        solicitarApi<ActivosResumen>("/api/activos-fijos").catch(() => null),
      ]);
      setBalance(rBg);
      setPnl(rPnl);
      setAsientos(Array.isArray(rAs) ? rAs : []);
      setActivos(rAf);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo cargar la gestión contable.");
    } finally {
      setCargando(false);
    }
  }, [permitido, desde, hasta]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar, { deshabilitado: !permitido });

  async function exportarPnl(tipo: "pdf" | "excel") {
    try {
      const token = obtenerToken();
      const resp = await fetch(`${URL_BASE_API}/api/admin/estado-resultados/${tipo}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!resp.ok) throw new Error();
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `estado_resultados_${desde}_${hasta}.${tipo === "pdf" ? "pdf" : "xlsx"}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      setError(`No se pudo exportar el Estado de Resultados en ${tipo.toUpperCase()}.`);
    }
  }

  if (!permitido) {
    return (
      <div className="mx-auto mt-10 max-w-lg rounded-2xl border border-red-200 bg-white p-8 text-center">
        <ShieldAlert className="mx-auto mb-3 h-10 w-10 text-red-500" />
        <h2 className="text-lg font-bold text-slate-900">Acceso restringido (403)</h2>
        <p className="mt-1 text-sm text-slate-600">
          Gestión Contable es exclusivo para Dirección y Administración.
        </p>
      </div>
    );
  }

  const asientosFiltrados = asientos.filter(
    (a) =>
      !busqueda.trim() ||
      a.descripcion.toLowerCase().includes(busqueda.toLowerCase()) ||
      a.numero.toLowerCase().includes(busqueda.toLowerCase())
  );

  return (
    <ModulePanelLayout
      title="Gestión Contable"
      subtitle="Plan de Cuentas, Libro Diario en partida doble, Balance General cuadrado, Estado de Resultados (P&L) y Activos Fijos."
      icon={<Scale className="h-5 w-5" />}
      desde={desde}
      hasta={hasta}
      onDesdeChange={setDesde}
      onHastaChange={setHasta}
      onExportPdf={() => void exportarPnl("pdf")}
      onExportExcel={() => void exportarPnl("excel")}
      primaryAction={{
        label: "Recalcular Balance",
        onClick: () => void cargar(),
        icon: <RefreshCw className="h-4 w-4" />,
      }}
      kpis={[
        {
          label: "Total Activos",
          value: formatearUsd(balance?.total_activos_usd || 0),
          sublabel: balance?.ecuacion_cuadrada ? "Balance Cuadrado · Varianza $0.00" : "Revisar varianza",
          tone: balance?.ecuacion_cuadrada ? "success" : "warning",
        },
        {
          label: "Pasivos + Patrimonio",
          value: formatearUsd((balance?.total_pasivos_usd || 0) + (balance?.total_patrimonio_usd || 0)),
          sublabel: `Pasivos: ${formatearUsd(balance?.total_pasivos_usd || 0)}`,
          tone: "brand",
        },
        {
          label: "Utilidad Neta (P&L)",
          value: formatearUsd(pnl?.utilidad_neta_usd || 0),
          sublabel: `Período ${desde} al ${hasta}`,
          tone: (pnl?.utilidad_neta_usd || 0) >= 0 ? "success" : "danger",
        },
        {
          label: "Activos Fijos (1.2.01)",
          value: formatearUsd(activos?.totales?.valor_total_usd || 0),
          sublabel: `${activos?.totales?.cantidad_unidades || 0} unidades registradas`,
        },
      ]}
      tabs={[
        { id: "balance", label: "Balance General", icon: <Scale className="h-3.5 w-3.5" /> },
        { id: "pnl", label: "Estado de Resultados (P&L)", icon: <BarChart3 className="h-3.5 w-3.5" /> },
        { id: "diario", label: "Libro Diario y Asientos", icon: <BookOpen className="h-3.5 w-3.5" />, badge: asientos.length },
        { id: "activos", label: "Activos Fijos y Apertura", icon: <Building2 className="h-3.5 w-3.5" /> },
      ]}
      activeTab={tab}
      onTabChange={setTab}
    >
      {error && (
        <div className="mb-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-semibold text-red-700">
          {error}
        </div>
      )}

      {cargando ? (
        <div className="flex items-center justify-center gap-2 py-16 text-sm text-slate-500">
          <Loader2 className="h-5 w-5 animate-spin text-[#003566]" /> Cargando contabilidad...
        </div>
      ) : (
        <>
          {tab === "balance" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-xs font-bold">
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  <span className={balance?.ecuacion_cuadrada ? "text-emerald-700" : "text-amber-700"}>
                    {balance?.ecuacion_cuadrada
                      ? "Ecuación Patrimonial Cuadrada (Activos = Pasivos + Patrimonio · Varianza $0.00)"
                      : "Balance con diferencia por conciliar"}
                  </span>
                </div>
                <Link
                  href="/dashboard/contabilidad"
                  className="rounded-xl bg-[#003566] px-3.5 py-2 text-xs font-bold text-white hover:bg-[#001D3D]"
                >
                  Abrir Contabilidad Completa →
                </Link>
              </div>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-3 text-xs tabular-nums">
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                  <p className="font-bold uppercase text-slate-500">Activos</p>
                  <p className="mt-1 text-xl font-black text-[#001D3D]">
                    {formatearUsd(balance?.total_activos_usd || 0)}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                  <p className="font-bold uppercase text-slate-500">Pasivos</p>
                  <p className="mt-1 text-xl font-black text-amber-700">
                    {formatearUsd(balance?.total_pasivos_usd || 0)}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                  <p className="font-bold uppercase text-slate-500">Patrimonio</p>
                  <p className="mt-1 text-xl font-black text-[#003566]">
                    {formatearUsd(balance?.total_patrimonio_usd || 0)}
                  </p>
                </div>
              </div>
            </div>
          )}

          {tab === "pnl" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4 text-xs tabular-nums">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-black text-[#001D3D]">Estado de Resultados ({desde} al {hasta})</h3>
                <Link href="/dashboard/administracion" className="font-bold text-[#003566] hover:underline">
                  Ver P&L Detallado →
                </Link>
              </div>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className="rounded-xl border border-slate-200 p-3">
                  <p className="text-slate-500 font-bold">Ingresos</p>
                  <p className="mt-1 text-lg font-black text-emerald-700">{formatearUsd(pnl?.ingresos_usd || 0)}</p>
                </div>
                <div className="rounded-xl border border-slate-200 p-3">
                  <p className="text-slate-500 font-bold">Costo de Ventas</p>
                  <p className="mt-1 text-lg font-black text-slate-700">{formatearUsd(pnl?.costo_ventas_usd || 0)}</p>
                </div>
                <div className="rounded-xl border border-slate-200 p-3">
                  <p className="text-slate-500 font-bold">Gastos Operativos</p>
                  <p className="mt-1 text-lg font-black text-amber-700">{formatearUsd(pnl?.gastos_operativos_usd || 0)}</p>
                </div>
                <div className="rounded-xl border border-[#003566]/20 bg-[#EDF3FA]/60 p-3">
                  <p className="text-[#003566] font-bold">Utilidad Neta</p>
                  <p className="mt-1 text-lg font-black text-[#001D3D]">{formatearUsd(pnl?.utilidad_neta_usd || 0)}</p>
                </div>
              </div>
            </div>
          )}

          {tab === "diario" && (
            <div className="space-y-3">
              <input
                type="text"
                value={busqueda}
                onChange={(e) => setBusqueda(e.target.value)}
                placeholder="Buscar asiento por número o descripción..."
                className="w-full max-w-sm rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs"
              />
              <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
                <table className="w-full text-left text-xs tabular-nums">
                  <thead className="bg-slate-50 text-slate-500">
                    <tr>
                      <th className="px-4 py-2.5">Asiento</th>
                      <th className="px-4 py-2.5">Fecha</th>
                      <th className="px-4 py-2.5">Descripción</th>
                      <th className="px-4 py-2.5 text-right">Debe USD</th>
                      <th className="px-4 py-2.5 text-right">Haber USD</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {asientosFiltrados.slice(0, 50).map((a) => (
                      <tr key={a.id} className="hover:bg-slate-50">
                        <td className="px-4 py-2.5 font-mono font-bold text-[#003566]">{a.numero}</td>
                        <td className="px-4 py-2.5 font-mono">{a.fecha}</td>
                        <td className="px-4 py-2.5 font-medium text-slate-800">{a.descripcion}</td>
                        <td className="px-4 py-2.5 text-right font-bold">{formatearUsd(a.total_debe_usd)}</td>
                        <td className="px-4 py-2.5 text-right font-bold">{formatearUsd(a.total_haber_usd)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {tab === "activos" && (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-3">
                <h3 className="text-sm font-black text-[#001D3D]">Inventario de Activos Fijos por Sede</h3>
                <p className="text-xs text-slate-500">
                  Control de mobiliario, equipos, herramientas y vehículos con contabilidad automática en cuenta 1.2.01, carga masiva Excel y Actas PDF.
                </p>
                <Link
                  href="/dashboard/finanzas/activos-fijos"
                  className="inline-flex rounded-xl bg-[#003566] px-4 py-2 text-xs font-bold text-white hover:bg-[#001D3D]"
                >
                  Gestionar Activos Fijos →
                </Link>
              </div>
              <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-3">
                <h3 className="text-sm font-black text-[#001D3D]">Apertura / Saldos Iniciales</h3>
                <p className="text-xs text-slate-500">
                  Asistente de saldos de apertura de inventario, cajas, bancos, CxC, CxP y capital inicial.
                </p>
                <Link
                  href="/dashboard/finanzas/apertura"
                  className="inline-flex rounded-xl border border-[#003566] px-4 py-2 text-xs font-bold text-[#003566] hover:bg-[#EDF3FA]"
                >
                  Ir a Saldos de Apertura →
                </Link>
              </div>
            </div>
          )}
        </>
      )}
    </ModulePanelLayout>
  );
}
