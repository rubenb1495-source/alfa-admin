"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  DollarSign,
  RefreshCw,
  Save,
  Search,
  Tag,
} from "lucide-react";
import {
  extraerMensajeError,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";

interface GrupoPrecioEquipo {
  clave: string;
  marca: string;
  modelo: string;
  procesador: string;
  ram: string;
  almacenamiento: string;
  configuracion: string;
  categoria: string;
  cantidad: number;
  sin_precio: number;
  estados: Record<string, number>;
  sucursales: Record<string, number>;
  precio_min_usd: number;
  precio_max_usd: number;
  precio_uniforme_usd: number | null;
  costo_promedio_usd?: number;
  equipo_ids: number[];
  seriales_muestra: string[];
}

interface Props {
  sucursales: Sucursal[];
  verCostos: boolean;
  soloLectura?: boolean;
  alActualizar?: () => void;
}

const ESTADOS_ACTIVOS = [
  "LISTO",
  "POR_PREPARAR",
  "EN_PREPARACION",
  "EN_TRANSITO",
  "HOSPITAL",
  "RESERVADO",
];

export default function PanelPreciosPorModelo({
  sucursales,
  verCostos,
  soloLectura = false,
  alActualizar,
}: Props) {
  const [grupos, setGrupos] = useState<GrupoPrecioEquipo[]>([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  const [busqueda, setBusqueda] = useState("");
  const [filtroSucursal, setFiltroSucursal] = useState("");
  const [filtroEstado, setFiltroEstado] = useState("");
  const [soloSinPrecioFiltro, setSoloSinPrecioFiltro] = useState(false);
  const [soloAplicarSinPrecio, setSoloAplicarSinPrecio] = useState(false);

  // Borradores de nuevo precio por clave de grupo
  const [borradores, setBorradores] = useState<Record<string, string>>({});
  const [guardandoClave, setGuardandoClave] = useState<string | null>(null);
  const [guardandoTodos, setGuardandoTodos] = useState(false);

  const cargarGrupos = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (filtroSucursal) params.set("sucursal_id", filtroSucursal);
      if (filtroEstado) params.set("estado", filtroEstado);
      if (soloSinPrecioFiltro) params.set("solo_sin_precio", "true");
      const qs = params.toString() ? `?${params.toString()}` : "";
      const data = await solicitarApi<GrupoPrecioEquipo[]>(
        `/api/inventario/equipos/grupos-precio${qs}`
      );
      setGrupos(data);
    } catch (err) {
      setError(
        extraerMensajeError(
          err,
          "No se pudieron cargar los grupos por modelo y especificaciones."
        )
      );
    } finally {
      setCargando(false);
    }
  }, [filtroSucursal, filtroEstado, soloSinPrecioFiltro]);

  useEffect(() => {
    void cargarGrupos();
  }, [cargarGrupos]);

  const gruposFiltrados = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    if (!q) return grupos;
    return grupos.filter((g) => {
      const texto = [
        g.marca,
        g.modelo,
        g.procesador,
        g.ram,
        g.almacenamiento,
        g.configuracion,
        g.categoria,
        ...g.seriales_muestra,
      ]
        .join(" ")
        .toLowerCase();
      return texto.includes(q);
    });
  }, [grupos, busqueda]);

  const resumen = useMemo(() => {
    let totalEquipos = 0;
    let totalSinPrecio = 0;
    for (const g of gruposFiltrados) {
      totalEquipos += g.cantidad;
      totalSinPrecio += g.sin_precio;
    }
    return {
      totalGrupos: gruposFiltrados.length,
      totalEquipos,
      totalSinPrecio,
    };
  }, [gruposFiltrados]);

  const pendientesPorGuardar = useMemo(() => {
    return gruposFiltrados.filter((g) => {
      const val = (borradores[g.clave] ?? "").trim();
      if (!val) return false;
      const num = Number(val);
      return Number.isFinite(num) && num >= 0;
    });
  }, [gruposFiltrados, borradores]);

  const totalEquiposPendientes = useMemo(() => {
    return pendientesPorGuardar.reduce(
      (acc, g) => acc + (soloAplicarSinPrecio ? g.sin_precio : g.cantidad),
      0
    );
  }, [pendientesPorGuardar, soloAplicarSinPrecio]);

  const aplicarPrecioGrupo = async (grupo: GrupoPrecioEquipo) => {
    const raw = (borradores[grupo.clave] ?? "").trim();
    const precio = Number(raw);
    if (!raw || !Number.isFinite(precio) || precio < 0) {
      setError(`Escribe un precio válido en USD para ${grupo.modelo}.`);
      return;
    }
    setGuardandoClave(grupo.clave);
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<{
        ok: boolean;
        actualizados: number;
        precio_promo_usd: number;
      }>("/api/inventario/equipos/precio-masivo", {
        method: "PATCH",
        body: JSON.stringify({
          equipo_ids: grupo.equipo_ids,
          modelo: grupo.modelo,
          configuracion: grupo.configuracion,
          precio_promo_usd: precio,
          solo_sin_precio: soloAplicarSinPrecio,
          motivo: `Precio masivo por modelo/specs: ${grupo.modelo}`,
        }),
      });
      setBorradores((prev) => {
        const next = { ...prev };
        delete next[grupo.clave];
        return next;
      });
      setExito(
        `Precio actualizado a ${formatearUsd(res.precio_promo_usd)} en ${res.actualizados} equipo(s) de ${grupo.modelo}.`
      );
      await cargarGrupos();
      alActualizar?.();
    } catch (err) {
      setError(
        extraerMensajeError(
          err,
          `No se pudo actualizar el precio de ${grupo.modelo}.`
        )
      );
    } finally {
      setGuardandoClave(null);
    }
  };

  const aplicarTodosLosBorradores = async () => {
    if (pendientesPorGuardar.length === 0) return;
    setGuardandoTodos(true);
    setError(null);
    setExito(null);
    let totalActualizados = 0;
    let gruposOk = 0;
    const errores: string[] = [];
    const clavesGuardadas: string[] = [];

    for (const grupo of pendientesPorGuardar) {
      const precio = Number((borradores[grupo.clave] ?? "").trim());
      try {
        const res = await solicitarApi<{ actualizados: number }>(
          "/api/inventario/equipos/precio-masivo",
          {
            method: "PATCH",
            body: JSON.stringify({
              equipo_ids: grupo.equipo_ids,
              modelo: grupo.modelo,
              configuracion: grupo.configuracion,
              precio_promo_usd: precio,
              solo_sin_precio: soloAplicarSinPrecio,
              motivo: `Precio masivo en lote: ${grupo.modelo}`,
            }),
          }
        );
        totalActualizados += res.actualizados;
        gruposOk += 1;
        clavesGuardadas.push(grupo.clave);
      } catch (err) {
        errores.push(
          `${grupo.modelo}: ${extraerMensajeError(err, "Error al guardar")}`
        );
      }
    }

    if (clavesGuardadas.length > 0) {
      setBorradores((prev) => {
        const next = { ...prev };
        for (const c of clavesGuardadas) delete next[c];
        return next;
      });
    }
    if (errores.length > 0) {
      setError(errores.join(" | "));
    }
    if (gruposOk > 0) {
      setExito(
        `Se aplicaron precios en ${gruposOk} grupo(s) (${totalActualizados} equipo(s) actualizados).`
      );
      await cargarGrupos();
      alActualizar?.();
    }
    setGuardandoTodos(false);
  };

  return (
    <div className="space-y-4">
      {/* Encabezado explicativo + KPIs */}
      <div className="bg-white rounded-2xl border border-[#003566]/30 p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <div className="p-2 rounded-xl bg-[#EDF3FA] text-[#003566]">
              <Tag className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-sm font-black text-[#001D3D]">
                Asignar Precios de Venta por Modelo y Especificaciones
              </h2>
              <p className="text-xs text-slate-500">
                Agrupa automáticamente todos los equipos activos (excluyendo vendidos y cementerio) con el mismo modelo, procesador, RAM, almacenamiento y características para fijar el precio Promo USD de una sola vez.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => void cargarGrupos()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 bg-[#F6F6F6] hover:bg-slate-200 text-xs font-bold text-[#001D3D] cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${cargando ? "animate-spin" : ""}`} />
            Actualizar
          </button>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
          <div className="rounded-xl bg-[#F6F6F6] px-3.5 py-2.5 border border-slate-200/70">
            <p className="text-[11px] font-bold uppercase text-slate-500">
              Modelos / Configuraciones
            </p>
            <p className="text-lg font-black text-[#001D3D]">
              {resumen.totalGrupos}
            </p>
          </div>
          <div className="rounded-xl bg-[#F6F6F6] px-3.5 py-2.5 border border-slate-200/70">
            <p className="text-[11px] font-bold uppercase text-slate-500">
              Equipos Activos en Grupos
            </p>
            <p className="text-lg font-black text-[#001D3D]">
              {resumen.totalEquipos} uds.
            </p>
          </div>
          <div
            className={`rounded-xl px-3.5 py-2.5 border ${
              resumen.totalSinPrecio > 0
                ? "bg-amber-50 border-amber-200"
                : "bg-emerald-50 border-emerald-200"
            }`}
          >
            <p
              className={`text-[11px] font-bold uppercase ${
                resumen.totalSinPrecio > 0
                  ? "text-amber-700"
                  : "text-emerald-700"
              }`}
            >
              Equipos Sin Precio ($0)
            </p>
            <p
              className={`text-lg font-black ${
                resumen.totalSinPrecio > 0
                  ? "text-amber-800"
                  : "text-emerald-800"
              }`}
            >
              {resumen.totalSinPrecio} uds.
            </p>
          </div>
        </div>
      </div>

      {/* Filtros */}
      <div className="bg-white p-4 rounded-2xl border border-slate-200 grid grid-cols-1 md:grid-cols-5 gap-3 items-center">
        <div className="md:col-span-2 relative">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={busqueda}
            onChange={(e) => setBusqueda(e.target.value)}
            placeholder="Buscar modelo, CPU, RAM, disco o característica..."
            className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 text-sm"
          />
        </div>
        <select
          value={filtroSucursal}
          onChange={(e) => setFiltroSucursal(e.target.value)}
          className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
        >
          <option value="">Todas las sucursales</option>
          {sucursales.map((s) => (
            <option key={s.id} value={s.id}>
              {s.nombre}
            </option>
          ))}
        </select>
        <select
          value={filtroEstado}
          onChange={(e) => setFiltroEstado(e.target.value)}
          className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
        >
          <option value="">Todos los estados activos</option>
          {ESTADOS_ACTIVOS.map((est) => (
            <option key={est} value={est}>
              {est}
            </option>
          ))}
        </select>
        <div className="flex flex-col gap-1">
          <label className="flex items-center gap-2 text-xs font-bold text-slate-700 cursor-pointer">
            <input
              type="checkbox"
              checked={soloSinPrecioFiltro}
              onChange={(e) => setSoloSinPrecioFiltro(e.target.checked)}
            />
            Ver solo sin precio ($0)
          </label>
          <label className="flex items-center gap-2 text-xs font-semibold text-slate-500 cursor-pointer">
            <input
              type="checkbox"
              checked={soloAplicarSinPrecio}
              onChange={(e) => setSoloAplicarSinPrecio(e.target.checked)}
            />
            No sobreescribir ya valorados
          </label>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2.5 p-3.5 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2.5 p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-sm text-emerald-700">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {/* Barra flotante cuando hay varios borradores escritos */}
      {pendientesPorGuardar.length > 0 && (
        <div className="bg-[#EDF3FA] border border-[#003566]/40 rounded-2xl p-3.5 flex flex-wrap items-center justify-between gap-3">
          <p className="text-xs font-black text-[#001D3D]">
            Tienes{" "}
            <span className="text-[#003566]">
              {pendientesPorGuardar.length} modelo(s)
            </span>{" "}
            listos para guardar ({totalEquiposPendientes} equipo(s) en total).
          </p>
          <button
            type="button"
            disabled={guardandoTodos}
            onClick={() => void aplicarTodosLosBorradores()}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] disabled:opacity-50 text-white text-xs font-black cursor-pointer"
          >
            <Save className="w-3.5 h-3.5" />
            {guardandoTodos
              ? "Aplicando precios..."
              : `Guardar todos (${pendientesPorGuardar.length} grupos)`}
          </button>
        </div>
      )}

      {/* Tabla de grupos */}
      <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
        {cargando ? (
          <div className="p-6 space-y-3">
            {[1, 2, 3, 4].map((i) => (
              <div
                key={i}
                className="h-14 rounded-xl bg-slate-100 animate-pulse"
              />
            ))}
          </div>
        ) : gruposFiltrados.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            No hay grupos de equipos que coincidan con los filtros actuales.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">Modelo y Especificaciones</th>
                  <th className="px-4 py-3 text-center">Unidades</th>
                  {verCostos && (
                    <th className="px-4 py-3 text-right">Costo Prom.</th>
                  )}
                  <th className="px-4 py-3 text-right">Precio Actual</th>
                  {!soloLectura && (
                    <th className="px-4 py-3 text-right w-[290px]">
                      Nuevo Precio Promo (USD)
                    </th>
                  )}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {gruposFiltrados.map((g) => {
                  const borrador = borradores[g.clave] ?? "";
                  const numBorrador = Number(borrador);
                  const tieneBorradorValido =
                    borrador.trim() !== "" &&
                    Number.isFinite(numBorrador) &&
                    numBorrador >= 0;
                  const cantObjetivo = soloAplicarSinPrecio
                    ? g.sin_precio
                    : g.cantidad;
                  const margenEst =
                    verCostos &&
                    tieneBorradorValido &&
                    g.costo_promedio_usd !== undefined &&
                    g.costo_promedio_usd > 0
                      ? numBorrador - g.costo_promedio_usd
                      : null;

                  return (
                    <tr key={g.clave} className="hover:bg-slate-50/70">
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap items-center gap-1.5">
                          {g.marca && (
                            <span className="text-xs font-bold uppercase text-slate-500">
                              {g.marca}
                            </span>
                          )}
                          <span className="font-bold text-[#001D3D]">
                            {g.modelo}
                          </span>
                          <span className="px-1.5 py-0.5 rounded bg-slate-100 text-[10px] font-bold text-slate-600">
                            {g.categoria}
                          </span>
                        </div>
                        <div className="flex flex-wrap gap-1.5 mt-1">
                          {g.procesador && (
                            <span className="px-2 py-0.5 rounded-md bg-blue-50 text-blue-800 text-[11px] font-semibold">
                              CPU: {g.procesador}
                            </span>
                          )}
                          {g.ram && (
                            <span className="px-2 py-0.5 rounded-md bg-violet-50 text-violet-800 text-[11px] font-semibold">
                              RAM: {g.ram}
                            </span>
                          )}
                          {g.almacenamiento && (
                            <span className="px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-800 text-[11px] font-semibold">
                              Disco: {g.almacenamiento}
                            </span>
                          )}
                        </div>
                        {g.configuracion && (
                          <p className="text-xs text-slate-500 mt-1">
                            {g.configuracion}
                          </p>
                        )}
                        <div className="flex flex-wrap gap-1 mt-1.5">
                          {Object.entries(g.estados).map(([est, cnt]) => (
                            <span
                              key={est}
                              className="px-1.5 py-0.5 rounded bg-slate-100 text-[10px] font-bold text-slate-600"
                            >
                              {est}: {cnt}
                            </span>
                          ))}
                        </div>
                      </td>

                      <td className="px-4 py-3 text-center">
                        <span className="inline-flex items-center justify-center px-2.5 py-1 rounded-full bg-[#001D3D] text-white text-xs font-black">
                          {g.cantidad} ud{g.cantidad === 1 ? "" : "s"}.
                        </span>
                        {g.sin_precio > 0 && (
                          <p className="text-[11px] font-bold text-amber-700 mt-1">
                            {g.sin_precio} sin precio
                          </p>
                        )}
                      </td>

                      {verCostos && (
                        <td className="px-4 py-3 text-right">
                          <span className="font-semibold text-slate-700">
                            {g.costo_promedio_usd !== undefined
                              ? formatearUsd(g.costo_promedio_usd)
                              : "—"}
                          </span>
                        </td>
                      )}

                      <td className="px-4 py-3 text-right">
                        {g.precio_uniforme_usd !== null ? (
                          <span className="font-black text-emerald-700">
                            {formatearUsd(g.precio_uniforme_usd)}
                          </span>
                        ) : g.precio_max_usd > 0 ? (
                          <div>
                            <span className="font-bold text-slate-800">
                              {formatearUsd(g.precio_min_usd)} –{" "}
                              {formatearUsd(g.precio_max_usd)}
                            </span>
                            <p className="text-[10px] text-amber-700 font-bold">
                              Precios mixtos
                            </p>
                          </div>
                        ) : (
                          <span className="inline-block px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 text-xs font-bold">
                            Sin precio ($0)
                          </span>
                        )}
                      </td>

                      {!soloLectura && (
                        <td className="px-4 py-3">
                          <div className="flex items-center justify-end gap-2">
                            <div className="relative w-28">
                              <DollarSign className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                              <input
                                type="number"
                                min="0"
                                step="0.01"
                                value={borrador}
                                onChange={(e) =>
                                  setBorradores((prev) => ({
                                    ...prev,
                                    [g.clave]: e.target.value,
                                  }))
                                }
                                onKeyDown={(e) => {
                                  if (e.key === "Enter" && tieneBorradorValido) {
                                    e.preventDefault();
                                    void aplicarPrecioGrupo(g);
                                  }
                                }}
                                placeholder={
                                  g.precio_uniforme_usd !== null
                                    ? String(g.precio_uniforme_usd)
                                    : "0.00"
                                }
                                className="w-full pl-7 pr-2 py-1.5 rounded-xl border border-slate-300 bg-white text-sm font-bold text-right text-[#001D3D]"
                              />
                            </div>
                            <button
                              type="button"
                              disabled={
                                !tieneBorradorValido ||
                                cantObjetivo === 0 ||
                                guardandoClave === g.clave ||
                                guardandoTodos
                              }
                              onClick={() => void aplicarPrecioGrupo(g)}
                              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-[#003566] hover:bg-[#001D3D] disabled:opacity-40 text-white text-xs font-bold whitespace-nowrap cursor-pointer"
                            >
                              <Save className="w-3.5 h-3.5" />
                              {guardandoClave === g.clave
                                ? "..."
                                : `Aplicar (${cantObjetivo})`}
                            </button>
                          </div>
                          {margenEst !== null && (
                            <p
                              className={`text-[11px] font-bold text-right mt-1 ${
                                margenEst >= 0
                                  ? "text-emerald-700"
                                  : "text-red-600"
                              }`}
                            >
                              Margen est.: {margenEst >= 0 ? "+" : ""}
                              {formatearUsd(margenEst)}
                            </p>
                          )}
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

