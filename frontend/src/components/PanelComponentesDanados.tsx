"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  PackageX,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  Wrench,
  X,
} from "lucide-react";

import { solicitarApi } from "@/servicios/api";

export interface ComponenteDanadoItem {
  id: number;
  codigo: string;
  articulo_id: number | null;
  descripcion: string;
  sku: string;
  sucursal_id: number;
  sucursal_nombre: string;
  cantidad: number;
  origen: "GARANTIA" | "TALLER_PREPARACION" | "STOCK_DANADO" | string;
  estado:
    | "PENDIENTE_REVISION"
    | "RECLAMO_PROVEEDOR"
    | "PARA_REPUESTO"
    | "DESECHO_MERMA"
    | "RESUELTO_PROVEEDOR"
    | string;
  motivo_falla: string;
  observacion_resolucion: string;
  equipo_id: number | null;
  serial_equipo: string;
  devolucion_id: number | null;
  documento_ref: string;
  descontado_stock: boolean;
  costo_unitario_usd?: number;
  costo_total_usd?: number;
  registrado_por: string | null;
  actualizado_por: string | null;
  fecha_registro: string | null;
}

interface RespuestaDanados {
  resumen: {
    total_registros: number;
    total_unidades: number;
    por_estado: Record<string, number>;
    por_origen: Record<string, number>;
    costo_total_activo_usd?: number;
  };
  items: ComponenteDanadoItem[];
}

interface SucursalOption {
  id: number;
  nombre: string;
}

interface ArticuloCatalogoOption {
  id: number;
  sku: string;
  descripcion: string;
  tipo: string;
}

interface PanelComponentesDanadosProps {
  sucursales?: SucursalOption[];
  verCostos: boolean;
  puedeGestionarEstado: boolean;
  puedeEliminar: boolean;
  sucursalPorDefectoId?: number | null;
  origenPorDefecto?: "STOCK_DANADO" | "TALLER_PREPARACION" | "GARANTIA";
  onCambioStock?: () => void;
}

const ETIQUETAS_ORIGEN: Record<string, { label: string; badge: string }> = {
  GARANTIA: {
    label: "Garantía Cliente",
    badge: "bg-purple-50 text-purple-700 border-purple-200",
  },
  TALLER_PREPARACION: {
    label: "Taller / Preparación",
    badge: "bg-blue-50 text-blue-700 border-blue-200",
  },
  STOCK_DANADO: {
    label: "Stock Dañado",
    badge: "bg-amber-50 text-amber-800 border-amber-200",
  },
};

const ETIQUETAS_ESTADO: Record<string, { label: string; badge: string }> = {
  PENDIENTE_REVISION: {
    label: "Pendiente Revisión",
    badge: "bg-amber-50 text-amber-800 border-amber-200",
  },
  RECLAMO_PROVEEDOR: {
    label: "Reclamo Proveedor",
    badge: "bg-orange-50 text-orange-800 border-orange-200",
  },
  PARA_REPUESTO: {
    label: "Para Repuesto",
    badge: "bg-sky-50 text-sky-800 border-sky-200",
  },
  DESECHO_MERMA: {
    label: "Desecho / Merma",
    badge: "bg-red-50 text-red-700 border-red-200",
  },
  RESUELTO_PROVEEDOR: {
    label: "Resuelto Proveedor",
    badge: "bg-emerald-50 text-emerald-700 border-emerald-200",
  },
};

