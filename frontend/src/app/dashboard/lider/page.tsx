"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  Award,
  BarChart3,
  ClipboardList,
  Download,
  FileSpreadsheet,
  Loader2,
  PackageX,
  ShieldCheck,
  TrendingUp,
  Wrench,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import {
  ErrorApi,
  fechaHoyCaracas,
  formatearUsd,
  obtenerToken,
  solicitarApi,
} from "@/servicios/api";

import { usarAutoRefresco } from "@/lib/autoSync";
type TabLider = "comisiones" | "ranking" | "garantias" | "taller";

interface ComisionesResp {
  desde: string;
  hasta: string;
  totales: {
    cantidad_ventas: number;
    monto_total_usd: number;
    comision_total_usd: number;
    comision_liquidada_usd: number;
    comision_pendiente_usd: number;
    desglose_origen: Record<string, { cantidad: number; monto_usd: number }>;
  };
  por_asesor: Array<{
    asesor_id: number;
    nombre: string;
    rol: string;
    sucursal: string;
    cantidad_ventas: number;
    monto_total_usd: number;
    ventas_lead: number;
    monto_lead_usd: number;
    ventas_pasillo: number;
    monto_pasillo_usd: number;
    ventas_otros: number;
    monto_otros_usd: number;
    comision_acumulada_usd: number;
    comision_liquidada_usd: number;
    comision_pendiente_usd: number;
  }>;
  detalle: Array<{
    venta_id: number;
    numero_venta: string;
    fecha: string;
    asesor: string;
    cliente: string;
    sucursal: string;
    equipos: string;
    origen_venta: string;
    monto_usd: number;
    porcentaje_aplicado: number;
    comision_usd: number;
    estado_comision: string;
  }>;
  origenes_disponibles: string[];
  sucursales: Array<{ id: number; nombre: string }>;
  asesores: Array<{ id: number; nombre: string; rol: string }>;
}

interface RankingResp {
  desde: string;
  hasta: string;
  total_unidades: number;
  total_facturado_usd: number;
  items: Array<{
    ranking: number;
    producto: string;
    tipo: string;
    unidades_vendidas: number;
    participacion_pct: number;
    total_facturado_usd: number;
    stock_actual: number | null;
    alerta_stock: string;
  }>;
}

interface CasoItem {
  id: number;
  numero_caso: string;
  tipo: string;
  sucursal: string | null;
  cliente: string;
  serial_o_codigo: string;
  descripcion_equipo: string;
  falla_reportada: string;
  tecnico: string | null;
  estado: string;
  dias_abiertos: number;
  fecha_ingreso: string;
}

const URL_BASE_API =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  process.env.NEXT_PUBLIC_URL_API_PYTHON?.replace(/\/+$/, "") ||
  "http://localhost:8000";

