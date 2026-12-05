"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  Check,
  ClipboardList,
  Copy,
  FileSpreadsheet,
  FileText,
  Loader2,
  MessageCircle,
} from "lucide-react";
import {
  ErrorApi,
  fechaHoyCaracas,
  formatearUsd,
  obtenerToken,
  solicitarApi,
} from "@/servicios/api";

import { usarAutoRefresco } from "@/lib/autoSync";
interface CierreComercialResp {
  fecha: string;
  sucursal: string;
  totales: {
    cantidad_ventas: number;
    unidades_vendidas: number;
    monto_total_usd: number;
    desglose_origen: Record<string, { cantidad: number; monto_usd: number }>;
    desglose_metodo_pago: Array<{ metodo: string; monto_usd: number }>;
  };
  por_asesor: Array<{
    asesor_id: number;
    nombre: string;
    sucursal: string;
    cantidad_ventas: number;
    unidades_vendidas: number;
    monto_total_usd: number;
    ventas_lead: number;
    ventas_pasillo: number;
    ventas_otros: number;
    meta_diaria_usd: number;
  }>;
  detalle: Array<{
    venta_id: number;
    numero_venta: string;
    asesor: string;
    cliente: string;
    sucursal: string;
    producto: string;
    serial: string;
    cantidad: number;
    origen_venta: string;
    metodo_pago: string;
    monto_usd: number;
  }>;
  texto_whatsapp: string;
  sucursales: Array<{ id: number; nombre: string }>;
}

const URL_BASE_API =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  process.env.NEXT_PUBLIC_URL_API_PYTHON?.replace(/\/+$/, "") ||
  "http://localhost:8000";

