"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  ArrowUpDown,
  BarChart3,
  Download,
  Loader2,
  Maximize2,
  Minimize2,
  RefreshCw,
  Settings2,
  Target,
  TrendingUp,
  Trophy,
  Users,
  X,
} from "lucide-react";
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

const URL_BASE_API =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  process.env.NEXT_PUBLIC_URL_API_PYTHON?.replace(/\/+$/, "") ||
  "http://localhost:8000";

type PeriodoPreset = "hoy" | "semana" | "mes" | "personalizado";
type ColumnaOrden =
  | "nombre"
  | "equipo_nombre"
  | "cantidad_ventas"
  | "unidades"
  | "vendido_usd"
  | "meta_usd"
  | "cumplimiento_pct"
  | "comision_usd";

interface EquipoResumen {
  equipo_id: number;
  nombre: string;
  vendido_usd: number;
  meta_usd: number;
  cumplimiento_pct: number;
  faltante_usd: number;
  cantidad_ventas: number;
  unidades: number;
  cantidad_asesores: number;
  comisiones_usd: number;
}

interface AsesorResumen {
  asesor_id: number;
  nombre: string;
  rol: string;
  equipo_id: number | null;
  equipo_nombre: string;
  sucursal_id: number | null;
  sucursal_nombre: string;
  cantidad_ventas: number;
  unidades: number;
  vendido_usd: number;
  meta_usd: number;
  cumplimiento_pct: number;
  faltante_usd: number;
  comision_propia_usd?: number;
  porcentaje_liderazgo?: number;
  base_liderazgo_usd?: number;
  comision_liderazgo_usd?: number;
  comision_usd: number;
  ventas_pasillo: number;
  ventas_lead: number;
}

interface DashboardVivoResp {
  kpis: {
    total_vendido_usd: number;
    meta_global_usd: number;
    cumplimiento_pct: number;
    faltante_usd: number;
    cantidad_ventas: number;
    unidades_vendidas: number;
    ticket_promedio_usd: number;
    comisiones_totales_usd: number;
    actualizado_a: string;
    fecha_inicio: string;
    fecha_fin: string;
    es_vista_hoy: boolean;
  };
  equipos: EquipoResumen[];
  asesores: AsesorResumen[];
  serie_temporal: {
    etiqueta: string;
    vendido_usd: number;
    cantidad_ventas: number;
  }[];
  filtros_disponibles: {
    equipos: { id: number; nombre: string }[];
    sucursales: { id: number; nombre: string }[];
    asesores: { id: number; nombre: string }[];
  };
}

interface EquiposMetasResp {
  equipos: {
    id: number;
    nombre: string;
    meta_mensual_usd: number;
    meta_diaria_usd: number;
    activo: boolean;
  }[];
  asesores: {
    usuario_id: number;
    nombre: string;
    rol: string;
    sucursal_nombre: string;
    equipo_venta_id: number | null;
    meta_mensual_usd: number;
  }[];
}

function colorBarra(pct: number): string {
  if (pct >= 100) return "bg-emerald-500";
  if (pct >= 70) return "bg-amber-500";
  return "bg-red-500";
}

function badgeColor(pct: number): string {
  if (pct >= 100) return "bg-emerald-100 text-emerald-800 border-emerald-200";
  if (pct >= 70) return "bg-amber-100 text-amber-900 border-amber-200";
  return "bg-red-100 text-red-800 border-red-200";
}

function calcularRango(preset: PeriodoPreset): { inicio: string; fin: string } {
  const hoyStr = fechaHoyCaracas();
  const [y, m, d] = hoyStr.split("-").map(Number);
  const dt = new Date(y, m - 1, d);

  if (preset === "hoy") {
    return { inicio: hoyStr, fin: hoyStr };
  }
  if (preset === "semana") {
    const day = dt.getDay(); // 0=dom, 1=lun...
    const diff = day === 0 ? 6 : day - 1;
    const lun = new Date(dt);
    lun.setDate(dt.getDate() - diff);
    const iniStr = `${lun.getFullYear()}-${String(lun.getMonth() + 1).padStart(2, "0")}-${String(lun.getDate()).padStart(2, "0")}`;
    return { inicio: iniStr, fin: hoyStr };
  }
  const iniMes = `${y}-${String(m).padStart(2, "0")}-01`;
  return { inicio: iniMes, fin: hoyStr };
}

