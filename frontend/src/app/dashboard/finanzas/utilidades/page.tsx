"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  Award,
  CheckCircle2,
  Loader2,
  Plus,
  Trash2,
  Wallet,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import {
  ErrorApi,
  esInstrumentoLiquido,
  esRolAdministrativo,
  fechaHoyCaracas,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";

import { usarAutoRefresco } from "@/lib/autoSync";
interface SocioItem {
  nombre: string;
  porcentaje: string;
}

interface HistorialPatrimonio {
  id: number;
  fecha: string;
  tipo: string;
  monto_usd: number;
  instrumento: string;
  referencia: string;
  nota: string;
}

interface PanelUtilidadesResp {
  utilidad_disponible_usd: number;
  capital_social_usd: number;
  patrimonio_total_usd: number;
  socios: { nombre: string; porcentaje: number }[];
  historial: HistorialPatrimonio[];
}

interface InstrumentoSimple {
  id: number;
  nombre: string;
  moneda: string;
}

export default function PaginaRepartoUtilidades() {
  const { usuario } = usarSesion();
  const esAdmin = usuario ? esRolAdministrativo(usuario.rol) : false;

  const [datos, setDatos] = useState<PanelUtilidadesResp | null>(null);
  const [instrumentos, setInstrumentos] = useState<InstrumentoSimple[]>([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  const [montoTotal, setMontoTotal] = useState("");
  const [instrumentoId, setInstrumentoId] = useState("");
  const [fecha, setFecha] = useState(fechaHoyCaracas());
  const [referencia, setReferencia] = useState("");
  const [descripcion, setDescripcion] = useState("");
  const [socios, setSocios] = useState<SocioItem[]>([
    { nombre: "Socio 1", porcentaje: "33.33" },
    { nombre: "Socio 2", porcentaje: "33.33" },
    { nombre: "Socio 3", porcentaje: "33.34" },
  ]);
  const [enviando, setEnviando] = useState(false);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const [respU, respInst] = await Promise.all([
        solicitarApi<PanelUtilidadesResp>("/api/contabilidad/utilidades"),
        solicitarApi<InstrumentoSimple[]>("/api/finanzas/instrumentos"),
      ]);
      const instLiq = respInst.filter(esInstrumentoLiquido);
      setDatos(respU);
      setInstrumentos(instLiq);
      if (respU.socios && respU.socios.length > 0) {
        setSocios(
          respU.socios.map((s) => ({
            nombre: s.nombre,
            porcentaje: String(s.porcentaje),
          }))
        );
      }
      if (!instrumentoId && instLiq.length > 0) {
        setInstrumentoId(String(instLiq[0].id));
      }
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el panel de Reparto de Utilidades."
      );
    } finally {
      setCargando(false);
    }
  }, [instrumentoId]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar);

  const sumaPct = useMemo(
    () => socios.reduce((acc, s) => acc + (parseFloat(s.porcentaje) || 0), 0),
    [socios]
  );
  const montoNum = Math.max(0, parseFloat(montoTotal) || 0);

  const manejarReparto = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setExito(null);

    if (montoNum <= 0) {
      setError("Indica un monto total a repartir mayor a 0.");
      return;
    }
    if (!instrumentoId) {
      setError("Selecciona la caja o banco de salida.");
      return;
    }
    if (Math.abs(sumaPct - 100) > 0.02) {
      setError(`La suma de porcentajes debe ser 100% (actual: ${sumaPct.toFixed(2)}%).`);
      return;
    }

    setEnviando(true);
    try {
      const resp = await solicitarApi<{
        monto_total_usd: number;
        desglose: { socio: string; monto_usd: number }[];
      }>("/api/contabilidad/utilidades/repartir", {
        method: "POST",
        body: JSON.stringify({
          monto_total_usd: montoNum,
          instrumento_pago_id: Number(instrumentoId),
          fecha,
          referencia: referencia.trim(),
          descripcion: descripcion.trim(),
          socios: socios.map((s) => ({
            nombre: s.nombre.trim(),
            porcentaje: parseFloat(s.porcentaje) || 0,
          })),
        }),
      });
      setExito(
        `Reparto de ${formatearUsd(resp.monto_total_usd)} contabilizado correctamente entre ${resp.desglose.length} socios.`
      );
      setMontoTotal("");
      setReferencia("");
      setDescripcion("");
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar el reparto de utilidades."
      );
    } finally {
      setEnviando(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-black text-[#000814] flex items-center gap-2">
          <Award className="h-6 w-6 text-[#003566]" />
          Reparto de Utilidades y Dividendos
        </h1>
        <p className="text-sm text-slate-500">
          Distribución proporcional de utilidades entre socios con egreso real en Tesorería y asiento contable automático (3.2.01 vs 1.1.01).
        </p>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-semibold text-red-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-700">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {/* KPIs de Patrimonio */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="rounded-2xl bg-gradient-to-br from-[#001D3D] to-[#003566] p-5 text-white">
          <p className="text-[11px] font-bold uppercase tracking-wider text-sky-200">
            Utilidad Disponible (3.2.01)
          </p>
          <p className="mt-2 text-2xl font-black cifra-tabular">
            {formatearUsd(datos?.utilidad_disponible_usd ?? 0)}
          </p>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-5">
          <p className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
            Capital Social (3.1.01)
          </p>
          <p className="mt-2 text-2xl font-black text-[#001D3D] cifra-tabular">
            {formatearUsd(datos?.capital_social_usd ?? 0)}
          </p>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-5">
          <p className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
            Patrimonio Total
          </p>
          <p className="mt-2 text-2xl font-black text-emerald-700 cifra-tabular">
            {formatearUsd(datos?.patrimonio_total_usd ?? 0)}
          </p>
        </div>
      </div>

      {/* Formulario de Reparto */}
      {esAdmin && (
        <form
          onSubmit={manejarReparto}
          className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-black text-[#001D3D] flex items-center gap-2">
              <Wallet className="h-4 w-4 text-[#003566]" />
              Registrar Reparto de Utilidades
            </h2>
            <span
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
                Math.abs(sumaPct - 100) <= 0.02
                  ? "bg-emerald-100 text-emerald-800"
                  : "bg-amber-100 text-amber-800"
              }`}
            >
              Suma participación: {sumaPct.toFixed(2)}%
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
            <div>
              <label className="block text-[11px] font-bold uppercase text-slate-600 mb-1">
                Monto Total a Repartir (USD) *
              </label>
              <input
                type="number"
                step="0.01"
                min="0.01"
                required
                value={montoTotal}
                onChange={(e) => setMontoTotal(e.target.value)}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-bold"
              />
            </div>
            <div>
              <label className="block text-[11px] font-bold uppercase text-slate-600 mb-1">
                Caja / Banco de Salida *
              </label>
              <select
                required
                value={instrumentoId}
                onChange={(e) => setInstrumentoId(e.target.value)}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-bold bg-white"
              >
                {instrumentos.map((i) => (
                  <option key={i.id} value={String(i.id)}>
                    {i.nombre} ({i.moneda})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-bold uppercase text-slate-600 mb-1">
                Fecha
              </label>
              <input
                type="date"
                value={fecha}
                onChange={(e) => setFecha(e.target.value)}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] font-bold uppercase text-slate-600 mb-1">
                Referencia / Nota
              </label>
              <input
                type="text"
                value={descripcion}
                onChange={(e) => setDescripcion(e.target.value)}
                placeholder="Ej. Utilidades Noviembre"
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs"
              />
            </div>
          </div>

          <div className="space-y-2 border-t border-slate-100 pt-3">
            <div className="flex items-center justify-between">
              <span className="text-xs font-bold text-[#001D3D]">
                Distribución por Socio
              </span>
              <button
                type="button"
                onClick={() =>
                  setSocios((prev) => [...prev, { nombre: "", porcentaje: "0" }])
                }
                className="inline-flex items-center gap-1 rounded-lg bg-[#EDF3FA] px-2.5 py-1 text-xs font-bold text-[#003566] cursor-pointer"
              >
                <Plus className="h-3.5 w-3.5" /> Agregar socio
              </button>
            </div>

            {socios.map((s, idx) => {
              const pct = parseFloat(s.porcentaje) || 0;
              const cuota = (montoNum * pct) / 100;
              return (
                <div
                  key={idx}
                  className="grid grid-cols-1 sm:grid-cols-12 gap-2 items-center rounded-xl border border-slate-200 bg-slate-50/70 p-2.5"
                >
                  <input
                    type="text"
                    required
                    placeholder="Nombre del socio"
                    value={s.nombre}
                    onChange={(e) =>
                      setSocios((prev) =>
                        prev.map((row, i) =>
                          i === idx ? { ...row, nombre: e.target.value } : row
                        )
                      )
                    }
                    className="sm:col-span-5 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-bold"
                  />
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    max="100"
                    required
                    value={s.porcentaje}
                    onChange={(e) =>
                      setSocios((prev) =>
                        prev.map((row, i) =>
                          i === idx ? { ...row, porcentaje: e.target.value } : row
                        )
                      )
                    }
                    className="sm:col-span-3 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-bold"
                  />
                  <div className="sm:col-span-3 text-right text-xs font-black text-[#003566] cifra-tabular">
                    {formatearUsd(cuota)}
                  </div>
                  <button
                    type="button"
                    onClick={() =>
                      setSocios((prev) =>
                        prev.length > 1 ? prev.filter((_, i) => i !== idx) : prev
                      )
                    }
                    className="sm:col-span-1 flex justify-center p-1.5 text-slate-400 hover:text-red-600 cursor-pointer"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              );
            })}
          </div>

          <div className="flex justify-end pt-2 border-t border-slate-100">
            <button
              type="submit"
              disabled={enviando}
              className="inline-flex items-center gap-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] disabled:opacity-50 px-5 py-2.5 text-xs font-bold text-white cursor-pointer"
            >
              {enviando && <Loader2 className="h-4 w-4 animate-spin" />}
              Confirmar Reparto de Utilidades
            </button>
          </div>
        </form>
      )}

      {/* Historial de Repartos y Aportes */}
      <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
        <div className="px-5 py-3.5 bg-slate-50 border-b border-slate-200">
          <h3 className="text-sm font-black text-[#001D3D]">
            Historial de Repartos y Aportes de Capital
          </h3>
        </div>
        {cargando ? (
          <div className="p-8 text-center text-xs text-slate-500 flex items-center justify-center gap-2">
            <Loader2 className="h-4 w-4 animate-spin" /> Cargando historial...
          </div>
        ) : !datos || datos.historial.length === 0 ? (
          <p className="p-8 text-center text-xs text-slate-500">
            Aún no se han registrado repartos de utilidades ni aportes de capital.
          </p>
        ) : (
          <table className="w-full text-xs text-left">
            <thead className="bg-slate-50 text-slate-500 uppercase">
              <tr>
                <th className="px-4 py-2.5">Fecha</th>
                <th className="px-4 py-2.5">Tipo</th>
                <th className="px-4 py-2.5">Caja / Banco</th>
                <th className="px-4 py-2.5">Detalle / Socio</th>
                <th className="px-4 py-2.5 text-right">Monto USD</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {datos.historial.map((h) => (
                <tr key={h.id}>
                  <td className="px-4 py-2.5">{h.fecha}</td>
                  <td className="px-4 py-2.5">
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                        h.tipo === "APORTE_CAPITAL"
                          ? "bg-emerald-100 text-emerald-800"
                          : "bg-sky-100 text-[#003566]"
                      }`}
                    >
                      {h.tipo === "APORTE_CAPITAL" ? "Aporte Capital" : "Dividendo"}
                    </span>
                  </td>
                  <td className="px-4 py-2.5">{h.instrumento}</td>
                  <td className="px-4 py-2.5 text-slate-700">{h.nota || h.referencia}</td>
                  <td className="px-4 py-2.5 text-right font-black cifra-tabular">
                    {formatearUsd(h.monto_usd)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
