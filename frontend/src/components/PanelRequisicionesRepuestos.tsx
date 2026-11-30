"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Copy,
  Download,
  Layers,
  List,
  Loader2,
  Search,
  Wrench,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import {
  ErrorApi,
  descargarPdfApi,
  esRolAdministrativo,
  solicitarApi,
} from "@/servicios/api";

interface RequisicionItem {
  id: number;
  codigo: string;
  equipo_id: number;
  serial_equipo: string;
  marca_modelo: string;
  repuesto_solicitado: string;
  prioridad: "ALTA" | "MEDIA" | "BAJA";
  observaciones_tecnico: string;
  tecnico_nombre: string;
  sucursal_nombre: string;
  estado: "PENDIENTE" | "EN_COMPRA" | "RECIBIDO" | "INSTALADO" | "CANCELADO";
  fecha_solicitud: string | null;
}

interface GrupoRepuesto {
  repuesto: string;
  cantidad: number;
  prioridad_maxima: "ALTA" | "MEDIA" | "BAJA";
  seriales: string[];
  estados: Record<string, number>;
}

interface RespuestaRequisiciones {
  resumen: {
    total: number;
    pendientes: number;
    en_compra: number;
    recibidos: number;
    instalados: number;
    cancelados: number;
  };
  agrupado_por_repuesto: GrupoRepuesto[];
  items: RequisicionItem[];
}

function badgePrioridad(p: string) {
  if (p === "ALTA") return "bg-red-100 text-red-800 border border-red-200";
  if (p === "MEDIA") return "bg-amber-100 text-amber-900 border border-amber-200";
  return "bg-slate-100 text-slate-700 border border-slate-200";
}

function badgeEstado(e: string) {
  if (e === "PENDIENTE") return "bg-amber-100 text-amber-900";
  if (e === "EN_COMPRA") return "bg-sky-100 text-sky-900";
  if (e === "RECIBIDO") return "bg-emerald-100 text-emerald-800";
  if (e === "INSTALADO") return "bg-indigo-100 text-indigo-800";
  return "bg-slate-100 text-slate-500";
}