function fmtUsd(val?: number): string {
  return `$${Number(val || 0).toLocaleString("es-VE", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export default function PanelComponentesDanados({
  sucursales: sucursalesProp,
  verCostos,
  puedeGestionarEstado,
  puedeEliminar,
  sucursalPorDefectoId,
  origenPorDefecto = "STOCK_DANADO",
  onCambioStock,
}: PanelComponentesDanadosProps) {
  const [sucursalesLocal, setSucursalesLocal] = useState<SucursalOption[]>(sucursalesProp ?? []);
  const sucursales = sucursalesProp && sucursalesProp.length > 0 ? sucursalesProp : sucursalesLocal;
  const [datos, setDatos] = useState<RespuestaDanados | null>(null);
  const [articulos, setArticulos] = useState<ArticuloCatalogoOption[]>([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState("");
  const [exito, setExito] = useState("");

  // Filtros
  const [buscar, setBuscar] = useState("");
  const [filtroOrigen, setFiltroOrigen] = useState("");
  const [filtroEstado, setFiltroEstado] = useState("");
  const [filtroSucursal, setFiltroSucursal] = useState("");

  // Modal Nuevo Registro
  const [modalCrear, setModalCrear] = useState(false);
  const [guardandoCrear, setGuardandoCrear] = useState(false);
  const [formArticuloId, setFormArticuloId] = useState("");
  const [formDescripcion, setFormDescripcion] = useState("");
  const [formSucursalId, setFormSucursalId] = useState(
    sucursalPorDefectoId ? String(sucursalPorDefectoId) : ""
  );
  const [formCantidad, setFormCantidad] = useState("1");
  const [formOrigen, setFormOrigen] = useState<string>(origenPorDefecto);
  const [formEstado, setFormEstado] = useState<string>("PENDIENTE_REVISION");
  const [formSerial, setFormSerial] = useState("");
  const [formDocRef, setFormDocRef] = useState("");
  const [formMotivo, setFormMotivo] = useState("");
  const [formDescontarStock, setFormDescontarStock] = useState(
    origenPorDefecto === "STOCK_DANADO"
  );

  // Modal Cambiar Estado / Destino
  const [itemEditando, setItemEditando] = useState<ComponenteDanadoItem | null>(null);
  const [editEstado, setEditEstado] = useState("");
  const [editObs, setEditObs] = useState("");
  const [guardandoEdit, setGuardandoEdit] = useState(false);

  const cargarDatos = useCallback(async () => {
    setCargando(true);
    setError("");
    try {
      const qs = new URLSearchParams();
      if (filtroOrigen) qs.set("origen", filtroOrigen);
      if (filtroEstado) qs.set("estado", filtroEstado);
      if (filtroSucursal) qs.set("sucursal_id", filtroSucursal);
      if (buscar.trim()) qs.set("buscar", buscar.trim());
      const resp = await solicitarApi<RespuestaDanados>(
        `/api/inventario/componentes-danados${qs.toString() ? `?${qs.toString()}` : ""}`
      );
      setDatos(resp);
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudieron cargar los componentes dañados.");
    } finally {
      setCargando(false);
    }
  }, [filtroOrigen, filtroEstado, filtroSucursal, buscar]);

  useEffect(() => {
    void cargarDatos();
  }, [cargarDatos]);

  useEffect(() => {
    let activo = true;
    (async () => {
      try {
        const [comp, acc, sucs] = await Promise.all([
          solicitarApi<ArticuloCatalogoOption[]>("/api/catalogo/articulos?tipo=COMPONENTE"),
          solicitarApi<ArticuloCatalogoOption[]>("/api/catalogo/articulos?tipo=ACCESORIO"),
          sucursalesProp && sucursalesProp.length > 0
            ? Promise.resolve(sucursalesProp)
            : solicitarApi<SucursalOption[]>("/api/sucursales"),
        ]);
        if (!activo) return;
        if (sucs && sucs.length > 0) setSucursalesLocal(sucs);
        const mapa = new Map<number, ArticuloCatalogoOption>();
        [...comp, ...acc].forEach((a) => mapa.set(a.id, a));
        setArticulos(
          Array.from(mapa.values()).sort((a, b) =>
            a.descripcion.localeCompare(b.descripcion, "es")
          )
        );
      } catch {
        // Opcional: si falla catálogo aún se puede registrar por descripción libre
      }
    })();
    return () => {
      activo = false;
    };
  }, [sucursalesProp]);

  const abrirModalCrear = () => {
    setFormArticuloId("");
    setFormDescripcion("");
    setFormSucursalId(
      sucursalPorDefectoId
        ? String(sucursalPorDefectoId)
        : sucursales[0]
          ? String(sucursales[0].id)
          : ""
    );
    setFormCantidad("1");
    setFormOrigen(origenPorDefecto);
    setFormEstado("PENDIENTE_REVISION");
    setFormSerial("");
    setFormDocRef("");
    setFormMotivo("");
    setFormDescontarStock(origenPorDefecto === "STOCK_DANADO");
    setModalCrear(true);
  };

  const handleCrear = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!formArticuloId && !formDescripcion.trim()) {
      setError("Selecciona un componente del catálogo o escribe una descripción.");
      return;
    }
    if (formMotivo.trim().length < 3) {
      setError("Describe brevemente el motivo de la falla (mínimo 3 caracteres).");
      return;
    }
    setGuardandoCrear(true);
    setError("");
    setExito("");
    try {
      const creado = await solicitarApi<ComponenteDanadoItem>(
        "/api/inventario/componentes-danados",
        {
          method: "POST",
          body: JSON.stringify({
            articulo_id: formArticuloId ? Number(formArticuloId) : null,
            descripcion: formDescripcion.trim(),
            sucursal_id: formSucursalId ? Number(formSucursalId) : null,
            cantidad: Math.max(1, Number(formCantidad) || 1),
            origen: formOrigen,
            estado: formEstado,
            motivo_falla: formMotivo.trim(),
            serial_equipo: formSerial.trim().toUpperCase(),
            documento_ref: formDocRef.trim(),
            descontar_stock: Boolean(formDescontarStock && formArticuloId),
          }),
        }
      );
      setModalCrear(false);
      setExito(
        `Registrado ${creado.codigo} (${creado.descripcion} ×${creado.cantidad})${
          creado.descontado_stock ? " y descontado del stock vendible." : "."
        }`
      );
      await cargarDatos();
      if (creado.descontado_stock && onCambioStock) {
        onCambioStock();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo registrar el componente dañado.");
    } finally {
      setGuardandoCrear(false);
    }
  };

  const handleGuardarEstado = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!itemEditando) return;
    setGuardandoEdit(true);
    setError("");
    setExito("");
    try {
      await solicitarApi(`/api/inventario/componentes-danados/${itemEditando.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          estado: editEstado,
          observacion_resolucion: editObs.trim(),
        }),
      });
      setExito(`Actualizado ${itemEditando.codigo} a ${ETIQUETAS_ESTADO[editEstado]?.label || editEstado}.`);
      setItemEditando(null);
      await cargarDatos();
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo actualizar el estado.");
    } finally {
      setGuardandoEdit(false);
    }
  };

  const handleEliminar = async (item: ComponenteDanadoItem) => {
    const msg = item.descontado_stock
      ? `¿Eliminar ${item.codigo} (${item.descripcion})? También se revertirá el descuento de stock (+${item.cantidad}).`
      : `¿Eliminar el registro ${item.codigo} (${item.descripcion})?`;
    if (!window.confirm(msg)) return;
    setError("");
    setExito("");
    try {
      await solicitarApi(
        `/api/inventario/componentes-danados/${item.id}?revertir_stock=${item.descontado_stock ? "true" : "false"}`,
        { method: "DELETE" }
      );
      setExito(`Registro ${item.codigo} eliminado.`);
      await cargarDatos();
      if (item.descontado_stock && onCambioStock) {
        onCambioStock();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo eliminar el registro.");
    }
  };

  const resumen = datos?.resumen;
  const items = useMemo(() => datos?.items ?? [], [datos]);

  return (
    <div className="space-y-4">
      {/* Encabezado y acción principal */}
      <div className="flex flex-col gap-3 rounded-2xl border border-neutral-200 bg-white p-4 shadow-sm sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="flex items-center gap-2 text-base font-bold text-[#001D3D]">
            <PackageX className="h-5 w-5 text-[#003566]" />
            Cementerio / Cuarentena de Componentes Dañados
          </h2>
          <p className="text-xs text-neutral-500">
            Controla piezas malas recibidas por <strong>Garantía</strong> (automático desde Devoluciones),{" "}
            <strong>Taller / Preparación</strong> o <strong>Stock dañado</strong> sin mezclarlas con el inventario vendible.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void cargarDatos()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-neutral-200 bg-white px-3 py-2 text-xs font-semibold text-neutral-700 hover:bg-neutral-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${cargando ? "animate-spin" : ""}`} />
            Actualizar
          </button>
          <button
            type="button"
            onClick={abrirModalCrear}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#003566] px-3.5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-[#001D3D]"
          >
            <Plus className="h-4 w-4" />
            Registrar Pieza Dañada
          </button>
        </div>
      </div>

      {/* KPIs */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <div className="rounded-xl border border-neutral-200 bg-white p-3">
          <p className="text-[11px] font-medium text-neutral-500">Unidades totales</p>
          <p className="mt-1 text-xl font-bold text-[#001D3D]">{resumen?.total_unidades ?? 0}</p>
        </div>
        <div className="rounded-xl border border-amber-200 bg-amber-50/50 p-3">
          <p className="text-[11px] font-medium text-amber-800">Pend. Revisión</p>
          <p className="mt-1 text-xl font-bold text-amber-900">
            {resumen?.por_estado?.PENDIENTE_REVISION ?? 0}
          </p>
        </div>
        <div className="rounded-xl border border-orange-200 bg-orange-50/50 p-3">
          <p className="text-[11px] font-medium text-orange-800">Reclamo Proveedor</p>
          <p className="mt-1 text-xl font-bold text-orange-900">
            {resumen?.por_estado?.RECLAMO_PROVEEDOR ?? 0}
          </p>
        </div>
        <div className="rounded-xl border border-sky-200 bg-sky-50/50 p-3">
          <p className="text-[11px] font-medium text-sky-800">Para Repuesto</p>
          <p className="mt-1 text-xl font-bold text-sky-900">
            {resumen?.por_estado?.PARA_REPUESTO ?? 0}
          </p>
        </div>
        <div className="rounded-xl border border-red-200 bg-red-50/50 p-3">
          <p className="text-[11px] font-medium text-red-700">Desecho / Merma</p>
          <p className="mt-1 text-xl font-bold text-red-800">
            {resumen?.por_estado?.DESECHO_MERMA ?? 0}
          </p>
        </div>
        {verCostos ? (
          <div className="rounded-xl border border-neutral-200 bg-[#001D3D] p-3 text-white">
            <p className="text-[11px] font-medium text-neutral-300">Costo en Cuarentena</p>
            <p className="mt-1 text-xl font-bold text-[#ff875e]">
              {fmtUsd(resumen?.costo_total_activo_usd)}
            </p>
          </div>
        ) : (
          <div className="rounded-xl border border-purple-200 bg-purple-50/50 p-3">
            <p className="text-[11px] font-medium text-purple-800">Desde Garantías</p>
            <p className="mt-1 text-xl font-bold text-purple-900">
              {resumen?.por_origen?.GARANTIA ?? 0}
            </p>
          </div>
        )}
      </div>

      {/* Mensajes */}
      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-700">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {/* Filtros */}
      <div className="grid grid-cols-1 gap-2 rounded-2xl border border-neutral-200 bg-white p-3 sm:grid-cols-4">
        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-neutral-400" />
          <input
            type="text"
            value={buscar}
            onChange={(e) => setBuscar(e.target.value)}
            placeholder="Buscar código, pieza, serial, nota..."
            className="w-full rounded-xl border border-neutral-200 bg-[#F6F6F6] py-2 pl-9 pr-3 text-xs text-[#001D3D] outline-none focus:border-[#003566] focus:bg-white"
          />
        </div>
        <select
          value={filtroOrigen}
          onChange={(e) => setFiltroOrigen(e.target.value)}
          className="rounded-xl border border-neutral-200 bg-[#F6F6F6] px-3 py-2 text-xs text-[#001D3D] outline-none focus:border-[#003566] focus:bg-white"
        >
          <option value="">Todos los orígenes</option>
          <option value="GARANTIA">Garantía Cliente</option>
          <option value="TALLER_PREPARACION">Taller / Preparación</option>
          <option value="STOCK_DANADO">Stock Dañado</option>
        </select>
        <select
          value={filtroEstado}
          onChange={(e) => setFiltroEstado(e.target.value)}
          className="rounded-xl border border-neutral-200 bg-[#F6F6F6] px-3 py-2 text-xs text-[#001D3D] outline-none focus:border-[#003566] focus:bg-white"
        >
          <option value="">Todos los destinos / estados</option>
          <option value="PENDIENTE_REVISION">Pendiente Revisión</option>
          <option value="RECLAMO_PROVEEDOR">Reclamo Proveedor</option>
          <option value="PARA_REPUESTO">Para Repuesto</option>
          <option value="DESECHO_MERMA">Desecho / Merma</option>
          <option value="RESUELTO_PROVEEDOR">Resuelto Proveedor</option>
        </select>
        <select
          value={filtroSucursal}
          onChange={(e) => setFiltroSucursal(e.target.value)}
          className="rounded-xl border border-neutral-200 bg-[#F6F6F6] px-3 py-2 text-xs text-[#001D3D] outline-none focus:border-[#003566] focus:bg-white"
        >
          <option value="">Todas las sucursales</option>
          {sucursales.map((s) => (
            <option key={s.id} value={s.id}>
              {s.nombre}
            </option>
          ))}
        </select>
      </div>

      {/* Tabla */}
      <div className="overflow-hidden rounded-2xl border border-neutral-200 bg-white shadow-sm">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-neutral-200 text-left text-xs">
            <thead className="bg-[#F6F6F6] text-[11px] font-semibold uppercase tracking-wide text-neutral-600">
              <tr>
                <th className="px-3 py-2.5">Código / Fecha</th>
                <th className="px-3 py-2.5">Componente / Pieza</th>
                <th className="px-3 py-2.5 text-center">Cant.</th>
                <th className="px-3 py-2.5">Origen / Referencia</th>
                <th className="px-3 py-2.5">Falla / Resolución</th>
                <th className="px-3 py-2.5">Estado / Destino</th>
                {verCostos && <th className="px-3 py-2.5 text-right">Costo</th>}
                {(puedeGestionarEstado || puedeEliminar) && (
                  <th className="px-3 py-2.5 text-right">Acciones</th>
                )}
              </tr>
            </thead>
            <tbody className="divide-y divide-neutral-100">
              {cargando ? (
                <tr>
                  <td
                    colSpan={verCostos ? 8 : 7}
                    className="px-4 py-8 text-center text-neutral-400"
                  >
                    Cargando bandeja de componentes dañados...
                  </td>
                </tr>
              ) : items.length === 0 ? (
                <tr>
                  <td
                    colSpan={verCostos ? 8 : 7}
                    className="px-4 py-8 text-center text-neutral-500"
                  >
                    No hay componentes dañados registrados con los filtros actuales.
                  </td>
                </tr>
              ) : (
                items.map((item) => {
                  const org = ETIQUETAS_ORIGEN[item.origen] || {
                    label: item.origen,
                    badge: "bg-neutral-100 text-neutral-700 border-neutral-200",
                  };
                  const est = ETIQUETAS_ESTADO[item.estado] || {
                    label: item.estado,
                    badge: "bg-neutral-100 text-neutral-700 border-neutral-200",
                  };
                  return (
                    <tr key={item.id} className="hover:bg-neutral-50/80">
                      <td className="px-3 py-2.5 align-top whitespace-nowrap">
                        <div className="font-mono font-bold text-[#001D3D]">{item.codigo}</div>
                        <div className="text-[11px] text-neutral-500">{item.fecha_registro || "-"}</div>
                        <div className="text-[10px] text-neutral-400">{item.sucursal_nombre}</div>
                      </td>
                      <td className="px-3 py-2.5 align-top">
                        <div className="font-semibold text-[#001D3D]">{item.descripcion}</div>
                        {item.sku && (
                          <div className="font-mono text-[11px] text-neutral-500">SKU: {item.sku}</div>
                        )}
                        {item.descontado_stock && (
                          <span className="mt-1 inline-block rounded bg-neutral-100 px-1.5 py-0.5 text-[10px] font-medium text-neutral-600">
                            Descontado de stock
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-2.5 text-center align-top font-bold text-[#001D3D]">
                        {item.cantidad}
                      </td>
                      <td className="px-3 py-2.5 align-top">
                        <span
                          className={`inline-flex rounded-full border px-2 py-0.5 text-[10px] font-semibold ${org.badge}`}
                        >
                          {org.label}
                        </span>
                        {item.serial_equipo && (
                          <div className="mt-1 font-mono text-[11px] text-neutral-700">
                            Serial: <strong>{item.serial_equipo}</strong>
                          </div>
                        )}
                        {item.documento_ref && (
                          <div className="text-[11px] text-neutral-500">Ref: {item.documento_ref}</div>
                        )}
                        {item.registrado_por && (
                          <div className="text-[10px] text-neutral-400">Por: {item.registrado_por}</div>
                        )}
                      </td>
                      <td className="max-w-xs px-3 py-2.5 align-top">
                        <div className="text-neutral-800">{item.motivo_falla || "—"}</div>
                        {item.observacion_resolucion && (
                          <div className="mt-1 rounded bg-emerald-50/70 px-2 py-1 text-[11px] text-emerald-800">
                            <strong>Resolución:</strong> {item.observacion_resolucion}
                          </div>
                        )}
                      </td>
                      <td className="px-3 py-2.5 align-top whitespace-nowrap">
                        <span
                          className={`inline-flex rounded-full border px-2 py-0.5 text-[10px] font-semibold ${est.badge}`}
                        >
                          {est.label}
                        </span>
                        {item.actualizado_por && (
                          <div className="mt-1 text-[10px] text-neutral-400">
                            Rev: {item.actualizado_por}
                          </div>
                        )}
                      </td>
                      {verCostos && (
                        <td className="px-3 py-2.5 text-right align-top whitespace-nowrap">
                          <div className="font-bold text-[#001D3D]">{fmtUsd(item.costo_total_usd)}</div>
                          {item.cantidad > 1 && (
                            <div className="text-[10px] text-neutral-400">
                              {fmtUsd(item.costo_unitario_usd)} c/u
                            </div>
                          )}
                        </td>
                      )}
                      {(puedeGestionarEstado || puedeEliminar) && (
                        <td className="px-3 py-2.5 text-right align-top whitespace-nowrap">
                          <div className="inline-flex items-center gap-1.5">
                            {puedeGestionarEstado && (
                              <button
                                type="button"
                                onClick={() => {
                                  setItemEditando(item);
                                  setEditEstado(item.estado);
                                  setEditObs(item.observacion_resolucion || "");
                                }}
                                className="inline-flex items-center gap-1 rounded-lg border border-neutral-200 bg-white px-2 py-1 text-[11px] font-semibold text-neutral-700 hover:border-[#003566] hover:text-[#003566]"
                              >
                                <Wrench className="h-3 w-3" />
                                Destino
                              </button>
                            )}
                            {puedeEliminar && (
                              <button
                                type="button"
                                onClick={() => void handleEliminar(item)}
                                title="Eliminar registro"
                                className="rounded-lg border border-red-200 bg-white p-1 text-red-600 hover:bg-red-50"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            )}
                          </div>
                        </td>
                      )}
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Modal: Registrar Componente Dañado */}
      {modalCrear && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="w-full max-w-lg rounded-2xl bg-white p-5 shadow-xl">
            <div className="mb-4 flex items-center justify-between border-b border-neutral-100 pb-3">
              <h3 className="flex items-center gap-2 text-base font-bold text-[#001D3D]">
                <PackageX className="h-5 w-5 text-[#003566]" />
                Registrar Componente / Accesorio Dañado
              </h3>
              <button
                type="button"
                onClick={() => setModalCrear(false)}
                className="rounded-lg p-1 text-neutral-400 hover:bg-neutral-100 hover:text-neutral-700"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <form onSubmit={handleCrear} className="space-y-3 text-xs">
              <div>
                <label className="mb-1 block font-semibold text-neutral-700">
                  Componente del catálogo (opcional si es pieza sin SKU)
                </label>
                <select
                  value={formArticuloId}
                  onChange={(e) => {
                    setFormArticuloId(e.target.value);
                    const art = articulos.find((a) => String(a.id) === e.target.value);
                    if (art && !formDescripcion.trim()) {
                      setFormDescripcion(art.descripcion);
                    }
                  }}
                  className="w-full rounded-xl border border-neutral-200 bg-[#F6F6F6] px-3 py-2 text-[#001D3D] outline-none focus:border-[#003566] focus:bg-white"
                >
                  <option value="">— Seleccionar del catálogo (o escribir abajo) —</option>
                  {articulos.map((a) => (
                    <option key={a.id} value={a.id}>
                      [{a.sku}] {a.descripcion}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="mb-1 block font-semibold text-neutral-700">
                  Descripción de la pieza dañada
                </label>
                <input
                  type="text"
                  value={formDescripcion}
                  onChange={(e) => setFormDescripcion(e.target.value)}
                  placeholder="Ej: Cargador Tipo-C 65W / Batería interna / SSD M.2 256GB"
                  className="w-full rounded-xl border border-neutral-200 bg-[#F6F6F6] px-3 py-2 text-[#001D3D] outline-none focus:border-[#003566] focus:bg-white"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block font-semibold text-neutral-700">Origen</label>
                  <select
                    value={formOrigen}
                    onChange={(e) => {
                      setFormOrigen(e.target.value);
                      setFormDescontarStock(e.target.value === "STOCK_DANADO");
                    }}
                    className="w-full rounded-xl border border-neutral-200 bg-[#F6F6F6] px-3 py-2 text-[#001D3D] outline-none focus:border-[#003566] focus:bg-white"
                  >
                    <option value="STOCK_DANADO">Stock Dañado (Tienda / Depósito)</option>
                    <option value="TALLER_PREPARACION">Retirado en Taller / Preparación</option>
                    <option value="GARANTIA">Recibido por Garantía</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block font-semibold text-neutral-700">Sucursal</label>
                  <select
                    value={formSucursalId}
                    onChange={(e) => setFormSucursalId(e.target.value)}
                    className="w-full rounded-xl border border-neutral-200 bg-[#F6F6F6] px-3 py-2 text-[#001D3D] outline-none focus:border-[#003566] focus:bg-white"
                  >
                    {sucursales.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.nombre}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="mb-1 block font-semibold text-neutral-700">Cantidad</label>
                  <input
                    type="number"
                    min={1}
                    max={500}
                    value={formCantidad}
                    onChange={(e) => setFormCantidad(e.target.value)}
                    className="w-full rounded-xl border border-neutral-200 bg-[#F6F6F6] px-3 py-2 text-[#001D3D] outline-none focus:border-[#003566] focus:bg-white"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-semibold text-neutral-700">
                    Serial Equipo (opc.)
                  </label>
                  <input
                    type="text"
                    value={formSerial}
                    onChange={(e) => setFormSerial(e.target.value.toUpperCase())}
                    placeholder="Ej: PF242DG2"
                    className="w-full rounded-xl border border-neutral-200 bg-[#F6F6F6] px-3 py-2 font-mono text-[#001D3D] outline-none focus:border-[#003566] focus:bg-white"
                  />
                </div>
                <div>
                  <label className="mb-1 block font-semibold text-neutral-700">Destino inicial</label>
                  <select
                    value={formEstado}
                    onChange={(e) => setFormEstado(e.target.value)}
                    className="w-full rounded-xl border border-neutral-200 bg-[#F6F6F6] px-3 py-2 text-[#001D3D] outline-none focus:border-[#003566] focus:bg-white"
                  >
                    <option value="PENDIENTE_REVISION">Pendiente Revisión</option>
                    <option value="RECLAMO_PROVEEDOR">Reclamo Proveedor</option>
                    <option value="PARA_REPUESTO">Para Repuesto</option>
                    <option value="DESECHO_MERMA">Desecho / Merma</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="mb-1 block font-semibold text-neutral-700">
                  Motivo de la falla *
                </label>
                <textarea
                  rows={2}
                  required
                  value={formMotivo}
                  onChange={(e) => setFormMotivo(e.target.value)}
                  placeholder="Ej: No carga / voltaje inestable / sectores dañados / pantalla con líneas..."
                  className="w-full rounded-xl border border-neutral-200 bg-[#F6F6F6] px-3 py-2 text-[#001D3D] outline-none focus:border-[#003566] focus:bg-white"
                />
              </div>

              {formArticuloId && (
                <label className="flex cursor-pointer items-start gap-2 rounded-xl border border-amber-200 bg-amber-50/70 p-2.5 text-[11px] text-amber-900">
                  <input
                    type="checkbox"
                    checked={formDescontarStock}
                    onChange={(e) => setFormDescontarStock(e.target.checked)}
                    className="mt-0.5 rounded border-amber-400 text-[#003566]"
                  />
                  <span>
                    <strong>Descontar del stock vendible de esta sucursal</strong> (marcar solo si la pieza
                    dañada estaba contabilizada en stock disponible; dejar desmarcado si salió de una laptop
                    o devolución de cliente).
                  </span>
                </label>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setModalCrear(false)}
                  className="rounded-xl border border-neutral-200 px-4 py-2 font-semibold text-neutral-600 hover:bg-neutral-50"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardandoCrear}
                  className="rounded-xl bg-[#003566] px-4 py-2 font-semibold text-white hover:bg-[#001D3D] disabled:opacity-60"
                >
                  {guardandoCrear ? "Guardando..." : "Guardar en Dañados"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal: Actualizar Estado / Destino */}
      {itemEditando && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="w-full max-w-md rounded-2xl bg-white p-5 shadow-xl">
            <div className="mb-3 flex items-center justify-between border-b border-neutral-100 pb-2.5">
              <h3 className="text-sm font-bold text-[#001D3D]">
                Definir Destino · {itemEditando.codigo}
              </h3>
              <button
                type="button"
                onClick={() => setItemEditando(null)}
                className="rounded-lg p-1 text-neutral-400 hover:bg-neutral-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <p className="mb-3 text-xs text-neutral-600">
              <strong>{itemEditando.descripcion}</strong> (×{itemEditando.cantidad})
            </p>
            <form onSubmit={handleGuardarEstado} className="space-y-3 text-xs">
              <div>
                <label className="mb-1 block font-semibold text-neutral-700">Estado / Destino</label>
                <select
                  value={editEstado}
                  onChange={(e) => setEditEstado(e.target.value)}
                  className="w-full rounded-xl border border-neutral-200 bg-[#F6F6F6] px-3 py-2 text-[#001D3D] outline-none focus:border-[#003566] focus:bg-white"
                >
                  <option value="PENDIENTE_REVISION">Pendiente Revisión</option>
                  <option value="RECLAMO_PROVEEDOR">Reclamo a Proveedor (RMA)</option>
                  <option value="PARA_REPUESTO">Para Repuesto / Revisión</option>
                  <option value="DESECHO_MERMA">Desecho / Merma definitiva</option>
                  <option value="RESUELTO_PROVEEDOR">Resuelto por Proveedor (reemplazado / nota crédito)</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block font-semibold text-neutral-700">
                  Observación de resolución
                </label>
                <textarea
                  rows={3}
                  value={editObs}
                  onChange={(e) => setEditObs(e.target.value)}
                  placeholder="Ej: Enviado a proveedor el 10/12 / Descartado por corto en placa..."
                  className="w-full rounded-xl border border-neutral-200 bg-[#F6F6F6] px-3 py-2 text-[#001D3D] outline-none focus:border-[#003566] focus:bg-white"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setItemEditando(null)}
                  className="rounded-xl border border-neutral-200 px-4 py-2 font-semibold text-neutral-600 hover:bg-neutral-50"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardandoEdit}
                  className="rounded-xl bg-[#003566] px-4 py-2 font-semibold text-white hover:bg-[#001D3D] disabled:opacity-60"
                >
                  {guardandoEdit ? "Guardando..." : "Guardar Destino"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