export default function PaginaVentasEnVivo() {
  const { usuario } = usarSesion();
  const puedeVer =
    usuario &&
    (esRolAdministrativo(usuario.rol) ||
      usuario.rol === "DIRECTOR" ||
      usuario.rol === "LIDER_VENTAS");
  const puedeEditarMetas =
    usuario &&
    (esRolAdministrativo(usuario.rol) || usuario.rol === "LIDER_VENTAS");

  const rangoInicial = useMemo(() => calcularRango("mes"), []);
  const [periodo, setPeriodo] = useState<PeriodoPreset>("mes");
  const [fechaInicio, setFechaInicio] = useState(rangoInicial.inicio);
  const [fechaFin, setFechaFin] = useState(rangoInicial.fin);
  const [equipoId, setEquipoId] = useState("");
  const [sucursalId, setSucursalId] = useState("");
  const [asesorId, setAsesorId] = useState("");
  const [agruparPorEquipo, setAgruparPorEquipo] = useState(true);
  const [ordenCol, setOrdenCol] = useState<ColumnaOrden>("vendido_usd");
  const [ordenAsc, setOrdenAsc] = useState(false);

  const [data, setData] = useState<DashboardVivoResp | null>(null);
  const [cargando, setCargando] = useState(true);
  const [refrescando, setRefrescando] = useState(false);
  const [descargandoExcel, setDescargandoExcel] = useState(false);
  const [modoTv, setModoTv] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Modal Configurar Metas
  const [modalMetas, setModalMetas] = useState(false);
  const [metasForm, setMetasForm] = useState<EquiposMetasResp | null>(null);
  const [guardandoMetas, setGuardandoMetas] = useState(false);

  const construirQuery = useCallback(() => {
    const sp = new URLSearchParams();
    if (fechaInicio) sp.set("fecha_inicio", fechaInicio);
    if (fechaFin) sp.set("fecha_fin", fechaFin);
    if (equipoId) sp.set("equipo_id", equipoId);
    if (sucursalId) sp.set("sucursal_id", sucursalId);
    if (asesorId) sp.set("asesor_id", asesorId);
    return sp.toString();
  }, [fechaInicio, fechaFin, equipoId, sucursalId, asesorId]);

  const cargarDatos = useCallback(
    async (silencioso = false) => {
      if (!puedeVer) {
        setCargando(false);
        return;
      }
      if (!silencioso) setCargando(true);
      else setRefrescando(true);
      setError(null);
      try {
        const qs = construirQuery();
        const res = await solicitarApi<DashboardVivoResp>(
          `/api/ventas/dashboard-vivo${qs ? `?${qs}` : ""}`
        );
        setData(res);
      } catch (err) {
        setError(
          err instanceof ErrorApi
            ? err.message
            : "No se pudieron cargar los datos de ventas en vivo."
        );
      } finally {
        setCargando(false);
        setRefrescando(false);
      }
    },
    [puedeVer, construirQuery]
  );

  useEffect(() => {
    void cargarDatos(false);
  }, [cargarDatos]);

  usarAutoRefresco(() => cargarDatos(true), { deshabilitado: !puedeVer });

  // Auto-polling cada 20 segundos sin perder filtros activos
  useEffect(() => {
    if (!puedeVer) return;
    const timer = setInterval(() => {
      void cargarDatos(true);
    }, 20000);
    return () => clearInterval(timer);
  }, [puedeVer, cargarDatos]);

  const cambiarPeriodo = (p: PeriodoPreset) => {
    setPeriodo(p);
    if (p !== "personalizado") {
      const r = calcularRango(p);
      setFechaInicio(r.inicio);
      setFechaFin(r.fin);
    }
  };

  const toggleModoTv = () => {
    const nuevo = !modoTv;
    setModoTv(nuevo);
    if (typeof document !== "undefined") {
      if (nuevo && document.documentElement.requestFullscreen) {
        void document.documentElement.requestFullscreen().catch(() => {});
      } else if (!nuevo && document.fullscreenElement && document.exitFullscreen) {
        void document.exitFullscreen().catch(() => {});
      }
    }
  };

  const descargarExcel = async () => {
    setDescargandoExcel(true);
    setError(null);
    try {
      const qs = construirQuery();
      const token = obtenerToken();
      const resp = await fetch(
        `${URL_BASE_API}/api/ventas/reporte-excel${qs ? `?${qs}` : ""}`,
        { headers: token ? { Authorization: `Bearer ${token}` } : {} }
      );
      if (!resp.ok) throw new Error("No se pudo generar el archivo Excel.");
      const blob = await resp.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `reporte_ventas_comisiones_${fechaHoyCaracas()}.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Error descargando el Excel."
      );
    } finally {
      setDescargandoExcel(false);
    }
  };

  const abrirModalMetas = async () => {
    try {
      const res = await solicitarApi<EquiposMetasResp>("/api/ventas/equipos-metas");
      setMetasForm(res);
      setModalMetas(true);
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudieron cargar las metas."
      );
    }
  };

  const guardarMetas = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!metasForm) return;
    setGuardandoMetas(true);
    try {
      await solicitarApi("/api/ventas/equipos-metas", {
        method: "PUT",
        body: JSON.stringify({
          equipos: metasForm.equipos.map((eq) => ({
            id: eq.id,
            nombre: eq.nombre,
            meta_mensual_usd: Number(eq.meta_mensual_usd || 0),
            meta_diaria_usd: Number(eq.meta_diaria_usd || 0),
            activo: eq.activo,
          })),
          asesores: metasForm.asesores.map((a) => ({
            usuario_id: a.usuario_id,
            equipo_venta_id: a.equipo_venta_id,
            meta_mensual_usd: Number(a.meta_mensual_usd || 0),
          })),
        }),
      });
      setModalMetas(false);
      await cargarDatos(true);
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "Error al guardar metas."
      );
    } finally {
      setGuardandoMetas(false);
    }
  };

  const asesoresOrdenados = useMemo(() => {
    if (!data) return [];
    const copia = [...data.asesores];
    copia.sort((a, b) => {
      const va = a[ordenCol];
      const vb = b[ordenCol];
      if (typeof va === "string" && typeof vb === "string") {
        return ordenAsc ? va.localeCompare(vb) : vb.localeCompare(va);
      }
      return ordenAsc
        ? Number(va || 0) - Number(vb || 0)
        : Number(vb || 0) - Number(va || 0);
    });
    return copia;
  }, [data, ordenCol, ordenAsc]);

  const gruposTabla = useMemo(() => {
    if (!agruparPorEquipo) {
      return [{ equipo: "Todos los Asesores", items: asesoresOrdenados }];
    }
    const map = new Map<string, AsesorResumen[]>();
    for (const a of asesoresOrdenados) {
      const key = a.equipo_nombre || "Sin Equipo";
      if (!map.has(key)) map.set(key, []);
      map.get(key)!.push(a);
    }
    return Array.from(map.entries()).map(([equipo, items]) => ({ equipo, items }));
  }, [asesoresOrdenados, agruparPorEquipo]);

  const alternarOrden = (col: ColumnaOrden) => {
    if (ordenCol === col) setOrdenAsc((v) => !v);
    else {
      setOrdenCol(col);
      setOrdenAsc(false);
    }
  };

  if (!puedeVer) {
    return (
      <div className="p-8 rounded-2xl bg-red-50 border border-red-200 text-red-800 text-sm font-bold">
        Acceso restringido. Esta pantalla es exclusiva para Dirección, Administración, Director y Líder de Ventas.
      </div>
    );
  }

  const maxVendidoAsesor = Math.max(
    1,
    ...(data?.asesores.map((a) => Math.max(a.vendido_usd, a.meta_usd)) || [1])
  );
  const maxSerie = Math.max(
    1,
    ...(data?.serie_temporal.map((s) => s.vendido_usd) || [1])
  );

  return (
    <div
      className={
        modoTv
          ? "fixed inset-0 z-50 bg-slate-950 text-white overflow-y-auto p-6 sm:p-8 space-y-6"
          : "space-y-6"
      }
    >
      {/* Encabezado EN VIVO + Acciones */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-emerald-500/15 border border-emerald-500/40 text-emerald-600 text-[11px] font-black tracking-wider">
              <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
              EN VIVO · 20s
            </span>
            {data?.kpis.actualizado_a && (
              <span className={`text-xs ${modoTv ? "text-slate-400" : "text-slate-500"}`}>
                Actualizado:{" "}
                {new Date(data.kpis.actualizado_a).toLocaleTimeString("es-VE")}
              </span>
            )}
          </div>
          <h1
            className={`font-black tracking-tight mt-1 ${
              modoTv ? "text-3xl sm:text-4xl text-white" : "text-2xl text-[#001D3D]"
            }`}
          >
            Pantalla de Ventas en Vivo · Equipos y Metas
          </h1>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void cargarDatos(true)}
            disabled={refrescando}
            className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-bold cursor-pointer border ${
              modoTv
                ? "border-slate-700 bg-slate-900 text-slate-200 hover:bg-slate-800"
                : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
            }`}
          >
            <RefreshCw className={`w-3.5 h-3.5 ${refrescando ? "animate-spin" : ""}`} />
            Refrescar
          </button>

          {puedeEditarMetas && !modoTv && (
            <button
              type="button"
              onClick={() => void abrirModalMetas()}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-[#003566] bg-[#EDF3FA] hover:bg-[#dce8f7] text-[#003566] text-xs font-black cursor-pointer"
            >
              <Settings2 className="w-3.5 h-3.5" />
              Configurar Metas
            </button>
          )}

          {!modoTv && (
            <button
              type="button"
              disabled={descargandoExcel}
              onClick={() => void descargarExcel()}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-black cursor-pointer disabled:opacity-50"
            >
              <Download className="w-3.5 h-3.5" />
              {descargandoExcel ? "Generando..." : "Descargar Reporte Excel (.xlsx)"}
            </button>
          )}

          <button
            type="button"
            onClick={toggleModoTv}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-black cursor-pointer"
          >
            {modoTv ? (
              <>
                <Minimize2 className="w-3.5 h-3.5" />
                Salir Modo TV
              </>
            ) : (
              <>
                <Maximize2 className="w-3.5 h-3.5" />
                Modo Pantalla Completa (TV)
              </>
            )}
          </button>
        </div>
      </div>

      {/* Filtros (compactos fuera de Modo TV) */}
      {!modoTv && (
        <div className="rounded-2xl bg-white border border-slate-200 p-4 flex flex-wrap items-end gap-3">
          <div className="flex items-center gap-1.5">
            {(
              [
                ["hoy", "Hoy"],
                ["semana", "Esta Semana"],
                ["mes", "Este Mes"],
                ["personalizado", "Rango"],
              ] as const
            ).map(([val, lbl]) => (
              <button
                key={val}
                type="button"
                onClick={() => cambiarPeriodo(val)}
                className={`px-3 py-1.5 rounded-xl text-xs font-bold cursor-pointer ${
                  periodo === val
                    ? "bg-[#003566] text-white"
                    : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                }`}
              >
                {lbl}
              </button>
            ))}
          </div>

          {periodo === "personalizado" && (
            <>
              <div>
                <label className="block text-[10px] font-bold uppercase text-slate-500">
                  Desde
                </label>
                <input
                  type="date"
                  value={fechaInicio}
                  onChange={(e) => setFechaInicio(e.target.value)}
                  className="px-2.5 py-1.5 rounded-xl border border-slate-300 text-xs"
                />
              </div>
              <div>
                <label className="block text-[10px] font-bold uppercase text-slate-500">
                  Hasta
                </label>
                <input
                  type="date"
                  value={fechaFin}
                  onChange={(e) => setFechaFin(e.target.value)}
                  className="px-2.5 py-1.5 rounded-xl border border-slate-300 text-xs"
                />
              </div>
            </>
          )}

          <select
            value={equipoId}
            onChange={(e) => setEquipoId(e.target.value)}
            className="px-3 py-1.5 rounded-xl border border-slate-300 text-xs bg-white"
          >
            <option value="">Todos los Equipos</option>
            {(data?.filtros_disponibles.equipos || []).map((eq) => (
              <option key={eq.id} value={eq.id}>
                {eq.nombre}
              </option>
            ))}
          </select>

          <select
            value={sucursalId}
            onChange={(e) => setSucursalId(e.target.value)}
            className="px-3 py-1.5 rounded-xl border border-slate-300 text-xs bg-white"
          >
            <option value="">Todas las Sedes</option>
            {(data?.filtros_disponibles.sucursales || []).map((s) => (
              <option key={s.id} value={s.id}>
                {s.nombre}
              </option>
            ))}
          </select>

          <select
            value={asesorId}
            onChange={(e) => setAsesorId(e.target.value)}
            className="px-3 py-1.5 rounded-xl border border-slate-300 text-xs bg-white"
          >
            <option value="">Todos los Asesores</option>
            {(data?.filtros_disponibles.asesores || []).map((a) => (
              <option key={a.id} value={a.id}>
                {a.nombre}
              </option>
            ))}
          </select>

          <label className="inline-flex items-center gap-1.5 text-xs font-bold text-slate-700 ml-auto cursor-pointer">
            <input
              type="checkbox"
              checked={agruparPorEquipo}
              onChange={(e) => setAgruparPorEquipo(e.target.checked)}
            />
            Agrupar por Equipo
          </label>
        </div>
      )}

      {error && (
        <div className="p-3.5 rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs font-bold">
          {error}
        </div>
      )}

      {cargando && !data ? (
        <div className="p-16 flex items-center justify-center gap-2 text-slate-500">
          <Loader2 className="w-5 h-5 animate-spin" />
          Cargando ventas en vivo...
        </div>
      ) : data ? (
        <>
          {/* KPIs Globales */}
          <div className="grid grid-cols-2 lg:grid-cols-5 gap-4">
            {[
              {
                titulo: "Total Vendido",
                valor: formatearUsd(data.kpis.total_vendido_usd),
                sub: `Meta: ${formatearUsd(data.kpis.meta_global_usd)}`,
                acento: "text-emerald-600",
              },
              {
                titulo: "Cumplimiento Global",
                valor: `${data.kpis.cumplimiento_pct.toFixed(1)}%`,
                sub: `Faltante: ${formatearUsd(data.kpis.faltante_usd)}`,
                acento:
                  data.kpis.cumplimiento_pct >= 100
                    ? "text-emerald-600"
                    : data.kpis.cumplimiento_pct >= 70
                    ? "text-amber-500"
                    : "text-red-500",
              },
              {
                titulo: "Ventas / Unidades",
                valor: `${data.kpis.cantidad_ventas}`,
                sub: `${data.kpis.unidades_vendidas} unidades vendidas`,
                acento: modoTv ? "text-sky-400" : "text-[#003566]",
              },
              {
                titulo: "Ticket Promedio",
                valor: formatearUsd(data.kpis.ticket_promedio_usd),
                sub: `${data.kpis.fecha_inicio} → ${data.kpis.fecha_fin}`,
                acento: modoTv ? "text-white" : "text-slate-900",
              },
              {
                titulo: "Comisiones Estimadas",
                valor: formatearUsd(data.kpis.comisiones_totales_usd),
                sub: "Reglas vigentes Pasillo / Lead",
                acento: modoTv ? "text-amber-400" : "text-amber-700",
              },
            ].map((k) => (
              <div
                key={k.titulo}
                className={`rounded-2xl border p-4 ${
                  modoTv
                    ? "bg-slate-900 border-slate-800"
                    : "bg-white border-slate-200"
                }`}
              >
                <p
                  className={`text-[11px] font-bold uppercase ${
                    modoTv ? "text-slate-400" : "text-slate-500"
                  }`}
                >
                  {k.titulo}
                </p>
                <p
                  className={`font-black tabular-nums mt-1 ${
                    modoTv ? "text-3xl" : "text-2xl"
                  } ${k.acento}`}
                >
                  {k.valor}
                </p>
                <p
                  className={`text-[11px] mt-1 ${
                    modoTv ? "text-slate-400" : "text-slate-500"
                  }`}
                >
                  {k.sub}
                </p>
              </div>
            ))}
          </div>

          {/* Tarjetas Comparativas Equipo 1 vs Equipo 2 */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {data.equipos.map((eq) => (
              <div
                key={eq.equipo_id}
                className={`rounded-2xl border p-5 space-y-3 ${
                  modoTv
                    ? "bg-slate-900 border-slate-800"
                    : "bg-white border-slate-200"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Trophy className="w-5 h-5 text-amber-500" />
                    <div>
                      <h2 className={modoTv ? "text-xl font-black" : "text-base font-black text-[#001D3D]"}>
                        {eq.nombre}
                      </h2>
                      <p className={`text-xs ${modoTv ? "text-slate-400" : "text-slate-500"}`}>
                        {eq.cantidad_asesores} asesores · {eq.cantidad_ventas} ventas · {eq.unidades} unid.
                      </p>
                    </div>
                  </div>
                  <span
                    className={`px-3 py-1 rounded-full border text-xs font-black tabular-nums ${badgeColor(
                      eq.cumplimiento_pct
                    )}`}
                  >
                    {eq.cumplimiento_pct.toFixed(1)}%
                  </span>
                </div>

                <div className="flex items-baseline justify-between tabular-nums">
                  <span className={modoTv ? "text-3xl font-black text-emerald-400" : "text-2xl font-black text-emerald-700"}>
                    {formatearUsd(eq.vendido_usd)}
                  </span>
                  <span className={`text-xs font-bold ${modoTv ? "text-slate-400" : "text-slate-500"}`}>
                    Meta: {formatearUsd(eq.meta_usd)} · Faltante: {formatearUsd(eq.faltante_usd)}
                  </span>
                </div>

                <div className={`w-full h-3 rounded-full overflow-hidden ${modoTv ? "bg-slate-800" : "bg-slate-100"}`}>
                  <div
                    className={`h-full transition-all duration-500 ${colorBarra(eq.cumplimiento_pct)}`}
                    style={{ width: `${Math.min(100, eq.cumplimiento_pct)}%` }}
                  />
                </div>
              </div>
            ))}
          </div>

          {/* Gráficos en Vivo */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {/* Gráfico 1: Ranking por Asesor vs Meta */}
            <div
              className={`rounded-2xl border p-5 space-y-3 ${
                modoTv ? "bg-slate-900 border-slate-800" : "bg-white border-slate-200"
              }`}
            >
              <div className="flex items-center gap-2">
                <BarChart3 className="w-4 h-4 text-sky-500" />
                <h3 className="text-sm font-black">
                  Ranking de Ventas por Asesor vs. Meta
                </h3>
              </div>
              <div className="space-y-2.5">
                {asesoresOrdenados.slice(0, 8).map((a) => {
                  const anchoVendido = Math.min(100, (a.vendido_usd / maxVendidoAsesor) * 100);
                  const anchoMeta = Math.min(100, (a.meta_usd / maxVendidoAsesor) * 100);
                  return (
                    <div key={a.asesor_id} className="space-y-1 text-xs">
                      <div className="flex justify-between gap-2 tabular-nums">
                        <span className="font-bold truncate">
                          {a.nombre}{" "}
                          <span className={modoTv ? "text-slate-400" : "text-slate-500"}>
                            ({a.equipo_nombre})
                          </span>
                        </span>
                        <span className="font-black shrink-0">
                          {formatearUsd(a.vendido_usd)} / {formatearUsd(a.meta_usd)} ({a.cumplimiento_pct.toFixed(0)}%)
                        </span>
                      </div>
                      <div className={`relative h-3 rounded-full overflow-hidden ${modoTv ? "bg-slate-800" : "bg-slate-100"}`}>
                        {anchoMeta > 0 && (
                          <div
                            className="absolute top-0 bottom-0 border-r-2 border-dashed border-slate-400 z-10"
                            style={{ left: `${anchoMeta}%` }}
                            title={`Meta: ${formatearUsd(a.meta_usd)}`}
                          />
                        )}
                        <div
                          className={`h-full ${colorBarra(a.cumplimiento_pct)}`}
                          style={{ width: `${anchoVendido}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
                {asesoresOrdenados.length === 0 && (
                  <p className="text-xs text-slate-400">Sin asesores para mostrar.</p>
                )}
              </div>
            </div>

            {/* Gráfico 2: Evolución de Ventas del Período */}
            <div
              className={`rounded-2xl border p-5 space-y-3 ${
                modoTv ? "bg-slate-900 border-slate-800" : "bg-white border-slate-200"
              }`}
            >
              <div className="flex items-center gap-2">
                <TrendingUp className="w-4 h-4 text-emerald-500" />
                <h3 className="text-sm font-black">
                  Evolución de Ventas ({data.kpis.es_vista_hoy ? "Por Hora" : "Por Día"})
                </h3>
              </div>
              {data.serie_temporal.length === 0 ? (
                <p className="text-xs text-slate-400 py-8 text-center">
                  Sin ventas registradas en el rango seleccionado.
                </p>
              ) : (
                <div className="flex items-end gap-2 h-44 pt-4 overflow-x-auto">
                  {data.serie_temporal.map((pt) => {
                    const hPct = Math.max(8, (pt.vendido_usd / maxSerie) * 100);
                    return (
                      <div
                        key={pt.etiqueta}
                        className="flex-1 min-w-[38px] flex flex-col items-center gap-1 h-full justify-end"
                      >
                        <span className="text-[10px] font-bold tabular-nums">
                          {formatearUsd(pt.vendido_usd)}
                        </span>
                        <div
                          className="w-full max-w-[36px] rounded-t-lg bg-[#003566] hover:bg-sky-600 transition-all"
                          style={{ height: `${hPct}%` }}
                          title={`${pt.etiqueta}: ${formatearUsd(pt.vendido_usd)} (${pt.cantidad_ventas} vtas)`}
                        />
                        <span className={`text-[10px] font-mono ${modoTv ? "text-slate-400" : "text-slate-500"}`}>
                          {pt.etiqueta.slice(-5)}
                        </span>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>

          {/* Tabla Dinámica Interactiva */}
          <div
            className={`rounded-2xl border overflow-hidden ${
              modoTv ? "bg-slate-900 border-slate-800" : "bg-white border-slate-200"
            }`}
          >
            <div
              className={`px-5 py-3.5 border-b flex items-center justify-between ${
                modoTv ? "border-slate-800 bg-slate-900" : "border-slate-200 bg-slate-50"
              }`}
            >
              <div className="flex items-center gap-2">
                <Users className="w-4 h-4 text-sky-500" />
                <h3 className="text-sm font-black">
                  Tabla Dinámica de Asesores y Comisiones
                </h3>
              </div>
              <span className={`text-xs ${modoTv ? "text-slate-400" : "text-slate-500"}`}>
                Clic en encabezados para ordenar
              </span>
            </div>
            <div className="overflow-x-auto">
              <table className={`w-full text-left tabular-nums ${modoTv ? "text-sm" : "text-xs"}`}>
                <thead
                  className={
                    modoTv
                      ? "bg-slate-800/80 text-slate-300 uppercase text-[11px]"
                      : "bg-slate-50 text-slate-500 uppercase text-[11px] border-b border-slate-200"
                  }
                >
                  <tr>
                    {(
                      [
                        ["nombre", "Asesor"],
                        ["equipo_nombre", "Equipo"],
                        ["cantidad_ventas", "Ventas"],
                        ["unidades", "Unid."],
                        ["vendido_usd", "Vendido USD"],
                        ["meta_usd", "Meta USD"],
                        ["cumplimiento_pct", "% Cumpl."],
                        ["comision_usd", "Comisión USD"],
                      ] as [ColumnaOrden, string][]
                    ).map(([col, lbl]) => (
                      <th key={col} className="px-4 py-3">
                        <button
                          type="button"
                          onClick={() => alternarOrden(col)}
                          className="inline-flex items-center gap-1 font-bold hover:underline cursor-pointer"
                        >
                          {lbl}
                          <ArrowUpDown className="w-3 h-3" />
                        </button>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className={modoTv ? "divide-y divide-slate-800" : "divide-y divide-slate-100"}>
                  {gruposTabla.map((g) => {
                    const subVentas = g.items.reduce((s, x) => s + x.cantidad_ventas, 0);
                    const subUnid = g.items.reduce((s, x) => s + x.unidades, 0);
                    const subVend = g.items.reduce((s, x) => s + x.vendido_usd, 0);
                    const subMeta = g.items.reduce((s, x) => s + x.meta_usd, 0);
                    const subCom = g.items.reduce((s, x) => s + x.comision_usd, 0);
                    const subPct = subMeta > 0 ? (subVend / subMeta) * 100 : 0;

                    return (
                      <React.Fragment key={g.equipo}>
                        {agruparPorEquipo && (
                          <tr className={modoTv ? "bg-slate-800/60 font-black" : "bg-[#EDF3FA]/70 font-black text-[#001D3D]"}>
                            <td className="px-4 py-2" colSpan={2}>
                              {g.equipo} ({g.items.length} asesores)
                            </td>
                            <td className="px-4 py-2">{subVentas}</td>
                            <td className="px-4 py-2">{subUnid}</td>
                            <td className="px-4 py-2">{formatearUsd(subVend)}</td>
                            <td className="px-4 py-2">{formatearUsd(subMeta)}</td>
                            <td className="px-4 py-2">{subPct.toFixed(1)}%</td>
                            <td className="px-4 py-2">{formatearUsd(subCom)}</td>
                          </tr>
                        )}
                        {g.items.map((a) => (
                          <tr key={a.asesor_id} className={modoTv ? "hover:bg-slate-800/40" : "hover:bg-slate-50"}>
                            <td className="px-4 py-2.5 font-bold">
                              {a.nombre}
                              <span className={`block text-[10px] font-normal ${modoTv ? "text-slate-400" : "text-slate-500"}`}>
                                {a.sucursal_nombre} · {a.ventas_pasillo}P / {a.ventas_lead}L
                              </span>
                            </td>
                            <td className="px-4 py-2.5">{a.equipo_nombre}</td>
                            <td className="px-4 py-2.5 font-semibold">{a.cantidad_ventas}</td>
                            <td className="px-4 py-2.5">{a.unidades}</td>
                            <td className="px-4 py-2.5 font-black text-emerald-600">
                              {formatearUsd(a.vendido_usd)}
                            </td>
                            <td className="px-4 py-2.5">{formatearUsd(a.meta_usd)}</td>
                            <td className="px-4 py-2.5">
                              <span
                                className={`px-2 py-0.5 rounded-full border text-[11px] font-black ${badgeColor(
                                  a.cumplimiento_pct
                                )}`}
                              >
                                {a.cumplimiento_pct.toFixed(1)}%
                              </span>
                            </td>
                            <td className="px-4 py-2.5 font-bold">
                              <span>{formatearUsd(a.comision_usd)}</span>
                              {(a.comision_liderazgo_usd || 0) > 0 && (
                                <span
                                  className={`block text-[10px] font-semibold ${
                                    modoTv ? "text-indigo-300" : "text-indigo-700"
                                  }`}
                                >
                                  Propia {formatearUsd(a.comision_propia_usd || 0)} + Lid.{" "}
                                  {a.porcentaje_liderazgo || 2}% ({formatearUsd(a.comision_liderazgo_usd || 0)})
                                </span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </React.Fragment>
                    );
                  })}
                  {/* Total General */}
                  <tr className={modoTv ? "bg-slate-800 font-black text-base" : "bg-[#003566] text-white font-black"}>
                    <td className="px-4 py-3" colSpan={2}>
                      TOTAL GENERAL
                    </td>
                    <td className="px-4 py-3">{data.kpis.cantidad_ventas}</td>
                    <td className="px-4 py-3">{data.kpis.unidades_vendidas}</td>
                    <td className="px-4 py-3">{formatearUsd(data.kpis.total_vendido_usd)}</td>
                    <td className="px-4 py-3">{formatearUsd(data.kpis.meta_global_usd)}</td>
                    <td className="px-4 py-3">{data.kpis.cumplimiento_pct.toFixed(1)}%</td>
                    <td className="px-4 py-3">{formatearUsd(data.kpis.comisiones_totales_usd)}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </>
      ) : null}

      {/* Modal Rápido: Configurar Metas de Equipos y Asesores */}
      {modalMetas && metasForm && (
        <div className="fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-2xl max-h-[90vh] overflow-y-auto rounded-2xl bg-white text-slate-900 shadow-2xl border border-slate-200">
            <div className="bg-[#003566] px-5 py-4 text-white flex items-center justify-between sticky top-0">
              <div className="flex items-center gap-2">
                <Target className="w-5 h-5 text-sky-300" />
                <h3 className="text-sm font-black">
                  Configurar Metas de Equipos y Asesores
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setModalMetas(false)}
                className="p-1 rounded-lg hover:bg-white/10 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={guardarMetas} className="p-5 space-y-5 text-xs">
              <div className="space-y-2.5">
                <h4 className="font-black uppercase text-slate-500">
                  Metas por Equipo de Venta
                </h4>
                {metasForm.equipos.map((eq, idx) => (
                  <div
                    key={eq.id}
                    className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 p-3 rounded-xl bg-slate-50 border border-slate-200"
                  >
                    <div>
                      <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                        Nombre Equipo
                      </label>
                      <input
                        type="text"
                        value={eq.nombre}
                        onChange={(e) => {
                          const copia = [...metasForm.equipos];
                          copia[idx] = { ...copia[idx], nombre: e.target.value };
                          setMetasForm({ ...metasForm, equipos: copia });
                        }}
                        className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white font-bold"
                      />
                    </div>
                    <div>
                      <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                        Meta Mensual (USD)
                      </label>
                      <input
                        type="number"
                        step="0.01"
                        min="0"
                        value={eq.meta_mensual_usd}
                        onChange={(e) => {
                          const copia = [...metasForm.equipos];
                          copia[idx] = { ...copia[idx], meta_mensual_usd: Number(e.target.value) };
                          setMetasForm({ ...metasForm, equipos: copia });
                        }}
                        className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                      />
                    </div>
                    <div>
                      <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                        Meta Diaria (USD)
                      </label>
                      <input
                        type="number"
                        step="0.01"
                        min="0"
                        value={eq.meta_diaria_usd}
                        onChange={(e) => {
                          const copia = [...metasForm.equipos];
                          copia[idx] = { ...copia[idx], meta_diaria_usd: Number(e.target.value) };
                          setMetasForm({ ...metasForm, equipos: copia });
                        }}
                        className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                      />
                    </div>
                  </div>
                ))}
              </div>

              <div className="space-y-2.5">
                <h4 className="font-black uppercase text-slate-500">
                  Asignación de Equipo y Meta por Asesor
                </h4>
                <div className="space-y-2 max-h-64 overflow-y-auto pr-1">
                  {metasForm.asesores.map((a, idx) => (
                    <div
                      key={a.usuario_id}
                      className="grid grid-cols-1 sm:grid-cols-3 gap-2 items-center p-2.5 rounded-xl border border-slate-200"
                    >
                      <div>
                        <p className="font-bold text-slate-900">{a.nombre}</p>
                        <p className="text-[10px] text-slate-500">{a.sucursal_nombre}</p>
                      </div>
                      <select
                        value={a.equipo_venta_id ?? ""}
                        onChange={(e) => {
                          const copia = [...metasForm.asesores];
                          copia[idx] = {
                            ...copia[idx],
                            equipo_venta_id: e.target.value ? Number(e.target.value) : null,
                          };
                          setMetasForm({ ...metasForm, asesores: copia });
                        }}
                        className="px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                      >
                        <option value="">Sin equipo</option>
                        {metasForm.equipos.map((eq) => (
                          <option key={eq.id} value={eq.id}>
                            {eq.nombre}
                          </option>
                        ))}
                      </select>
                      <input
                        type="number"
                        step="0.01"
                        min="0"
                        value={a.meta_mensual_usd}
                        onChange={(e) => {
                          const copia = [...metasForm.asesores];
                          copia[idx] = {
                            ...copia[idx],
                            meta_mensual_usd: Number(e.target.value),
                          };
                          setMetasForm({ ...metasForm, asesores: copia });
                        }}
                        placeholder="Meta mensual USD"
                        className="px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                      />
                    </div>
                  ))}
                </div>
              </div>

              <div className="flex justify-end gap-2 pt-2 border-t border-slate-200">
                <button
                  type="button"
                  onClick={() => setModalMetas(false)}
                  className="px-4 py-2 rounded-xl border border-slate-300 font-bold text-slate-700 cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardandoMetas}
                  className="px-4 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white font-black cursor-pointer disabled:opacity-50"
                >
                  {guardandoMetas ? "Guardando..." : "Guardar Metas"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
