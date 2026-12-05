"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Building2,
  CreditCard,
  DollarSign,
  FileText,
  Landmark,
  Loader2,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import ModulePanelLayout from "@/components/ModulePanelLayout";
import { usarSesion } from "@/contexto/SesionContexto";
import { usarAutoRefresco } from "@/lib/autoSync";
import {
  ErrorApi,
  esRolAdministrativo,
  fechaHoyCaracas,
  formatearBs,
  formatearUsd,
  obtenerToken,
  solicitarApi,
} from "@/servicios/api";

interface TasaItem {
  id: number;
  fecha: string;
  tasa_bcv: number;
  tasa_usdt: number;
  brecha_porcentaje: number;
  fecha_valor_bcv?: string | null;
}

interface RetencionItem {
  id: number;
  numero_comprobante: string;
  tipo: string;
  rif_sujeto: string;
  razon_social: string;
  fecha_emision: string;
  periodo_fiscal: string;
  porcentaje_retencion: number;
  monto_retenido_bs: number;
  monto_retenido_usd: number;
  estado: string;
}

interface ResumenCashea {
  totales?: {
    total_financiado_usd?: number;
    total_cargos_usd?: number;
    total_iva_usd?: number;
    total_islr_usd?: number;
    total_neto_usd?: number;
  };
  ordenes?: Array<{
    id: number;
    numero_orden_cashea: string;
    fecha_venta: string;
    monto_financiado_usd: number;
    comision_total_usd: number;
    iva_usd: number;
    islr_usd: number;
    estado: string;
  }>;
}

const URL_BASE_API =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  process.env.NEXT_PUBLIC_URL_API_PYTHON?.replace(/\/+$/, "") ||
  "http://localhost:8000";