export default function PanelRequisicionesRepuestos() {
  const { usuario } = usarSesion();
  const puedeGestionar = usuario
    ? esRolAdministrativo(usuario.rol) || usuario.rol === "LOGISTICA"
    : false;

  const [datos, setDatos] = useState<RespuestaRequisiciones | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  const [vista, setVista] = useState<"SERIAL" | "AGRUPADA">("SERIAL");
  const [filtroEstado, setFiltroEstado] = useState("");
  const [filtroPrioridad, setFiltroPrioridad] = useState("");
  const [busqueda, setBusqueda] = useState("");
  const [actualizandoId, setActualizandoId] = useState<number | null>(null);
  const [copiadoWa, setCopiadoWa] = useState(false);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const p = new URLSearchParams();
      if (filtroEstado) p.set("estado", filtroEstado);
      if (filtroPrioridad) p.set("prioridad", filtroPrioridad);
      if (busqueda.trim()) p.set("q", busqueda.trim());
      const qs = p.toString();
      const resp = await solicitarApi<RespuestaRequisiciones>(
        `/api/compras/requisiciones-repuestos${qs ? `?${qs}` : ""}`
      );
      setDatos(resp);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudieron cargar las requisiciones de repuestos."
      );
    } finally {
      setCargando(false);
    }
  }, [filtroEstado, filtroPrioridad, busqueda]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  const cambiarEstado = async (id: number, nuevoEstado: string) => {
    setActualizandoId(id);
    setError(null);
    setExito(null);
    try {
      const resp = await solicitarApi<RequisicionItem>(
        `/api/compras/requisiciones-repuestos/${id}/estado`,
        {
          method: "PATCH",
          body: JSON.stringify({ estado: nuevoEstado }),
        }
      );
      setExito(
        nuevoEstado === "RECIBIDO"
          ? `${resp.codigo} (${resp.serial_equipo}) marcado como RECIBIDO · Se notificó al área técnica en el Centro de Alertas.`
          : `${resp.codigo} (${resp.serial_equipo}) actualizado a ${resp.estado}.`
      );
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo actualizar el estado de la requisición."
      );
    } finally {
      setActualizandoId(null);
    }
  };

  const copiarListaWhatsApp = async () => {
    const grupos = datos?.agrupado_por_repuesto ?? [];
    if (grupos.length === 0) return;
    const lineas = [
      "🔧 *REQUISICIÓN DE REPUESTOS PARA COMPRAS — ALFA*",
      "",
      ...grupos.map(
        (g) =>
          `• *${g.cantidad}x ${g.repuesto}* [${g.prioridad_maxima}] — Seriales: ${g.seriales.join(", ")}`
      ),
    ];
    await navigator.clipboard.writeText(lineas.join("\n"));
    setCopiadoWa(true);
    setTimeout(() => setCopiadoWa(false), 2500);
  };

  const exportarExcel = async () => {
    try {
      const p = new URLSearchParams();
      if (filtroEstado) p.set("estado", filtroEstado);
      if (filtroPrioridad) p.set("prioridad", filtroPrioridad);
      const qs = p.toString();
      await descargarPdfApi(
        `/api/compras/requisiciones-repuestos/excel${qs ? `?${qs}` : ""}`,
        "requisiciones_repuestos_alfa.xlsx"
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo exportar la lista a Excel."
      );
    }
  };

  const r = datos?.resumen;
  const items = datos?.items ?? [];
  const grupos = datos?.agrupado_por_repuesto ?? [];

  return (
    <div className="space-y-4">
      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {/* KPIs */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <div className="bg-white rounded-2xl border border-amber-200 p-3.5">
          <p className="text-[11px] font-bold uppercase text-amber-800">Pendientes</p>
          <p className="text-2xl font-black text-amber-800">{r?.pendientes ?? 0}</p>
        </div>
        <div className="bg-white rounded-2xl border border-sky-200 p-3.5">
          <p className="text-[11px] font-bold uppercase text-sky-800">En Compra</p>
          <p className="text-2xl font-black text-sky-800">{r?.en_compra ?? 0}</p>
        </div>
        <div className="bg-white rounded-2xl border border-emerald-200 p-3.5">
          <p className="text-[11px] font-bold uppercase text-emerald-700">Recibidos (Listos Taller)</p>
          <p className="text-2xl font-black text-emerald-700">{r?.recibidos ?? 0}</p>
        </div>
        <div className="bg-white rounded-2xl border border-slate-200 p-3.5">
          <p className="text-[11px] font-bold uppercase text-slate-500">Instalados</p>
          <p className="text-2xl font-black text-slate-800">{r?.instalados ?? 0}</p>
        </div>
      </div>

      {/* Barra de controles: toggle vista + filtros + exportar */}
      <div className="bg-white rounded-2xl border border-slate-200 p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="inline-flex rounded-xl border border-slate-200 bg-slate-50 p-1">
          <button
            type="button"
            onClick={() => setVista("SERIAL")}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-bold cursor-pointer ${
              vista === "SERIAL"
                ? "bg-[#003566] text-white"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <List className="w-3.5 h-3.5" />
            Vista por Serial
          </button>
          <button
            type="button"
            onClick={() => setVista("AGRUPADA")}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-bold cursor-pointer ${
              vista === "AGRUPADA"
                ? "bg-[#003566] text-white"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <Layers className="w-3.5 h-3.5" />
            Vista Agrupada para Comprar
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={busqueda}
              onChange={(e) => setBusqueda(e.target.value)}
              placeholder="Buscar serial, repuesto..."
              className="pl-8 pr-3 py-1.5 rounded-xl border border-slate-300 text-xs"
            />
          </div>
          <select
            value={filtroPrioridad}
            onChange={(e) => setFiltroPrioridad(e.target.value)}
            className="px-2.5 py-1.5 rounded-xl border border-slate-300 text-xs bg-white"
          >
            <option value="">Prioridad: Todas</option>
            <option value="ALTA">ALTA</option>
            <option value="MEDIA">MEDIA</option>
            <option value="BAJA">BAJA</option>
          </select>
          <select
            value={filtroEstado}
            onChange={(e) => setFiltroEstado(e.target.value)}
            className="px-2.5 py-1.5 rounded-xl border border-slate-300 text-xs bg-white"
          >
            <option value="">Estado: Todos</option>
            <option value="PENDIENTE">PENDIENTE</option>
            <option value="EN_COMPRA">EN_COMPRA</option>
            <option value="RECIBIDO">RECIBIDO</option>
            <option value="INSTALADO">INSTALADO</option>
          </select>
          <button
            type="button"
            onClick={() => void copiarListaWhatsApp()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-xs font-bold text-slate-700 cursor-pointer"
          >
            <Copy className="w-3.5 h-3.5" />
            {copiadoWa ? "¡Copiado!" : "WhatsApp"}
          </button>
          <button
            type="button"
            onClick={() => void exportarExcel()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-700 hover:bg-emerald-800 text-white text-xs font-bold cursor-pointer"
          >
            <Download className="w-3.5 h-3.5" />
            Excel
          </button>
        </div>
      </div>

      {/* Tabla principal */}
      <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
        {cargando ? (
          <div className="p-8 text-center text-sm text-slate-500 flex items-center justify-center gap-2">
            <Loader2 className="w-4 h-4 animate-spin" />
            Cargando requisiciones de repuestos...
          </div>
        ) : vista === "AGRUPADA" ? (
          grupos.length === 0 ? (
            <div className="p-10 text-center text-sm text-slate-500">
              No hay repuestos pendientes agrupados para comprar.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500">
                  <tr>
                    <th className="px-4 py-3">Repuesto Solicitado</th>
                    <th className="px-4 py-3 text-center">Cant. Total</th>
                    <th className="px-4 py-3">Prioridad Máx.</th>
                    <th className="px-4 py-3">Seriales Asociados</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {grupos.map((g, i) => (
                    <tr key={i} className="hover:bg-slate-50">
                      <td className="px-4 py-3 font-bold text-slate-900">
                        <span className="inline-flex items-center gap-1.5">
                          <Wrench className="w-3.5 h-3.5 text-[#003566]" />
                          {g.repuesto}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-center">
                        <span className="px-2.5 py-0.5 rounded-full bg-[#EDF3FA] text-[#003566] font-black">
                          {g.cantidad}x
                        </span>
                      </td>
                      <td className="px-4 py-3">
                        <span className={`px-2 py-0.5 rounded-full text-[10px] font-black ${badgePrioridad(g.prioridad_maxima)}`}>
                          {g.prioridad_maxima}
                        </span>
                      </td>
                      <td className="px-4 py-3 font-mono text-[11px] text-slate-700">
                        {g.seriales.join(", ")}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        ) : items.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            No hay requisiciones de repuestos registradas con los filtros actuales.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500">
                <tr>
                  <th className="px-3 py-3">Código</th>
                  <th className="px-3 py-3">Serial / Equipo</th>
                  <th className="px-3 py-3">Repuesto Solicitado</th>
                  <th className="px-3 py-3">Prioridad</th>
                  <th className="px-3 py-3">Observaciones Técnico</th>
                  <th className="px-3 py-3">Estado</th>
                  {puedeGestionar && <th className="px-3 py-3 text-right">Avanzar Estado</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {items.map((it) => (
                  <tr key={it.id} className="hover:bg-slate-50">
                    <td className="px-3 py-2.5 font-mono font-bold text-[#003566]">{it.codigo}</td>
                    <td className="px-3 py-2.5">
                      <div className="font-mono font-bold text-slate-900">{it.serial_equipo}</div>
                      <div className="text-[11px] text-slate-500">{it.marca_modelo}</div>
                    </td>
                    <td className="px-3 py-2.5 font-semibold text-slate-900">
                      {it.repuesto_solicitado}
                    </td>
                    <td className="px-3 py-2.5">
                      <span className={`px-2 py-0.5 rounded-full text-[10px] font-black ${badgePrioridad(it.prioridad)}`}>
                        {it.prioridad}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 text-slate-600 max-w-[240px] truncate" title={it.observaciones_tecnico}>
                      {it.observaciones_tecnico || "—"}
                    </td>
                    <td className="px-3 py-2.5">
                      <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${badgeEstado(it.estado)}`}>
                        {it.estado}
                      </span>
                    </td>
                    {puedeGestionar && (
                      <td className="px-3 py-2.5 text-right space-x-1 whitespace-nowrap">
                        {it.estado === "PENDIENTE" && (
                          <button
                            type="button"
                            disabled={actualizandoId === it.id}
                            onClick={() => void cambiarEstado(it.id, "EN_COMPRA")}
                            className="px-2 py-1 rounded-lg bg-sky-600 hover:bg-sky-700 text-white text-[10px] font-bold cursor-pointer"
                          >
                            En Compra
                          </button>
                        )}
                        {(it.estado === "PENDIENTE" || it.estado === "EN_COMPRA") && (
                          <button
                            type="button"
                            disabled={actualizandoId === it.id}
                            onClick={() => void cambiarEstado(it.id, "RECIBIDO")}
                            className="px-2 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[10px] font-bold cursor-pointer"
                          >
                            Recibido
                          </button>
                        )}
                        {it.estado === "RECIBIDO" && (
                          <button
                            type="button"
                            disabled={actualizandoId === it.id}
                            onClick={() => void cambiarEstado(it.id, "INSTALADO")}
                            className="px-2 py-1 rounded-lg bg-[#003566] hover:bg-[#001D3D] text-white text-[10px] font-bold cursor-pointer"
                          >
                            Instalado
                          </button>
                        )}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
