"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  Calendar,
  CheckCircle2,
  ClipboardCheck,
  Copy,
  Eye,
  FileSpreadsheet,
  PackageCheck,
  Printer,
  RefreshCw,
  Wrench,
} from "lucide-react";
import {
  abrirPdfEnPestanaApi,
  descargarPdfApi,
  extraerMensajeError,
  fechaHoyCaracas,
  solicitarApi,
} from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";

interface EquipoRecibidoDia {
  id: number;
  serial: string;
  marca: string;
  modelo: string;
  especificaciones: string;
  estado: string;
  sucursal: string;
  compra: string;
  recibido_por: string;
  verificado: boolean;
  precio_promo_usd: number;
}

interface EquipoEnRevisionDia {
  equipo_id: number;
  serial: string;
  marca: string;
  modelo: string;
  especificaciones: string;
  estado_anterior: string;
  estado_actual: string;
  usuario: string;
  origen: string;
  sucursal: string;
  hora: string;
  nota: string;
}

interface EquipoPreparadoDia {
  preparacion_id: number;
  equipo_id: number;
  serial: string;
  marca: string;
  modelo: string;
  especificaciones: string;
  tecnico: string;
  tipo: string;
  resultado: string;
  estado_actual: string;
  sucursal: string;
  nota: string;
  hora: string;
  origen?: string;
}

interface ReporteDiarioEquiposRespuesta {
  fecha: string;
  sucursal_id: number | null;
  sucursal_nombre: string;
  total_recibidos: number;
  total_en_revision?: number;
  total_preparados: number;
  recibidos_por_estado?: Record<string, number>;
  recibidos_por_compra?: { compra: string; cantidad: number }[];
  preparados_por_resultado: {
    LISTO: number;
    HOSPITAL: number;
    CEMENTERIO: number;
  };
  por_tecnico: {
    tecnico: string;
    total: number;
    listos: number;
    hospital: number;
    cementerio: number;
  }[];
  recibidos_por_modelo: { modelo: string; cantidad: number }[];
  preparados_por_modelo: { modelo: string; cantidad: number }[];
  recibidos: EquipoRecibidoDia[];
  en_revision?: EquipoEnRevisionDia[];
  preparados: EquipoPreparadoDia[];
  texto_whatsapp: string;
}

interface Props {
  sucursales?: Sucursal[];
}

