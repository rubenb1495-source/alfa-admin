"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  Boxes,
  CheckCircle2,
  Clock,
  FileSpreadsheet,
  Pencil,
  Plus,
  Printer,
  Search,
  ShieldCheck,
  Truck,
  XCircle,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { puedeEditarModulo, usePermisos } from "@/lib/permisos";
import { suscribirEscaner } from "@/lib/escanerBus";
import BarraListaPrecios from "@/components/BarraListaPrecios";
import PanelPreciosPorModelo from "@/components/PanelPreciosPorModelo";
import PanelReporteDiarioEquipos from "@/components/PanelReporteDiarioEquipos";
import PanelComponentesDanados from "@/components/PanelComponentesDanados";
import {
  abrirPdfEnPestanaApi,
  ErrorApi,
  formatearUsd,
  obtenerToken,
  solicitarApi,
} from "@/servicios/api";

const URL_BASE_API_INV =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  process.env.NEXT_PUBLIC_URL_API_PYTHON?.replace(/\/+$/, "") ||
  "http://localhost:8000";
import type { Sucursal } from "@/tipos/dominio";
import type {
  AjusteResumen,
  EquipoInventario,
  EstadoEquipo,
  KardexRespuesta,
  SaldoComponente,
  TipoAjuste,
  TrazabilidadEquipo,
} from "@/tipos/logistica";

import { usarAutoRefresco } from "@/lib/autoSync";
const ESTADOS_EQUIPO: EstadoEquipo[] = [
  "EN_TRANSITO",
  "PENDIENTE_REVISION",
  "POR_PREPARAR",
  "EN_PREPARACION",
  "LISTO",
  "DEFECTUOSO",
  "RESERVADO",
  "EN_GARANTIA",
  "HOSPITAL",
  "CEMENTERIO",
  "VENDIDO",
];

const OPCIONES_CAMBIO_ESTADO: { valor: string; etiqueta: string }[] = [
  { valor: "PENDIENTE_REVISION", etiqueta: "Pendiente Revisión" },
  { valor: "POR_PREPARAR", etiqueta: "Por Preparar" },
  { valor: "EN_PREPARACION", etiqueta: "En Preparación" },
  { valor: "DISPONIBLE", etiqueta: "Disponible (POS)" },
  { valor: "DEFECTUOSO", etiqueta: "Defectuoso" },
  { valor: "RESERVADO", etiqueta: "Reservado" },
  { valor: "EN_GARANTIA", etiqueta: "En Garantía" },
];