export default function PaginaCierreDiarioComercial() {
  const [fecha, setFecha] = useState(fechaHoyCaracas());
  const [sucursalId, setSucursalId] = useState("");
  const [data, setData] = useState<CierreComercialResp | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [copiado, setCopiado] = useState(false);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const params = new URLSearchParams({ fecha });
      if (sucursalId) params.set("sucursal_id", sucursalId);
      const resp = await solicitarApi<CierreComercialResp>(
        `/api/ventas/lider/cierre-diario?${params.toString()}`
      );
      setData(resp);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo cargar el cierre diario comercial.");
    } finally {
      setCargando(false);
    }
  }, [fecha, sucursalId]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar);

  async function descargarArchivo(tipo: "pdf" | "excel") {
    try {
      const token = obtenerToken();
      const params = new URLSearchParams({ fecha });
      if (sucursalId) params.set("sucursal_id", sucursalId);
      const resp = await fetch(`${URL_BASE_API}/api/ventas/lider/cierre-diario/${tipo}?${params.toString()}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!resp.ok) throw new Error();
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `cierre_comercial_${fecha}.${tipo === "pdf" ? "pdf" : "xlsx"}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      setError(`No se pudo descargar el reporte en formato ${tipo.toUpperCase()}.`);
    }
  }

  function copiarWhatsApp() {
    if (!data?.texto_whatsapp) return;
    void navigator.clipboard.writeText(data.texto_whatsapp);
    setCopiado(true);
    setTimeout(() => setCopiado(false), 2000);
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <Link
            href="/dashboard/lider"
            className="mb-1 inline-flex items-center gap-1 text-xs font-bold text-[#003566] hover:underline"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> Volver al Panel del Líder
          </Link>
          <h1 className="flex items-center gap-2 text-2xl font-black text-[#001D3D]">
            <ClipboardList className="h-6 w-6 text-[#003566]" />
            Cierre Diario Comercial
          </h1>
          <p className="text-xs text-slate-500">
            Reporte consolidado de ventas de todos los asesores listo para Gerencia (WhatsApp, PDF y Excel).
          </p>
        </div>

        {/* 3 botones de entrega */}
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={copiarWhatsApp}
            className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-300 bg-emerald-50 px-3.5 py-2 text-xs font-bold text-emerald-800 hover:bg-emerald-100 cursor-pointer"
          >
            {copiado ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
            {copiado ? "Copiado" : "Copiar WhatsApp"}
          </button>
          {data?.texto_whatsapp && (
            <a
              href={`https://wa.me/?text=${encodeURIComponent(data.texto_whatsapp)}`}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-emerald-700"
            >
              <MessageCircle className="h-4 w-4" /> Enviar WhatsApp
            </a>
          )}
          <button
            type="button"
            onClick={() => void descargarArchivo("pdf")}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#003566] px-3.5 py-2 text-xs font-bold text-white hover:bg-[#001D3D] cursor-pointer"
          >
            <FileText className="h-4 w-4" /> Descargar PDF
          </button>
          <button
            type="button"
            onClick={() => void descargarArchivo("excel")}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-bold text-slate-700 hover:bg-slate-50 cursor-pointer"
          >
            <FileSpreadsheet className="h-4 w-4 text-emerald-700" /> Descargar Excel
          </button>
        </div>
      </div>

      {/* Filtros */}
      <div className="flex flex-wrap items-end gap-3 rounded-2xl border border-slate-200 bg-white p-4 text-xs">
        <div>
          <label className="mb-1 block font-bold text-slate-600">Fecha (America/Caracas)</label>
          <input
            type="date"
            value={fecha}
            onChange={(e) => setFecha(e.target.value)}
            className="rounded-lg border border-slate-300 px-2.5 py-1.5"
          />
        </div>
        <div>
          <label className="mb-1 block font-bold text-slate-600">Sede</label>
          <select
            value={sucursalId}
            onChange={(e) => setSucursalId(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
          >
            <option value="">Todas las sedes</option>
            {(data?.sucursales || []).map((s) => (
              <option key={s.id} value={String(s.id)}>
                {s.nombre}
              </option>
            ))}
          </select>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-semibold text-red-700">
          {error}
        </div>
      )}

      {cargando ? (
        <div className="flex items-center justify-center gap-2 py-16 text-sm text-slate-500">
          <Loader2 className="h-5 w-5 animate-spin text-[#003566]" /> Generando cierre diario...
        </div>
      ) : data ? (
        <div className="space-y-5">
          {/* KPIs */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-2xl border border-slate-200 bg-[#EDF3FA]/60 p-4">
              <p className="text-[11px] font-bold uppercase text-slate-500">Total Facturado</p>
              <p className="mt-1 text-2xl font-black text-[#001D3D]">
                {formatearUsd(data.totales.monto_total_usd)}
              </p>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-4">
              <p className="text-[11px] font-bold uppercase text-slate-500">Unidades Vendidas</p>
              <p className="mt-1 text-2xl font-black text-[#003566]">{data.totales.unidades_vendidas}</p>
              <p className="text-[11px] text-slate-500">{data.totales.cantidad_ventas} notas</p>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-4">
              <p className="text-[11px] font-bold uppercase text-slate-500">Por Origen</p>
              <div className="mt-1 space-y-0.5 text-xs">
                {Object.entries(data.totales.desglose_origen).length === 0 ? (
                  <span className="text-slate-400">Sin ventas</span>
                ) : (
                  Object.entries(data.totales.desglose_origen).map(([k, v]) => (
                    <div key={k} className="flex justify-between">
                      <span className="font-semibold text-slate-600">{k}:</span>
                      <span className="font-bold">{v.cantidad} ({formatearUsd(v.monto_usd)})</span>
                    </div>
                  ))
                )}
              </div>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-4">
              <p className="text-[11px] font-bold uppercase text-slate-500">Métodos de Pago</p>
              <div className="mt-1 space-y-0.5 text-xs">
                {data.totales.desglose_metodo_pago.length === 0 ? (
                  <span className="text-slate-400">Sin pagos</span>
                ) : (
                  data.totales.desglose_metodo_pago.slice(0, 4).map((m) => (
                    <div key={m.metodo} className="flex justify-between">
                      <span className="truncate text-slate-600">{m.metodo}:</span>
                      <span className="font-bold">{formatearUsd(m.monto_usd)}</span>
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>

          {/* Resumen por Asesor */}
          <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
            <div className="border-b border-slate-100 bg-slate-50 px-4 py-3 text-xs font-black uppercase text-[#003566]">
              Resumen por Asesor ({data.por_asesor.length})
            </div>
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-slate-500">
                <tr>
                  <th className="px-4 py-2.5">Asesor</th>
                  <th className="px-4 py-2.5">Sede</th>
                  <th className="px-4 py-2.5 text-center">Notas</th>
                  <th className="px-4 py-2.5 text-center">Unidades</th>
                  <th className="px-4 py-2.5 text-center">Lead / Pasillo</th>
                  <th className="px-4 py-2.5 text-right">Meta Día</th>
                  <th className="px-4 py-2.5 text-right">Total USD</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.por_asesor.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="px-4 py-6 text-center text-slate-400">
                      Sin ventas registradas para esta fecha.
                    </td>
                  </tr>
                ) : (
                  data.por_asesor.map((a) => (
                    <tr key={a.asesor_id} className="hover:bg-slate-50">
                      <td className="px-4 py-2.5 font-bold text-[#001D3D]">{a.nombre}</td>
                      <td className="px-4 py-2.5 text-slate-600">{a.sucursal}</td>
                      <td className="px-4 py-2.5 text-center">{a.cantidad_ventas}</td>
                      <td className="px-4 py-2.5 text-center font-bold">{a.unidades_vendidas}</td>
                      <td className="px-4 py-2.5 text-center">
                        {a.ventas_lead} / {a.ventas_pasillo}
                      </td>
                      <td className="px-4 py-2.5 text-right text-slate-500">
                        {a.meta_diaria_usd > 0 ? formatearUsd(a.meta_diaria_usd) : "—"}
                      </td>
                      <td className="px-4 py-2.5 text-right font-black text-[#003566]">
                        {formatearUsd(a.monto_total_usd)}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          {/* Detalle línea por línea */}
          <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
            <div className="border-b border-slate-100 bg-slate-50 px-4 py-3 text-xs font-black uppercase text-[#003566]">
              Detalle Línea por Línea ({data.detalle.length})
            </div>
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-slate-500">
                <tr>
                  <th className="px-3 py-2">Nota</th>
                  <th className="px-3 py-2">Asesor</th>
                  <th className="px-3 py-2">Cliente</th>
                  <th className="px-3 py-2">Equipo / Producto</th>
                  <th className="px-3 py-2">Origen</th>
                  <th className="px-3 py-2">Pago</th>
                  <th className="px-3 py-2 text-right">Monto</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.detalle.map((d, idx) => (
                  <tr key={`${d.venta_id}-${idx}`} className="hover:bg-slate-50">
                    <td className="px-3 py-2 font-mono font-bold text-[#003566]">{d.numero_venta}</td>
                    <td className="px-3 py-2 font-semibold">{d.asesor}</td>
                    <td className="px-3 py-2 text-slate-600">{d.cliente}</td>
                    <td className="px-3 py-2">
                      <div className="font-semibold text-slate-800">{d.producto}</div>
                      {d.serial && <div className="text-[10px] font-mono text-slate-400">{d.serial}</div>}
                    </td>
                    <td className="px-3 py-2">
                      <span className="rounded-full bg-[#EDF3FA] px-2 py-0.5 text-[10px] font-bold text-[#003566]">
                        {d.origen_venta}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-slate-600">{d.metodo_pago}</td>
                    <td className="px-3 py-2 text-right font-bold">{formatearUsd(d.monto_usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </div>
  );
}
