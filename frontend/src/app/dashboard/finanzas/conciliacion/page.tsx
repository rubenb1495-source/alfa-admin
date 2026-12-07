"use client";

import React, { useEffect, useMemo, useState } from "react";
import { AlertCircle, CheckCircle2, FileSpreadsheet, Plus, Upload } from "lucide-react";
import BuscadorTabla from "@/componentes/BuscadorTabla";
import { ErrorApi, solicitarApi, subirArchivoApi } from "@/servicios/api";
import type {
  InstrumentoFinanciero,
  ResultadoConciliacion,
} from "@/tipos/finanzas";

interface LineaExtractoSinSistema {
  id?: number;
  extracto_id?: number;
  fecha?: string;
  referencia?: string;
  descripcion?: string;
  monto?: number;
  monto_con_signo?: number;
  [key: string]: unknown;
}

export default function PaginaConciliacion() {
  const [instrumentos, setInstrumentos] = useState<InstrumentoFinanciero[]>([]);
  const [instrumentoId, setInstrumentoId] = useState("");
  const [resultado, setResultado] = useState<ResultadoConciliacion | null>(null);
  const [busqueda, setBusqueda] = useState("");
  const [pestana, setPestana] = useState<
    "cuadrados" | "sin_banco" | "sin_sistema"
  >("cuadrados");
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Modal + Registrar y Conciliar desde extracto
  const [extSel, setExtSel] = useState<LineaExtractoSinSistema | null>(null);
  const [tipoReg, setTipoReg] = useState<
    "COMISION_BANCARIA" | "GASTO_OPERATIVO" | "INGRESO_TESORERIA" | "EGRESO_TESORERIA"
  >("COMISION_BANCARIA");
  const [regCategoria, setRegCategoria] = useState("Comisiones Bancarias");
  const [regProveedor, setRegProveedor] = useState("");
  const [regDescripcion, setRegDescripcion] = useState("");
  const [guardandoConc, setGuardandoConc] = useState(false);

  useEffect(() => {
    void solicitarApi<InstrumentoFinanciero[]>("/api/finanzas/instrumentos")
      .then((lista) => {
        setInstrumentos(lista);
        if (lista[0]) setInstrumentoId(String(lista[0].id));
      })
      .catch(() => {});
  }, []);

  const importarExtracto = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const archivo = e.target.files?.[0];
    if (!archivo || !instrumentoId) return;
    setError(null);
    setExito(null);
    setCargando(true);
    try {
      const form = new FormData();
      form.append("instrumento_id", instrumentoId);
      form.append("archivo", archivo);
      const resp = await subirArchivoApi<ResultadoConciliacion>(
        "/api/finanzas/conciliacion/importar",
        form
      );
      setResultado(resp);
      setExito(
        `Extracto procesado: ${resp.cuadrados.length} cuadrados automáticamente.`
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo importar el extracto bancario."
      );
    } finally {
      setCargando(false);
      e.target.value = "";
    }
  };

  const abrirModalRegistrar = (item: LineaExtractoSinSistema) => {
    const monto = Number(item.monto_con_signo ?? item.monto ?? 0);
    setExtSel(item);
    setTipoReg(monto > 0 ? "INGRESO_TESORERIA" : "COMISION_BANCARIA");
    setRegCategoria("Comisiones Bancarias");
    setRegProveedor("");
    setRegDescripcion(String(item.descripcion || ""));
  };

  const manejarRegistrarYConciliar = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!extSel) return;
    const extId = Number(extSel.extracto_id ?? extSel.id ?? 0);
    if (!extId) {
      setError("No se encontró el ID del extracto para conciliar.");
      return;
    }
    setError(null);
    setExito(null);
    setGuardandoConc(true);
    try {
      const resp = await solicitarApi<{ mensaje?: string; pago_id?: number }>(
        `/api/finanzas/conciliacion/extractos/${extId}/registrar-y-conciliar`,
        {
          method: "POST",
          body: JSON.stringify({
            tipo_registro: tipoReg,
            categoria: regCategoria.trim() || "Otros",
            proveedor: regProveedor.trim(),
            descripcion: regDescripcion.trim(),
          }),
        }
      );
      setExito(resp.mensaje || "Movimiento registrado y conciliado automáticamente.");
      setResultado((prev) =>
        prev
          ? {
              ...prev,
              en_banco_sin_registrar: prev.en_banco_sin_registrar.filter((it) => {
                const rec = it as LineaExtractoSinSistema;
                return Number(rec.extracto_id ?? rec.id ?? 0) !== extId;
              }),
              cuadrados: [
                ...prev.cuadrados,
                {
                  pago_id: Number(resp.pago_id ?? 0),
                  extracto_id: extId,
                  referencia: String(extSel.referencia || ""),
                  monto: Number(extSel.monto_con_signo ?? extSel.monto ?? 0),
                },
              ],
            }
          : prev
      );
      setExtSel(null);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar y conciliar el movimiento."
      );
    } finally {
      setGuardandoConc(false);
    }
  };

  const listaActiva = useMemo(() => {
    if (!resultado) return [];
    const base =
      pestana === "cuadrados"
        ? resultado.cuadrados
        : pestana === "sin_banco"
        ? resultado.registrados_sin_banco
        : resultado.en_banco_sin_registrar;
    const q = busqueda.trim().toLowerCase();
    if (!q) return base;
    return base.filter((item) =>
      JSON.stringify(item).toLowerCase().includes(q)
    );
  }, [resultado, pestana, busqueda]);

  const totalActiva = resultado
    ? pestana === "cuadrados"
      ? resultado.cuadrados.length
      : pestana === "sin_banco"
      ? resultado.registrados_sin_banco.length
      : resultado.en_banco_sin_registrar.length
    : 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-black text-[#000814] flex items-center gap-2">
            <FileSpreadsheet className="w-6 h-6 text-[#003566]" />
            Conciliación Bancaria (CSV / Excel)
          </h2>
          <p className="text-sm text-slate-500">
            Cruce automático por instrumento, referencia y monto, con registro y conciliación en 1 clic.
          </p>
        </div>

        <div className="flex flex-wrap gap-2 items-center">
          <select
            value={instrumentoId}
            onChange={(e) => setInstrumentoId(e.target.value)}
            className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
          >
            {instrumentos.map((i) => (
              <option key={i.id} value={i.id}>
                {i.nombre} ({i.moneda})
              </option>
            ))}
          </select>

          <label className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-sm font-bold cursor-pointer">
            <Upload className="w-4 h-4" />
            <span>{cargando ? "Procesando..." : "Importar Extracto"}</span>
            <input
              type="file"
              accept=".csv,.xlsx"
              onChange={importarExtracto}
              className="hidden"
            />
          </label>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2.5 p-4 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2.5 p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-sm text-emerald-700">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {resultado ? (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => setPestana("cuadrados")}
              className={`px-4 py-2 rounded-xl text-xs font-bold cursor-pointer ${
                pestana === "cuadrados"
                  ? "bg-emerald-600 text-white"
                  : "bg-white border border-slate-200 text-slate-700"
              }`}
            >
              Cuadrados ({resultado.cuadrados.length})
            </button>
            <button
              type="button"
              onClick={() => setPestana("sin_banco")}
              className={`px-4 py-2 rounded-xl text-xs font-bold cursor-pointer ${
                pestana === "sin_banco"
                  ? "bg-amber-600 text-white"
                  : "bg-white border border-slate-200 text-slate-700"
              }`}
            >
              Faltan en banco ({resultado.registrados_sin_banco.length})
            </button>
            <button
              type="button"
              onClick={() => setPestana("sin_sistema")}
              className={`px-4 py-2 rounded-xl text-xs font-bold cursor-pointer ${
                pestana === "sin_sistema"
                  ? "bg-[#003566] text-white"
                  : "bg-white border border-slate-200 text-slate-700"
              }`}
            >
              Faltan en sistema ({resultado.en_banco_sin_registrar.length})
            </button>
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 p-4 space-y-3 text-xs">
            <BuscadorTabla
              valor={busqueda}
              alCambiar={setBusqueda}
              placeholder="Buscar por referencia, monto, fecha o descripción..."
              totalRegistros={totalActiva}
              totalFiltrados={listaActiva.length}
            />
            {pestana === "sin_sistema" ? (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 uppercase text-slate-500">
                    <tr>
                      <th className="px-3 py-2.5">Fecha</th>
                      <th className="px-3 py-2.5">Referencia</th>
                      <th className="px-3 py-2.5">Descripción</th>
                      <th className="px-3 py-2.5 text-right">Monto</th>
                      <th className="px-3 py-2.5 text-right">Acción</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {listaActiva.map((raw, i) => {
                      const it = raw as LineaExtractoSinSistema;
                      const monto = Number(it.monto_con_signo ?? it.monto ?? 0);
                      return (
                        <tr key={String(it.extracto_id ?? it.id ?? i)}>
                          <td className="px-3 py-2.5 font-mono">{String(it.fecha || "—")}</td>
                          <td className="px-3 py-2.5 font-mono font-bold">{String(it.referencia || "—")}</td>
                          <td className="px-3 py-2.5">{String(it.descripcion || "—")}</td>
                          <td
                            className={`px-3 py-2.5 text-right font-bold cifra-tabular ${
                              monto >= 0 ? "text-emerald-700" : "text-red-700"
                            }`}
                          >
                            {monto.toFixed(2)}
                          </td>
                          <td className="px-3 py-2.5 text-right">
                            <button
                              type="button"
                              onClick={() => abrirModalRegistrar(it)}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#003566] hover:bg-[#001D3D] text-white text-[11px] font-bold cursor-pointer"
                            >
                              <Plus className="w-3.5 h-3.5" />
                              Registrar y Conciliar
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : (
              <pre className="overflow-x-auto text-slate-700">
                {JSON.stringify(listaActiva, null, 2)}
              </pre>
            )}
          </div>
        </div>
      ) : (
        <div className="bg-white rounded-2xl border border-slate-200 p-10 text-center text-sm text-slate-500">
          Selecciona un instrumento bancario y sube un extracto CSV o Excel para
          iniciar el cruce automático.
        </div>
      )}

      {extSel && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <h3 className="text-base font-black text-[#000814]">
              Registrar y Conciliar Movimiento Bancario
            </h3>
            <p className="text-xs text-slate-600">
              Fecha: <strong>{String(extSel.fecha || "—")}</strong> · Ref:{" "}
              <strong>{String(extSel.referencia || "—")}</strong> · Monto:{" "}
              <strong>{Number(extSel.monto_con_signo ?? extSel.monto ?? 0).toFixed(2)}</strong>
            </p>
            <form onSubmit={manejarRegistrarYConciliar} className="space-y-3">
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Tipo de registro
                </label>
                <select
                  value={tipoReg}
                  onChange={(e) =>
                    setTipoReg(
                      e.target.value as
                        | "COMISION_BANCARIA"
                        | "GASTO_OPERATIVO"
                        | "INGRESO_TESORERIA"
                        | "EGRESO_TESORERIA"
                    )
                  }
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                >
                  <option value="COMISION_BANCARIA">Comisión Bancaria (Gasto + Egreso)</option>
                  <option value="GASTO_OPERATIVO">Gasto Operativo (Gasto + Egreso)</option>
                  <option value="INGRESO_TESORERIA">Ingreso Directo Tesorería</option>
                  <option value="EGRESO_TESORERIA">Egreso Directo Tesorería</option>
                </select>
              </div>
              {tipoReg === "GASTO_OPERATIVO" && (
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Categoría
                  </label>
                  <input
                    type="text"
                    value={regCategoria}
                    onChange={(e) => setRegCategoria(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                </div>
              )}
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Proveedor / Banco (opcional)
                </label>
                <input
                  type="text"
                  value={regProveedor}
                  onChange={(e) => setRegProveedor(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Descripción
                </label>
                <input
                  type="text"
                  required
                  value={regDescripcion}
                  onChange={(e) => setRegDescripcion(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setExtSel(null)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardandoConc}
                  className="px-4 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-sm font-bold cursor-pointer"
                >
                  {guardandoConc ? "Conciliando..." : "Registrar y Conciliar"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