export default function PaginaInventario() {
  const { usuario } = usarSesion();
  const permisos = usePermisos();
  const verCostos = permisos.puedeVerCostos;
  const esDireccion = usuario?.rol === "DIRECCION";
  const puedeEditarInventario = puedeEditarModulo(
    usuario?.permisos_efectivos,
    "inventario_equipos",
    usuario ? usuario.rol !== "ASESORA" && usuario.rol !== "DIRECTOR" : false
  );
  const puedeSolicitarAjuste = puedeEditarInventario;
  const puedeCambiarEstado =
    puedeEditarInventario ||
    (usuario
      ? ["DIRECCION", "ADMINISTRACION", "LOGISTICA", "ENCARGADO_TIENDA", "LIDER", "TECNICO"].includes(
          usuario.rol
        ) && !Array.isArray(usuario.permisos_efectivos)
      : false);

  const [pestana, setPestana] = useState<
    "equipos" | "kardex" | "trazabilidad" | "ajustes" | "precios" | "reporte" | "danados"
  >("equipos");
  const [seleccionadosEstado, setSeleccionadosEstado] = useState<number[]>([]);

  useEffect(() => {
    return suscribirEscaner((ev) => {
      if (ev.serial) {
        setPestana("equipos");
        setBusqueda(ev.serial);
      }
    });
  }, []);
  const [estadoLote, setEstadoLote] = useState("DISPONIBLE");
  const [cambiandoEstado, setCambiandoEstado] = useState(false);
  const [exportandoExcel, setExportandoExcel] = useState(false);
  const [equipoEditar, setEquipoEditar] = useState<EquipoInventario | null>(null);
  const [editEqModelo, setEditEqModelo] = useState("");
  const [editEqConfig, setEditEqConfig] = useState("");
  const [editEqPromo, setEditEqPromo] = useState("");
  const [editEqNota, setEditEqNota] = useState("");
  const [guardandoEquipo, setGuardandoEquipo] = useState(false);

  const [equipos, setEquipos] = useState<EquipoInventario[]>([]);
  const [kardex, setKardex] = useState<KardexRespuesta | null>(null);
  const [ajustes, setAjustes] = useState<AjusteResumen[]>([]);
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Filtros equipos
  const [busqueda, setBusqueda] = useState("");
  const [filtroSucursal, setFiltroSucursal] = useState("");
  const [filtroEstado, setFiltroEstado] = useState("");

  // Trazabilidad
  const [serialBuscar, setSerialBuscar] = useState("");
  const [trazabilidad, setTrazabilidad] = useState<TrazabilidadEquipo | null>(
    null
  );
  const [buscandoTraz, setBuscandoTraz] = useState(false);

  // Modal ajuste
  const [modalAjuste, setModalAjuste] = useState(false);
  const [tipoAjuste, setTipoAjuste] = useState<TipoAjuste>("BAJA_EQUIPO");
  const [sucursalAjuste, setSucursalAjuste] = useState("");
  const [equipoAjuste, setEquipoAjuste] = useState("");
  const [motivoAjuste, setMotivoAjuste] = useState("");

  // Filtros y modal edición de stock de Componentes / Accesorios
  const [busquedaComp, setBusquedaComp] = useState("");
  const [filtroSucursalComp, setFiltroSucursalComp] = useState("");
  const [filtroTipoComp, setFiltroTipoComp] = useState("");
  const [soloConStockComp, setSoloConStockComp] = useState(true);
  const [compEditar, setCompEditar] = useState<SaldoComponente | null>(null);
  const [nuevoStockComp, setNuevoStockComp] = useState("");
  const [motivoStockComp, setMotivoStockComp] = useState("");
  const [guardandoStockComp, setGuardandoStockComp] = useState(false);

  const cargarTodo = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (busqueda.trim()) params.set("busqueda", busqueda.trim());
      if (filtroSucursal) params.set("sucursal_id", filtroSucursal);
      if (filtroEstado) params.set("estado", filtroEstado);
      const qs = params.toString() ? `?${params.toString()}` : "";

      const [respEq, respKar, respAju, respSuc] = await Promise.all([
        solicitarApi<EquipoInventario[]>(
          `/api/logistica/inventario/equipos${qs}`
        ),
        solicitarApi<KardexRespuesta>("/api/logistica/inventario/kardex"),
        solicitarApi<AjusteResumen[]>("/api/logistica/ajustes"),
        solicitarApi<Sucursal[]>("/api/sucursales"),
      ]);
      setEquipos(respEq);
      setKardex(respKar);
      setAjustes(respAju);
      setSucursales(respSuc);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el inventario."
      );
    } finally {
      setCargando(false);
    }
  }, [busqueda, filtroSucursal, filtroEstado]);

  useEffect(() => {
    const t = setTimeout(() => {
      void cargarTodo();
    }, 200);
    return () => clearTimeout(t);
  }, [cargarTodo]);

  usarAutoRefresco(cargarTodo);

  const saldosCompRef = React.useRef<SaldoComponente[]>([]);
  useEffect(() => {
    saldosCompRef.current = kardex?.saldos || [];
  }, [kardex?.saldos]);

  // Leer ?serial=... o ?sku=... al abrir Inventario + escuchar escaneos en vivo (Equipos o Componentes/Accesorios)
  useEffect(() => {
    if (typeof window !== "undefined") {
      const qs = new URLSearchParams(window.location.search);
      const skuParam = qs.get("sku");
      const sn = qs.get("serial");
      if (skuParam && skuParam.trim()) {
        setPestana("kardex");
        setBusquedaComp(skuParam.trim().toUpperCase());
      } else if (sn && sn.trim()) {
        setPestana("equipos");
        setBusqueda(sn.trim().toUpperCase());
      }
    }
    return suscribirEscaner((ev) => {
      const norm = (ev.serial || "").trim().toUpperCase();
      if (!norm) return;
      const esSkuComp = saldosCompRef.current.some(
        (s) => (s.sku || "").trim().toUpperCase() === norm
      );
      if (esSkuComp) {
        setPestana("kardex");
        setBusquedaComp(norm);
      } else {
        setPestana("equipos");
        setBusqueda(norm);
      }
    });
  }, []);

  const imprimirEtiquetaArticulo = async (
    articuloId: number,
    sku: string,
    formato: "termica" | "carta"
  ) => {
    const respCopias = window.prompt(
      `¿Cuántas etiquetas QR deseas imprimir para ${sku}? (1 a 100)`,
      "1"
    );
    if (respCopias === null) return;
    const copias = Math.min(100, Math.max(1, parseInt(respCopias, 10) || 1));
    setError(null);
    try {
      await abrirPdfEnPestanaApi(
        `/api/inventario/articulos/${articuloId}/etiqueta-pdf?formato=${formato}&copias=${copias}`
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo generar la etiqueta QR del componente."
      );
    }
  };

  const buscarTrazabilidad = async (serialParam?: string) => {
    const objetivo = (serialParam ?? serialBuscar).trim();
    if (!objetivo) return;
    setError(null);
    setBuscandoTraz(true);
    setPestana("trazabilidad");
    setSerialBuscar(objetivo.toUpperCase());
    try {
      const resp = await solicitarApi<TrazabilidadEquipo>(
        `/api/logistica/trazabilidad/${encodeURIComponent(objetivo)}`
      );
      setTrazabilidad(resp);
    } catch (err) {
      setTrazabilidad(null);
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se encontró el serial indicado."
      );
    } finally {
      setBuscandoTraz(false);
    }
  };

  const manejarCrearAjuste = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setExito(null);
    try {
      await solicitarApi("/api/logistica/ajustes", {
        method: "POST",
        body: JSON.stringify({
          sucursal_id: Number(sucursalAjuste),
          tipo: tipoAjuste,
          equipo_id: equipoAjuste ? Number(equipoAjuste) : null,
          cantidad: 1,
          motivo: motivoAjuste.trim(),
        }),
      });
      setModalAjuste(false);
      setMotivoAjuste("");
      setExito("Solicitud de ajuste creada (PENDIENTE de aprobación por Dirección).");
      await cargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo solicitar el ajuste."
      );
    }
  };

  const revisarAjuste = async (
    id: number,
    decision: "APROBADO" | "RECHAZADO"
  ) => {
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/logistica/ajustes/${id}/revisar`, {
        method: "PATCH",
        body: JSON.stringify({ decision }),
      });
      setExito(`Ajuste marcado como ${decision}.`);
      await cargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo revisar el ajuste."
      );
    }
  };

  const cambiarEstadoEquipos = async (ids: number[], nuevoEstado: string) => {
    if (ids.length === 0) return;
    setCambiandoEstado(true);
    setError(null);
    setExito(null);
    try {
      const resp = await solicitarApi<{ actualizados: number; estado_etiqueta: string }>(
        "/api/preparaciones/estado-masivo",
        {
          method: "PATCH",
          body: JSON.stringify({
            equipo_ids: ids,
            nuevo_estado: nuevoEstado,
            observacion: "Cambio de estado desde Inventario",
          }),
        }
      );
      setExito(
        `${resp.actualizados} equipo(s) actualizados a "${resp.estado_etiqueta}".`
      );
      setSeleccionadosEstado([]);
      await cargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cambiar el estado del equipo."
      );
    } finally {
      setCambiandoEstado(false);
    }
  };

  const saldosComponentesFiltrados = useMemo(() => {
    const lista = kardex?.saldos ?? [];
    const q = busquedaComp.trim().toLowerCase();
    return lista.filter((s) => {
      if (soloConStockComp && s.stock_actual <= 0) return false;
      if (filtroSucursalComp && String(s.sucursal_id) !== filtroSucursalComp) return false;
      if (filtroTipoComp && (s.tipo || "").toUpperCase() !== filtroTipoComp) return false;
      if (q) {
        const txt = `${s.sku} ${s.descripcion} ${s.categoria || ""} ${s.tipo || ""} ${s.sucursal}`.toLowerCase();
        if (!txt.includes(q)) return false;
      }
      return true;
    });
  }, [kardex?.saldos, busquedaComp, filtroSucursalComp, filtroTipoComp, soloConStockComp]);

  const totalUnidadesComponentes = useMemo(
    () =>
      (kardex?.saldos ?? []).reduce(
        (acc, s) => acc + Math.max(0, s.stock_actual),
        0
      ),
    [kardex?.saldos]
  );

  const manejarGuardarStockComponente = async (
    e: React.FormEvent<HTMLFormElement>
  ) => {
    e.preventDefault();
    if (!compEditar) return;
    setError(null);
    setExito(null);
    setGuardandoStockComp(true);
    try {
      const resp = await solicitarApi<{ mensaje: string }>(
        "/api/logistica/inventario/componentes/stock",
        {
          method: "PATCH",
          body: JSON.stringify({
            articulo_id: compEditar.articulo_id,
            sucursal_id: compEditar.sucursal_id,
            nuevo_stock: Math.max(0, Math.floor(Number(nuevoStockComp) || 0)),
            motivo: motivoStockComp.trim() || "Ajuste manual de stock desde Inventario",
          }),
        }
      );
      setCompEditar(null);
      setMotivoStockComp("");
      setExito(resp.mensaje);
      await cargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo actualizar el stock del componente/accesorio."
      );
    } finally {
      setGuardandoStockComp(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-black text-slate-900">
            Inventario, Kardex, Trazabilidad y Ajustes
          </h2>
          <p className="text-sm text-slate-500">
            Stock por serial, Kardex de componentes y aprobaciones de Dirección.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={exportandoExcel}
            onClick={async () => {
              setExportandoExcel(true);
              setError(null);
              try {
                const token = obtenerToken();
                const res = await fetch(`${URL_BASE_API_INV}/api/inventario/equipos/excel`, {
                  headers: token ? { Authorization: `Bearer ${token}` } : {},
                });
                if (!res.ok) throw new Error("No se pudo exportar Excel de inventario.");
                const blob = await res.blob();
                const url = window.URL.createObjectURL(blob);
                const a = document.createElement("a");
                a.href = url;
                a.download = "Inventario_Equipos_Alfa.xlsx";
                document.body.appendChild(a);
                a.click();
                a.remove();
                window.URL.revokeObjectURL(url);
              } catch (err) {
                setError(err instanceof Error ? err.message : "Error exportando inventario.");
              } finally {
                setExportandoExcel(false);
              }
            }}
            className="inline-flex items-center gap-1.5 px-3.5 py-2.5 rounded-xl border border-slate-200 bg-white hover:bg-[#EDF3FA] text-[#003566] text-xs font-bold cursor-pointer disabled:opacity-50"
          >
            <FileSpreadsheet className="w-4 h-4" />
            {exportandoExcel ? "Exportando..." : "Exportar Excel"}
          </button>
          {puedeSolicitarAjuste && (
            <button
              type="button"
              onClick={() => setModalAjuste(true)}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-sm font-bold cursor-pointer"
            >
              <Plus className="w-4 h-4" />
              Solicitar ajuste
            </button>
          )}
        </div>
      </div>

      {/* Lista de precios exportable (solo LISTO, sin costos) */}
      <BarraListaPrecios sucursalInicialId={filtroSucursal} />

      {/* Pestañas */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-2">
        {[
          { id: "equipos", label: `Equipos por Serial (${equipos.length})` },
          {
            id: "kardex",
            label: `Componentes y Accesorios (${totalUnidadesComponentes} uds.)`,
          },
          { id: "precios", label: "Precios por Modelo" },
          { id: "reporte", label: "Reporte Diario" },
          { id: "danados", label: "Componentes Dañados" },
          { id: "trazabilidad", label: "Trazabilidad" },
          {
            id: "ajustes",
            label: `Ajustes (${ajustes.filter((a) => a.estado === "PENDIENTE").length} pendientes)`,
          },
        ].map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() =>
              setPestana(
                tab.id as "equipos" | "kardex" | "trazabilidad" | "ajustes" | "precios" | "reporte" | "danados"
              )
            }
            className={`px-4 py-2 rounded-xl text-sm font-bold cursor-pointer ${
              pestana === tab.id
                ? "bg-[#003566] text-white"
                : "bg-white border border-slate-200 text-slate-700"
            }`}
          >
            {tab.label}
          </button>
        ))}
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

      {/* Pestaña 1: Equipos por serial */}
      {pestana === "equipos" && (
        <div className="space-y-4">
          <div className="bg-white p-4 rounded-2xl border border-slate-200 grid grid-cols-1 md:grid-cols-4 gap-3">
            <div className="md:col-span-2 relative">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={busqueda}
                onChange={(e) => setBusqueda(e.target.value)}
                placeholder="Buscar por serial, modelo o configuración..."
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
              <option value="">Todos los estados</option>
              {ESTADOS_EQUIPO.map((e) => (
                <option key={e} value={e}>
                  {e}
                </option>
              ))}
            </select>
          </div>

          {puedeCambiarEstado && seleccionadosEstado.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#003566]/30 bg-[#EDF3FA] px-4 py-3 text-xs">
              <span className="font-bold text-[#001D3D]">
                {seleccionadosEstado.length} equipo(s) seleccionado(s)
              </span>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={estadoLote}
                  onChange={(e) => setEstadoLote(e.target.value)}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold"
                >
                  {OPCIONES_CAMBIO_ESTADO.map((o) => (
                    <option key={o.valor} value={o.valor}>
                      Cambiar a: {o.etiqueta}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  disabled={cambiandoEstado}
                  onClick={() => void cambiarEstadoEquipos(seleccionadosEstado, estadoLote)}
                  className="rounded-lg bg-[#003566] px-3.5 py-1.5 font-bold text-white hover:bg-[#001D3D] disabled:opacity-50 cursor-pointer"
                >
                  {cambiandoEstado ? "Aplicando..." : "Aplicar Cambio Masivo"}
                </button>
                <button
                  type="button"
                  onClick={() =>
                    void abrirPdfEnPestanaApi(
                      `/api/inventario/equipos/etiquetas-lote-pdf?equipo_ids=${seleccionadosEstado.join(",")}&formato=termica`
                    )
                  }
                  className="inline-flex items-center gap-1 rounded-lg border border-[#003566]/30 bg-white px-3 py-1.5 font-bold text-[#003566] hover:bg-[#003566] hover:text-white cursor-pointer"
                >
                  <Printer className="w-3.5 h-3.5" />
                  Etiquetas 50×30mm
                </button>
                <button
                  type="button"
                  onClick={() =>
                    void abrirPdfEnPestanaApi(
                      `/api/inventario/equipos/etiquetas-lote-pdf?equipo_ids=${seleccionadosEstado.join(",")}&formato=carta`
                    )
                  }
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-bold text-slate-700 hover:bg-slate-100 cursor-pointer"
                >
                  <Printer className="w-3.5 h-3.5" />
                  Etiquetas Carta
                </button>
              </div>
            </div>
          )}

          <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
            {cargando ? (
              <div className="p-6 space-y-3">
                {[1, 2, 3].map((i) => (
                  <div
                    key={i}
                    className="h-12 rounded-xl bg-slate-100 animate-pulse"
                  />
                ))}
              </div>
            ) : equipos.length === 0 ? (
              <div className="p-10 text-center space-y-2">
                <Boxes className="w-10 h-10 text-slate-300 mx-auto" />
                <p className="text-sm font-semibold text-slate-600">
                  No hay equipos registrados con los filtros seleccionados.
                </p>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm text-left">
                  <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                    <tr>
                      {puedeCambiarEstado && <th className="px-3 py-3 w-8"></th>}
                      <th className="px-4 py-3">Serial</th>
                      <th className="px-4 py-3">Modelo</th>
                      <th className="px-4 py-3">Ubicación</th>
                      <th className="px-4 py-3">Estado</th>
                      <th className="px-4 py-3 text-right">Promo USD</th>
                      {verCostos && (
                        <>
                          <th className="px-4 py-3 text-right">Compra</th>
                          <th className="px-4 py-3 text-right">Flete</th>
                          <th className="px-4 py-3 text-right">Costo Total</th>
                        </>
                      )}
                      <th className="px-4 py-3 text-right">Vida</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {equipos.map((eq) => {
                      const bloqueadoEstado =
                        eq.estado === "VENDIDO" || eq.estado === "EN_TRANSITO";
                      const valorSelect =
                        eq.estado === "LISTO" ? "DISPONIBLE" : eq.estado;
                      return (
                      <tr key={eq.id} className="hover:bg-slate-50">
                        {puedeCambiarEstado && (
                          <td className="px-3 py-3">
                            <input
                              type="checkbox"
                              disabled={bloqueadoEstado}
                              checked={seleccionadosEstado.includes(eq.id)}
                              onChange={() =>
                                setSeleccionadosEstado((prev) =>
                                  prev.includes(eq.id)
                                    ? prev.filter((x) => x !== eq.id)
                                    : [...prev, eq.id]
                                )
                              }
                            />
                          </td>
                        )}
                        <td className="px-4 py-3 font-mono font-bold text-slate-900">
                          <div>{eq.serial}</div>
                          {eq.es_consignacion && (
                            <span className="mt-1 inline-block rounded-full bg-amber-100 px-2 py-0.5 font-sans text-[10px] font-bold text-amber-800">
                              Consignación{eq.consignante_nombre ? ` · ${eq.consignante_nombre}` : ""}
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-3">
                          <p className="font-semibold">{eq.modelo || "—"}</p>
                          <p className="text-xs text-slate-500">
                            {eq.configuracion}
                          </p>
                        </td>
                        <td className="px-4 py-3">{eq.ubicacion}</td>
                        <td className="px-4 py-3">
                          {puedeCambiarEstado && !bloqueadoEstado ? (
                            <select
                              disabled={cambiandoEstado}
                              value={valorSelect}
                              onChange={(e) =>
                                void cambiarEstadoEquipos([eq.id], e.target.value)
                              }
                              className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs font-bold text-[#001D3D]"
                            >
                              {OPCIONES_CAMBIO_ESTADO.map((o) => (
                                <option key={o.valor} value={o.valor}>
                                  {o.etiqueta}
                                </option>
                              ))}
                            </select>
                          ) : (
                            <span className="px-2 py-0.5 rounded-full text-xs font-bold bg-slate-100 text-slate-800">
                              {eq.estado === "LISTO" ? "Disponible (POS)" : eq.estado}
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-3 text-right font-bold text-emerald-700">
                          {formatearUsd(eq.precio_promo_usd)}
                        </td>
                        {verCostos && (
                          <>
                            <td className="px-4 py-3 text-right text-slate-600">
                              {formatearUsd(eq.costo_compra_usd)}
                            </td>
                            <td className="px-4 py-3 text-right text-slate-600">
                              {formatearUsd(eq.costo_flete_usd)}
                            </td>
                            <td className="px-4 py-3 text-right font-bold text-slate-900">
                              {formatearUsd(eq.costo_total_usd)}
                            </td>
                          </>
                        )}
                        <td className="px-4 py-3 text-right whitespace-nowrap space-x-2">
                          {puedeEditarInventario && (
                            <button
                              type="button"
                              onClick={() => {
                                setEquipoEditar(eq);
                                setEditEqModelo(eq.modelo || "");
                                setEditEqConfig(eq.configuracion || "");
                                setEditEqPromo(String(eq.precio_promo_usd ?? 0));
                                setEditEqNota("");
                              }}
                              className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-[#003566]/30 bg-[#EDF3FA] text-[#003566] hover:bg-[#003566] hover:text-white text-xs font-bold cursor-pointer"
                            >
                              <Pencil className="w-3 h-3" />
                              Editar
                            </button>
                          )}
                          <button
                            type="button"
                            title="Etiqueta de Recepción 50×30mm (solo Modelo + Serial + QR, sin RAM/Disco)"
                            onClick={() =>
                              void abrirPdfEnPestanaApi(
                                `/api/inventario/equipos/${eq.id}/etiqueta-pdf?formato=termica&tipo=recepcion`
                              )
                            }
                            className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-amber-300 bg-amber-50 text-amber-800 hover:bg-amber-100 text-xs font-bold cursor-pointer"
                          >
                            <Printer className="w-3 h-3" />
                            Recep.
                          </button>
                          <button
                            type="button"
                            title="Etiqueta Final 50×30mm (Modelo + Procesador + RAM + Disco + QR)"
                            onClick={() =>
                              void abrirPdfEnPestanaApi(
                                `/api/inventario/equipos/${eq.id}/etiqueta-pdf?formato=termica&tipo=final`
                              )
                            }
                            className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-[#003566]/30 bg-white text-[#003566] hover:bg-[#003566] hover:text-white text-xs font-bold cursor-pointer"
                          >
                            <Printer className="w-3 h-3" />
                            Final
                          </button>
                          <button
                            type="button"
                            onClick={() => void buscarTrazabilidad(eq.serial)}
                            className="text-xs font-bold text-[#003566] hover:underline cursor-pointer"
                          >
                            Ver línea de tiempo
                          </button>
                        </td>
                      </tr>
                    );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {equipoEditar && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <h3 className="text-base font-black text-[#000814]">
              Editar Equipo · {equipoEditar.serial}
            </h3>
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                setError(null);
                setExito(null);
                setGuardandoEquipo(true);
                try {
                  await solicitarApi(`/api/inventario/equipos/${equipoEditar.id}`, {
                    method: "PATCH",
                    body: JSON.stringify({
                      modelo: editEqModelo.trim(),
                      configuracion: editEqConfig.trim(),
                      precio_promo_usd: Number(editEqPromo || 0),
                      ...(editEqNota.trim() ? { nota: editEqNota.trim() } : {}),
                    }),
                  });
                  setEquipoEditar(null);
                  setExito(`Equipo ${equipoEditar.serial} actualizado.`);
                  await cargarTodo();
                } catch (err) {
                  setError(err instanceof ErrorApi ? err.message : "No se pudo actualizar el equipo.");
                } finally {
                  setGuardandoEquipo(false);
                }
              }}
              className="space-y-3"
            >
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">Modelo</label>
                <input
                  type="text"
                  required
                  value={editEqModelo}
                  onChange={(e) => setEditEqModelo(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">Configuración</label>
                <input
                  type="text"
                  value={editEqConfig}
                  onChange={(e) => setEditEqConfig(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">Precio Promo USD</label>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  required
                  value={editEqPromo}
                  onChange={(e) => setEditEqPromo(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">Nota (opcional)</label>
                <input
                  type="text"
                  value={editEqNota}
                  onChange={(e) => setEditEqNota(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setEquipoEditar(null)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardandoEquipo}
                  className="px-4 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-sm font-bold cursor-pointer"
                >
                  Guardar cambios
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Pestaña: Precios por Modelo (en lote) */}
      {pestana === "precios" && (
        <PanelPreciosPorModelo
          sucursales={sucursales}
          verCostos={verCostos}
          alActualizar={() => void cargarTodo()}
        />
      )}

      {/* Pestaña: Reporte Diario de Equipos Recibidos y Preparados */}
      {pestana === "reporte" && (
        <PanelReporteDiarioEquipos sucursales={sucursales} />
      )}

      {/* Pestaña: Cementerio de Componentes Dañados */}
      {pestana === "danados" && (
        <PanelComponentesDanados
          sucursales={sucursales}
          verCostos={verCostos}
          puedeGestionarEstado={puedeEditarInventario}
          puedeEliminar={esDireccion}
          origenPorDefecto="STOCK_DANADO"
          onCambioStock={() => void cargarTodo()}
        />
      )}

      {/* Pestaña 2: Componentes y Accesorios (Stock por SKU y Sucursal) */}
      {pestana === "kardex" && (
        <div className="space-y-4">
          <div className="bg-white p-4 rounded-2xl border border-slate-200 grid grid-cols-1 md:grid-cols-5 gap-3 items-center">
            <div className="md:col-span-2 relative">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={busquedaComp}
                onChange={(e) => setBusquedaComp(e.target.value)}
                placeholder="Buscar SKU, componente, cargador, RAM, SSD..."
                className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
            </div>
            <select
              value={filtroSucursalComp}
              onChange={(e) => setFiltroSucursalComp(e.target.value)}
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
              value={filtroTipoComp}
              onChange={(e) => setFiltroTipoComp(e.target.value)}
              className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
            >
              <option value="">Todos los tipos</option>
              <option value="COMPONENTE">Componentes</option>
              <option value="ACCESORIO">Accesorios</option>
              <option value="SERVICIO">Servicios</option>
            </select>
            <label className="flex items-center gap-2 text-xs font-bold text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={soloConStockComp}
                onChange={(e) => setSoloConStockComp(e.target.checked)}
              />
              Solo con stock &gt; 0
            </label>
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
            {saldosComponentesFiltrados.length === 0 ? (
              <div className="p-10 text-center text-sm text-slate-500">
                No hay componentes ni accesorios que coincidan con los filtros actuales.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm text-left">
                  <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                    <tr>
                      <th className="px-4 py-3">SKU</th>
                      <th className="px-4 py-3">Descripción</th>
                      <th className="px-4 py-3">Tipo</th>
                      <th className="px-4 py-3">Sucursal</th>
                      <th className="px-4 py-3 text-right">Precio Promo</th>
                      {verCostos && (
                        <th className="px-4 py-3 text-right">Costo Ref.</th>
                      )}
                      <th className="px-4 py-3 text-right">Stock</th>
                      <th className="px-4 py-3 text-right">Acciones</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {saldosComponentesFiltrados.map((s) => (
                      <tr
                        key={`${s.articulo_id}-${s.sucursal_id}`}
                        className="hover:bg-slate-50"
                      >
                        <td className="px-4 py-3 font-mono font-bold text-slate-900">
                          {s.sku}
                        </td>
                        <td className="px-4 py-3">
                          <p className="font-semibold text-slate-900">
                            {s.descripcion}
                          </p>
                          {s.categoria && (
                            <p className="text-[11px] text-slate-500">
                              {s.categoria}
                            </p>
                          )}
                        </td>
                        <td className="px-4 py-3">
                          <span className="px-2 py-0.5 rounded-full text-[11px] font-bold bg-sky-100 text-[#003566]">
                            {s.tipo || "COMPONENTE"}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-slate-700">
                          {s.sucursal}
                        </td>
                        <td className="px-4 py-3 text-right font-bold tabular-nums text-emerald-700">
                          {formatearUsd(s.precio_promo_usd ?? 0)}
                        </td>
                        {verCostos && (
                          <td className="px-4 py-3 text-right font-semibold tabular-nums text-slate-600">
                            {formatearUsd(s.costo_referencia_usd ?? 0)}
                          </td>
                        )}
                        <td className="px-4 py-3 text-right font-black tabular-nums text-slate-900">
                          {s.stock_actual}
                        </td>
                        <td className="px-4 py-3 text-right whitespace-nowrap">
                          <div className="flex flex-wrap items-center justify-end gap-1.5">
                            <button
                              type="button"
                              onClick={() =>
                                void imprimirEtiquetaArticulo(
                                  s.articulo_id,
                                  s.sku,
                                  "termica"
                                )
                              }
                              title="Imprimir etiqueta térmica 50×30mm con QR y código de barras del SKU"
                              className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-slate-300 bg-white hover:bg-[#001D3D] hover:text-white text-xs font-bold text-[#001D3D] transition-colors cursor-pointer"
                            >
                              <Printer className="w-3.5 h-3.5 text-[#003566]" />
                              QR 50×30
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                void imprimirEtiquetaArticulo(
                                  s.articulo_id,
                                  s.sku,
                                  "carta"
                                )
                              }
                              title="Imprimir etiqueta en hoja Carta (2×4) con QR del SKU"
                              className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-slate-200 bg-slate-50 hover:bg-slate-200 text-xs font-semibold text-slate-700 cursor-pointer"
                            >
                              Carta
                            </button>
                            {puedeEditarInventario && (
                              <button
                                type="button"
                                onClick={() => {
                                  setCompEditar(s);
                                  setNuevoStockComp(String(s.stock_actual));
                                  setMotivoStockComp("");
                                }}
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-300 hover:border-[#003566] text-xs font-bold text-slate-700 cursor-pointer"
                              >
                                <Pencil className="w-3.5 h-3.5 text-[#003566]" />
                                Editar Stock
                              </button>
                            )}
                            {permisos.puedeRegistrarTraslados && s.stock_actual > 0 && (
                              <Link
                                href="/dashboard/logistica/traslados"
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#003566]/10 hover:bg-[#003566]/20 text-xs font-bold text-[#003566]"
                              >
                                <Truck className="w-3.5 h-3.5" />
                                Trasladar
                              </Link>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {compEditar && (
            <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
              <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
                <div>
                  <h3 className="text-lg font-black text-slate-900">
                    Editar Stock de Componente / Accesorio
                  </h3>
                  <p className="text-xs text-slate-500 mt-0.5">
                    <strong>{compEditar.sku}</strong> · {compEditar.descripcion} ({compEditar.sucursal})
                  </p>
                </div>
                <form
                  onSubmit={manejarGuardarStockComponente}
                  className="space-y-3"
                >
                  <div className="grid grid-cols-2 gap-3">
                    <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
                      <p className="text-[11px] font-bold text-slate-500">
                        Stock actual
                      </p>
                      <p className="text-xl font-black text-slate-900 tabular-nums">
                        {compEditar.stock_actual}
                      </p>
                    </div>
                    <div>
                      <label className="block text-xs font-bold text-slate-700 mb-1">
                        Nuevo stock exacto
                      </label>
                      <input
                        type="number"
                        min={0}
                        required
                        value={nuevoStockComp}
                        onChange={(e) => setNuevoStockComp(e.target.value)}
                        className="w-full px-3 py-2.5 rounded-xl border border-slate-300 text-base font-black tabular-nums"
                      />
                    </div>
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-slate-700 mb-1">
                      Motivo del ajuste (auditable)
                    </label>
                    <input
                      type="text"
                      required
                      minLength={3}
                      value={motivoStockComp}
                      onChange={(e) => setMotivoStockComp(e.target.value)}
                      placeholder="Ej. Conteo físico semanal, ingreso de cargadores..."
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                    />
                  </div>
                  <div className="flex justify-end gap-2 pt-2">
                    <button
                      type="button"
                      onClick={() => setCompEditar(null)}
                      className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                    >
                      Cancelar
                    </button>
                    <button
                      type="submit"
                      disabled={guardandoStockComp}
                      className="px-4 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-sm font-bold disabled:opacity-60 cursor-pointer"
                    >
                      {guardandoStockComp ? "Guardando..." : "Guardar Stock"}
                    </button>
                  </div>
                </form>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Pestaña 3: Trazabilidad por Serial */}
      {pestana === "trazabilidad" && (
        <div className="space-y-4">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void buscarTrazabilidad();
            }}
            className="bg-white p-4 rounded-2xl border border-slate-200 flex gap-2"
          >
            <input
              type="text"
              value={serialBuscar}
              onChange={(e) => setSerialBuscar(e.target.value)}
              placeholder="Ingresa el número de serial exacto..."
              className="flex-1 px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
            />
            <button
              type="submit"
              disabled={buscandoTraz}
              className="px-5 py-2 rounded-xl bg-[#003566] text-white text-sm font-bold cursor-pointer"
            >
              {buscandoTraz ? "Buscando..." : "Rastrear"}
            </button>
          </form>

          {trazabilidad && (
            <div className="bg-white rounded-2xl border border-slate-200 p-6 space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-4">
                <div>
                  <p className="text-xs font-mono font-bold text-[#003566]">
                    {trazabilidad.equipo.serial}
                  </p>
                  <h3 className="text-lg font-black text-slate-900">
                    {trazabilidad.equipo.modelo || "Equipo"} ·{" "}
                    {trazabilidad.equipo.ubicacion}
                  </h3>
                </div>
                <span className="px-3 py-1 rounded-full bg-orange-100 text-[#001D3D] text-xs font-black">
                  {trazabilidad.equipo.estado}
                </span>
              </div>

              <div className="space-y-3">
                {trazabilidad.linea_tiempo.length === 0 ? (
                  <p className="text-xs text-slate-500">
                    Sin movimientos registrados aún.
                  </p>
                ) : (
                  trazabilidad.linea_tiempo.map((ev, i) => (
                    <div
                      key={i}
                      className="flex items-start gap-3 p-3 rounded-xl bg-slate-50 border border-slate-200"
                    >
                      <Clock className="w-4 h-4 text-[#003566] mt-0.5 shrink-0" />
                      <div className="text-xs space-y-0.5">
                        <p className="font-bold text-slate-900">
                          {ev.tipo} · {ev.sucursal}{" "}
                          {ev.documento_ref ? `(${ev.documento_ref})` : ""}
                        </p>
                        <p className="text-slate-600">{ev.motivo}</p>
                        <p className="text-[11px] text-slate-400">
                          {ev.fecha.slice(0, 19).replace("T", " ")} ·{" "}
                          {ev.usuario || "Sistema"}
                        </p>
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Pestaña 4: Ajustes */}
      {pestana === "ajustes" && (
        <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
          {ajustes.length === 0 ? (
            <div className="p-10 text-center text-sm text-slate-500">
              No hay solicitudes de ajuste registradas.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm text-left">
                <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                  <tr>
                    <th className="px-4 py-3">Ajuste</th>
                    <th className="px-4 py-3">Tipo / Ítem</th>
                    <th className="px-4 py-3">Motivo</th>
                    <th className="px-4 py-3">Estado</th>
                    <th className="px-4 py-3 text-right">Revisión Dirección</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {ajustes.map((a) => (
                    <tr key={a.id}>
                      <td className="px-4 py-3">
                        <p className="font-mono font-bold">{a.numero_ajuste}</p>
                        <p className="text-xs text-slate-500">
                          Por: {a.solicitado_por}
                        </p>
                      </td>
                      <td className="px-4 py-3 text-xs">
                        <span className="font-bold">{a.tipo}</span> ·{" "}
                        {a.serial || a.sku}
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-600">
                        {a.motivo}
                      </td>
                      <td className="px-4 py-3">
                        <span
                          className={`px-2 py-0.5 rounded-full text-xs font-bold ${
                            a.estado === "APROBADO"
                              ? "bg-emerald-50 text-emerald-700"
                              : a.estado === "RECHAZADO"
                              ? "bg-red-50 text-red-700"
                              : "bg-amber-50 text-amber-800"
                          }`}
                        >
                          {a.estado}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-right space-x-2">
                        {esDireccion && a.estado === "PENDIENTE" ? (
                          <>
                            <button
                              type="button"
                              onClick={() =>
                                void revisarAjuste(a.id, "APROBADO")
                              }
                              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-bold cursor-pointer"
                            >
                              <ShieldCheck className="w-3.5 h-3.5" />
                              Aprobar
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                void revisarAjuste(a.id, "RECHAZADO")
                              }
                              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-red-300 text-red-700 text-xs font-bold cursor-pointer"
                            >
                              <XCircle className="w-3.5 h-3.5" />
                              Rechazar
                            </button>
                          </>
                        ) : (
                          <span className="text-xs text-slate-400">
                            {a.revisado_por || "Esperando Dirección"}
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Modal solicitar ajuste */}
      {modalAjuste && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <h3 className="text-lg font-black text-slate-900">
              Solicitar ajuste de inventario
            </h3>
            <form onSubmit={manejarCrearAjuste} className="space-y-3">
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Sucursal
                </label>
                <select
                  required
                  value={sucursalAjuste}
                  onChange={(e) => setSucursalAjuste(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                >
                  <option value="">Seleccionar...</option>
                  {sucursales.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.nombre}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Tipo de ajuste
                </label>
                <select
                  value={tipoAjuste}
                  onChange={(e) => setTipoAjuste(e.target.value as TipoAjuste)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                >
                  <option value="BAJA_EQUIPO">BAJA_EQUIPO (Cementerio)</option>
                  <option value="CORRECCION_MAS">CORRECCION_MAS</option>
                  <option value="CORRECCION_MENOS">CORRECCION_MENOS</option>
                </select>
              </div>
              {tipoAjuste === "BAJA_EQUIPO" && (
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Equipo
                  </label>
                  <select
                    required
                    value={equipoAjuste}
                    onChange={(e) => setEquipoAjuste(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                  >
                    <option value="">Seleccionar serial...</option>
                    {equipos
                      .filter((e) => e.estado !== "CEMENTERIO")
                      .map((e) => (
                        <option key={e.id} value={e.id}>
                          {e.serial} — {e.modelo}
                        </option>
                      ))}
                  </select>
                </div>
              )}
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Motivo obligatorio
                </label>
                <input
                  type="text"
                  required
                  minLength={3}
                  value={motivoAjuste}
                  onChange={(e) => setMotivoAjuste(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setModalAjuste(false)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  className="px-4 py-2 rounded-xl bg-[#003566] text-white text-sm font-bold cursor-pointer"
                >
                  Enviar a Dirección
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
