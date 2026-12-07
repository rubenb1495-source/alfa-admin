"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowDownUp,
  BarChart3,
  CheckCircle2,
  ClipboardCheck,
  Clock,
  Copy,
  FileSpreadsheet,
  Lock,
  Pencil,
  Plus,
  Printer,
  RefreshCw,
  Save,
  ScanBarcode,
  Search,
  Trash2,
  TrendingUp,
  X,
} from "lucide-react";
import ModulePanelLayout, {
  type KpiCardItem,
  type ModuleTabItem,
} from "@/components/ModulePanelLayout";
import { usarSesion } from "@/contexto/SesionContexto";
import { usePermisos } from "@/lib/permisos";
import { copiarTextoPortapapeles } from "@/lib/whatsapp";
import {
  abrirPdfEnPestanaApi,
  descargarPdfApi,
  ErrorApi,
  fechaHoyCaracas,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";

function EstadoBadge({
  estado,
  variante = "neutro",
}: {
  estado: string;
  variante?: "ok" | "pendiente" | "alerta" | "neutro";
}) {
  const clases =
    variante === "ok"
      ? "bg-emerald-50 text-emerald-700 border-emerald-200"
      : variante === "pendiente"
        ? "bg-amber-50 text-amber-800 border-amber-200"
        : variante === "alerta"
          ? "bg-red-50 text-red-700 border-red-200"
          : "bg-slate-100 text-slate-600 border-slate-200";
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded-lg border text-[10px] font-bold uppercase ${clases}`}
    >
      {estado}
    </span>
  );
}

interface AuditoriaResumen {
  id: number;
  codigo: string;
  sucursal_id: number | null;
  sucursal: string;
  fecha_inicio_periodo: string;
  fecha_corte: string;
  conteo_ciego: boolean;
  modo_ciego_activo: boolean;
  estado: string;
  observaciones: string;
  creado_por: string;
  cerrado_por: string | null;
  creado_en: string | null;
  cerrado_en: string | null;
  resumen: {
    total_items: number;
    verificados: number;
    pendientes: number;
    confirmados: number | null;
    faltantes: number | null;
    sobrantes: number | null;
    teorico_uds: number | null;
    contado_uds: number;
    diferencia_uds: number | null;
    venta_teorica_usd: number | null;
    varianza_venta_usd: number | null;
    costo_teorico_usd?: number;
    varianza_costo_usd?: number;
  };
  detalles?: AuditoriaDetalleItem[];
}

interface AuditoriaDetalleItem {
  id: number;
  tipo_item: string;
  sucursal_id: number | null;
  sucursal: string;
  equipo_id: number | null;
  articulo_id: number | null;
  serial: string;
  sku: string;
  descripcion: string;
  categoria: string;
  estado_equipo: string;
  cantidad_teorica: number | null;
  cantidad_contada: number | null;
  diferencia: number | null;
  estado_verificacion: string;
  precio_venta_usd: number;
  costo_unitario_usd?: number;
  costo_total_usd?: number;
  observacion: string;
  verificado_en: string | null;
}

interface FlujoSemanalResp {
  desde: string;
  hasta: string;
  total_movimientos: number;
  total_entradas_uds: number;
  total_salidas_uds: number;
  variacion_neta_uds: number;
  costo_entradas_usd?: number;
  costo_salidas_usd?: number;
  resumen_por_tipo: {
    tipo: string;
    movimientos: number;
    unidades_entrada: number;
    unidades_salida: number;
  }[];
  movimientos: {
    id: number;
    fecha: string;
    tipo: string;
    direccion: "ENTRADA" | "SALIDA";
    sucursal: string;
    serial: string;
    sku: string;
    descripcion: string;
    cantidad: number;
    documento_ref: string;
    motivo: string;
    usuario: string;
    costo_unitario_usd?: number;
    costo_total_usd?: number;
  }[];
}

interface AntiguedadResp {
  fecha_corte: string;
  total_equipos: number;
  total_venta_usd: number;
  total_costo_usd?: number;
  equipos_mas_60_dias: number;
  equipos_mas_90_dias: number;
  capital_inmovilizado_60_mas_usd?: number;
  capital_inmovilizado_90_mas_usd?: number;
  tramos: {
    codigo: string;
    etiqueta: string;
    cantidad: number;
    porcentaje_uds: number;
    venta_total_usd: number;
    costo_total_usd?: number;
  }[];
  equipos: {
    equipo_id: number;
    serial: string;
    modelo: string;
    configuracion: string;
    categoria: string;
    sucursal: string;
    estado: string;
    fecha_ingreso: string;
    dias_en_inventario: number;
    tramo: string;
    tramo_etiqueta: string;
    estrategia_sugerida: string;
    precio_venta_usd: number;
    costo_usd?: number;
    margen_potencial_usd?: number;
  }[];
}

interface ParetoResp {
  desde: string;
  hasta: string;
  total_productos_vendidos: number;
  total_unidades_vendidas: number;
  total_ingresos_usd: number;
  resumen_abc: {
    A: { productos: number; porcentaje_productos: number; ingresos_usd: number; porcentaje_ingresos: number };
    B: { productos: number; porcentaje_productos: number; ingresos_usd: number; porcentaje_ingresos: number };
    C: { productos: number; porcentaje_productos: number; ingresos_usd: number; porcentaje_ingresos: number };
  };
  alertas_reposicion_clase_a: ParetoItem[];
  ranking: ParetoItem[];
}

interface ParetoItem {
  posicion: number;
  articulo_id: number | null;
  sku: string;
  descripcion: string;
  tipo: string;
  categoria: string;
  unidades_vendidas: number;
  ingresos_usd: number;
  participacion_pct: number;
  acumulado_pct: number;
  clase_abc: "A" | "B" | "C";
  stock_actual: number;
  velocidad_semanal_uds: number;
  requiere_reposicion_prioritaria: boolean;
}

function restarDiasIso(iso: string, dias: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(y, (m || 1) - 1, d || 1);
  dt.setDate(dt.getDate() - dias);
  const yy = dt.getFullYear();
  const mm = String(dt.getMonth() + 1).padStart(2, "0");
  const dd = String(dt.getDate()).padStart(2, "0");
  return `${yy}-${mm}-${dd}`;
}

export default function PaginaAuditoriaInventario() {
  const { usuario } = usarSesion();
  const permisos = usePermisos();
  const verCostos = permisos.puedeVerCostos;
  const esAdmin = permisos.esAdmin;

  const hoy = useMemo(() => fechaHoyCaracas(), []);
  const [fechaDesde, setFechaDesde] = useState(() => restarDiasIso(hoy, 30));
  const [fechaHasta, setFechaHasta] = useState(hoy);
  const [sucursalId, setSucursalId] = useState("");
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);

  const [pestana, setPestana] = useState<"conteo" | "flujo" | "aging" | "pareto">("conteo");
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Auditorías semanales
  const [auditorias, setAuditorias] = useState<AuditoriaResumen[]>([]);
  const [auditoriaActiva, setAuditoriaActiva] = useState<AuditoriaResumen | null>(null);
  const [modalNueva, setModalNueva] = useState(false);
  const [nuevaSucursalId, setNuevaSucursalId] = useState("");
  const [nuevoConteoCiego, setNuevoConteoCiego] = useState(true);
  const [nuevaObs, setNuevaObs] = useState("");
  const [procesando, setProcesando] = useState(false);

  // Escaneo & conteo en vivo
  const [serialScan, setSerialScan] = useState("");
  const [filtroDetalle, setFiltroDetalle] = useState("");
  const [filtroTipoDetalle, setFiltroTipoDetalle] = useState("");
  const [conteosEdit, setConteosEdit] = useState<Record<number, string>>({});
  const [modalCerrar, setModalCerrar] = useState(false);
  const [aplicarAjustesCierre, setAplicarAjustesCierre] = useState(false);
  const [obsCierre, setObsCierre] = useState("");

  // Modal editar ítem/serial mal tipeado en auditoría abierta
  const [detalleEditar, setDetalleEditar] = useState<AuditoriaDetalleItem | null>(null);
  const [editSerialDet, setEditSerialDet] = useState("");
  const [editCantDet, setEditCantDet] = useState("");
  const [editObsDet, setEditObsDet] = useState("");
  const [editCorregirInv, setEditCorregirInv] = useState(false);

  const abrirEditarDetalle = (d: AuditoriaDetalleItem) => {
    setDetalleEditar(d);
    setEditSerialDet(d.serial || "");
    setEditCantDet(d.cantidad_contada !== null ? String(d.cantidad_contada) : "1");
    setEditObsDet(d.observacion || "");
    setEditCorregirInv(false);
  };

  const guardarEdicionDetalle = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!auditoriaActiva || !detalleEditar) return;
    setProcesando(true);
    setError(null);
    setExito(null);
    try {
      const payload: Record<string, unknown> = {
        observacion: editObsDet.trim(),
        corregir_en_inventario: editCorregirInv,
      };
      if (detalleEditar.tipo_item === "EQUIPO" && editSerialDet.trim()) {
        payload.serial = editSerialDet.trim().toUpperCase();
      }
      if (editCantDet.trim() !== "") {
        payload.cantidad_contada = Math.max(0, Number(editCantDet) || 0);
      }
      const res = await solicitarApi<{ mensaje: string }>(
        `/api/logistica/auditoria-inventario/${auditoriaActiva.id}/detalles/${detalleEditar.id}`,
        {
          method: "PATCH",
          body: JSON.stringify(payload),
        }
      );
      setDetalleEditar(null);
      setExito(res.mensaje || "Registro corregido correctamente.");
      await seleccionarAuditoria(auditoriaActiva.id);
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo corregir el registro."
      );
    } finally {
      setProcesando(false);
    }
  };

  const eliminarOResetearDetalle = async (d: AuditoriaDetalleItem) => {
    if (!auditoriaActiva) return;
    const esSobrante = (d.cantidad_teorica ?? 0) === 0;
    const ident = d.serial || d.sku || `#${d.id}`;
    const ok = window.confirm(
      esSobrante
        ? `¿Eliminar el serial sobrante "${ident}" del conteo de esta auditoría?`
        : `¿Reiniciar el conteo de "${ident}" a PENDIENTE?`
    );
    if (!ok) return;
    setProcesando(true);
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<{ mensaje: string }>(
        `/api/logistica/auditoria-inventario/${auditoriaActiva.id}/detalles/${d.id}`,
        { method: "DELETE" }
      );
      setExito(res.mensaje || "Conteo actualizado.");
      await seleccionarAuditoria(auditoriaActiva.id);
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo actualizar el registro."
      );
    } finally {
      setProcesando(false);
    }
  };

  // Análisis
  const [flujo, setFlujo] = useState<FlujoSemanalResp | null>(null);
  const [aging, setAging] = useState<AntiguedadResp | null>(null);
  const [filtroTramoAging, setFiltroTramoAging] = useState("");
  const [pareto, setPareto] = useState<ParetoResp | null>(null);

  const cargarTodo = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const pSuc = sucursalId ? `&sucursal_id=${sucursalId}` : "";
      const qSuc = sucursalId ? `?sucursal_id=${sucursalId}` : "";
      const [respSuc, respAuds, respFlujo, respAging, respPareto] = await Promise.all([
        solicitarApi<Sucursal[]>("/api/sucursales"),
        solicitarApi<AuditoriaResumen[]>(`/api/logistica/auditoria-inventario${qSuc}`),
        solicitarApi<FlujoSemanalResp>(
          `/api/logistica/auditoria-inventario/analisis/flujo-semanal?desde=${fechaDesde}&hasta=${fechaHasta}${pSuc}`
        ),
        solicitarApi<AntiguedadResp>(
          `/api/logistica/auditoria-inventario/analisis/antiguedad${qSuc}`
        ),
        solicitarApi<ParetoResp>(
          `/api/logistica/auditoria-inventario/analisis/pareto?desde=${fechaDesde}&hasta=${fechaHasta}${pSuc}`
        ),
      ]);
      setSucursales(respSuc);
      setAuditorias(respAuds);
      setFlujo(respFlujo);
      setAging(respAging);
      setPareto(respPareto);

      if (respAuds.length > 0) {
        const idObj =
          auditoriaActiva && respAuds.some((a) => a.id === auditoriaActiva.id)
            ? auditoriaActiva.id
            : respAuds[0].id;
        const det = await solicitarApi<AuditoriaResumen>(
          `/api/logistica/auditoria-inventario/${idObj}`
        );
        setAuditoriaActiva(det);
      } else {
        setAuditoriaActiva(null);
      }
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar la auditoría semanal de inventario."
      );
    } finally {
      setCargando(false);
    }
  }, [sucursalId, fechaDesde, fechaHasta, auditoriaActiva?.id]);

  useEffect(() => {
    void cargarTodo();
  }, [cargarTodo]);

  const seleccionarAuditoria = async (id: number) => {
    setError(null);
    try {
      const det = await solicitarApi<AuditoriaResumen>(
        `/api/logistica/auditoria-inventario/${id}`
      );
      setAuditoriaActiva(det);
      setConteosEdit({});
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo abrir la sesión."
      );
    }
  };

  const abrirNuevaAuditoria = async (e: React.FormEvent) => {
    e.preventDefault();
    setProcesando(true);
    setError(null);
    setExito(null);
    try {
      const creada = await solicitarApi<AuditoriaResumen>(
        "/api/logistica/auditoria-inventario",
        {
          method: "POST",
          body: JSON.stringify({
            sucursal_id: nuevaSucursalId ? Number(nuevaSucursalId) : null,
            conteo_ciego: nuevoConteoCiego,
            observaciones: nuevaObs.trim(),
          }),
        }
      );
      setModalNueva(false);
      setNuevaObs("");
      setAuditoriaActiva(creada);
      setExito(`Auditoría semanal ${creada.codigo} abierta (${creada.resumen.total_items} ítems congelados).`);
      await cargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo abrir la auditoría."
      );
    } finally {
      setProcesando(false);
    }
  };

  const manejarEscanearSerial = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!auditoriaActiva || !serialScan.trim()) return;
    setError(null);
    setExito(null);
    try {
      const resp = await solicitarApi<{ mensaje: string; resultado: string }>(
        `/api/logistica/auditoria-inventario/${auditoriaActiva.id}/escanear-serial`,
        {
          method: "POST",
          body: JSON.stringify({ serial: serialScan.trim() }),
        }
      );
      setSerialScan("");
      setExito(resp.mensaje);
      await seleccionarAuditoria(auditoriaActiva.id);
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "Error al escanear serial."
      );
    }
  };

  const guardarConteosEditados = async () => {
    if (!auditoriaActiva) return;
    const items = Object.entries(conteosEdit)
      .filter(([, v]) => v !== "")
      .map(([id, v]) => ({
        detalle_id: Number(id),
        cantidad_contada: Math.max(0, Math.floor(Number(v) || 0)),
        observacion: "",
      }));
    if (items.length === 0) {
      setError("Ingresa al menos una cantidad contada para guardar.");
      return;
    }
    setProcesando(true);
    setError(null);
    setExito(null);
    try {
      const resp = await solicitarApi<{ mensaje: string }>(
        `/api/logistica/auditoria-inventario/${auditoriaActiva.id}/conteo`,
        {
          method: "PATCH",
          body: JSON.stringify({ items }),
        }
      );
      setConteosEdit({});
      setExito(resp.mensaje);
      await seleccionarAuditoria(auditoriaActiva.id);
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo guardar el conteo."
      );
    } finally {
      setProcesando(false);
    }
  };

  const confirmarCierreAuditoria = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!auditoriaActiva) return;
    setProcesando(true);
    setError(null);
    setExito(null);
    try {
      const cerrada = await solicitarApi<AuditoriaResumen & { ajustes_aplicados?: number }>(
        `/api/logistica/auditoria-inventario/${auditoriaActiva.id}/cerrar`,
        {
          method: "POST",
          body: JSON.stringify({
            aplicar_ajustes: aplicarAjustesCierre,
            observaciones: obsCierre.trim(),
          }),
        }
      );
      setModalCerrar(false);
      setObsCierre("");
      setAuditoriaActiva(cerrada);
      setExito(
        `Auditoría ${cerrada.codigo} cerrada e inmutabilizada.${
          cerrada.ajustes_aplicados ? ` Se aplicaron ${cerrada.ajustes_aplicados} ajuste(s) de stock.` : ""
        }`
      );
      await cargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo cerrar la auditoría."
      );
    } finally {
      setProcesando(false);
    }
  };

  const copiarResumenWhatsApp = async (incluirCostosWa: boolean) => {
    const a = auditoriaActiva;
    const lineas: string[] = [
      `📊 *ALFA IMPORTACIONES · AUDITORÍA SEMANAL DE INVENTARIO*`,
      a
        ? `🔖 Sesión: *${a.codigo}* (${a.estado}) · Sede: *${a.sucursal}*`
        : `🏪 Sede: *${sucursalId ? sucursales.find((s) => String(s.id) === sucursalId)?.nombre || "Sucursal" : "Consolidado"}*`,
      `📅 Período: ${a ? `${a.fecha_inicio_periodo} al ${a.fecha_corte}` : `${fechaDesde} al ${fechaHasta}`}`,
      "",
    ];
    if (a) {
      const r = a.resumen;
      lineas.push(
        `✅ *Cuadre Físico:* ${r.verificados}/${r.total_items} ítems verificados`,
        `• Confirmados: ${r.confirmados ?? "Ciego"} · Faltantes: ${r.faltantes ?? "Ciego"} · Sobrantes: ${r.sobrantes ?? "Ciego"}`
      );
      if (incluirCostosWa && verCostos && r.costo_teorico_usd !== undefined) {
        lineas.push(
          `• Valor Costo: ${formatearUsd(r.costo_teorico_usd)} · Varianza Costo: ${formatearUsd(r.varianza_costo_usd ?? 0)}`
        );
      }
      if (r.venta_teorica_usd !== null) {
        lineas.push(`• Valor Venta Promo: ${formatearUsd(r.venta_teorica_usd)}`);
      }
    }
    if (flujo) {
      lineas.push(
        "",
        `🔄 *Flujo Período:* Entradas +${flujo.total_entradas_uds} uds · Salidas -${flujo.total_salidas_uds} uds (Neto: ${flujo.variacion_neta_uds >= 0 ? "+" : ""}${flujo.variacion_neta_uds})`
      );
    }
    if (aging) {
      lineas.push(
        "",
        `⏳ *Antigüedad (Aging):* ${aging.total_equipos} equipos en stock`,
        `• +60 días: *${aging.equipos_mas_60_dias}* eq. · +90 días: *${aging.equipos_mas_90_dias}* eq.${
          incluirCostosWa && verCostos && aging.capital_inmovilizado_90_mas_usd !== undefined
            ? ` (Capital +90d: ${formatearUsd(aging.capital_inmovilizado_90_mas_usd)})`
            : ""
        }`
      );
    }
    if (pareto && pareto.ranking.length > 0) {
      lineas.push(
        "",
        `🏆 *Top Pareto 80/20 (Clase A: ${pareto.resumen_abc.A.productos} prod. = ${pareto.resumen_abc.A.porcentaje_ingresos}% ingresos):*`
      );
      for (const p of pareto.ranking.slice(0, 5)) {
        lineas.push(
          `• [${p.clase_abc}] ${p.descripcion} — ${p.unidades_vendidas} uds (${formatearUsd(p.ingresos_usd)}) · Stock: ${p.stock_actual}${
            p.requiere_reposicion_prioritaria ? " ⚠️ REPONER" : ""
          }`
        );
      }
    }
    await copiarTextoPortapapeles(lineas.join("\n"));
    setExito(
      incluirCostosWa
        ? "Reporte gerencial (con costos) copiado para WhatsApp."
        : "Reporte comercial (sin costos) copiado para WhatsApp."
    );
  };

  const detallesFiltrados = useMemo(() => {
    const lista = auditoriaActiva?.detalles ?? [];
    const q = filtroDetalle.trim().toLowerCase();
    return lista.filter((d) => {
      if (filtroTipoDetalle && d.tipo_item !== filtroTipoDetalle) return false;
      if (q) {
        const txt = `${d.serial} ${d.sku} ${d.descripcion} ${d.categoria} ${d.estado_verificacion}`.toLowerCase();
        if (!txt.includes(q)) return false;
      }
      return true;
    });
  }, [auditoriaActiva?.detalles, filtroDetalle, filtroTipoDetalle]);

  const equiposAgingFiltrados = useMemo(() => {
    const lista = aging?.equipos ?? [];
    if (!filtroTramoAging) return lista;
    return lista.filter((e) => e.tramo === filtroTramoAging);
  }, [aging?.equipos, filtroTramoAging]);

  const kpis: KpiCardItem[] = [
    {
      label: "Cuadre Semanal Activo",
      value: auditoriaActiva
        ? `${auditoriaActiva.resumen.verificados}/${auditoriaActiva.resumen.total_items}`
        : "Sin sesión",
      sublabel: auditoriaActiva
        ? `${auditoriaActiva.codigo} · ${auditoriaActiva.estado}`
        : "Abre una auditoría semanal",
      tone: "brand",
    },
    {
      label: "Flujo Período (Entradas / Salidas)",
      value: flujo
        ? `+${flujo.total_entradas_uds} / -${flujo.total_salidas_uds}`
        : "0 / 0",
      sublabel: flujo
        ? `Variación neta: ${flujo.variacion_neta_uds >= 0 ? "+" : ""}${flujo.variacion_neta_uds} uds`
        : "Sin movimientos",
      tone: "default",
    },
    {
      label: "Equipos > 60 / > 90 días",
      value: aging
        ? `${aging.equipos_mas_60_dias} / ${aging.equipos_mas_90_dias}`
        : "0 / 0",
      sublabel:
        verCostos && aging?.capital_inmovilizado_90_mas_usd !== undefined
          ? `Capital +90d: ${formatearUsd(aging.capital_inmovilizado_90_mas_usd)}`
          : `Total en stock: ${aging?.total_equipos ?? 0} equipos`,
      tone: (aging?.equipos_mas_90_dias ?? 0) > 0 ? "danger" : "success",
    },
    {
      label: "Pareto 80 / 20 (Clase A)",
      value: pareto
        ? `${pareto.resumen_abc.A.productos} SKUs`
        : "0 SKUs",
      sublabel: pareto
        ? `Generan ${pareto.resumen_abc.A.porcentaje_ingresos}% (${formatearUsd(pareto.resumen_abc.A.ingresos_usd)})`
        : "Sin ventas en período",
      tone: "success",
    },
  ];

  const tabsModulo: ModuleTabItem[] = [
    { id: "conteo", label: "1. Conteo Semanal y Cuadre", icon: <ClipboardCheck className="w-4 h-4" /> },
    { id: "flujo", label: "2. Entradas y Salidas", icon: <ArrowDownUp className="w-4 h-4" /> },
    { id: "aging", label: "3. Antigüedad (Aging)", icon: <Clock className="w-4 h-4" /> },
    { id: "pareto", label: "4. Pareto 80 / 20 (ABC)", icon: <TrendingUp className="w-4 h-4" /> },
  ];

  return (
    <ModulePanelLayout
      title="Auditoría Semanal, Antigüedad y Pareto 80/20"
      subtitle="Conteo físico semanal con modo ciego, flujo de entradas/salidas, capital inmovilizado por días en stock y ranking ABC 80/20."
      icon={<ClipboardCheck className="w-6 h-6" />}
      sucursales={sucursales.map((s) => ({ id: s.id, nombre: s.nombre }))}
      selectedSucursal={sucursalId}
      onSucursalChange={setSucursalId}
      desde={fechaDesde}
      hasta={fechaHasta}
      onDesdeChange={setFechaDesde}
      onHastaChange={setFechaHasta}
      tabs={tabsModulo}
      activeTab={pestana}
      onTabChange={(id) => setPestana(id as "conteo" | "flujo" | "aging" | "pareto")}
      primaryAction={{
        label: "Nueva Auditoría Semanal",
        icon: <Plus className="w-4 h-4" />,
        onClick: () => {
          setNuevaSucursalId(sucursalId || String(usuario?.sucursal?.id ?? ""));
          setNuevoConteoCiego(true);
          setModalNueva(true);
        },
      }}
      onExportPdf={
        auditoriaActiva
          ? () =>
              void abrirPdfEnPestanaApi(
                `/api/logistica/auditoria-inventario/${auditoriaActiva.id}/pdf`
              )
          : undefined
      }
      onExportExcel={
        auditoriaActiva
          ? () =>
              void descargarPdfApi(
                `/api/logistica/auditoria-inventario/${auditoriaActiva.id}/excel`,
                `auditoria_inventario_alfa_${auditoriaActiva.codigo}.xlsx`
              )
          : undefined
      }
      kpis={kpis}
    >
      <div className="space-y-4">
        {/* Alertas y barra rápida */}
        {error && (
          <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs font-semibold text-red-700">
            {error}
          </div>
        )}
        {exito && (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-800">
            {exito}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2">
          <button
            type="button"
            onClick={() => void cargarTodo()}
            disabled={cargando}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 text-xs font-bold cursor-pointer disabled:opacity-60"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${cargando ? "animate-spin" : ""}`} />
            {cargando ? "Actualizando..." : "Actualizar"}
          </button>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void copiarResumenWhatsApp(false)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-emerald-300 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 text-xs font-bold cursor-pointer"
            >
              <Copy className="w-3.5 h-3.5" />
              WhatsApp Comercial
            </button>
            {verCostos && (
              <button
                type="button"
                onClick={() => void copiarResumenWhatsApp(true)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#001D3D] hover:bg-[#003566] text-white text-xs font-bold cursor-pointer"
              >
                <Copy className="w-3.5 h-3.5" />
                WhatsApp Dirección (Costos)
              </button>
            )}
          </div>
        </div>

        {/* TAB 1: CONTEO SEMANAL Y CUADRE */}
        {pestana === "conteo" && (
          <div className="space-y-4">
            {/* Selector de sesión + acciones de cierre */}
            <div className="bg-white rounded-2xl border border-slate-200 p-4 flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-3">
                <div>
                  <label className="block text-[11px] font-bold text-slate-500 uppercase mb-1">
                    Sesión Semanal
                  </label>
                  <select
                    value={auditoriaActiva ? String(auditoriaActiva.id) : ""}
                    onChange={(e) => {
                      if (e.target.value) void seleccionarAuditoria(Number(e.target.value));
                    }}
                    className="px-3 py-2 rounded-xl border border-slate-300 text-xs font-bold bg-white min-w-[260px]"
                  >
                    {auditorias.length === 0 ? (
                      <option value="">Sin auditorías registradas</option>
                    ) : (
                      auditorias.map((a) => (
                        <option key={a.id} value={String(a.id)}>
                          {a.codigo} · {a.sucursal} ({a.fecha_corte}) · {a.estado}
                        </option>
                      ))
                    )}
                  </select>
                </div>
                {auditoriaActiva && (
                  <div className="flex items-center gap-2 pt-4">
                    <EstadoBadge
                      estado={auditoriaActiva.estado}
                      variante={auditoriaActiva.estado === "CERRADA" ? "ok" : "pendiente"}
                    />
                    {auditoriaActiva.modo_ciego_activo && (
                      <EstadoBadge estado="Conteo Ciego Activo" variante="alerta" />
                    )}
                  </div>
                )}
              </div>

              {auditoriaActiva && (
                <div className="flex flex-wrap items-center gap-2">
                  {auditoriaActiva.estado === "ABIERTA" && Object.keys(conteosEdit).length > 0 && (
                    <button
                      type="button"
                      disabled={procesando}
                      onClick={() => void guardarConteosEditados()}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer"
                    >
                      <Save className="w-3.5 h-3.5" />
                      Guardar Conteo ({Object.keys(conteosEdit).length})
                    </button>
                  )}
                  {auditoriaActiva.estado === "ABIERTA" && esAdmin && (
                    <button
                      type="button"
                      onClick={() => setModalCerrar(true)}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#001D3D] hover:bg-[#003566] text-white text-xs font-bold cursor-pointer"
                    >
                      <Lock className="w-3.5 h-3.5" />
                      Cerrar y Consolidar Cuadre
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() =>
                      void abrirPdfEnPestanaApi(
                        `/api/logistica/auditoria-inventario/${auditoriaActiva.id}/pdf`
                      )
                    }
                    className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-300 hover:bg-slate-50 text-xs font-bold text-slate-700 cursor-pointer"
                  >
                    <Printer className="w-3.5 h-3.5 text-[#003566]" />
                    PDF Membrete
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      void descargarPdfApi(
                        `/api/logistica/auditoria-inventario/${auditoriaActiva.id}/excel`,
                        `auditoria_inventario_alfa_${auditoriaActiva.codigo}.xlsx`
                      )
                    }
                    className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-emerald-300 bg-emerald-50 hover:bg-emerald-100 text-xs font-bold text-emerald-800 cursor-pointer"
                  >
                    <FileSpreadsheet className="w-3.5 h-3.5" />
                    Excel 5 Hojas
                  </button>
                </div>
              )}
            </div>

            {!auditoriaActiva ? (
              <div className="bg-white rounded-2xl border border-slate-200 p-10 text-center space-y-2">
                <ClipboardCheck className="w-10 h-10 text-slate-300 mx-auto" />
                <p className="text-sm font-bold text-slate-700">
                  Aún no hay sesiones de auditoría semanal abiertas.
                </p>
                <p className="text-xs text-slate-500">
                  Haz clic en <strong>Nueva Auditoría Semanal</strong> para congelar el inventario y comenzar el conteo físico.
                </p>
              </div>
            ) : (
              <>
                {/* Escáner rápido de seriales (solo si ABIERTA) */}
                {auditoriaActiva.estado === "ABIERTA" && (
                  <form
                    onSubmit={manejarEscanearSerial}
                    className="bg-[#EDF3FA] border border-[#003566]/20 rounded-2xl p-4 flex flex-wrap items-center gap-3"
                  >
                    <div className="flex items-center gap-2 text-xs font-black text-[#001D3D]">
                      <ScanBarcode className="w-5 h-5 text-[#003566]" />
                      Escaneo rápido de Serial:
                    </div>
                    <input
                      type="text"
                      value={serialScan}
                      onChange={(e) => setSerialScan(e.target.value)}
                      placeholder="Escanea o escribe el serial del equipo físico y presiona Enter..."
                      className="flex-1 min-w-[240px] px-3 py-2 rounded-xl border border-[#003566]/30 bg-white text-sm font-mono focus:outline-none focus:border-[#003566]"
                    />
                    <button
                      type="submit"
                      className="px-4 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold cursor-pointer"
                    >
                      Verificar Serial
                    </button>
                  </form>
                )}

                {/* Filtros de tabla */}
                <div className="bg-white rounded-2xl border border-slate-200 p-3 flex flex-wrap items-center gap-3">
                  <div className="relative flex-1 min-w-[220px]">
                    <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      value={filtroDetalle}
                      onChange={(e) => setFiltroDetalle(e.target.value)}
                      placeholder="Buscar serial, SKU, descripción o estado..."
                      className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 text-xs"
                    />
                  </div>
                  <select
                    value={filtroTipoDetalle}
                    onChange={(e) => setFiltroTipoDetalle(e.target.value)}
                    className="px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white"
                  >
                    <option value="">Todos los tipos</option>
                    <option value="EQUIPO">Equipos / Laptops</option>
                    <option value="COMPONENTE">Componentes</option>
                    <option value="ACCESORIO">Accesorios</option>
                  </select>
                </div>

                {/* Tabla de Conteo y Cuadre */}
                <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
                  <div className="overflow-x-auto">
                    <table className="w-full text-xs text-left">
                      <thead className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500">
                        <tr>
                          <th className="px-3 py-2.5">Tipo</th>
                          <th className="px-3 py-2.5">Serial / SKU</th>
                          <th className="px-3 py-2.5">Descripción</th>
                          <th className="px-3 py-2.5">Sede</th>
                          {!auditoriaActiva.modo_ciego_activo && (
                            <th className="px-3 py-2.5 text-right">Teórico</th>
                          )}
                          <th className="px-3 py-2.5 text-center w-24">Físico</th>
                          {!auditoriaActiva.modo_ciego_activo && (
                            <th className="px-3 py-2.5 text-right">Dif.</th>
                          )}
                          <th className="px-3 py-2.5 text-right">Precio Venta</th>
                          {verCostos && (
                            <th className="px-3 py-2.5 text-right">Costo Unit.</th>
                          )}
                          <th className="px-3 py-2.5 text-center">Estado</th>
                          {auditoriaActiva.estado === "ABIERTA" && (
                            <th className="px-3 py-2.5 text-right">Acciones</th>
                          )}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {detallesFiltrados.map((d) => {
                          const valInput =
                            conteosEdit[d.id] !== undefined
                              ? conteosEdit[d.id]
                              : d.cantidad_contada !== null
                                ? String(d.cantidad_contada)
                                : "";
                          return (
                            <tr key={d.id} className="hover:bg-slate-50">
                              <td className="px-3 py-2">
                                <span className="px-2 py-0.5 rounded bg-slate-100 font-bold text-[10px] text-slate-700">
                                  {d.tipo_item}
                                </span>
                              </td>
                              <td className="px-3 py-2 font-mono font-bold text-[#001D3D]">
                                {d.serial || d.sku}
                              </td>
                              <td className="px-3 py-2">
                                <p className="font-semibold text-[#001D3D]">{d.descripcion}</p>
                                {d.observacion && (
                                  <p className="text-[10px] text-amber-700">{d.observacion}</p>
                                )}
                              </td>
                              <td className="px-3 py-2 text-slate-600">{d.sucursal}</td>
                              {!auditoriaActiva.modo_ciego_activo && (
                                <td className="px-3 py-2 text-right font-bold tabular-nums">
                                  {d.cantidad_teorica}
                                </td>
                              )}
                              <td className="px-3 py-2 text-center">
                                {auditoriaActiva.estado === "ABIERTA" ? (
                                  <input
                                    type="number"
                                    min={0}
                                    value={valInput}
                                    placeholder="—"
                                    onChange={(e) =>
                                      setConteosEdit((prev) => ({
                                        ...prev,
                                        [d.id]: e.target.value,
                                      }))
                                    }
                                    className="w-16 px-2 py-1 rounded-lg border border-slate-300 text-center font-bold tabular-nums"
                                  />
                                ) : (
                                  <span className="font-black tabular-nums">
                                    {d.cantidad_contada ?? 0}
                                  </span>
                                )}
                              </td>
                              {!auditoriaActiva.modo_ciego_activo && (
                                <td
                                  className={`px-3 py-2 text-right font-black tabular-nums ${
                                    (d.diferencia ?? 0) === 0
                                      ? "text-emerald-700"
                                      : (d.diferencia ?? 0) < 0
                                        ? "text-red-600"
                                        : "text-blue-700"
                                  }`}
                                >
                                  {d.cantidad_contada === null
                                    ? "—"
                                    : `${(d.diferencia ?? 0) > 0 ? "+" : ""}${d.diferencia}`}
                                </td>
                              )}
                              <td className="px-3 py-2 text-right tabular-nums font-semibold text-emerald-700">
                                {formatearUsd(d.precio_venta_usd)}
                              </td>
                              {verCostos && (
                                <td className="px-3 py-2 text-right tabular-nums text-slate-600">
                                  {formatearUsd(d.costo_unitario_usd ?? 0)}
                                </td>
                              )}
                              <td className="px-3 py-2 text-center">
                                <EstadoBadge
                                  estado={d.estado_verificacion}
                                  variante={
                                    d.estado_verificacion === "CONFIRMADO" || d.estado_verificacion === "CONTADO"
                                      ? "ok"
                                      : d.estado_verificacion === "PENDIENTE"
                                        ? "neutro"
                                        : "alerta"
                                  }
                                />
                              </td>
                              {auditoriaActiva.estado === "ABIERTA" && (
                                <td className="px-3 py-2 text-right whitespace-nowrap">
                                  <div className="inline-flex items-center gap-1">
                                    <button
                                      type="button"
                                      onClick={() => abrirEditarDetalle(d)}
                                      title="Editar serial, cantidad u observación"
                                      className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-slate-200 bg-white hover:bg-[#EDF3FA] text-[#003566] text-[11px] font-bold cursor-pointer transition-colors"
                                    >
                                      <Pencil className="w-3 h-3" />
                                      Editar
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => void eliminarOResetearDetalle(d)}
                                      title={
                                        (d.cantidad_teorica ?? 0) === 0
                                          ? "Eliminar serial sobrante del conteo"
                                          : "Reiniciar conteo a PENDIENTE"
                                      }
                                      className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-red-200 bg-red-50 hover:bg-red-100 text-red-700 text-[11px] font-bold cursor-pointer transition-colors"
                                    >
                                      <Trash2 className="w-3 h-3" />
                                      Quitar
                                    </button>
                                  </div>
                                </td>
                              )}
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              </>
            )}
          </div>
        )}

        {/* TAB 2: ENTRADAS Y SALIDAS SEMANALES */}
        {pestana === "flujo" && flujo && (
          <div className="space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              {flujo.resumen_por_tipo.map((r) => (
                <div
                  key={r.tipo}
                  className="bg-white rounded-2xl border border-slate-200 p-4 space-y-1"
                >
                  <p className="text-[11px] font-bold uppercase text-slate-500">
                    {r.tipo}
                  </p>
                  <p className="text-lg font-black text-[#001D3D]">
                    {r.movimientos} mov.
                  </p>
                  <p className="text-xs text-slate-600">
                    <span className="text-emerald-700 font-bold">+{r.unidades_entrada}</span>{" "}
                    / <span className="text-red-600 font-bold">-{r.unidades_salida}</span> uds
                  </p>
                </div>
              ))}
            </div>

            <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500">
                    <tr>
                      <th className="px-3 py-2.5">Fecha</th>
                      <th className="px-3 py-2.5">Tipo</th>
                      <th className="px-3 py-2.5">Sucursal</th>
                      <th className="px-3 py-2.5">Serial / SKU</th>
                      <th className="px-3 py-2.5">Descripción</th>
                      <th className="px-3 py-2.5 text-right">Cant.</th>
                      {verCostos && <th className="px-3 py-2.5 text-right">Costo Total</th>}
                      <th className="px-3 py-2.5">Ref / Motivo</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {flujo.movimientos.map((m) => (
                      <tr key={m.id} className="hover:bg-slate-50">
                        <td className="px-3 py-2 font-mono text-slate-600">{m.fecha}</td>
                        <td className="px-3 py-2">
                          <EstadoBadge
                            estado={m.tipo}
                            variante={m.direccion === "ENTRADA" ? "ok" : "pendiente"}
                          />
                        </td>
                        <td className="px-3 py-2">{m.sucursal}</td>
                        <td className="px-3 py-2 font-mono font-bold">
                          {m.serial || m.sku || "—"}
                        </td>
                        <td className="px-3 py-2 font-semibold">{m.descripcion}</td>
                        <td
                          className={`px-3 py-2 text-right font-black tabular-nums ${
                            m.cantidad >= 0 ? "text-emerald-700" : "text-red-600"
                          }`}
                        >
                          {m.cantidad > 0 ? `+${m.cantidad}` : m.cantidad}
                        </td>
                        {verCostos && (
                          <td className="px-3 py-2 text-right tabular-nums">
                            {formatearUsd(m.costo_total_usd ?? 0)}
                          </td>
                        )}
                        <td className="px-3 py-2 text-slate-500">
                          {m.documento_ref} {m.motivo ? `· ${m.motivo}` : ""}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}

        {/* TAB 3: ANTIGÜEDAD (AGING) Y ESTRATEGIAS */}
        {pestana === "aging" && aging && (
          <div className="space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              {aging.tramos.map((t) => {
                const activo = filtroTramoAging === t.codigo;
                return (
                  <button
                    key={t.codigo}
                    type="button"
                    onClick={() => setFiltroTramoAging(activo ? "" : t.codigo)}
                    className={`text-left rounded-2xl border p-4 transition cursor-pointer ${
                      activo
                        ? "bg-[#EDF3FA] border-[#003566] ring-1 ring-[#003566]"
                        : "bg-white border-slate-200 hover:border-slate-300"
                    }`}
                  >
                    <p className="text-xs font-black text-[#001D3D]">{t.etiqueta}</p>
                    <p className="text-2xl font-black text-[#001D3D] mt-1 tabular-nums">
                      {t.cantidad}{" "}
                      <span className="text-xs font-bold text-slate-400">
                        ({t.porcentaje_uds}%)
                      </span>
                    </p>
                    <p className="text-[11px] text-emerald-700 font-bold mt-1">
                      Venta: {formatearUsd(t.venta_total_usd)}
                    </p>
                    {verCostos && t.costo_total_usd !== undefined && (
                      <p className="text-[11px] text-slate-500 font-semibold">
                        Capital Costo: {formatearUsd(t.costo_total_usd)}
                      </p>
                    )}
                  </button>
                );
              })}
            </div>

            <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500">
                    <tr>
                      <th className="px-3 py-2.5">Serial</th>
                      <th className="px-3 py-2.5">Equipo</th>
                      <th className="px-3 py-2.5">Sede</th>
                      <th className="px-3 py-2.5 text-center">Días Stock</th>
                      <th className="px-3 py-2.5">Tramo</th>
                      <th className="px-3 py-2.5 text-right">Precio Venta</th>
                      {verCostos && <th className="px-3 py-2.5 text-right">Costo</th>}
                      <th className="px-3 py-2.5">Estrategia Comercial Sugerida</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {equiposAgingFiltrados.map((e) => (
                      <tr key={e.equipo_id} className="hover:bg-slate-50">
                        <td className="px-3 py-2 font-mono font-bold">{e.serial}</td>
                        <td className="px-3 py-2">
                          <p className="font-semibold text-[#001D3D]">{e.modelo}</p>
                          <p className="text-[10px] text-slate-500">
                            Ingreso: {e.fecha_ingreso} · {e.estado}
                          </p>
                        </td>
                        <td className="px-3 py-2">{e.sucursal}</td>
                        <td className="px-3 py-2 text-center font-black tabular-nums">
                          {e.dias_en_inventario} d
                        </td>
                        <td className="px-3 py-2">
                          <EstadoBadge
                            estado={e.tramo_etiqueta}
                            variante={
                              e.tramo === "0_30"
                                ? "ok"
                                : e.tramo === "31_60"
                                  ? "pendiente"
                                  : "alerta"
                            }
                          />
                        </td>
                        <td className="px-3 py-2 text-right font-bold tabular-nums text-emerald-700">
                          {formatearUsd(e.precio_venta_usd)}
                        </td>
                        {verCostos && (
                          <td className="px-3 py-2 text-right tabular-nums text-slate-600">
                            {formatearUsd(e.costo_usd ?? 0)}
                          </td>
                        )}
                        <td className="px-3 py-2 text-slate-700">
                          {e.estrategia_sugerida}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}

        {/* TAB 4: PARETO 80 / 20 (ABC) */}
        {pestana === "pareto" && pareto && (
          <div className="space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              {(["A", "B", "C"] as const).map((cls) => {
                const info = pareto.resumen_abc[cls];
                const titulo =
                  cls === "A"
                    ? "Clase A · Vitales (~80% ingresos)"
                    : cls === "B"
                      ? "Clase B · Intermedios (~15%)"
                      : "Clase C · Baja Rotación (~5%)";
                return (
                  <div
                    key={cls}
                    className="bg-white rounded-2xl border border-slate-200 p-4 space-y-1"
                  >
                    <p className="text-xs font-black text-[#001D3D]">{titulo}</p>
                    <p className="text-xl font-black text-[#003566] tabular-nums">
                      {formatearUsd(info.ingresos_usd)}{" "}
                      <span className="text-xs text-slate-500 font-bold">
                        ({info.porcentaje_ingresos}%)
                      </span>
                    </p>
                    <p className="text-xs text-slate-600">
                      <strong>{info.productos}</strong> productos ({info.porcentaje_productos}% del catálogo vendido)
                    </p>
                  </div>
                );
              })}
            </div>

            {pareto.alertas_reposicion_clase_a.length > 0 && (
              <div className="bg-amber-50 border border-amber-200 rounded-2xl p-4 space-y-2">
                <div className="flex items-center gap-2 text-xs font-black text-amber-900">
                  <AlertTriangle className="w-4 h-4 text-amber-600" />
                  Alerta de Reposición Prioritaria (Productos Clase A con stock bajo):
                </div>
                <div className="flex flex-wrap gap-2">
                  {pareto.alertas_reposicion_clase_a.map((a) => (
                    <span
                      key={`${a.posicion}-${a.descripcion}`}
                      className="px-2.5 py-1 rounded-xl bg-white border border-amber-300 text-[11px] font-bold text-amber-900"
                    >
                      {a.descripcion} · Stock: {a.stock_actual} (Vel: {a.velocidad_semanal_uds}/sem)
                    </span>
                  ))}
                </div>
              </div>
            )}

            <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500">
                    <tr>
                      <th className="px-3 py-2.5">#</th>
                      <th className="px-3 py-2.5 text-center">ABC</th>
                      <th className="px-3 py-2.5">Producto / SKU</th>
                      <th className="px-3 py-2.5 text-right">Uds.</th>
                      <th className="px-3 py-2.5 text-right">Ingresos USD</th>
                      <th className="px-3 py-2.5 text-right">% Part.</th>
                      <th className="px-3 py-2.5 w-36">% Acumulado</th>
                      <th className="px-3 py-2.5 text-right">Stock</th>
                      <th className="px-3 py-2.5 text-center">Acción</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {pareto.ranking.map((p) => (
                      <tr key={`${p.posicion}-${p.descripcion}`} className="hover:bg-slate-50">
                        <td className="px-3 py-2 font-bold text-slate-400">{p.posicion}</td>
                        <td className="px-3 py-2 text-center">
                          <EstadoBadge
                            estado={`Clase ${p.clase_abc}`}
                            variante={
                              p.clase_abc === "A"
                                ? "ok"
                                : p.clase_abc === "B"
                                  ? "pendiente"
                                  : "neutro"
                            }
                          />
                        </td>
                        <td className="px-3 py-2">
                          <p className="font-bold text-[#001D3D]">{p.descripcion}</p>
                          <p className="text-[10px] font-mono text-slate-500">
                            {p.sku || p.tipo} · {p.categoria}
                          </p>
                        </td>
                        <td className="px-3 py-2 text-right font-black tabular-nums">
                          {p.unidades_vendidas}
                        </td>
                        <td className="px-3 py-2 text-right font-black tabular-nums text-emerald-700">
                          {formatearUsd(p.ingresos_usd)}
                        </td>
                        <td className="px-3 py-2 text-right tabular-nums">
                          {p.participacion_pct}%
                        </td>
                        <td className="px-3 py-2">
                          <div className="flex items-center gap-2">
                            <div className="flex-1 h-2 bg-slate-100 rounded-full overflow-hidden">
                              <div
                                className={`h-full ${
                                  p.clase_abc === "A" ? "bg-[#003566]" : "bg-slate-400"
                                }`}
                                style={{ width: `${Math.min(100, p.acumulado_pct)}%` }}
                              />
                            </div>
                            <span className="font-bold tabular-nums w-10 text-right">
                              {p.acumulado_pct}%
                            </span>
                          </div>
                        </td>
                        <td className="px-3 py-2 text-right font-black tabular-nums">
                          {p.stock_actual}
                        </td>
                        <td className="px-3 py-2 text-center">
                          {p.requiere_reposicion_prioritaria ? (
                            <EstadoBadge estado="Reponer YA" variante="alerta" />
                          ) : (
                            <span className="text-[11px] text-slate-400 flex items-center justify-center gap-1">
                              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500" />
                              OK
                            </span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}

        {/* Modal abrir nueva auditoría semanal */}
        {modalNueva && (
          <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
            <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
              <h3 className="text-lg font-black text-[#001D3D] flex items-center gap-2">
                <BarChart3 className="w-5 h-5 text-[#003566]" />
                Abrir Auditoría Semanal
              </h3>
              <form onSubmit={abrirNuevaAuditoria} className="space-y-3">
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Sucursal a auditar
                  </label>
                  <select
                    value={nuevaSucursalId}
                    onChange={(e) => setNuevaSucursalId(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                  >
                    {esAdmin && <option value="">Consolidado (Todas las sucursales)</option>}
                    {sucursales.map((s) => (
                      <option key={s.id} value={String(s.id)}>
                        {s.nombre}
                      </option>
                    ))}
                  </select>
                </div>
                <label className="flex items-start gap-2.5 p-3 rounded-xl bg-slate-50 border border-slate-200 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={nuevoConteoCiego}
                    onChange={(e) => setNuevoConteoCiego(e.target.checked)}
                    className="mt-0.5"
                  />
                  <span className="text-xs text-slate-700">
                    <strong>Activar Conteo Ciego para encargados:</strong> oculta el stock teórico mientras cuentan para garantizar un conteo físico real.
                  </span>
                </label>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Observaciones iniciales
                  </label>
                  <input
                    type="text"
                    value={nuevaObs}
                    onChange={(e) => setNuevaObs(e.target.value)}
                    placeholder="Ej. Conteo semanal sábado cierre de jornada..."
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                </div>
                <div className="flex justify-end gap-2 pt-2">
                  <button
                    type="button"
                    onClick={() => setModalNueva(false)}
                    className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold cursor-pointer"
                  >
                    Cancelar
                  </button>
                  <button
                    type="submit"
                    disabled={procesando}
                    className="px-4 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold disabled:opacity-60 cursor-pointer"
                  >
                    {procesando ? "Abriendo..." : "Congelar Stock y Abrir"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}

        {/* Modal cerrar auditoría */}
        {modalCerrar && auditoriaActiva && (
          <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
            <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
              <h3 className="text-lg font-black text-[#001D3D] flex items-center gap-2">
                <Lock className="w-5 h-5 text-[#003566]" />
                Cerrar Auditoría {auditoriaActiva.codigo}
              </h3>
              <p className="text-xs text-slate-600">
                Los ítems que queden sin contar se consolidarán con cantidad física <strong>0 (Faltante)</strong> y la sesión quedará bloqueada como base para la próxima semana.
              </p>
              <form onSubmit={confirmarCierreAuditoria} className="space-y-3">
                <label className="flex items-start gap-2.5 p-3 rounded-xl bg-amber-50 border border-amber-200 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={aplicarAjustesCierre}
                    onChange={(e) => setAplicarAjustesCierre(e.target.checked)}
                    className="mt-0.5"
                  />
                  <span className="text-xs text-amber-900">
                    <strong>Aplicar ajustes automáticos de componentes/accesorios:</strong> genera los movimientos de ajuste en inventario para cuadrar las diferencias detectadas.
                  </span>
                </label>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Conclusión / Observación de cierre
                  </label>
                  <input
                    type="text"
                    value={obsCierre}
                    onChange={(e) => setObsCierre(e.target.value)}
                    placeholder="Ej. Cuadre revisado y aprobado por Dirección..."
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                </div>
                <div className="flex justify-end gap-2 pt-2">
                  <button
                    type="button"
                    onClick={() => setModalCerrar(false)}
                    className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold cursor-pointer"
                  >
                    Cancelar
                  </button>
                  <button
                    type="submit"
                    disabled={procesando}
                    className="px-4 py-2 rounded-xl bg-[#001D3D] hover:bg-[#003566] text-white text-xs font-bold disabled:opacity-60 cursor-pointer"
                  >
                    {procesando ? "Cerrando..." : "Confirmar Cierre"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}

        {/* Modal editar serial / conteo mal tipeado */}
        {detalleEditar && (
          <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-[2px] flex items-center justify-center p-4">
            <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4 border border-slate-200">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <h3 className="text-lg font-black text-[#001D3D]">
                    Corregir Conteo / Serial
                  </h3>
                  <p className="text-xs text-slate-500">
                    {detalleEditar.descripcion || detalleEditar.serial || detalleEditar.sku}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setDetalleEditar(null)}
                  className="p-1.5 rounded-lg text-slate-500 hover:bg-slate-100 cursor-pointer"
                  aria-label="Cerrar modal"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
              <form onSubmit={guardarEdicionDetalle} className="space-y-3">
                {detalleEditar.tipo_item === "EQUIPO" && (
                  <div>
                    <label className="block text-xs font-bold text-slate-700 mb-1">
                      Serial del equipo
                    </label>
                    <input
                      type="text"
                      required
                      value={editSerialDet}
                      onChange={(e) => setEditSerialDet(e.target.value)}
                      placeholder="Escribe el serial correcto..."
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 font-mono text-sm uppercase focus:border-[#003566] focus:outline-none"
                    />
                    {(detalleEditar.cantidad_teorica ?? 0) === 0 && (
                      <p className="text-[11px] text-slate-500 mt-1">
                        Si el serial corregido coincide con un equipo esperado en esta auditoría, se confirmará automáticamente y se eliminará el sobrante mal tipeado.
                      </p>
                    )}
                  </div>
                )}
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Cantidad física contada
                  </label>
                  <input
                    type="number"
                    min={0}
                    value={editCantDet}
                    onChange={(e) => setEditCantDet(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-bold focus:border-[#003566] focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Observación
                  </label>
                  <input
                    type="text"
                    value={editObsDet}
                    onChange={(e) => setEditObsDet(e.target.value)}
                    placeholder="Ej. Corrección de tipeo en serial..."
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm focus:border-[#003566] focus:outline-none"
                  />
                </div>
                {detalleEditar.tipo_item === "EQUIPO" && (detalleEditar.cantidad_teorica ?? 0) > 0 && (
                  <label className="flex items-start gap-2.5 p-3 rounded-xl bg-amber-50 border border-amber-200 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={editCorregirInv}
                      onChange={(e) => setEditCorregirInv(e.target.checked)}
                      className="mt-0.5"
                    />
                    <span className="text-xs text-amber-900">
                      <strong>Corregir también en Inventario de Equipos:</strong> actualiza el serial directamente en la ficha maestra del equipo.
                    </span>
                  </label>
                )}
                <div className="flex justify-end gap-2 pt-2">
                  <button
                    type="button"
                    onClick={() => setDetalleEditar(null)}
                    className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold text-slate-700 hover:bg-slate-50 cursor-pointer"
                  >
                    Cancelar
                  </button>
                  <button
                    type="submit"
                    disabled={procesando}
                    className="px-4 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold disabled:opacity-60 cursor-pointer"
                  >
                    {procesando ? "Guardando..." : "Guardar Corrección"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}
      </div>
    </ModulePanelLayout>
  );
}