export default function PaginaGestionFiscal() {
  const { usuario } = usarSesion();
  const permitido = Boolean(usuario && (esRolAdministrativo(usuario.rol) || usuario.rol === "DIRECTOR"));

  const [tab, setTab] = useState("tasas");
  const hoy = fechaHoyCaracas();
  const [desde, setDesde] = useState(`${hoy.slice(0, 7)}-01`);
  const [hasta, setHasta] = useState(hoy);

  const [tasas, setTasas] = useState<TasaItem[]>([]);
  const [retenciones, setRetenciones] = useState<RetencionItem[]>([]);
  const [sucursales, setSucursales] = useState<Array<{ id: number; nombre: string; direccion?: string }>>([]);
  const [cashea, setCashea] = useState<ResumenCashea | null>(null);
  const [busqueda, setBusqueda] = useState("");
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    if (!permitido) return;
    setCargando(true);
    setError(null);
    try {
      const [rTasas, rRet, rSuc, rCas] = await Promise.all([
        solicitarApi<TasaItem[]>("/api/tasas/historial").catch(() => []),
        solicitarApi<RetencionItem[]>("/api/admin/fiscal/retenciones").catch(() => []),
        solicitarApi<Array<{ id: number; nombre: string; direccion?: string }>>("/api/sucursales").catch(() => []),
        solicitarApi<ResumenCashea>("/api/finanzas/cashea/ordenes").catch(() => null),
      ]);
      setTasas(Array.isArray(rTasas) ? rTasas : []);
      setRetenciones(Array.isArray(rRet) ? rRet : []);
      setSucursales(Array.isArray(rSuc) ? rSuc : []);
      setCashea(rCas);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudieron cargar los datos fiscales.");
    } finally {
      setCargando(false);
    }
  }, [permitido]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar, { deshabilitado: !permitido });

  async function exportarLibrosExcel() {
    try {
      const token = obtenerToken();
      const periodo = desde.slice(0, 7);
      const resp = await fetch(`${URL_BASE_API}/api/admin/fiscal/libros/excel?periodo=${periodo}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!resp.ok) throw new Error();
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `libros_fiscales_${periodo}.xlsx`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      setError("No se pudo exportar los Libros Fiscales en Excel.");
    }
  }

  async function descargarRetencionPdf(id: number, num: string) {
    try {
      const token = obtenerToken();
      const resp = await fetch(`${URL_BASE_API}/api/admin/fiscal/retenciones/${id}/pdf`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!resp.ok) throw new Error();
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `retencion_${num}.pdf`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      setError("No se pudo descargar el comprobante PDF de retención.");
    }
  }

  if (!permitido) {
    return (
      <div className="mx-auto mt-10 max-w-lg rounded-2xl border border-red-200 bg-white p-8 text-center">
        <ShieldAlert className="mx-auto mb-3 h-10 w-10 text-red-500" />
        <h2 className="text-lg font-bold text-slate-900">Acceso restringido (403)</h2>
        <p className="mt-1 text-sm text-slate-600">
          Gestión Fiscal es exclusivo para Dirección y Administración.
        </p>
      </div>
    );
  }

  const tasaActual = tasas[0];
  const totalRetenidoUsd = retenciones.reduce((acc, r) => acc + (r.monto_retenido_usd || 0), 0);
  const retencionesFiltradas = retenciones.filter(
    (r) =>
      !busqueda.trim() ||
      r.razon_social.toLowerCase().includes(busqueda.toLowerCase()) ||
      r.numero_comprobante.toLowerCase().includes(busqueda.toLowerCase()) ||
      r.rif_sujeto.toLowerCase().includes(busqueda.toLowerCase())
  );

  return (
    <ModulePanelLayout
      title="Gestión Fiscal"
      subtitle="Configuración fiscal, tasa oficial BCV y USDT, retenciones IVA/ISLR/IGTF y desglose fiscal Cashea."
      icon={<Landmark className="h-5 w-5" />}
      desde={desde}
      hasta={hasta}
      onDesdeChange={setDesde}
      onHastaChange={setHasta}
      onExportExcel={() => void exportarLibrosExcel()}
      primaryAction={{
        label: "Actualizar Datos",
        onClick: () => void cargar(),
        icon: <RefreshCw className="h-4 w-4" />,
      }}
      kpis={[
        {
          label: "Tasa Oficial BCV",
          value: tasaActual ? `Bs. ${tasaActual.tasa_bcv.toFixed(2)}` : "—",
          sublabel: tasaActual ? `Fecha valor: ${tasaActual.fecha_valor_bcv || tasaActual.fecha}` : "Sin tasa",
          tone: "brand",
        },
        {
          label: "Tasa Mercado USDT",
          value: tasaActual ? `Bs. ${tasaActual.tasa_usdt.toFixed(2)}` : "—",
          sublabel: tasaActual ? `Brecha: ${tasaActual.brecha_porcentaje.toFixed(2)}%` : "—",
        },
        {
          label: "Retenciones Emitidas",
          value: formatearUsd(totalRetenidoUsd),
          sublabel: `${retenciones.length} comprobantes IVA/ISLR`,
          tone: "success",
        },
        {
          label: "Sedes Activas",
          value: String(sucursales.length),
          sublabel: "Alfa Importaciones C.A.",
        },
      ]}
      tabs={[
        { id: "tasas", label: "Tasas BCV / USDT", icon: <DollarSign className="h-3.5 w-3.5" />, badge: tasas.length },
        { id: "retenciones", label: "Retenciones IVA / ISLR / IGTF", icon: <FileText className="h-3.5 w-3.5" />, badge: retenciones.length },
        { id: "cashea", label: "Desglose Fiscal Cashea", icon: <CreditCard className="h-3.5 w-3.5" /> },
        { id: "empresa", label: "Configuración Fiscal y Sedes", icon: <Building2 className="h-3.5 w-3.5" /> },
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
          <Loader2 className="h-5 w-5 animate-spin text-[#003566]" /> Cargando gestión fiscal...
        </div>
      ) : (
        <>
          {tab === "tasas" && (
            <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
              <div className="flex items-center justify-between border-b border-slate-100 bg-slate-50 px-4 py-3 text-xs">
                <span className="font-black uppercase text-[#003566]">Historial Diario de Tasas BCV y USDT</span>
                <Link href="/dashboard/tasas" className="font-bold text-[#003566] hover:underline">
                  Gestionar Tasas →
                </Link>
              </div>
              <table className="w-full text-left text-xs tabular-nums">
                <thead className="bg-slate-50 text-slate-500">
                  <tr>
                    <th className="px-4 py-2.5">Fecha</th>
                    <th className="px-4 py-2.5">Fecha Valor BCV</th>
                    <th className="px-4 py-2.5 text-right">Tasa BCV (Bs.)</th>
                    <th className="px-4 py-2.5 text-right">Tasa USDT (Bs.)</th>
                    <th className="px-4 py-2.5 text-right">Brecha (%)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {tasas.slice(0, 30).map((t) => (
                    <tr key={t.id} className="hover:bg-slate-50">
                      <td className="px-4 py-2.5 font-mono font-bold">{t.fecha}</td>
                      <td className="px-4 py-2.5 text-slate-500">{t.fecha_valor_bcv || t.fecha}</td>
                      <td className="px-4 py-2.5 text-right font-bold text-[#003566]">Bs. {t.tasa_bcv.toFixed(2)}</td>
                      <td className="px-4 py-2.5 text-right font-bold">Bs. {t.tasa_usdt.toFixed(2)}</td>
                      <td className="px-4 py-2.5 text-right">
                        <span className="rounded-full bg-[#EDF3FA] px-2 py-0.5 text-[10px] font-bold text-[#003566]">
                          {t.brecha_porcentaje.toFixed(2)}%
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {tab === "retenciones" && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <input
                  type="text"
                  value={busqueda}
                  onChange={(e) => setBusqueda(e.target.value)}
                  placeholder="Buscar por comprobante, proveedor o RIF..."
                  className="w-full max-w-sm rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs"
                />
                <Link
                  href="/dashboard/administracion?tab=fiscal"
                  className="rounded-xl bg-[#003566] px-3.5 py-2 text-xs font-bold text-white hover:bg-[#001D3D]"
                >
                  Emitir / Gestionar Retenciones →
                </Link>
              </div>
              <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
                <table className="w-full text-left text-xs tabular-nums">
                  <thead className="bg-slate-50 text-slate-500">
                    <tr>
                      <th className="px-4 py-2.5">Comprobante</th>
                      <th className="px-4 py-2.5">Tipo</th>
                      <th className="px-4 py-2.5">Sujeto / RIF</th>
                      <th className="px-4 py-2.5">Período</th>
                      <th className="px-4 py-2.5 text-right">Retenido Bs.</th>
                      <th className="px-4 py-2.5 text-right">Retenido USD</th>
                      <th className="px-4 py-2.5 text-right">PDF</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {retencionesFiltradas.length === 0 ? (
                      <tr>
                        <td colSpan={7} className="px-4 py-8 text-center text-slate-400">
                          Sin retenciones fiscales registradas.
                        </td>
                      </tr>
                    ) : (
                      retencionesFiltradas.map((r) => (
                        <tr key={r.id} className="hover:bg-slate-50">
                          <td className="px-4 py-2.5 font-mono font-bold text-[#003566]">{r.numero_comprobante}</td>
                          <td className="px-4 py-2.5">
                            <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">
                              {r.tipo} ({r.porcentaje_retencion}%)
                            </span>
                          </td>
                          <td className="px-4 py-2.5">
                            <div className="font-bold text-slate-800">{r.razon_social}</div>
                            <div className="text-[10px] text-slate-500">{r.rif_sujeto}</div>
                          </td>
                          <td className="px-4 py-2.5">{r.periodo_fiscal}</td>
                          <td className="px-4 py-2.5 text-right">{formatearBs(r.monto_retenido_bs)}</td>
                          <td className="px-4 py-2.5 text-right font-bold">{formatearUsd(r.monto_retenido_usd)}</td>
                          <td className="px-4 py-2.5 text-right">
                            <button
                              type="button"
                              onClick={() => void descargarRetencionPdf(r.id, r.numero_comprobante)}
                              className="rounded-lg bg-[#EDF3FA] px-2.5 py-1 text-[11px] font-bold text-[#003566] hover:bg-[#003566] hover:text-white cursor-pointer"
                            >
                              PDF
                            </button>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {tab === "cashea" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-black text-[#001D3D]">Desglose Fiscal de Liquidaciones Cashea</h3>
                  <p className="text-xs text-slate-500">
                    IVA (16%), retención ISLR (2%) y comisiones aplicadas en liquidaciones de CxC Cashea.
                  </p>
                </div>
                <Link
                  href="/dashboard/finanzas/cashea"
                  className="rounded-xl bg-[#003566] px-4 py-2 text-xs font-bold text-white hover:bg-[#001D3D]"
                >
                  Ir a Conciliación Cashea →
                </Link>
              </div>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 text-xs tabular-nums">
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <p className="text-slate-500 font-bold">Financiado Cashea</p>
                  <p className="mt-1 text-lg font-black text-[#001D3D]">
                    {formatearUsd(cashea?.totales?.total_financiado_usd || 0)}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <p className="text-slate-500 font-bold">IVA Cashea (16%)</p>
                  <p className="mt-1 text-lg font-black text-amber-700">
                    {formatearUsd(cashea?.totales?.total_iva_usd || 0)}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <p className="text-slate-500 font-bold">ISLR Cashea (2%)</p>
                  <p className="mt-1 text-lg font-black text-amber-700">
                    {formatearUsd(cashea?.totales?.total_islr_usd || 0)}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-emerald-50 p-3">
                  <p className="text-emerald-800 font-bold">Neto Liquidado</p>
                  <p className="mt-1 text-lg font-black text-emerald-700">
                    {formatearUsd(cashea?.totales?.total_neto_usd || 0)}
                  </p>
                </div>
              </div>
            </div>
          )}

          {tab === "empresa" && (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-2 text-xs">
                <h3 className="text-sm font-black text-[#003566]">Datos Fiscales de la Empresa</h3>
                <p><span className="text-slate-500">Razón Social:</span> <strong>Alfa Importaciones C.A.</strong></p>
                <p><span className="text-slate-500">Zona Horaria:</span> <strong>America/Caracas (VET)</strong></p>
                <p><span className="text-slate-500">Alícuota IVA General:</span> <strong>16.00%</strong></p>
                <p><span className="text-slate-500">IGTF Divisas:</span> <strong>3.00%</strong></p>
              </div>
              <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-2 text-xs">
                <h3 className="text-sm font-black text-[#003566]">Sedes y Almacenes Activos ({sucursales.length})</h3>
                <div className="space-y-1.5">
                  {sucursales.map((s) => (
                    <div key={s.id} className="rounded-lg border border-slate-100 bg-slate-50 px-3 py-2">
                      <p className="font-bold text-[#001D3D]">{s.nombre}</p>
                      <p className="text-[11px] text-slate-500">{s.direccion || "Sede operativa activa"}</p>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}
        </>
      )}
    </ModulePanelLayout>
  );
}
