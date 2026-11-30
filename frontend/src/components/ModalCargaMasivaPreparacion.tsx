"use client";

import React, { useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Loader2,
  Upload,
  X,
} from "lucide-react";
import {
  ErrorApi,
  descargarPdfApi,
  subirArchivoApi,
} from "@/servicios/api";

interface ComponentePreview {
  categoria_par: string;
  sku: string;
  descripcion: string;
  almacen_nombre: string;
  cantidad: number;
}

interface RequisicionPreview {
  repuesto_solicitado: string;
  prioridad: string;
  observaciones_tecnico: string;
}

interface FilaPreview {
  fila: number;
  valida: boolean;
  serial: string;
  marca_modelo: string;
  tecnico: string;
  estado_destino: string;
  componentes_a_descontar: ComponentePreview[];
  requisiciones_a_crear: RequisicionPreview[];
  errores: string[];
}

interface PreviewRespuesta {
  nombre_archivo: string;
  resumen: {
    total_filas: number;
    validas: number;
    con_error: number;
    pasan_a_listo: number;
    pasan_a_incidencia: number;
    total_componentes_a_descontar: number;
    total_requisiciones_a_crear: number;
  };
  filas: FilaPreview[];
}

export async function descargarPlantillaPreparacion28(formato: "xlsx" | "csv" = "xlsx") {
  await descargarPdfApi(
    `/api/preparacion/carga-masiva/plantilla?formato=${formato}`,
    `plantilla_preparacion_28_columnas.${formato}`
  );
}

interface Props {
  abierto: boolean;
  alCerrar: () => void;
  alConfirmarExito: (mensaje: string) => void;
}