export default function PanelReporteDiarioEquipos({ sucursales = [] }: Props) {
  const [fecha, setFecha] = useState<string>(() => fechaHoyCaracas());
  const [sucursalId, setSucursalId] = useState<string>("");
  const [reporte, setReporte] = useState<ReporteDiarioEquiposRespuesta | null>(
    null
  );
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [copiado, setCopiado] = useState(false);

  const construirQs = useCallback(() => {
    const params = new URLSearchParams();
    if (fecha) params.set("fecha", fecha);
    if (sucursalId) params.set("sucursal_id", sucursalId);
    const s = params.toString();
    return s ? `?${s}` : "";
  }, [fecha, sucursalId]);

  const cargarReporte = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const data = await solicitarApi<ReporteDiarioEquiposRespuesta>(
        `/api/inventario/equipos/reporte-diario${construirQs()}`
      );
      setReporte(data);
    } catch (err) {
      setError(
        extraerMensajeError(
          err,
          "No se pudo cargar el reporte diario de equipos."
        )
      );
    } finally {
      setCargando(false);
    }
  }, [construirQs]);

  useEffect(() => {
    void cargarReporte();
  }, [cargarReporte]);

  const copiarWhatsapp = async () => {
    if (!reporte?.texto_whatsapp) return;
    try {
      await navigator.clipboard.writeText(reporte.texto_whatsapp);
      setCopiado(true);
      setTimeout(() => setCopiado(false), 2500);
    } catch {
      setError("No se pudo copiar al portapapeles.");
    }
  };

  const listaEnRevision = reporte?.en_revision ?? [];

  return (
    <div className="space-y-4">
      {/* Barra superior de filtros y exportaciones */}
      <div className="bg-white rounded-2xl border border-[#003566]/30 p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <div className="p-2 rounded-xl bg-[#EDF3FA] text-[#003566]">
              <ClipboardCheck className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-sm font-black text-[#001D3D]">
                Reporte Diario · Recibidos, En Revisión y Listos
              </h2>
              <p className="text-xs text-slate-500">
                Incluye recepciones del día, equipos colocados en EN_REVISION y todos los equipos pasados a LISTO / HOSPITAL (tanto desde Taller como directamente desde Inventario o Ficha).
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() =>
                void abrirPdfEnPestanaApi(
                  `/api/inventario/equipos/reporte-diario/pdf${construirQs()}`
                )
              }
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold cursor-pointer"
            >
              <Printer className="w-3.5 h-3.5" />
              Descargar PDF
            </button>
            <button
              type="button"
              onClick={() =>
                void descargarPdfApi(
                  `/api/inventario/equipos/reporte-diario/excel${construirQs()}`,
                  `reporte_equipos_${fecha || "hoy"}.xlsx`
                )
              }
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-[#001D3D] hover:bg-neutral-800 text-white text-xs font-bold cursor-pointer"
            >
              <FileSpreadsheet className="w-3.5 h-3.5" />
              Exportar Excel
            </button>
            <button
              type="button"
              onClick={() => void copiarWhatsapp()}
              disabled={!reporte}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-emerald-300 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 text-xs font-bold cursor-pointer disabled:opacity-50"
            >
              {copiado ? (
                <CheckCircle2 className="w-3.5 h-3.5" />
              ) : (
                <Copy className="w-3.5 h-3.5" />
              )}
              {copiado ? "¡Copiado!" : "Copiar WhatsApp"}
            </button>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5 pt-1">
          <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-xl border border-slate-300 bg-white">
            <Calendar className="w-4 h-4 text-[#003566]" />
            <input
              type="date"
              value={fecha}
              onChange={(e) => setFecha(e.target.value)}
              className="text-xs font-bold text-[#001D3D] outline-none bg-transparent"
            />
          </div>

          {sucursales.length > 0 && (
            <select
              value={sucursalId}
              onChange={(e) => setSucursalId(e.target.value)}
              className="px-3 py-2 rounded-xl border border-slate-300 bg-white text-xs font-semibold text-[#001D3D]"
            >
              <option value="">Todas las sucursales</option>
              {sucursales.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.nombre}
                </option>
              ))}
            </select>
          )}

          <button
            type="button"
            onClick={() => void cargarReporte()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 bg-[#F6F6F6] hover:bg-slate-200 text-xs font-bold text-[#001D3D] cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${cargando ? "animate-spin" : ""}`} />
            Actualizar
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2.5 p-3.5 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {cargando || !reporte ? (
        <div className="bg-white rounded-2xl border border-slate-200 p-6 space-y-3">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-12 rounded-xl bg-slate-100 animate-pulse" />
          ))}
        </div>
      ) : (
        <>
          {/* KPIs del día */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <div className="bg-white rounded-2xl border border-slate-200 p-4">
              <p className="text-[11px] font-bold uppercase text-slate-500 flex items-center gap-1.5">
                <PackageCheck className="w-3.5 h-3.5 text-[#003566]" />
                Recibidos Hoy
              </p>
              <p className="text-2xl font-black text-[#001D3D] mt-1">
                {reporte.total_recibidos}
              </p>
            </div>
            <div className="bg-blue-50 rounded-2xl border border-blue-200 p-4">
              <p className="text-[11px] font-bold uppercase text-blue-700 flex items-center gap-1.5">
                <Eye className="w-3.5 h-3.5 text-blue-600" />
                En Revisión Hoy
              </p>
              <p className="text-2xl font-black text-blue-900 mt-1">
                {reporte.total_en_revision ?? listaEnRevision.length}
              </p>
            </div>
            <div className="bg-emerald-50 rounded-2xl border border-emerald-200 p-4">
              <p className="text-[11px] font-bold uppercase text-emerald-700 flex items-center gap-1.5">
                <Wrench className="w-3.5 h-3.5 text-emerald-600" />
                Listos para Venta Hoy
              </p>
              <p className="text-2xl font-black text-emerald-800 mt-1">
                {reporte.preparados_por_resultado.LISTO}
              </p>
            </div>
            <div className="bg-amber-50 rounded-2xl border border-amber-200 p-4">
              <p className="text-[11px] font-bold uppercase text-amber-700">
                Hospital / Cementerio
              </p>
              <p className="text-2xl font-black text-amber-800 mt-1">
                {reporte.preparados_por_resultado.HOSPITAL} /{" "}
                {reporte.preparados_por_resultado.CEMENTERIO}
              </p>
            </div>
          </div>

          {/* Desglose de Recibidos (por Compra y por Estado actual) */}
          {reporte.total_recibidos > 0 && (
            <div className="bg-white rounded-2xl border border-slate-200 p-4 grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <h3 className="text-xs font-black uppercase text-slate-500 mb-2">
                  Desglose de Recibidos por Compra / Lote
                </h3>
                <div className="flex flex-wrap gap-1.5">
                  {(reporte.recibidos_por_compra || []).map((rc) => (
                    <span
                      key={rc.compra}
                      className="px-2.5 py-1 rounded-lg bg-[#F6F6F6] border border-slate-200 text-xs font-bold text-[#001D3D]"
                    >
                      {rc.compra}:{" "}
                      <span className="text-[#003566]">{rc.cantidad} uds.</span>
                    </span>
                  ))}
                </div>
              </div>
              <div>
                <h3 className="text-xs font-black uppercase text-slate-500 mb-2">
                  Estado Actual de los Recibidos Hoy
                </h3>
                <div className="flex flex-wrap gap-1.5">
                  {Object.entries(reporte.recibidos_por_estado || {}).map(
                    ([est, cnt]) => (
                      <span
                        key={est}
                        className="px-2.5 py-1 rounded-lg bg-slate-100 text-xs font-bold text-slate-700"
                      >
                        {est}: {cnt}
                      </span>
                    )
                  )}
                </div>
              </div>
            </div>
          )}

          {/* Resumen por Técnico / Usuario */}
          {reporte.por_tecnico.length > 0 && (
            <div className="bg-white rounded-2xl border border-slate-200 p-4">
              <h3 className="text-xs font-black uppercase text-slate-500 mb-2.5">
                Equipos Preparados / Pasados a Listo por Usuario
              </h3>
              <div className="flex flex-wrap gap-2">
                {reporte.por_tecnico.map((t) => (
                  <div
                    key={t.tecnico}
                    className="px-3 py-2 rounded-xl bg-[#F6F6F6] border border-slate-200 text-xs"
                  >
                    <span className="font-black text-[#001D3D]">{t.tecnico}</span>
                    <span className="ml-2 font-bold text-[#003566]">
                      {t.total} eq.
                    </span>
                    <span className="ml-1.5 text-slate-500">
                      (Listos: {t.listos} · Hosp: {t.hospital})
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Tabla 1: Equipos Colocados en EN_REVISION Hoy */}
          <div className="bg-white rounded-2xl border border-blue-200 overflow-hidden">
            <div className="px-4 py-3 border-b border-blue-200 bg-blue-50/70 flex items-center justify-between">
              <h3 className="text-xs font-black uppercase text-blue-900">
                1. Equipos Colocados en EN_REVISION Hoy ({listaEnRevision.length})
              </h3>
            </div>
            {listaEnRevision.length === 0 ? (
              <p className="p-5 text-center text-xs text-slate-500">
                No se registraron equipos pasados a EN_REVISION en esta fecha.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 border-b border-slate-200 uppercase text-slate-500">
                    <tr>
                      <th className="px-4 py-2.5">Serial</th>
                      <th className="px-4 py-2.5">Modelo / Specs</th>
                      <th className="px-4 py-2.5">Origen</th>
                      <th className="px-4 py-2.5">Usuario</th>
                      <th className="px-4 py-2.5">Hora</th>
                      <th className="px-4 py-2.5">Estado Actual</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {listaEnRevision.map((r) => (
                      <tr key={r.equipo_id} className="hover:bg-slate-50">
                        <td className="px-4 py-2.5 font-mono font-bold text-[#001D3D]">
                          {r.serial}
                        </td>
                        <td className="px-4 py-2.5">
                          <p className="font-bold text-[#001D3D]">{r.modelo}</p>
                          <p className="text-[11px] text-slate-500">
                            {r.especificaciones}
                          </p>
                        </td>
                        <td className="px-4 py-2.5 text-slate-600">
                          {r.origen}
                          {r.estado_anterior && (
                            <span className="ml-1 text-[10px] text-slate-400">
                              ({r.estado_anterior} → EN_REVISION)
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-2.5 font-semibold text-slate-700">
                          {r.usuario}
                        </td>
                        <td className="px-4 py-2.5 text-slate-500">
                          {r.hora || "—"}
                        </td>
                        <td className="px-4 py-2.5">
                          <span className="px-2 py-0.5 rounded-full bg-blue-100 text-blue-800 font-bold text-[11px]">
                            {r.estado_actual}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Tabla 2: Equipos Preparados / Colocados LISTO Hoy */}
          <div className="bg-white rounded-2xl border border-emerald-200 overflow-hidden">
            <div className="px-4 py-3 border-b border-emerald-200 bg-emerald-50/70 flex items-center justify-between">
              <h3 className="text-xs font-black uppercase text-emerald-900">
                2. Equipos Preparados / Pasados a LISTO Hoy ({reporte.total_preparados})
              </h3>
            </div>
            {reporte.preparados.length === 0 ? (
              <p className="p-5 text-center text-xs text-slate-500">
                No se registraron preparaciones ni cambios a LISTO en esta fecha.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 border-b border-slate-200 uppercase text-slate-500">
                    <tr>
                      <th className="px-4 py-2.5">Serial</th>
                      <th className="px-4 py-2.5">Modelo / Specs</th>
                      <th className="px-4 py-2.5">Técnico / Usuario</th>
                      <th className="px-4 py-2.5">Origen</th>
                      <th className="px-4 py-2.5">Resultado</th>
                      <th className="px-4 py-2.5">Hora / Nota</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {reporte.preparados.map((p) => (
                      <tr key={`${p.preparacion_id}-${p.equipo_id}`} className="hover:bg-slate-50">
                        <td className="px-4 py-2.5 font-mono font-bold text-[#001D3D]">
                          {p.serial}
                        </td>
                        <td className="px-4 py-2.5">
                          <p className="font-bold text-[#001D3D]">{p.modelo}</p>
                          <p className="text-[11px] text-slate-500">
                            {p.especificaciones}
                          </p>
                        </td>
                        <td className="px-4 py-2.5 font-semibold text-slate-700">
                          {p.tecnico}
                        </td>
                        <td className="px-4 py-2.5 text-slate-600">
                          {p.origen || p.tipo}
                        </td>
                        <td className="px-4 py-2.5">
                          <span
                            className={`px-2 py-0.5 rounded-full font-bold text-[11px] ${
                              p.resultado === "LISTO"
                                ? "bg-emerald-100 text-emerald-800"
                                : p.resultado === "HOSPITAL"
                                ? "bg-amber-100 text-amber-800"
                                : "bg-red-100 text-red-700"
                            }`}
                          >
                            {p.resultado}
                          </span>
                        </td>
                        <td className="px-4 py-2.5 text-slate-500">
                          {p.hora ? `[${p.hora}] ` : ""}
                          {p.nota || "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Tabla 3: Equipos Recibidos en el Día */}
          <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
            <div className="px-4 py-3 border-b border-slate-200 bg-slate-50 flex items-center justify-between">
              <h3 className="text-xs font-black uppercase text-[#001D3D]">
                3. Equipos Recibidos en el Día ({reporte.total_recibidos})
              </h3>
            </div>
            {reporte.recibidos.length === 0 ? (
              <p className="p-5 text-center text-xs text-slate-500">
                No se registraron equipos recibidos en esta fecha.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 border-b border-slate-200 uppercase text-slate-500">
                    <tr>
                      <th className="px-4 py-2.5">Serial</th>
                      <th className="px-4 py-2.5">Modelo / Specs</th>
                      <th className="px-4 py-2.5">Compra / Lote</th>
                      <th className="px-4 py-2.5">Sucursal</th>
                      <th className="px-4 py-2.5">Recibido por</th>
                      <th className="px-4 py-2.5">Estado</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {reporte.recibidos.map((r) => (
                      <tr key={r.id} className="hover:bg-slate-50">
                        <td className="px-4 py-2.5 font-mono font-bold text-[#001D3D]">
                          {r.serial}
                        </td>
                        <td className="px-4 py-2.5">
                          <p className="font-bold text-[#001D3D]">{r.modelo}</p>
                          <p className="text-[11px] text-slate-500">
                            {r.especificaciones}
                          </p>
                        </td>
                        <td className="px-4 py-2.5 text-slate-600">{r.compra}</td>
                        <td className="px-4 py-2.5 text-slate-600">{r.sucursal}</td>
                        <td className="px-4 py-2.5 text-slate-600">
                          {r.recibido_por}
                        </td>
                        <td className="px-4 py-2.5">
                          <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-700 font-bold text-[11px]">
                            {r.estado}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}