export default function PaginaPanelLiderVentas() {
  const { usuario } = usarSesion();
  const [tab, setTab] = useState<TabLider>("comisiones");

  const hoy = fechaHoyCaracas();
  const inicioMes = `${hoy.slice(0, 7)}-01`;

  const [desde, setDesde] = useState(inicioMes);
  const [hasta, setHasta] = useState(hoy);
  const [sucursalId, setSucursalId] = useState("");
  const [asesorId, setAsesorId] = useState("");
  const [origenVenta, setOrigenVenta] = useState("");

  const [comisiones, setComisiones] = useState<ComisionesResp | null>(null);
  const [ranking, setRanking] = useState<RankingResp | null>(null);
  const [casos, setCasos] = useState<CasoItem[]>([]);
  const [filtroCasoGrupo, setFiltroCasoGrupo] = useState<"PENDIENTES" | "ENTREGADAS" | "TODAS">("PENDIENTES");

  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const rol = (usuario?.rol || "").toUpperCase();
  const permitido = ["DIRECCION", "ADMINISTRACION", "LIDER_VENTAS", "DIRECTOR"].includes(rol);

  const cargarDatos = useCallback(async () => {
    if (!permitido) return;
    setCargando(true);
    setError(null);
    try {
      if (tab === "comisiones") {
        const params = new URLSearchParams({ desde, hasta });
        if (sucursalId) params.set("sucursal_id", sucursalId);
        if (asesorId) params.set("asesor_id", asesorId);
        if (origenVenta) params.set("origen_venta", origenVenta);
        const data = await solicitarApi<ComisionesResp>(`/api/ventas/lider/comisiones?${params.toString()}`);
        setComisiones(data);
      } else if (tab === "ranking") {
        const params = new URLSearchParams({ desde, hasta });
        if (sucursalId) params.set("sucursal_id", sucursalId);
        const data = await solicitarApi<RankingResp>(`/api/ventas/lider/mas-vendidos?${params.toString()}`);
        setRanking(data);
      } else {
        const tipoCaso = tab === "garantias" ? "GARANTIA" : "SERVICIO";
        const params = new URLSearchParams({ tipo: tipoCaso });
        if (filtroCasoGrupo !== "TODAS") params.set("grupo_estado", filtroCasoGrupo);
        if (sucursalId) params.set("sucursal_id", sucursalId);
        const data = await solicitarApi<CasoItem[]>(`/api/taller/casos?${params.toString()}`);
        setCasos(Array.isArray(data) ? data : []);
      }
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudieron cargar los datos del panel.");
    } finally {
      setCargando(false);
    }
  }, [permitido, tab, desde, hasta, sucursalId, asesorId, origenVenta, filtroCasoGrupo]);

  useEffect(() => {
    void cargarDatos();
  }, [cargarDatos]);

  usarAutoRefresco(cargarDatos);

  async function exportarRankingExcel() {
    try {
      const token = obtenerToken();
      const params = new URLSearchParams({ desde, hasta });
      if (sucursalId) params.set("sucursal_id", sucursalId);
      const resp = await fetch(`${URL_BASE_API}/api/ventas/lider/mas-vendidos/excel?${params.toString()}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!resp.ok) throw new Error();
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `ranking_mas_vendidos_${desde}_${hasta}.xlsx`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      setError("No se pudo exportar el Excel del ranking.");
    }
  }

  if (!permitido) {
    return (
      <div className="mx-auto mt-10 max-w-lg rounded-2xl border border-red-200 bg-white p-8 text-center">
        <ShieldCheck className="mx-auto mb-3 h-10 w-10 text-red-500" />
        <h2 className="text-lg font-bold text-slate-900">Acceso restringido</h2>
        <p className="mt-1 text-sm text-slate-600">
          Este panel está reservado para Líder de Ventas, Administración y Dirección.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      {/* Cabecera */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-black text-[#001D3D]">
            <TrendingUp className="h-6 w-6 text-[#003566]" />
            Panel Integral del Líder de Ventas
          </h1>
          <p className="text-xs text-slate-500">
            Supervisión comercial global: comisiones por origen, ranking de más vendidos, garantías y taller.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link
            href="/dashboard/lider/cierre-diario"
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#003566] px-4 py-2 text-xs font-bold text-white hover:bg-[#001D3D]"
          >
            <ClipboardList className="h-4 w-4" />
            Cierre Diario Comercial
          </Link>
          <Link
            href="/dashboard/lider/demanda"
            className="inline-flex items-center gap-1.5 rounded-xl bg-amber-600 px-4 py-2 text-xs font-bold text-white hover:bg-amber-700"
          >
            <PackageX className="h-4 w-4" />
            Demanda sin Stock
          </Link>
        </div>
      </div>

      {/* Pestañas */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
        {[
          { id: "comisiones", label: "Comisiones por Asesor", icon: Award },
          { id: "ranking", label: "Ranking Más Vendidos", icon: BarChart3 },
          { id: "garantias", label: "Garantías (GT)", icon: ShieldCheck },
          { id: "taller", label: "Servicios Técnicos (ST)", icon: Wrench },
        ].map((t) => {
          const Icon = t.icon;
          const active = tab === t.id;
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id as TabLider)}
              className={`inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-bold transition cursor-pointer ${
                active
                  ? "bg-[#003566] text-white shadow-xs"
                  : "bg-white border border-slate-200 text-slate-700 hover:bg-[#EDF3FA]"
              }`}
            >
              <Icon className="h-4 w-4" />
              {t.label}
            </button>
          );
        })}
      </div>

      {/* Barra de filtros */}
      <div className="flex flex-wrap items-end gap-3 rounded-2xl border border-slate-200 bg-white p-4 text-xs">
        {(tab === "comisiones" || tab === "ranking") && (
          <>
            <div>
              <label className="mb-1 block font-bold text-slate-600">Desde</label>
              <input
                type="date"
                value={desde}
                onChange={(e) => setDesde(e.target.value)}
                className="rounded-lg border border-slate-300 px-2.5 py-1.5"
              />
            </div>
            <div>
              <label className="mb-1 block font-bold text-slate-600">Hasta</label>
              <input
                type="date"
                value={hasta}
                onChange={(e) => setHasta(e.target.value)}
                className="rounded-lg border border-slate-300 px-2.5 py-1.5"
              />
            </div>
          </>
        )}
        <div>
          <label className="mb-1 block font-bold text-slate-600">Sede</label>
          <select
            value={sucursalId}
            onChange={(e) => setSucursalId(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
          >
            <option value="">Todas las sedes</option>
            {(comisiones?.sucursales || []).map((s) => (
              <option key={s.id} value={String(s.id)}>
                {s.nombre}
              </option>
            ))}
          </select>
        </div>
        {tab === "comisiones" && (
          <>
            <div>
              <label className="mb-1 block font-bold text-slate-600">Asesor</label>
              <select
                value={asesorId}
                onChange={(e) => setAsesorId(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
              >
                <option value="">Todos los asesores</option>
                {(comisiones?.asesores || []).map((a) => (
                  <option key={a.id} value={String(a.id)}>
                    {a.nombre}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block font-bold text-slate-600">Origen de Venta</label>
              <select
                value={origenVenta}
                onChange={(e) => setOrigenVenta(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
              >
                <option value="">Todos los orígenes</option>
                {(comisiones?.origenes_disponibles || ["LEAD", "PASILLO", "REFERIDO", "INSTAGRAM", "WHATSAPP", "RECOMPRA", "OTRO"]).map((o) => (
                  <option key={o} value={o}>
                    {o}
                  </option>
                ))}
              </select>
            </div>
          </>
        )}
        {(tab === "garantias" || tab === "taller") && (
          <div className="flex items-center gap-1.5">
            {(["PENDIENTES", "ENTREGADAS", "TODAS"] as const).map((g) => (
              <button
                key={g}
                type="button"
                onClick={() => setFiltroCasoGrupo(g)}
                className={`rounded-lg px-3 py-1.5 text-xs font-bold cursor-pointer ${
                  filtroCasoGrupo === g
                    ? "bg-[#003566] text-white"
                    : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                }`}
              >
                {g === "PENDIENTES" ? "Pendientes / En Proceso" : g === "ENTREGADAS" ? "Entregadas / Resueltas" : "Todas"}
              </button>
            ))}
          </div>
        )}
        {tab === "ranking" && (
          <button
            type="button"
            onClick={() => void exportarRankingExcel()}
            className="ml-auto inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-emerald-700 cursor-pointer"
          >
            <FileSpreadsheet className="h-4 w-4" />
            Exportar Excel (.xlsx)
          </button>
        )}
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-semibold text-red-700">
          {error}
        </div>
      )}

      {cargando ? (
        <div className="flex items-center justify-center gap-2 py-16 text-sm text-slate-500">
          <Loader2 className="h-5 w-5 animate-spin text-[#003566]" /> Cargando información comercial...
        </div>
      ) : (
        <>
          {/* TAB 1: COMISIONES POR ASESOR */}
          {tab === "comisiones" && comisiones && (
            <div className="space-y-5">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className="rounded-2xl border border-slate-200 bg-white p-4">
                  <p className="text-[11px] font-bold uppercase text-slate-500">Ventas Totales</p>
                  <p className="mt-1 text-xl font-black text-[#001D3D]">
                    {formatearUsd(comisiones.totales.monto_total_usd)}
                  </p>
                  <p className="text-[11px] text-slate-500">{comisiones.totales.cantidad_ventas} operaciones</p>
                </div>
                <div className="rounded-2xl border border-slate-200 bg-[#EDF3FA]/60 p-4">
                  <p className="text-[11px] font-bold uppercase text-slate-500">Comisión Acumulada</p>
                  <p className="mt-1 text-xl font-black text-[#003566]">
                    {formatearUsd(comisiones.totales.comision_total_usd)}
                  </p>
                  <p className="text-[11px] text-slate-500">Período seleccionado</p>
                </div>
                <div className="rounded-2xl border border-slate-200 bg-white p-4">
                  <p className="text-[11px] font-bold uppercase text-slate-500">Liquidada / Pagada</p>
                  <p className="mt-1 text-xl font-black text-emerald-700">
                    {formatearUsd(comisiones.totales.comision_liquidada_usd)}
                  </p>
                </div>
                <div className="rounded-2xl border border-slate-200 bg-white p-4">
                  <p className="text-[11px] font-bold uppercase text-slate-500">Pendiente por Liquidar</p>
                  <p className="mt-1 text-xl font-black text-amber-700">
                    {formatearUsd(comisiones.totales.comision_pendiente_usd)}
                  </p>
                </div>
              </div>

              {/* Resumen por Asesor */}
              <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
                <div className="border-b border-slate-100 bg-slate-50 px-4 py-3 text-xs font-black uppercase text-[#003566]">
                  Resumen por Asesor (Leads vs. Pasillo vs. Otros)
                </div>
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-500">
                    <tr>
                      <th className="px-4 py-2.5">Asesor</th>
                      <th className="px-4 py-2.5">Sede</th>
                      <th className="px-4 py-2.5 text-center">Ventas</th>
                      <th className="px-4 py-2.5 text-right">Total USD</th>
                      <th className="px-4 py-2.5 text-center">Leads / Pasillo / Otros</th>
                      <th className="px-4 py-2.5 text-right">Comisión Acum.</th>
                      <th className="px-4 py-2.5 text-right">Liquidada</th>
                      <th className="px-4 py-2.5 text-right">Pendiente</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {comisiones.por_asesor.length === 0 ? (
                      <tr>
                        <td colSpan={8} className="px-4 py-6 text-center text-slate-400">
                          Sin ventas registradas con estos filtros.
                        </td>
                      </tr>
                    ) : (
                      comisiones.por_asesor.map((a) => (
                        <tr key={a.asesor_id} className="hover:bg-slate-50">
                          <td className="px-4 py-2.5 font-bold text-[#001D3D]">{a.nombre}</td>
                          <td className="px-4 py-2.5 text-slate-600">{a.sucursal}</td>
                          <td className="px-4 py-2.5 text-center font-bold">{a.cantidad_ventas}</td>
                          <td className="px-4 py-2.5 text-right font-bold">{formatearUsd(a.monto_total_usd)}</td>
                          <td className="px-4 py-2.5 text-center">
                            <span className="rounded bg-blue-50 px-1.5 py-0.5 font-bold text-blue-800">L: {a.ventas_lead}</span>{" "}
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 font-bold text-slate-700">P: {a.ventas_pasillo}</span>{" "}
                            {a.ventas_otros > 0 && (
                              <span className="rounded bg-purple-50 px-1.5 py-0.5 font-bold text-purple-800">O: {a.ventas_otros}</span>
                            )}
                          </td>
                          <td className="px-4 py-2.5 text-right font-black text-[#003566]">
                            {formatearUsd(a.comision_acumulada_usd)}
                          </td>
                          <td className="px-4 py-2.5 text-right text-emerald-700">
                            {formatearUsd(a.comision_liquidada_usd)}
                          </td>
                          <td className="px-4 py-2.5 text-right font-bold text-amber-700">
                            {formatearUsd(a.comision_pendiente_usd)}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>

              {/* Detalle de ventas */}
              <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
                <div className="border-b border-slate-100 bg-slate-50 px-4 py-3 text-xs font-black uppercase text-[#003566]">
                  Detalle de Ventas y Comisiones ({comisiones.detalle.length})
                </div>
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-500">
                    <tr>
                      <th className="px-3 py-2">Fecha / Nota</th>
                      <th className="px-3 py-2">Asesor</th>
                      <th className="px-3 py-2">Equipo / Producto</th>
                      <th className="px-3 py-2">Origen</th>
                      <th className="px-3 py-2 text-right">Monto</th>
                      <th className="px-3 py-2 text-center">%</th>
                      <th className="px-3 py-2 text-right">Comisión</th>
                      <th className="px-3 py-2">Estado</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {comisiones.detalle.map((d) => (
                      <tr key={d.venta_id} className="hover:bg-slate-50">
                        <td className="px-3 py-2 font-mono">
                          <div className="font-bold text-[#003566]">{d.numero_venta}</div>
                          <div className="text-[10px] text-slate-400">{d.fecha}</div>
                        </td>
                        <td className="px-3 py-2 font-semibold">{d.asesor}</td>
                        <td className="px-3 py-2 text-slate-700 max-w-xs truncate">{d.equipos}</td>
                        <td className="px-3 py-2">
                          <span className="rounded-full bg-[#EDF3FA] px-2 py-0.5 text-[10px] font-bold text-[#003566]">
                            {d.origen_venta}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-right font-bold">{formatearUsd(d.monto_usd)}</td>
                        <td className="px-3 py-2 text-center">{d.porcentaje_aplicado}%</td>
                        <td className="px-3 py-2 text-right font-bold text-emerald-700">
                          {formatearUsd(d.comision_usd)}
                        </td>
                        <td className="px-3 py-2 text-[10px] font-bold">{d.estado_comision}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* TAB 2: RANKING MÁS VENDIDOS */}
          {tab === "ranking" && ranking && (
            <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
              <div className="flex items-center justify-between border-b border-slate-100 bg-slate-50 px-4 py-3 text-xs">
                <span className="font-black uppercase text-[#003566]">
                  Top Equipos y Productos Más Vendidos ({ranking.total_unidades} unds · {formatearUsd(ranking.total_facturado_usd)})
                </span>
                <button
                  type="button"
                  onClick={() => void exportarRankingExcel()}
                  className="inline-flex items-center gap-1 font-bold text-[#003566] hover:underline cursor-pointer"
                >
                  <Download className="h-3.5 w-3.5" /> Excel
                </button>
              </div>
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 text-slate-500">
                  <tr>
                    <th className="px-4 py-2.5">#</th>
                    <th className="px-4 py-2.5">Producto / Modelo</th>
                    <th className="px-4 py-2.5">Tipo</th>
                    <th className="px-4 py-2.5 text-center">Unidades</th>
                    <th className="px-4 py-2.5 text-center">% Part.</th>
                    <th className="px-4 py-2.5 text-right">Facturado USD</th>
                    <th className="px-4 py-2.5 text-center">Stock Actual</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {ranking.items.length === 0 ? (
                    <tr>
                      <td colSpan={7} className="px-4 py-8 text-center text-slate-400">
                        Sin ventas en el rango seleccionado.
                      </td>
                    </tr>
                  ) : (
                    ranking.items.map((it) => (
                      <tr key={it.ranking} className="hover:bg-slate-50">
                        <td className="px-4 py-2.5 font-black text-[#003566]">#{it.ranking}</td>
                        <td className="px-4 py-2.5 font-bold text-[#001D3D]">{it.producto}</td>
                        <td className="px-4 py-2.5 text-slate-500">{it.tipo}</td>
                        <td className="px-4 py-2.5 text-center font-black">{it.unidades_vendidas}</td>
                        <td className="px-4 py-2.5 text-center">{it.participacion_pct}%</td>
                        <td className="px-4 py-2.5 text-right font-bold">{formatearUsd(it.total_facturado_usd)}</td>
                        <td className="px-4 py-2.5 text-center">
                          {it.alerta_stock === "AGOTADO" ? (
                            <span className="inline-flex items-center gap-1 rounded-full bg-red-100 px-2.5 py-0.5 text-[10px] font-black text-red-700">
                              <AlertTriangle className="h-3 w-3" /> AGOTADO (0)
                            </span>
                          ) : it.alerta_stock === "BAJO" ? (
                            <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-0.5 text-[10px] font-black text-amber-800">
                              <AlertTriangle className="h-3 w-3" /> BAJO ({it.stock_actual})
                            </span>
                          ) : it.stock_actual === null ? (
                            <span className="text-slate-400">Servicio</span>
                          ) : (
                            <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-[10px] font-bold text-emerald-800">
                              {it.stock_actual} disp.
                            </span>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          )}

          {/* TAB 3 & 4: GARANTÍAS Y SERVICIOS TÉCNICOS */}
          {(tab === "garantias" || tab === "taller") && (
            <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
              <div className="border-b border-slate-100 bg-slate-50 px-4 py-3 text-xs font-black uppercase text-[#003566]">
                {tab === "garantias" ? "Garantías Registradas" : "Órdenes de Servicio Técnico"} ({casos.length})
              </div>
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 text-slate-500">
                  <tr>
                    <th className="px-4 py-2.5">Caso</th>
                    <th className="px-4 py-2.5">Cliente</th>
                    <th className="px-4 py-2.5">Equipo / Serial</th>
                    <th className="px-4 py-2.5">Sede / Técnico</th>
                    <th className="px-4 py-2.5">Estado</th>
                    <th className="px-4 py-2.5 text-center">Días</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {casos.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="px-4 py-8 text-center text-slate-400">
                        Sin casos en este estado.
                      </td>
                    </tr>
                  ) : (
                    casos.map((c) => (
                      <tr key={c.id} className="hover:bg-slate-50">
                        <td className="px-4 py-2.5 font-mono font-bold text-[#003566]">
                          <div>{c.numero_caso}</div>
                          <div className="text-[10px] text-slate-400">{c.fecha_ingreso.slice(0, 10)}</div>
                        </td>
                        <td className="px-4 py-2.5 font-semibold">{c.cliente}</td>
                        <td className="px-4 py-2.5">
                          <div className="font-semibold text-slate-800">{c.descripcion_equipo}</div>
                          <div className="text-[10px] text-slate-500">{c.serial_o_codigo} · {c.falla_reportada}</div>
                        </td>
                        <td className="px-4 py-2.5">
                          <div>{c.sucursal || "General"}</div>
                          <div className="text-[10px] text-slate-500">{c.tecnico || "Sin asignar"}</div>
                        </td>
                        <td className="px-4 py-2.5">
                          <span
                            className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                              c.estado === "ENTREGADO"
                                ? "bg-emerald-100 text-emerald-800"
                                : "bg-amber-100 text-amber-800"
                            }`}
                          >
                            {c.estado}
                          </span>
                        </td>
                        <td className="px-4 py-2.5 text-center font-bold">{c.dias_abiertos}d</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  );
}
