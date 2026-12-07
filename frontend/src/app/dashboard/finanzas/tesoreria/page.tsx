"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  ArrowDownLeft,
  ArrowLeftRight,
  ArrowUpRight,
  Ban,
  BookOpen,
  CheckCircle2,
  Eye,
  FileSpreadsheet,
  Landmark,
  Loader2,
  Plus,
  RotateCcw,
  Search,
  Trash2,
  TrendingDown,
  TrendingUp,
  Wallet,
  X,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { cleanPayload } from "@/lib/apiErrors";
import {
  ErrorApi,
  esRolAdministrativo,
  formatearBs,
  formatearUsd,
  obtenerToken,
  solicitarApi,
} from "@/servicios/api";

const URL_BASE_API_TESORERIA =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  process.env.NEXT_PUBLIC_URL_API_PYTHON?.replace(/\/+$/, "") ||
  "http://localhost:8000";

import { usarAutoRefresco } from "@/lib/autoSync";
interface InstrumentoSaldo {
  id: number;
  nombre: string;
  moneda: "USD" | "USDT" | "BS";
  saldo_actual?: number;
}

type TipoTesoreria = "CAMBIO_DIVISA" | "TRASLADO" | "INGRESO_ADMIN" | "EGRESO_ADMIN";

interface MovimientoTesoreria {
  id: number;
  codigo: string;
  tipo: TipoTesoreria;
  fecha: string;
  estado: "CONFIRMADO" | "ANULADO";
  cuenta_origen_id: number | null;
  cuenta_origen_nombre: string | null;
  moneda_origen: string;
  monto_salida: number;
  cuenta_destino_id: number | null;
  cuenta_destino_nombre: string | null;
  moneda_destino: string;
  monto_entrada: number;
  comision_usd: number;
  tasa_referencia_tipo: "BCV" | "USDT";
  tasa_bcv_dia: number;
  tasa_usdt_dia: number;
  tasa_referencia_aplicada: number;
  tasa_operacion: number | null;
  equivalente_salida_usd: number;
  equivalente_entrada_usd: number;
  diferencial_usd: number;
  diferencial_porcentaje: number;
  resultado_tipo: "GANANCIA" | "PERDIDA" | "NEUTRO";
  concepto: string;
  referencia: string;
  observaciones: string;
  registrado_por: string;
  anulado_por: string | null;
  motivo_anulacion: string;
}

interface RespuestaTesoreria {
  resumen: {
    total_ganancia_usd: number;
    total_perdida_usd: number;
    resultado_neto_usd: number;
    cantidad_movimientos: number;
  };
  movimientos: MovimientoTesoreria[];
}

interface SaldoCuentaLibro {
  id: number;
  nombre: string;
  moneda: string;
  tipo_instrumento: string;
  sucursal_id: number | null;
  saldo_moneda_origen: number;
  saldo_usd: number;
  cantidad_movimientos: number;
}

interface MovimientoLibro {
  id: number;
  fecha: string;
  tipo_movimiento: "INGRESO" | "EGRESO";
  tipo_documento: string;
  instrumento_id: number;
  instrumento: string;
  moneda: string;
  monto_moneda_origen: number;
  monto_firmado: number;
  usd_nominal: number;
  usd_real: number;
  usd_firmado: number;
  tasa_bcv_dia: number;
  tasa_usdt_dia: number;
  referencia: string;
  nota: string;
  tercero_nombre: string;
  venta_id: number | null;
  numero_venta: string | null;
  asesor: string;
  sucursal: string;
  categoria_gasto: string;
  estado_verificacion: string;
  conciliado: boolean;
  verificado_por: string;
}

interface ResumenLibro {
  total_registros: number;
  mostrados: number;
  cantidad_entradas: number;
  cantidad_salidas: number;
  total_entradas_usd: number;
  total_salidas_usd: number;
  neto_usd: number;
  total_entradas_bs: number;
  total_salidas_bs: number;
  neto_bs: number;
}

interface RespuestaLibroMovimientos {
  saldos_cuentas: SaldoCuentaLibro[];
  movimientos: MovimientoLibro[];
  resumen: ResumenLibro;
}

type PestanaTesoreria = "libro" | "cambios";

function formatearMontoConMoneda(monto: number, moneda: string): string {
  const abs = Math.abs(monto);
  if (moneda === "BS") return formatearBs(abs);
  if (moneda === "USD") return formatearUsd(abs);
  return `${formatearUsd(abs)} ${moneda}`;
}

function formatearSaldoConMoneda(monto: number, moneda: string): string {
  if (moneda === "BS") return formatearBs(monto);
  if (moneda === "USD") return formatearUsd(monto);
  return `${formatearUsd(monto)} ${moneda}`;
}