export default function ModalCargaMasivaPreparacion({
  abierto,
  alCerrar,
  alConfirmarExito,
}: Props) {
  const [archivo, setArchivo] = useState<File | null>(null);
  const [preview, setPreview] = useState<PreviewRespuesta | null>(null);
  const [analizando, setAnalizando] = useState(false);
  const [confirmando, setConfirmando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!abierto) return null;

  const analizarArchivo = async (file: File) => {
    setArchivo(file);
    setPreview(null);
    setError(null);
    setAnalizando(true);
    try {
      const form = new FormData();
      form.append("archivo", file);
      const data = await subirArchivoApi<PreviewRespuesta>(
        "/api/preparacion/carga-masiva/preview",
        form
      );
      setPreview(data);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo analizar el archivo.");
    } finally {
      setAnalizando(false);
    }
  };

  const confirmarCarga = async () => {
    if (!archivo || !preview || preview.resumen.con_error > 0) return;
    setConfirmando(true);
    setError(null);
    try {
      const form = new FormData();
      form.append("archivo", archivo);
      const data = await subirArchivoApi<{
        equipos_actualizados: number;
        pasan_a_listo: number;
        pasan_a_incidencia: number;
        componentes_descontados: number;
        requisiciones_creadas?: unknown[];
      }>("/api/preparacion/carga-masiva/confirmar", form);
      const msg =
        `Carga masiva aplicada: ${data.equipos_actualizados} equipo(s) actualizado(s) · ` +
        `${data.pasan_a_listo} LISTO · ${data.pasan_a_incidencia} POR_INCIDENCIA · ` +
        `${data.componentes_descontados} componente(s) descontado(s) · ` +
        `${(data.requisiciones_creadas || []).length} requisición(es) creada(s).`;
      setArchivo(null);
      setPreview(null);
      alConfirmarExito(msg);
      alCerrar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error al confirmar la carga masiva.");
    } finally {
      setConfirmando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/45 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl max-w-5xl w-full max-h-[90vh] flex flex-col shadow-2xl border border-slate-200 overflow-hidden">
        <div className="flex items-center justify-between bg-[#003566] px-5 py-3.5 text-white">
          <div className="flex items-center gap-2">
            <FileSpreadsheet className="w-5 h-5" />
            <span className="font-bold text-sm">
              Carga Masiva de Revisión y Preparación (28 Columnas · CSV / Excel)
            </span>
          </div>
          <button
            type="button"
            onClick={alCerrar}
            className="text-white/80 hover:text-white cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-5 space-y-4 overflow-y-auto flex-1">
          <div className="flex flex-wrap items-center justify-between gap-3 bg-slate-50 border border-slate-200 rounded-xl p-3.5">
            <div className="space-y-0.5">
              <p className="text-xs font-bold text-slate-800">
                Formato oficial con diagnóstico hardware, componentes instalados y requisiciones por serial
              </p>
              <p className="text-[11px] text-slate-500">
                Soporta <code>.csv</code> (delimitador <code>;</code> o <code>,</code>) y{" "}
                <code>.xlsx</code>. Limpia acentos mal codificados y USBs de diagnóstico automáticamente.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => void descargarPlantillaPreparacion28("xlsx")}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-xs font-bold text-[#003566] cursor-pointer"
              >
                <Download className="w-3.5 h-3.5" />
                Plantilla .xlsx (28 cols)
              </button>
              <button
                type="button"
                onClick={() => void descargarPlantillaPreparacion28("csv")}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-xs font-bold text-slate-700 cursor-pointer"
              >
                <Download className="w-3.5 h-3.5" />
                Plantilla .csv
              </button>
            </div>
          </div>

          <label className="flex flex-col items-center justify-center gap-2 border-2 border-dashed border-[#003566]/35 rounded-xl p-5 bg-[#EDF3FA]/40 hover:bg-[#EDF3FA]/70 cursor-pointer transition-colors">
            <Upload className="w-6 h-6 text-[#003566]" />
            <span className="text-xs font-bold text-[#003566]">
              {archivo ? archivo.name : "Haz clic para seleccionar archivo CSV o Excel (.xlsx)"}
            </span>
            <input
              type="file"
              accept=".csv,.xlsx"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) void analizarArchivo(f);
              }}
            />
          </label>

          {analizando && (
            <div className="flex items-center justify-center gap-2 py-6 text-sm text-[#003566] font-semibold">
              <Loader2 className="w-4 h-4 animate-spin" />
              Analizando y validando archivo...
            </div>
          )}

          {error && (
            <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {preview && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5">
                <div className="rounded-xl border border-slate-200 p-3 bg-white">
                  <p className="text-[10px] font-bold uppercase text-slate-500">Filas</p>
                  <p className="text-xl font-black text-slate-900">{preview.resumen.total_filas}</p>
                </div>
                <div className="rounded-xl border border-emerald-200 p-3 bg-emerald-50/70">
                  <p className="text-[10px] font-bold uppercase text-emerald-700">Pasan a LISTO</p>
                  <p className="text-xl font-black text-emerald-700">{preview.resumen.pasan_a_listo}</p>
                </div>
                <div className="rounded-xl border border-amber-200 p-3 bg-amber-50/70">
                  <p className="text-[10px] font-bold uppercase text-amber-800">POR_INCIDENCIA</p>
                  <p className="text-xl font-black text-amber-800">{preview.resumen.pasan_a_incidencia}</p>
                </div>
                <div className="rounded-xl border border-sky-200 p-3 bg-sky-50/70">
                  <p className="text-[10px] font-bold uppercase text-sky-800">Comp. a descontar</p>
                  <p className="text-xl font-black text-sky-800">
                    {preview.resumen.total_componentes_a_descontar}
                  </p>
                </div>
                <div className="rounded-xl border border-rose-200 p-3 bg-rose-50/70">
                  <p className="text-[10px] font-bold uppercase text-rose-700">Errores</p>
                  <p className="text-xl font-black text-rose-700">{preview.resumen.con_error}</p>
                </div>
              </div>

              <div className="overflow-x-auto rounded-xl border border-slate-200">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500">
                    <tr>
                      <th className="px-3 py-2">#</th>
                      <th className="px-3 py-2">Serial / Equipo</th>
                      <th className="px-3 py-2">Estado Destino</th>
                      <th className="px-3 py-2">Componentes a Descontar</th>
                      <th className="px-3 py-2">Requisiciones a Crear</th>
                      <th className="px-3 py-2">Validación</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {preview.filas.map((f) => (
                      <tr key={f.fila} className={f.valida ? "bg-white" : "bg-red-50/60"}>
                        <td className="px-3 py-2 text-slate-500">{f.fila}</td>
                        <td className="px-3 py-2">
                          <div className="font-mono font-bold text-[#003566]">{f.serial || "—"}</div>
                          <div className="text-[11px] text-slate-500">{f.marca_modelo}</div>
                        </td>
                        <td className="px-3 py-2">
                          {f.estado_destino === "LISTO" ? (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 text-[10px] font-bold">
                              <CheckCircle2 className="w-3 h-3" />
                              LISTO
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-100 text-amber-900 text-[10px] font-bold">
                              <AlertTriangle className="w-3 h-3" />
                              POR_INCIDENCIA
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-2">
                          {f.componentes_a_descontar.length === 0 ? (
                            <span className="text-slate-400">Ninguno</span>
                          ) : (
                            <div className="space-y-0.5">
                              {f.componentes_a_descontar.map((c, i) => (
                                <div key={i} className="text-[11px] text-slate-700">
                                  <span className="font-mono font-bold">{c.sku}</span> ×{c.cantidad} ({c.almacen_nombre})
                                </div>
                              ))}
                            </div>
                          )}
                        </td>
                        <td className="px-3 py-2">
                          {f.requisiciones_a_crear.length === 0 ? (
                            <span className="text-slate-400">—</span>
                          ) : (
                            <div className="space-y-1">
                              {f.requisiciones_a_crear.map((r, i) => (
                                <div key={i} className="flex items-center gap-1.5 text-[11px]">
                                  <span
                                    className={`px-1.5 py-0.5 rounded text-[9px] font-black ${
                                      r.prioridad === "ALTA"
                                        ? "bg-red-100 text-red-800"
                                        : r.prioridad === "MEDIA"
                                        ? "bg-amber-100 text-amber-900"
                                        : "bg-slate-100 text-slate-700"
                                    }`}
                                  >
                                    {r.prioridad}
                                  </span>
                                  <span className="font-semibold text-slate-800">
                                    {r.repuesto_solicitado}
                                  </span>
                                </div>
                              ))}
                            </div>
                          )}
                        </td>
                        <td className="px-3 py-2">
                          {f.valida ? (
                            <span className="text-emerald-700 font-bold text-[11px]">OK</span>
                          ) : (
                            <ul className="text-[11px] text-red-700 list-disc pl-4 space-y-0.5">
                              {f.errores.map((e, i) => (
                                <li key={i}>{e}</li>
                              ))}
                            </ul>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 px-5 py-3.5 border-t border-slate-200 bg-slate-50">
          <button
            type="button"
            onClick={alCerrar}
            className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold text-slate-700 hover:bg-white cursor-pointer"
          >
            Cancelar
          </button>
          <button
            type="button"
            disabled={!preview || preview.resumen.con_error > 0 || confirmando}
            onClick={() => void confirmarCarga()}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] disabled:opacity-50 text-white text-xs font-bold cursor-pointer"
          >
            {confirmando && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
            {confirmando ? "Confirmando..." : "Confirmar Carga Masiva"}
          </button>
        </div>
      </div>
    </div>
  );
}