export default function PaginaTesoreria() {
  const { usuario, tasaHoy } = usarSesion();
  const esAdmin = usuario ? esRolAdministrativo(usuario.rol) : false;
  const esDireccion = (usuario?.rol || "").toUpperCase() === "DIRECCION";

  // Pestaña activa (Libro Detallado por defecto)
  const [pestana, setPestana] = useState<PestanaTesoreria>("libro");

  const [instrumentos, setInstrumentos] = useState<InstrumentoSaldo[]>([]);
  const [datos, setDatos] = useState<RespuestaTesoreria | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Estado del Libro Detallado de Bancos y Cajas
  const [libro, setLibro] = useState<RespuestaLibroMovimientos | null>(null);
  const [cargandoLibro, setCargandoLibro] = useState(true);
  const [filtroInstrumentoId, setFiltroInstrumentoId] = useState("");
  const [filtroTipoMovimiento, setFiltroTipoMovimiento] = useState<"" | "INGRESO" | "EGRESO">("");
  const [filtroFechaDesde, setFiltroFechaDesde] = useState("");
  const [filtroFechaHasta, setFiltroFechaHasta] = useState("");
  const [filtroBusqueda, setFiltroBusqueda] = useState("");
  const [filtroBusquedaAplicada, setFiltroBusquedaAplicada] = useState("");
  const [detalleMovimiento, setDetalleMovimiento] = useState<MovimientoLibro | null>(null);

  useEffect(() => {
    const timer = setTimeout(() => {
      setFiltroBusquedaAplicada(filtroBusqueda.trim());
    }, 280);
    return () => clearTimeout(timer);
  }, [filtroBusqueda]);

  // Filtros historial
  const [filtroTipo, setFiltroTipo] = useState("");
  const [filtroCuenta, setFiltroCuenta] = useState("");
  const [filtroInicio, setFiltroInicio] = useState("");
  const [filtroFin, setFiltroFin] = useState("");

  // Formulario nuevo movimiento
  const [mostrarForm, setMostrarForm] = useState(true);
  const [tipo, setTipo] = useState<TipoTesoreria>("CAMBIO_DIVISA");
  const [cuentaOrigenId, setCuentaOrigenId] = useState("");
  const [cuentaDestinoId, setCuentaDestinoId] = useState("");
  const [montoSalida, setMontoSalida] = useState("");
  const [montoEntrada, setMontoEntrada] = useState("");
  const [tasaOperacion, setTasaOperacion] = useState("");
  const [tasaRefTipo, setTasaRefTipo] = useState<"BCV" | "USDT">("BCV");
  const [comisionUsd, setComisionUsd] = useState("0");
  const [concepto, setConcepto] = useState("");
  const [referencia, setReferencia] = useState("");
  const [observaciones, setObservaciones] = useState("");
  const [guardando, setGuardando] = useState(false);
  const [exportandoExcel, setExportandoExcel] = useState(false);

  const exportarExcelTesoreria = async () => {
    setExportandoExcel(true);
    setError(null);
    try {
      const token = obtenerToken();
      const res = await fetch(`${URL_BASE_API_TESORERIA}/api/finanzas/tesoreria/excel`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) throw new Error("No se pudo exportar el Excel de Tesorería.");
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "Tesoreria_Alfa.xlsx";
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error exportando Excel de Tesorería.");
    } finally {
      setExportandoExcel(false);
    }
  };

  const cargarTodo = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (filtroTipo) qs.set("tipo", filtroTipo);
      if (filtroCuenta) qs.set("cuenta_id", filtroCuenta);
      if (filtroInicio) qs.set("fecha_inicio", filtroInicio);
      if (filtroFin) qs.set("fecha_fin", filtroFin);
      const sufijo = qs.toString() ? `?${qs.toString()}` : "";

      const [respInst, respMovs] = await Promise.all([
        solicitarApi<InstrumentoSaldo[]>("/api/finanzas/instrumentos"),
        solicitarApi<RespuestaTesoreria>(`/api/tesoreria/movimientos${sufijo}`),
      ]);
      const NO_LIQUIDOS = new Set([
        "cashea · financiado",
        "equipo como parte de pago",
        "cuenta por cobrar",
      ]);
      setInstrumentos(
        respInst.filter((i) => !NO_LIQUIDOS.has(i.nombre.trim().toLowerCase()))
      );
      setDatos(respMovs);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar Tesorería."
      );
    } finally {
      setCargando(false);
    }
  }, [filtroTipo, filtroCuenta, filtroInicio, filtroFin]);

  const cargarLibro = useCallback(async () => {
    setCargandoLibro(true);
    try {
      const params = new URLSearchParams();
      params.set("limite", "500");
      if (filtroInstrumentoId) params.set("instrumento_id", filtroInstrumentoId);
      if (filtroTipoMovimiento) params.set("tipo_movimiento", filtroTipoMovimiento);
      if (filtroFechaDesde) params.set("fecha_desde", filtroFechaDesde);
      if (filtroFechaHasta) params.set("fecha_hasta", filtroFechaHasta);
      if (filtroBusquedaAplicada) params.set("busqueda", filtroBusquedaAplicada);

      const resp = await solicitarApi<RespuestaLibroMovimientos>(
        `/api/finanzas/tesoreria/libro-movimientos?${params.toString()}`
      );
      setLibro(resp);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el libro detallado de bancos y cajas."
      );
    } finally {
      setCargandoLibro(false);
    }
  }, [
    filtroInstrumentoId,
    filtroTipoMovimiento,
    filtroFechaDesde,
    filtroFechaHasta,
    filtroBusquedaAplicada,
  ]);

  const recargarTodo = useCallback(async () => {
    await Promise.all([cargarTodo(), cargarLibro()]);
  }, [cargarTodo, cargarLibro]);

  useEffect(() => {
    void cargarTodo();
  }, [cargarTodo]);

  useEffect(() => {
    void cargarLibro();
  }, [cargarLibro]);

  usarAutoRefresco(recargarTodo);

  const hayFiltrosLibro = Boolean(
    filtroInstrumentoId ||
      filtroTipoMovimiento ||
      filtroFechaDesde ||
      filtroFechaHasta ||
      filtroBusqueda.trim()
  );

  const limpiarFiltrosLibro = () => {
    setFiltroInstrumentoId("");
    setFiltroTipoMovimiento("");
    setFiltroFechaDesde("");
    setFiltroFechaHasta("");
    setFiltroBusqueda("");
    setFiltroBusquedaAplicada("");
  };

  const anularMovimientoLibro = async (m: {
    id: number;
    instrumento?: string | null;
    monto_moneda_origen: number;
    moneda: string;
  }) => {
    const ok = window.confirm(
      `¿Seguro que deseas anular el movimiento #${m.id} (${m.instrumento || "Cuenta"} · ${m.monto_moneda_origen} ${m.moneda})? Esta acción revertirá su impacto en el saldo.`
    );
    if (!ok) return;
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<{ mensaje?: string }>(
        `/api/finanzas/tesoreria/movimientos/${m.id}`,
        { method: "DELETE" }
      );
      if (detalleMovimiento?.id === m.id) {
        setDetalleMovimiento(null);
      }
      setExito(res.mensaje || `Movimiento #${m.id} anulado correctamente.`);
      await recargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo anular el movimiento."
      );
    }
  };

  const cuentaOrigen = useMemo(
    () => instrumentos.find((i) => String(i.id) === cuentaOrigenId) || null,
    [instrumentos, cuentaOrigenId]
  );
  const cuentaDestino = useMemo(
    () => instrumentos.find((i) => String(i.id) === cuentaDestinoId) || null,
    [instrumentos, cuentaDestinoId]
  );

  const tasaRefDia = useMemo(() => {
    const bcv = Number(tasaHoy?.tasa_bcv || 0);
    const usdt = Number(tasaHoy?.tasa_usdt || 0);
    return tasaRefTipo === "USDT" ? (usdt > 0 ? usdt : bcv) : (bcv > 0 ? bcv : usdt);
  }, [tasaHoy, tasaRefTipo]);

  // Calculadora en vivo de diferencial cambiario
  const calculoVivo = useMemo(() => {
    if (tipo !== "CAMBIO_DIVISA" && tipo !== "TRASLADO") return null;
    if (!cuentaOrigen || !cuentaDestino) return null;

    const sal = parseFloat(montoSalida || "0") || 0;
    if (sal <= 0) return null;

    const tasaOpNum = parseFloat(tasaOperacion || "0") || 0;
    let ent = parseFloat(montoEntrada || "0") || 0;

    if (!montoEntrada.trim() && tasaOpNum > 0) {
      if (cuentaOrigen.moneda !== "BS" && cuentaDestino.moneda === "BS") {
        ent = sal * tasaOpNum;
      } else if (cuentaOrigen.moneda === "BS" && cuentaDestino.moneda !== "BS") {
        ent = sal / tasaOpNum;
      } else {
        ent = sal * tasaOpNum;
      }
    } else if (!montoEntrada.trim() && cuentaOrigen.moneda === cuentaDestino.moneda) {
      ent = sal;
    }

    if (ent <= 0) return null;

    const aUsd = (m: number, mon: string) =>
      mon === "BS" ? (tasaRefDia > 0 ? m / tasaRefDia : 0) : m;

    const eqSalida = aUsd(sal, cuentaOrigen.moneda);
    const eqEntrada = aUsd(ent, cuentaDestino.moneda);
    const comision = parseFloat(comisionUsd || "0") || 0;
    const diferencialUsd = eqEntrada - eqSalida - comision;
    const diferencialPct = eqSalida > 0 ? (diferencialUsd / eqSalida) * 100 : 0;

    let tasaEfectiva: number | null = null;
    if (cuentaOrigen.moneda !== "BS" && cuentaDestino.moneda === "BS") {
      tasaEfectiva = ent / sal;
    } else if (cuentaOrigen.moneda === "BS" && cuentaDestino.moneda !== "BS") {
      tasaEfectiva = sal / ent;
    }

    return {
      entCalculado: ent,
      eqSalida,
      eqEntrada,
      diferencialUsd,
      diferencialPct,
      tasaEfectiva,
      resultado:
        diferencialUsd > 0.004
          ? "GANANCIA"
          : diferencialUsd < -0.004
            ? "PERDIDA"
            : "NEUTRO",
    };
  }, [
    tipo,
    cuentaOrigen,
    cuentaDestino,
    montoSalida,
    montoEntrada,
    tasaOperacion,
    tasaRefDia,
    comisionUsd,
  ]);

  const manejarRegistrar = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setExito(null);
    setGuardando(true);
    try {
      const payload: Record<string, unknown> = {
        tipo,
        tasa_referencia_tipo: tasaRefTipo,
        comision_usd: parseFloat(comisionUsd || "0") || 0,
        concepto: concepto.trim(),
        referencia: referencia.trim(),
        observaciones: observaciones.trim(),
      };
      if (tipo === "CAMBIO_DIVISA" || tipo === "TRASLADO") {
        payload.cuenta_origen_id = Number(cuentaOrigenId);
        payload.cuenta_destino_id = Number(cuentaDestinoId);
        payload.monto_salida = parseFloat(montoSalida || "0") || 0;
        if (montoEntrada.trim()) {
          payload.monto_entrada = parseFloat(montoEntrada);
        }
        if (tasaOperacion.trim()) {
          payload.tasa_operacion = parseFloat(tasaOperacion);
        }
      } else if (tipo === "INGRESO_ADMIN") {
        payload.cuenta_destino_id = Number(cuentaDestinoId);
        payload.monto_entrada = parseFloat(montoEntrada || "0") || 0;
      } else if (tipo === "EGRESO_ADMIN") {
        payload.cuenta_origen_id = Number(cuentaOrigenId);
        payload.monto_salida = parseFloat(montoSalida || "0") || 0;
      }

      const creado = await solicitarApi<MovimientoTesoreria>("/api/tesoreria/movimientos", {
        method: "POST",
        body: JSON.stringify(cleanPayload(payload)),
      });
      setExito(
        `Movimiento ${creado.codigo} registrado. Saldos actualizados atómicamente.`
      );
      setMontoSalida("");
      setMontoEntrada("");
      setTasaOperacion("");
      setComisionUsd("0");
      setConcepto("");
      setReferencia("");
      setObservaciones("");
      await recargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar el movimiento."
      );
    } finally {
      setGuardando(false);
    }
  };

  const manejarAnular = async (mov: MovimientoTesoreria) => {
    const motivo = window.prompt(
      `Motivo para anular el movimiento ${mov.codigo} (revertirá los saldos de las cuentas):`
    );
    if (!motivo || motivo.trim().length < 3) return;
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/tesoreria/movimientos/${mov.id}/anular`, {
        method: "POST",
        body: JSON.stringify({ motivo: motivo.trim() }),
      });
      setExito(`Movimiento ${mov.codigo} anulado y saldos revertidos.`);
      await recargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo anular el movimiento."
      );
    }
  };

  const saldosCuentas = libro?.saldos_cuentas ?? [];
  const movimientosLibro = libro?.movimientos ?? [];
  const resumenLibro = libro?.resumen ?? {
    total_registros: 0,
    mostrados: 0,
    cantidad_entradas: 0,
    cantidad_salidas: 0,
    total_entradas_usd: 0,
    total_salidas_usd: 0,
    neto_usd: 0,
    total_entradas_bs: 0,
    total_salidas_bs: 0,
    neto_bs: 0,
  };
  const cuentaActiva = saldosCuentas.find((c) => String(c.id) === filtroInstrumentoId);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold tracking-tight text-[#001D3D]">
            <Landmark className="h-6 w-6 text-[#003566]" />
            Tesorería · Bancos, Cajas y Divisas
          </h1>
          <p className="text-sm text-slate-600">
            Consulta cada entrada y salida de bancos y cajas, o registra traslados y cambios de divisas con diferencial automático.
          </p>
        </div>
        {esAdmin && (
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={exportandoExcel}
              onClick={() => void exportarExcelTesoreria()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white hover:bg-[#EDF3FA] px-3.5 py-2 text-xs font-bold text-[#003566] cursor-pointer disabled:opacity-50"
            >
              <FileSpreadsheet className="h-4 w-4" />
              {exportandoExcel ? "Exportando..." : "Exportar Excel"}
            </button>
            <button
              type="button"
              onClick={() => {
                setPestana("cambios");
                setMostrarForm(true);
              }}
              className="inline-flex items-center gap-2 rounded-xl bg-[#003566] px-4 py-2 text-xs font-bold text-white hover:bg-[#001D3D] cursor-pointer"
            >
              <Plus className="h-4 w-4" />
              + Ingreso / Egreso / Cambio
            </button>
          </div>
        )}
      </div>

      {/* Pestañas superiores en pastilla */}
      <div className="inline-flex flex-wrap items-center gap-1.5 p-1.5 rounded-2xl bg-[#EDF3FA] border border-[#003566]/15">
        <button
          type="button"
          onClick={() => setPestana("libro")}
          className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs sm:text-sm font-bold transition-all cursor-pointer ${
            pestana === "libro"
              ? "bg-[#001D3D] text-white shadow-sm"
              : "text-slate-600 hover:text-[#001D3D] hover:bg-white/80"
          }`}
        >
          <BookOpen className="w-4 h-4" />
          Libro Detallado de Bancos y Cajas
          <span
            className={`px-2 py-0.5 rounded-full text-[11px] font-black tabular-nums ${
              pestana === "libro"
                ? "bg-[#003566] text-white border border-white/25"
                : "bg-white text-[#003566]"
            }`}
          >
            {resumenLibro.total_registros}
          </span>
        </button>

        <button
          type="button"
          onClick={() => setPestana("cambios")}
          className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs sm:text-sm font-bold transition-all cursor-pointer ${
            pestana === "cambios"
              ? "bg-[#001D3D] text-white shadow-sm"
              : "text-slate-600 hover:text-[#001D3D] hover:bg-white/80"
          }`}
        >
          <ArrowLeftRight className="w-4 h-4" />
          Cambios de Divisa y Traslados
          <span
            className={`px-2 py-0.5 rounded-full text-[11px] font-black tabular-nums ${
              pestana === "cambios"
                ? "bg-[#003566] text-white border border-white/25"
                : "bg-white text-[#003566]"
            }`}
          >
            {datos?.movimientos.length ?? 0}
          </span>
        </button>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {/* ==================== PESTAÑA 1: LIBRO DETALLADO DE BANCOS Y CAJAS ==================== */}
      {pestana === "libro" && (
        <div className="space-y-5">
          {/* Tarjetas clickeables de Bancos y Cajas */}
          <div className="space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Wallet className="w-4 h-4 text-[#003566]" />
                <h3 className="text-sm font-black uppercase tracking-wide text-[#001D3D]">
                  Bancos y Cajas ({saldosCuentas.length})
                </h3>
                {cuentaActiva && (
                  <span className="px-2.5 py-0.5 rounded-full bg-[#EDF3FA] text-[#003566] text-xs font-bold border border-[#003566]/20">
                    Filtrado: {cuentaActiva.nombre}
                  </span>
                )}
              </div>
              {filtroInstrumentoId && (
                <button
                  type="button"
                  onClick={() => setFiltroInstrumentoId("")}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-300 bg-white hover:bg-[#EDF3FA] text-xs font-bold text-[#001D3D] cursor-pointer transition-colors"
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                  Ver todas las cuentas
                </button>
              )}
            </div>

            {cargandoLibro && saldosCuentas.length === 0 ? (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                {[1, 2, 3, 4].map((i) => (
                  <div key={i} className="h-24 rounded-2xl bg-slate-100 animate-pulse" />
                ))}
              </div>
            ) : saldosCuentas.length === 0 ? (
              <div className="bg-white rounded-2xl border border-slate-200 p-5 text-sm text-slate-500 text-center">
                No hay cuentas bancarias o cajas disponibles.
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                {saldosCuentas.map((cuenta) => {
                  const activa = String(cuenta.id) === filtroInstrumentoId;
                  return (
                    <button
                      key={cuenta.id}
                      type="button"
                      onClick={() =>
                        setFiltroInstrumentoId(activa ? "" : String(cuenta.id))
                      }
                      className={`text-left rounded-2xl p-4 transition-all cursor-pointer border-2 ${
                        activa
                          ? "bg-[#EDF3FA] border-[#003566] shadow-[0_6px_20px_rgba(0,53,102,0.12)]"
                          : "bg-white border-slate-200 hover:border-[#003566]/50 hover:shadow-sm"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2 mb-2">
                        <div className="min-w-0">
                          <p className="text-sm font-black text-[#001D3D] truncate">
                            {cuenta.nombre}
                          </p>
                          <p className="text-[11px] font-medium text-slate-500 truncate">
                            {cuenta.tipo_instrumento}
                          </p>
                        </div>
                        <span
                          className={`shrink-0 px-2 py-0.5 rounded-full text-[10px] font-black uppercase ${
                            activa
                              ? "bg-[#003566] text-white"
                              : "bg-slate-100 text-slate-700 border border-slate-200"
                          }`}
                        >
                          {cuenta.moneda}
                        </span>
                      </div>

                      <p
                        className={`text-lg font-black cifra-tabular leading-tight ${
                          cuenta.saldo_moneda_origen < 0
                            ? "text-red-600"
                            : "text-[#001D3D]"
                        }`}
                      >
                        {formatearSaldoConMoneda(
                          cuenta.saldo_moneda_origen,
                          cuenta.moneda
                        )}
                      </p>

                      <div className="mt-1.5 flex items-center justify-between gap-2 text-[11px] text-slate-500 cifra-tabular">
                        <span>
                          {cuenta.moneda === "BS"
                            ? `≈ ${formatearUsd(cuenta.saldo_usd)}`
                            : `Equiv. ${formatearUsd(cuenta.saldo_usd)}`}
                        </span>
                        <span className="font-semibold text-slate-600">
                          {cuenta.cantidad_movimientos}{" "}
                          {cuenta.cantidad_movimientos === 1 ? "mov." : "movs."}
                        </span>
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          {/* Barra de búsqueda y filtros en 1 bloque limpio */}
          <div className="bg-white border border-slate-200 rounded-2xl p-4 shadow-xs space-y-3">
            <div className="flex flex-col lg:flex-row gap-3">
              {/* Buscador amplio */}
              <div className="relative flex-1 min-w-0">
                <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  type="text"
                  value={filtroBusqueda}
                  onChange={(e) => setFiltroBusqueda(e.target.value)}
                  placeholder="Buscar por referencia, nombre (cliente/proveedor), monto, fecha (2026-12-05 o 05/12/2026), nota o venta..."
                  className="w-full pl-10 pr-9 py-2.5 rounded-xl border border-slate-200 bg-slate-50 focus:bg-white focus:border-[#003566] focus:outline-none text-sm text-[#001D3D] placeholder:text-slate-400 transition-colors"
                />
                {filtroBusqueda && (
                  <button
                    type="button"
                    onClick={() => setFiltroBusqueda("")}
                    aria-label="Borrar búsqueda"
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 rounded-lg hover:bg-slate-200/70 text-slate-500 cursor-pointer"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>

              {/* Selector de Banco / Caja */}
              <div className="w-full lg:w-64">
                <select
                  value={filtroInstrumentoId}
                  onChange={(e) => setFiltroInstrumentoId(e.target.value)}
                  className="w-full px-3 py-2.5 rounded-xl border border-slate-200 bg-white text-sm font-semibold text-[#001D3D] focus:border-[#003566] focus:outline-none"
                >
                  <option value="">Todas las cuentas</option>
                  {saldosCuentas.map((c) => (
                    <option key={c.id} value={String(c.id)}>
                      {c.nombre} ({c.moneda})
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 pt-1 border-t border-slate-100">
              {/* Botones pill Todos / Entradas / Salidas */}
              <div className="inline-flex items-center gap-1 p-1 rounded-xl bg-slate-100 border border-slate-200/70">
                <button
                  type="button"
                  onClick={() => setFiltroTipoMovimiento("")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
                    filtroTipoMovimiento === ""
                      ? "bg-[#001D3D] text-white"
                      : "text-slate-600 hover:text-[#001D3D]"
                  }`}
                >
                  Todos
                </button>
                <button
                  type="button"
                  onClick={() => setFiltroTipoMovimiento("INGRESO")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
                    filtroTipoMovimiento === "INGRESO"
                      ? "bg-emerald-600 text-white"
                      : "text-emerald-700 hover:bg-emerald-50"
                  }`}
                >
                  ↑ Entradas
                </button>
                <button
                  type="button"
                  onClick={() => setFiltroTipoMovimiento("EGRESO")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
                    filtroTipoMovimiento === "EGRESO"
                      ? "bg-red-600 text-white"
                      : "text-red-700 hover:bg-red-50"
                  }`}
                >
                  ↓ Salidas
                </button>
              </div>

              {/* Fechas + Limpiar */}
              <div className="flex flex-wrap items-center gap-2">
                <div className="flex items-center gap-1.5">
                  <label className="text-[11px] font-bold uppercase text-slate-500">
                    Desde
                  </label>
                  <input
                    type="date"
                    value={filtroFechaDesde}
                    onChange={(e) => setFiltroFechaDesde(e.target.value)}
                    className="px-2.5 py-1.5 rounded-xl border border-slate-200 bg-white text-xs font-medium text-[#001D3D] focus:border-[#003566] focus:outline-none"
                  />
                </div>
                <div className="flex items-center gap-1.5">
                  <label className="text-[11px] font-bold uppercase text-slate-500">
                    Hasta
                  </label>
                  <input
                    type="date"
                    value={filtroFechaHasta}
                    onChange={(e) => setFiltroFechaHasta(e.target.value)}
                    className="px-2.5 py-1.5 rounded-xl border border-slate-200 bg-white text-xs font-medium text-[#001D3D] focus:border-[#003566] focus:outline-none"
                  />
                </div>
                {hayFiltrosLibro && (
                  <button
                    type="button"
                    onClick={limpiarFiltrosLibro}
                    className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-[#EDF3FA] hover:bg-[#dce8f6] text-[#003566] text-xs font-bold cursor-pointer transition-colors"
                  >
                    <X className="w-3.5 h-3.5" />
                    Limpiar
                  </button>
                )}
              </div>
            </div>
          </div>

          {/* 3 KPIs en vivo del filtro */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {/* Entradas */}
            <div className="bg-white border border-emerald-200 rounded-2xl p-4 shadow-xs">
              <div className="flex items-center justify-between gap-2 mb-1.5">
                <span className="text-[11px] font-black uppercase tracking-wide text-emerald-700">
                  Entradas (Ingresos)
                </span>
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 text-[11px] font-bold cifra-tabular">
                  <ArrowUpRight className="w-3 h-3" />
                  {resumenLibro.cantidad_entradas} movs.
                </span>
              </div>
              <p className="text-2xl font-black text-emerald-700 cifra-tabular">
                +{formatearUsd(resumenLibro.total_entradas_usd)}
              </p>
              {resumenLibro.total_entradas_bs > 0 && (
                <p className="text-xs font-semibold text-emerald-700/80 mt-1 cifra-tabular">
                  En Bs: +{formatearBs(resumenLibro.total_entradas_bs)}
                </p>
              )}
            </div>

            {/* Salidas */}
            <div className="bg-white border border-red-200 rounded-2xl p-4 shadow-xs">
              <div className="flex items-center justify-between gap-2 mb-1.5">
                <span className="text-[11px] font-black uppercase tracking-wide text-red-700">
                  Salidas (Egresos)
                </span>
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-red-50 text-red-700 text-[11px] font-bold cifra-tabular">
                  <ArrowDownLeft className="w-3 h-3" />
                  {resumenLibro.cantidad_salidas} movs.
                </span>
              </div>
              <p className="text-2xl font-black text-red-700 cifra-tabular">
                -{formatearUsd(resumenLibro.total_salidas_usd)}
              </p>
              {resumenLibro.total_salidas_bs > 0 && (
                <p className="text-xs font-semibold text-red-700/80 mt-1 cifra-tabular">
                  En Bs: -{formatearBs(resumenLibro.total_salidas_bs)}
                </p>
              )}
            </div>

            {/* Flujo Neto */}
            <div
              className={`rounded-2xl p-4 shadow-xs border ${
                resumenLibro.neto_usd > 0
                  ? "bg-emerald-950 text-white border-emerald-900"
                  : resumenLibro.neto_usd < 0
                    ? "bg-red-950 text-white border-red-900"
                    : "bg-[#001D3D] text-white border-[#003566]"
              }`}
            >
              <div className="flex items-center justify-between gap-2 mb-1.5">
                <span className="text-[11px] font-black uppercase tracking-wide text-white/75">
                  Flujo Neto del Filtro
                </span>
                <span className="px-2 py-0.5 rounded-full bg-white/15 text-white text-[11px] font-bold cifra-tabular">
                  {resumenLibro.mostrados} / {resumenLibro.total_registros}
                </span>
              </div>
              <p
                className={`text-2xl font-black cifra-tabular ${
                  resumenLibro.neto_usd > 0
                    ? "text-emerald-300"
                    : resumenLibro.neto_usd < 0
                      ? "text-red-300"
                      : "text-white"
                }`}
              >
                {resumenLibro.neto_usd > 0 ? "+" : ""}
                {formatearUsd(resumenLibro.neto_usd)}
              </p>
              {(resumenLibro.total_entradas_bs > 0 || resumenLibro.total_salidas_bs > 0) && (
                <p className="text-xs font-semibold text-white/75 mt-1 cifra-tabular">
                  Neto Bs: {resumenLibro.neto_bs > 0 ? "+" : ""}
                  {formatearBs(resumenLibro.neto_bs)}
                </p>
              )}
            </div>
          </div>

          {/* Tabla completa de Entradas y Salidas */}
          <div className="bg-white border border-slate-200 rounded-2xl p-5 shadow-xs space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-base font-black text-[#001D3D]">
                  Libro de Entradas y Salidas ({resumenLibro.mostrados}
                  {resumenLibro.total_registros > resumenLibro.mostrados
                    ? ` de ${resumenLibro.total_registros}`
                    : ""}
                  )
                </h3>
                <p className="text-xs text-slate-500">
                  Movimientos cronológicos de todas las cuentas bancarias y cajas con trazabilidad completa.
                </p>
              </div>
            </div>

            {cargandoLibro ? (
              <div className="space-y-2">
                {[1, 2, 3, 4, 5].map((i) => (
                  <div key={i} className="h-12 rounded-xl bg-slate-100 animate-pulse" />
                ))}
              </div>
            ) : movimientosLibro.length === 0 ? (
              <div className="py-10 text-center space-y-2">
                <p className="text-sm font-semibold text-slate-600">
                  No se encontraron movimientos con los filtros actuales.
                </p>
                {hayFiltrosLibro && (
                  <button
                    type="button"
                    onClick={limpiarFiltrosLibro}
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold cursor-pointer"
                  >
                    <RotateCcw className="w-3.5 h-3.5" />
                    Limpiar filtros
                  </button>
                )}
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 border-y border-slate-200 uppercase text-[10px] font-bold text-slate-500">
                    <tr>
                      <th className="px-3 py-2.5 whitespace-nowrap">Fecha / ID</th>
                      <th className="px-3 py-2.5 whitespace-nowrap">Banco / Caja</th>
                      <th className="px-3 py-2.5 whitespace-nowrap">Tipo / Documento</th>
                      <th className="px-3 py-2.5">Nombre / Referencia / Detalle</th>
                      <th className="px-3 py-2.5 text-right whitespace-nowrap">Monto Origen</th>
                      <th className="px-3 py-2.5 text-right whitespace-nowrap">Equiv. USD</th>
                      <th className="px-3 py-2.5 text-center whitespace-nowrap">Estado</th>
                      <th className="px-3 py-2.5 text-right whitespace-nowrap">Acciones</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 cifra-tabular">
                    {movimientosLibro.map((m) => {
                      const esEntrada = m.tipo_movimiento === "INGRESO";
                      const puedeAnular =
                        esDireccion && !m.venta_id && m.tipo_documento !== "VENTA";
                      return (
                        <tr
                          key={m.id}
                          className="hover:bg-[#EDF3FA]/40 transition-colors"
                        >
                          {/* Fecha / ID */}
                          <td className="px-3 py-2.5 whitespace-nowrap align-top">
                            <p className="font-bold text-[#001D3D]">{m.fecha}</p>
                            <p className="font-mono text-[11px] text-slate-400">
                              #{m.id}
                            </p>
                          </td>

                          {/* Banco / Caja */}
                          <td className="px-3 py-2.5 align-top">
                            <p className="font-bold text-[#001D3D] whitespace-nowrap">
                              {m.instrumento || "—"}
                            </p>
                            <div className="flex items-center gap-1.5 mt-0.5">
                              <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-600 font-bold text-[10px]">
                                {m.moneda}
                              </span>
                              {m.sucursal && (
                                <span className="text-[11px] text-slate-500 truncate max-w-[120px]">
                                  {m.sucursal}
                                </span>
                              )}
                            </div>
                          </td>

                          {/* Tipo / Documento */}
                          <td className="px-3 py-2.5 whitespace-nowrap align-top">
                            <div className="flex flex-col items-start gap-1">
                              <span
                                className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full font-black text-[10px] ${
                                  esEntrada
                                    ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                                    : "bg-red-50 text-red-700 border border-red-200"
                                }`}
                              >
                                {esEntrada ? "↑ ENTRADA" : "↓ SALIDA"}
                              </span>
                              <span className="inline-block px-2 py-0.5 rounded-full bg-[#EDF3FA] text-[#003566] font-bold text-[10px]">
                                {m.tipo_documento}
                              </span>
                            </div>
                          </td>

                          {/* Nombre / Referencia / Detalle */}
                          <td className="px-3 py-2.5 align-top max-w-[320px]">
                            <div className="flex flex-wrap items-center gap-1.5">
                              {m.tercero_nombre && (
                                <span className="font-bold text-[#001D3D]">
                                  {m.tercero_nombre}
                                </span>
                              )}
                              {m.numero_venta && (
                                <span className="px-1.5 py-0.5 rounded bg-[#001D3D] text-white font-mono text-[10px] font-bold">
                                  {m.numero_venta}
                                </span>
                              )}
                              {m.categoria_gasto && (
                                <span className="px-1.5 py-0.5 rounded bg-amber-50 text-amber-800 border border-amber-200 text-[10px] font-semibold">
                                  {m.categoria_gasto}
                                </span>
                              )}
                            </div>
                            {m.referencia && (
                              <p className="font-mono text-[11px] text-slate-700 mt-0.5 truncate">
                                Ref: {m.referencia}
                              </p>
                            )}
                            {m.nota ? (
                              <p className="text-[11px] text-slate-500 mt-0.5 line-clamp-2">
                                {m.nota}
                              </p>
                            ) : (
                              !m.tercero_nombre &&
                              !m.referencia && (
                                <span className="text-slate-400">—</span>
                              )
                            )}
                          </td>

                          {/* Monto Origen */}
                          <td
                            className={`px-3 py-2.5 text-right whitespace-nowrap font-black align-top ${
                              esEntrada ? "text-emerald-700" : "text-red-700"
                            }`}
                          >
                            {esEntrada ? "+" : "-"}
                            {formatearMontoConMoneda(
                              m.monto_moneda_origen,
                              m.moneda
                            )}
                          </td>

                          {/* Equiv. USD */}
                          <td
                            className={`px-3 py-2.5 text-right whitespace-nowrap font-bold align-top ${
                              esEntrada ? "text-emerald-700" : "text-red-700"
                            }`}
                          >
                            {m.usd_firmado >= 0 ? "+" : "-"}
                            {formatearUsd(Math.abs(m.usd_firmado))}
                          </td>

                          {/* Estado */}
                          <td className="px-3 py-2.5 text-center whitespace-nowrap align-top">
                            <span
                              className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                m.conciliado
                                  ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                                  : "bg-amber-50 text-amber-700 border border-amber-200"
                              }`}
                            >
                              {m.conciliado ? "Conciliado" : "Pendiente"}
                            </span>
                          </td>

                          {/* Acciones */}
                          <td className="px-3 py-2.5 text-right whitespace-nowrap align-top">
                            <div className="inline-flex items-center justify-end gap-1.5">
                              <button
                                type="button"
                                onClick={() => setDetalleMovimiento(m)}
                                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-[#EDF3FA] text-[#003566] text-xs font-bold cursor-pointer transition-colors"
                              >
                                <Eye className="w-3.5 h-3.5 text-[#003566]" />
                                Ver
                              </button>
                              {puedeAnular && (
                                <button
                                  type="button"
                                  onClick={() => void anularMovimientoLibro(m)}
                                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-red-200 bg-red-50 hover:bg-red-100 text-red-700 text-xs font-bold cursor-pointer transition-colors"
                                >
                                  <Trash2 className="w-3.5 h-3.5" />
                                  Anular
                                </button>
                              )}
                            </div>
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

      {/* ==================== PESTAÑA 2: CAMBIOS DE DIVISA Y TRASLADOS ==================== */}
      {pestana === "cambios" && (
        <div className="space-y-6">
          {/* KPIs de Diferencial Cambiario */}
          {datos && (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <div className="rounded-2xl border border-emerald-200 bg-emerald-50/70 p-4">
                <div className="flex items-center justify-between text-xs font-semibold text-emerald-800">
                  <span>Total Ganancia Cambiaria</span>
                  <TrendingUp className="h-4 w-4" />
                </div>
                <p className="mt-1.5 text-2xl font-black text-emerald-700 cifra-tabular">
                  +{formatearUsd(datos.resumen.total_ganancia_usd)}
                </p>
              </div>
              <div className="rounded-2xl border border-red-200 bg-red-50/70 p-4">
                <div className="flex items-center justify-between text-xs font-semibold text-red-800">
                  <span>Total Pérdida Cambiaria</span>
                  <TrendingDown className="h-4 w-4" />
                </div>
                <p className="mt-1.5 text-2xl font-black text-red-700 cifra-tabular">
                  -{formatearUsd(datos.resumen.total_perdida_usd)}
                </p>
              </div>
              <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
                <div className="flex items-center justify-between text-xs font-semibold text-slate-600">
                  <span>Resultado Neto Cambiario</span>
                  <ArrowLeftRight className="h-4 w-4 text-[#003566]" />
                </div>
                <p
                  className={`mt-1.5 text-2xl font-black cifra-tabular ${
                    datos.resumen.resultado_neto_usd > 0
                      ? "text-emerald-700"
                      : datos.resumen.resultado_neto_usd < 0
                        ? "text-red-700"
                        : "text-[#001D3D]"
                  }`}
                >
                  {datos.resumen.resultado_neto_usd >= 0 ? "+" : ""}
                  {formatearUsd(datos.resumen.resultado_neto_usd)}
                </p>
              </div>
            </div>
          )}

      {/* Formulario con Calculadora en Vivo (solo ADMIN) */}
      {esAdmin && mostrarForm && (
        <form
          onSubmit={manejarRegistrar}
          className="space-y-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
            <h2 className="text-base font-bold text-[#001D3D]">
              Registrar Movimiento de Tesorería
            </h2>
            <div className="flex flex-wrap gap-1.5">
              {(
                [
                  { id: "CAMBIO_DIVISA", label: "Cambio de Divisas" },
                  { id: "TRASLADO", label: "Traslado entre Cuentas" },
                  { id: "INGRESO_ADMIN", label: "Ingreso Admin" },
                  { id: "EGRESO_ADMIN", label: "Egreso Admin" },
                ] as const
              ).map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setTipo(t.id)}
                  className={`rounded-xl px-3 py-1.5 text-xs font-bold transition cursor-pointer ${
                    tipo === t.id
                      ? "bg-[#003566] text-white"
                      : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {tipo !== "INGRESO_ADMIN" && (
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">
                  Cuenta de Origen *
                </label>
                <select
                  required
                  value={cuentaOrigenId}
                  onChange={(e) => setCuentaOrigenId(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm"
                >
                  <option value="">Selecciona origen...</option>
                  {instrumentos.map((i) => (
                    <option key={i.id} value={i.id}>
                      {i.nombre} ({i.moneda}) — Saldo:{" "}
                      {i.moneda === "BS"
                        ? formatearBs(i.saldo_actual ?? 0)
                        : formatearUsd(i.saldo_actual ?? 0)}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {tipo !== "INGRESO_ADMIN" && (
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">
                  Monto de Salida ({cuentaOrigen?.moneda || "Moneda"}) *
                </label>
                <input
                  type="number"
                  step="0.01"
                  min="0.01"
                  required
                  value={montoSalida}
                  onChange={(e) => setMontoSalida(e.target.value)}
                  placeholder="0.00"
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
            )}

            {tipo !== "EGRESO_ADMIN" && (
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">
                  Cuenta de Destino *
                </label>
                <select
                  required
                  value={cuentaDestinoId}
                  onChange={(e) => setCuentaDestinoId(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm"
                >
                  <option value="">Selecciona destino...</option>
                  {instrumentos.map((i) => (
                    <option key={i.id} value={i.id}>
                      {i.nombre} ({i.moneda}) — Saldo:{" "}
                      {i.moneda === "BS"
                        ? formatearBs(i.saldo_actual ?? 0)
                        : formatearUsd(i.saldo_actual ?? 0)}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {(tipo === "CAMBIO_DIVISA" || tipo === "TRASLADO") && (
              <>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">
                    Tasa de Operación (opcional si escribes entrada)
                  </label>
                  <input
                    type="number"
                    step="0.0001"
                    min="0"
                    value={tasaOperacion}
                    onChange={(e) => setTasaOperacion(e.target.value)}
                    placeholder={tasaRefDia ? `Ref. hoy: ${tasaRefDia}` : "Ej. 52.50"}
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">
                    Monto de Entrada ({cuentaDestino?.moneda || "Moneda"})
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={montoEntrada}
                    onChange={(e) => setMontoEntrada(e.target.value)}
                    placeholder={
                      calculoVivo
                        ? `Auto: ${calculoVivo.entCalculado.toFixed(2)}`
                        : "0.00"
                    }
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-700">
                      Tasa Ref. del Día
                    </label>
                    <select
                      value={tasaRefTipo}
                      onChange={(e) =>
                        setTasaRefTipo(e.target.value as "BCV" | "USDT")
                      }
                      className="w-full rounded-xl border border-slate-300 bg-white px-2.5 py-2 text-sm"
                    >
                      <option value="BCV">BCV ({tasaHoy?.tasa_bcv ?? "—"})</option>
                      <option value="USDT">USDT ({tasaHoy?.tasa_usdt ?? "—"})</option>
                    </select>
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-700">
                      Comisión (USD)
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      min="0"
                      value={comisionUsd}
                      onChange={(e) => setComisionUsd(e.target.value)}
                      className="w-full rounded-xl border border-slate-300 px-2.5 py-2 text-sm"
                    />
                  </div>
                </div>
              </>
            )}

            {tipo === "INGRESO_ADMIN" && (
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">
                  Monto de Entrada ({cuentaDestino?.moneda || "Moneda"}) *
                </label>
                <input
                  type="number"
                  step="0.01"
                  min="0.01"
                  required
                  value={montoEntrada}
                  onChange={(e) => setMontoEntrada(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
            )}

            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">
                Concepto
              </label>
              <input
                type="text"
                value={concepto}
                onChange={(e) => setConcepto(e.target.value)}
                placeholder="Ej. Compra de efectivo USD / Traslado a Zelle"
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">
                Referencia
              </label>
              <input
                type="text"
                value={referencia}
                onChange={(e) => setReferencia(e.target.value)}
                placeholder="Nro. comprobante"
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">
                Observaciones
              </label>
              <input
                type="text"
                value={observaciones}
                onChange={(e) => setObservaciones(e.target.value)}
                placeholder="Notas internas..."
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
          </div>

          {/* Recuadro destacado en vivo del Diferencial Cambiario */}
          {calculoVivo && (
            <div
              className={`rounded-2xl border p-4 flex flex-wrap items-center justify-between gap-3 ${
                calculoVivo.resultado === "GANANCIA"
                  ? "border-emerald-300 bg-emerald-50 text-emerald-900"
                  : calculoVivo.resultado === "PERDIDA"
                    ? "border-red-300 bg-red-50 text-red-900"
                    : "border-slate-200 bg-slate-50 text-slate-800"
              }`}
            >
              <div>
                <p className="text-sm font-black cifra-tabular">
                  {calculoVivo.resultado === "GANANCIA"
                    ? `Ganancia cambiaria: +${formatearUsd(calculoVivo.diferencialUsd)} (+${calculoVivo.diferencialPct.toFixed(2)}%)`
                    : calculoVivo.resultado === "PERDIDA"
                      ? `Pérdida cambiaria: -${formatearUsd(Math.abs(calculoVivo.diferencialUsd))} (${calculoVivo.diferencialPct.toFixed(2)}%)`
                      : "Operación neutra: $0.00 (0.00%)"}
                </p>
                <p className="text-xs opacity-80 mt-0.5">
                  Salida equiv.: {formatearUsd(calculoVivo.eqSalida)} · Entrada equiv.:{" "}
                  {formatearUsd(calculoVivo.eqEntrada)}
                </p>
              </div>
              <div className="text-right text-xs cifra-tabular">
                <p>
                  Tasa ref. {tasaRefTipo}: <strong>{tasaRefDia.toFixed(4)}</strong>
                </p>
                {calculoVivo.tasaEfectiva !== null && (
                  <p>
                    Tasa efectiva op.:{" "}
                    <strong>{calculoVivo.tasaEfectiva.toFixed(4)}</strong>
                  </p>
                )}
              </div>
            </div>
          )}

          <div className="flex justify-end">
            <button
              type="submit"
              disabled={guardando}
              className="inline-flex items-center gap-2 rounded-xl bg-[#003566] px-6 py-2.5 text-sm font-bold text-white hover:bg-[#001D3D] disabled:opacity-50"
            >
              {guardando ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <CheckCircle2 className="h-4 w-4" />
              )}
              Confirmar Movimiento
            </button>
          </div>
        </form>
      )}

      {/* Filtros + Historial */}
      <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-slate-50 px-5 py-3.5">
          <h2 className="text-sm font-bold text-[#001D3D]">
            Historial de Tesorería
          </h2>
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={filtroTipo}
              onChange={(e) => setFiltroTipo(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="">Todos los tipos</option>
              <option value="CAMBIO_DIVISA">Cambio de Divisa</option>
              <option value="TRASLADO">Traslado</option>
              <option value="INGRESO_ADMIN">Ingreso Admin</option>
              <option value="EGRESO_ADMIN">Egreso Admin</option>
            </select>
            <select
              value={filtroCuenta}
              onChange={(e) => setFiltroCuenta(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="">Todas las cuentas</option>
              {instrumentos.map((i) => (
                <option key={i.id} value={i.id}>
                  {i.nombre}
                </option>
              ))}
            </select>
            <input
              type="date"
              value={filtroInicio}
              onChange={(e) => setFiltroInicio(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
            />
            <input
              type="date"
              value={filtroFin}
              onChange={(e) => setFiltroFin(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
            />
          </div>
        </div>

        {cargando ? (
          <div className="flex items-center justify-center gap-2 py-12 text-sm text-slate-500">
            <Loader2 className="h-4 w-4 animate-spin" /> Cargando movimientos...
          </div>
        ) : !datos || datos.movimientos.length === 0 ? (
          <div className="py-12 text-center text-sm text-slate-500">
            No hay movimientos de tesorería con los filtros seleccionados.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-xs">
              <thead className="bg-slate-50 text-left uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">Código / Fecha</th>
                  <th className="px-4 py-3">Operación</th>
                  <th className="px-4 py-3">Salida → Entrada</th>
                  <th className="px-4 py-3 text-right">Diferencial USD</th>
                  <th className="px-4 py-3">Estado</th>
                  {esAdmin && <th className="px-4 py-3 text-right">Acción</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {datos.movimientos.map((m) => (
                  <tr
                    key={m.id}
                    className={m.estado === "ANULADO" ? "bg-slate-50 opacity-60" : ""}
                  >
                    <td className="px-4 py-3">
                      <div className="font-mono font-bold text-[#003566]">{m.codigo}</div>
                      <div className="text-[11px] text-slate-500">{m.fecha}</div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="font-semibold text-slate-800">{m.tipo}</div>
                      <div className="text-[11px] text-slate-500">{m.concepto}</div>
                    </td>
                    <td className="px-4 py-3 cifra-tabular">
                      {m.cuenta_origen_nombre && (
                        <div>
                          <span className="text-red-600 font-semibold">
                            -
                            {m.moneda_origen === "BS"
                              ? formatearBs(m.monto_salida)
                              : formatearUsd(m.monto_salida)}
                          </span>{" "}
                          <span className="text-slate-500">({m.cuenta_origen_nombre})</span>
                        </div>
                      )}
                      {m.cuenta_destino_nombre && (
                        <div>
                          <span className="text-emerald-700 font-semibold">
                            +
                            {m.moneda_destino === "BS"
                              ? formatearBs(m.monto_entrada)
                              : formatearUsd(m.monto_entrada)}
                          </span>{" "}
                          <span className="text-slate-500">({m.cuenta_destino_nombre})</span>
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right cifra-tabular">
                      {m.resultado_tipo === "GANANCIA" ? (
                        <span className="inline-block rounded-full bg-emerald-100 px-2.5 py-0.5 font-bold text-emerald-800">
                          +{formatearUsd(m.diferencial_usd)} (+{m.diferencial_porcentaje.toFixed(2)}%)
                        </span>
                      ) : m.resultado_tipo === "PERDIDA" ? (
                        <span className="inline-block rounded-full bg-red-100 px-2.5 py-0.5 font-bold text-red-700">
                          -{formatearUsd(Math.abs(m.diferencial_usd))} ({m.diferencial_porcentaje.toFixed(2)}%)
                        </span>
                      ) : (
                        <span className="text-slate-500">$0.00</span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                          m.estado === "ANULADO"
                            ? "bg-red-100 text-red-700"
                            : "bg-emerald-100 text-emerald-800"
                        }`}
                      >
                        {m.estado}
                      </span>
                    </td>
                    {esAdmin && (
                      <td className="px-4 py-3 text-right">
                        {m.estado === "CONFIRMADO" && (
                          <button
                            type="button"
                            onClick={() => void manejarAnular(m)}
                            className="inline-flex items-center gap-1 rounded-lg border border-red-200 px-2.5 py-1 text-[11px] font-semibold text-red-700 hover:bg-red-50"
                          >
                            <Ban className="h-3 w-3" />
                            Anular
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
      )}

      {/* ==================== MODAL: DETALLE COMPLETO DEL MOVIMIENTO ==================== */}
      {detalleMovimiento && (
        <div
          className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4"
          onClick={() => setDetalleMovimiento(null)}
        >
          <div
            className="bg-white rounded-2xl max-w-2xl w-full max-h-[90vh] overflow-y-auto p-6 shadow-2xl space-y-5"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Cabecera del modal */}
            <div className="flex items-start justify-between gap-3 border-b border-slate-100 pb-4">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-lg font-black text-[#001D3D]">
                    Detalle Completo del Movimiento #{detalleMovimiento.id}
                  </h3>
                  <span
                    className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-[11px] font-black ${
                      detalleMovimiento.tipo_movimiento === "INGRESO"
                        ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                        : "bg-red-50 text-red-700 border border-red-200"
                    }`}
                  >
                    {detalleMovimiento.tipo_movimiento === "INGRESO"
                      ? "↑ ENTRADA"
                      : "↓ SALIDA"}
                  </span>
                  <span className="px-2.5 py-0.5 rounded-full bg-[#EDF3FA] text-[#003566] text-[11px] font-bold">
                    {detalleMovimiento.tipo_documento}
                  </span>
                </div>
                <p className="text-xs text-slate-500 mt-1">
                  Fecha: <span className="font-bold text-[#001D3D]">{detalleMovimiento.fecha}</span> ·{" "}
                  {detalleMovimiento.instrumento} ({detalleMovimiento.moneda})
                </p>
              </div>
              <button
                type="button"
                onClick={() => setDetalleMovimiento(null)}
                className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-500 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Bloque destacado de montos */}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div className="rounded-xl bg-slate-50 p-3.5 border border-slate-200/70">
                <p className="text-[10px] font-bold uppercase text-slate-500">
                  Monto Moneda Origen
                </p>
                <p
                  className={`text-lg font-black cifra-tabular mt-0.5 ${
                    detalleMovimiento.tipo_movimiento === "INGRESO"
                      ? "text-emerald-700"
                      : "text-red-700"
                  }`}
                >
                  {detalleMovimiento.tipo_movimiento === "INGRESO" ? "+" : "-"}
                  {formatearMontoConMoneda(
                    detalleMovimiento.monto_moneda_origen,
                    detalleMovimiento.moneda
                  )}
                </p>
              </div>

              <div className="rounded-xl bg-slate-50 p-3.5 border border-slate-200/70">
                <p className="text-[10px] font-bold uppercase text-slate-500">
                  Equivalente USD Real
                </p>
                <p
                  className={`text-lg font-black cifra-tabular mt-0.5 ${
                    detalleMovimiento.usd_firmado >= 0
                      ? "text-emerald-700"
                      : "text-red-700"
                  }`}
                >
                  {detalleMovimiento.usd_firmado >= 0 ? "+" : "-"}
                  {formatearUsd(Math.abs(detalleMovimiento.usd_real))}
                </p>
              </div>

              <div className="rounded-xl bg-slate-50 p-3.5 border border-slate-200/70">
                <p className="text-[10px] font-bold uppercase text-slate-500">
                  Equivalente USD Nominal
                </p>
                <p className="text-lg font-black cifra-tabular text-[#001D3D] mt-0.5">
                  {formatearUsd(detalleMovimiento.usd_nominal)}
                </p>
              </div>
            </div>

            {/* Cuadrícula de campos detallados */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-[10px] font-bold uppercase text-slate-500">ID / Fecha</p>
                <p className="font-bold text-[#001D3D] mt-0.5 font-mono">
                  #{detalleMovimiento.id} · {detalleMovimiento.fecha}
                </p>
              </div>

              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-[10px] font-bold uppercase text-slate-500">Banco / Caja</p>
                <p className="font-bold text-[#001D3D] mt-0.5">
                  {detalleMovimiento.instrumento} ({detalleMovimiento.moneda})
                </p>
              </div>

              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-[10px] font-bold uppercase text-slate-500">
                  Cliente / Proveedor
                </p>
                <p className="font-bold text-[#001D3D] mt-0.5">
                  {detalleMovimiento.tercero_nombre || "—"}
                </p>
              </div>

              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-[10px] font-bold uppercase text-slate-500">Nro. Venta</p>
                <p className="font-bold text-[#001D3D] font-mono mt-0.5">
                  {detalleMovimiento.numero_venta || "—"}
                </p>
              </div>

              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-[10px] font-bold uppercase text-slate-500">Asesor</p>
                <p className="font-bold text-[#001D3D] mt-0.5">
                  {detalleMovimiento.asesor || "—"}
                </p>
              </div>

              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-[10px] font-bold uppercase text-slate-500">Sucursal</p>
                <p className="font-bold text-[#001D3D] mt-0.5">
                  {detalleMovimiento.sucursal || "—"}
                </p>
              </div>

              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-[10px] font-bold uppercase text-slate-500">
                  Categoría de Gasto
                </p>
                <p className="font-bold text-[#001D3D] mt-0.5">
                  {detalleMovimiento.categoria_gasto || "—"}
                </p>
              </div>

              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-[10px] font-bold uppercase text-slate-500">Referencia</p>
                <p className="font-bold text-[#001D3D] font-mono mt-0.5 break-all">
                  {detalleMovimiento.referencia || "—"}
                </p>
              </div>

              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-[10px] font-bold uppercase text-slate-500">
                  Tasas del Día (BCV / USDT)
                </p>
                <p className="font-bold text-[#001D3D] cifra-tabular mt-0.5">
                  BCV: {detalleMovimiento.tasa_bcv_dia > 0 ? detalleMovimiento.tasa_bcv_dia.toFixed(2) : "—"} ·{" "}
                  USDT: {detalleMovimiento.tasa_usdt_dia > 0 ? detalleMovimiento.tasa_usdt_dia.toFixed(2) : "—"}
                </p>
              </div>

              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-[10px] font-bold uppercase text-slate-500">
                  Estado de Verificación
                </p>
                <p className="font-bold text-[#001D3D] mt-0.5">
                  {detalleMovimiento.estado_verificacion || "—"}
                </p>
              </div>

              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-[10px] font-bold uppercase text-slate-500">
                  Conciliado Bancariamente
                </p>
                <p className="mt-0.5">
                  <span
                    className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-bold ${
                      detalleMovimiento.conciliado
                        ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                        : "bg-amber-50 text-amber-700 border border-amber-200"
                    }`}
                  >
                    {detalleMovimiento.conciliado ? "Sí · Conciliado" : "No · Pendiente"}
                  </span>
                </p>
              </div>

              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-[10px] font-bold uppercase text-slate-500">
                  Verificado por
                </p>
                <p className="font-bold text-[#001D3D] mt-0.5">
                  {detalleMovimiento.verificado_por || "—"}
                </p>
              </div>
            </div>

            {/* Nota completa */}
            <div className="rounded-xl bg-slate-50 border border-slate-200 p-3.5">
              <p className="text-[10px] font-bold uppercase text-slate-500 mb-1">
                Nota / Concepto Completo
              </p>
              <p className="text-sm text-[#001D3D] whitespace-pre-wrap break-words">
                {detalleMovimiento.nota || "Sin nota registrada."}
              </p>
            </div>

            {/* Pie del modal */}
            <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-100">
              <div>
                {esDireccion &&
                  !detalleMovimiento.venta_id &&
                  detalleMovimiento.tipo_documento !== "VENTA" && (
                    <button
                      type="button"
                      onClick={() => void anularMovimientoLibro(detalleMovimiento)}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-red-200 bg-red-50 hover:bg-red-100 text-red-700 text-xs font-bold cursor-pointer"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                      Anular Movimiento
                    </button>
                  )}
              </div>
              <button
                type="button"
                onClick={() => setDetalleMovimiento(null)}
                className="px-4 py-2 rounded-xl bg-[#001D3D] hover:bg-[#003566] text-white text-xs font-bold cursor-pointer"
              >
                Cerrar
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
