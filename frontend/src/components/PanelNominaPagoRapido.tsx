"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  Banknote,
  CheckCircle2,
  FileText,
  HandCoins,
  Loader2,
  Lock,
  Search,
  UserCheck,
  UserPlus,
  Wallet,
} from "lucide-react";
import ModalFichaEmpleado from "@/components/ModalFichaEmpleado";
import ModalNuevoIngresoPersonal, {
  type DatosInicialesPersonal,
} from "@/components/ModalNuevoIngresoPersonal";
import {
  ErrorApi,
  fechaHoyCaracas,
  formatearUsd,
  obtenerToken,
  solicitarApi,
} from "@/servicios/api";

interface DeudaPersonalItem {
  id: number;
  tipo: string;
  fecha: string;
  monto_original_usd: number;
  saldo_pendiente_usd: number;
  nota: string;
}

interface PersonalPagoRapidoItem {
  usuario_id: number;
  nombre: string;
  cedula: string;
  rol: string;
  cargo: string;
  sucursal: string;
  salario_base_usd: number;
  bonos_mensuales_usd: number;
  quincena_sugerida_usd: number;
  saldo_prestamos_adelantos_usd: number;
  deudas_pendientes: DeudaPersonalItem[];
}

interface EstadoQuincena {
  quincena_codigo: string;
  etiqueta_quincena: string;
  quincena_base_usd: number;
  pagado_quincena_usd: number;
  adelantos_quincena_usd: number;
  disponible_quincena_usd: number;
  saldo_deudas_pendientes_usd: number;
  quincena_pagada: boolean;
  bloqueado_doble_pago: boolean;
}

interface ResumenDeudasEmpleados {
  total_prestamos_usd: number;
  total_adelantos_usd: number;
  total_deudas_usd: number;
  cantidad_empleados: number;
  empleados: Array<{
    usuario_id: number;
    nombre: string;
    cedula: string;
    cargo: string;
    sucursal: string;
    saldo_total_usd: number;
    items: DeudaPersonalItem[];
  }>;
}

interface InstrumentoSimple {
  id: number;
  nombre: string;
  moneda: string;
}

interface Props {
  instrumentos: InstrumentoSimple[];
  esAdmin: boolean;
  onPagoRegistrado: () => Promise<void> | void;
}

type TipoPagoRapido = "QUINCENA" | "ADELANTO" | "PRESTAMO";

const URL_BASE_API =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  process.env.NEXT_PUBLIC_URL_API_PYTHON?.replace(/\/+$/, "") ||
  "http://localhost:8000";

function quincenaActualPorDefecto(): string {
  const hoy = fechaHoyCaracas();
  const [anio, mes, dia] = hoy.split("-");
  return `${anio}-${mes}-${Number(dia) <= 15 ? "Q1" : "Q2"}`;
}

export default function PanelNominaPagoRapido({
  instrumentos,
  esAdmin,
  onPagoRegistrado,
}: Props) {
  const [personal, setPersonal] = useState<PersonalPagoRapidoItem[]>([]);
  const [cargandoPersonal, setCargandoPersonal] = useState(true);
  const [busqueda, setBusqueda] = useState("");
  const [seleccionadoId, setSeleccionadoId] = useState<number | null>(null);

  const [tipoPago, setTipoPago] = useState<TipoPagoRapido>("QUINCENA");
  const [quincena, setQuincena] = useState<string>(quincenaActualPorDefecto());
  const [estadoQuincena, setEstadoQuincena] = useState<EstadoQuincena | null>(null);
  const [permitirExcedente, setPermitirExcedente] = useState(false);

  const [montoUsd, setMontoUsd] = useState("");
  const [descuentoDeudaUsd, setDescuentoDeudaUsd] = useState("0");
  const [instrumentoId, setInstrumentoId] = useState<string>("");
  const [referencia, setReferencia] = useState("");
  const [fechaPago, setFechaPago] = useState(fechaHoyCaracas());
  const [notas, setNotas] = useState("");

  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const [ultimoPdfUrl, setUltimoPdfUrl] = useState<string | null>(null);

  const [mostrarDeudas, setMostrarDeudas] = useState(false);
  const [deudasResumen, setDeudasResumen] = useState<ResumenDeudasEmpleados | null>(null);
  const [modalIngresoAbierto, setModalIngresoAbierto] = useState(false);
  const [datosIngresoEditar, setDatosIngresoEditar] = useState<DatosInicialesPersonal | null>(null);
  const [fichaUsuarioId, setFichaUsuarioId] = useState<number | null>(null);

  const cargarPersonal = useCallback(async () => {
    setCargandoPersonal(true);
    try {
      const [lista, deudas] = await Promise.all([
        solicitarApi<PersonalPagoRapidoItem[]>("/api/admin/nominas/personal-rapido"),
        solicitarApi<ResumenDeudasEmpleados>("/api/admin/nominas/deudas-empleados").catch(() => null),
      ]);
      setPersonal(lista);
      setDeudasResumen(deudas);
    } catch {
      setPersonal([]);
    } finally {
      setCargandoPersonal(false);
    }
  }, []);

  useEffect(() => {
    void cargarPersonal();
  }, [cargarPersonal]);

  useEffect(() => {
    if (!instrumentoId && instrumentos.length > 0) {
      setInstrumentoId(String(instrumentos[0].id));
    }
  }, [instrumentos, instrumentoId]);

  const cargarEstadoQuincena = useCallback(async (uid: number, qCod: string) => {
    try {
      const st = await solicitarApi<EstadoQuincena>(
        `/api/admin/nominas/estado-quincena?usuario_id=${uid}&quincena=${encodeURIComponent(qCod)}`
      );
      setEstadoQuincena(st);
    } catch {
      setEstadoQuincena(null);
    }
  }, []);

  useEffect(() => {
    if (seleccionadoId) {
      setPermitirExcedente(false);
      void cargarEstadoQuincena(seleccionadoId, quincena);
    } else {
      setEstadoQuincena(null);
    }
  }, [seleccionadoId, quincena, cargarEstadoQuincena]);

  const personalFiltrado = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    if (!q) return personal;
    return personal.filter(
      (p) =>
        p.nombre.toLowerCase().includes(q) ||
        (p.cedula || "").toLowerCase().includes(q) ||
        (p.cargo || "").toLowerCase().includes(q)
    );
  }, [personal, busqueda]);

  const seleccionado = useMemo(
    () => personal.find((p) => p.usuario_id === seleccionadoId) || null,
    [personal, seleccionadoId]
  );

  const opcionesQuincena = useMemo(() => {
    const hoy = fechaHoyCaracas();
    const [anioStr, mesStr] = hoy.split("-");
    const anio = Number(anioStr);
    const mes = Number(mesStr);
    const mesAnt = mes === 1 ? 12 : mes - 1;
    const anioAnt = mes === 1 ? anio - 1 : anio;
    const pad = (n: number) => String(n).padStart(2, "0");
    return [
      { value: `${anio}-${pad(mes)}-Q1`, label: `1ra Quincena ${pad(mes)}/${anio} (01 al 15)` },
      { value: `${anio}-${pad(mes)}-Q2`, label: `2da Quincena ${pad(mes)}/${anio} (16 al fin)` },
      { value: `${anioAnt}-${pad(mesAnt)}-Q2`, label: `2da Quincena ${pad(mesAnt)}/${anioAnt}` },
      { value: `${anioAnt}-${pad(mesAnt)}-Q1`, label: `1ra Quincena ${pad(mesAnt)}/${anioAnt}` },
    ];
  }, []);

  const seleccionarColaborador = (emp: PersonalPagoRapidoItem) => {
    setSeleccionadoId(emp.usuario_id);
    setError(null);
    setExito(null);
    setUltimoPdfUrl(null);
    setPermitirExcedente(false);
    if (tipoPago === "QUINCENA") {
      setMontoUsd(
        emp.quincena_sugerida_usd > 0 ? emp.quincena_sugerida_usd.toFixed(2) : ""
      );
      setDescuentoDeudaUsd("0");
    } else {
      setMontoUsd("");
      setDescuentoDeudaUsd("0");
    }
  };

  const cambiarTipoPago = (nuevoTipo: TipoPagoRapido) => {
    setTipoPago(nuevoTipo);
    setError(null);
    setExito(null);
    setUltimoPdfUrl(null);
    setDescuentoDeudaUsd("0");
    if (nuevoTipo === "QUINCENA" && seleccionado) {
      setMontoUsd(
        seleccionado.quincena_sugerida_usd > 0
          ? seleccionado.quincena_sugerida_usd.toFixed(2)
          : ""
      );
    } else {
      setMontoUsd("");
    }
  };

  const descargarComprobantePdf = async (rutaRelativa: string) => {
    try {
      const token = obtenerToken();
      const resp = await fetch(`${URL_BASE_API}${rutaRelativa}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!resp.ok) throw new Error("Error descargando PDF");
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `comprobante_nomina_${quincena}.pdf`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      setError("No se pudo descargar el comprobante PDF.");
    }
  };

  const montoBrutoNum = Math.max(0, Number(montoUsd) || 0);
  const descuentoNum =
    tipoPago === "QUINCENA" ? Math.max(0, Number(descuentoDeudaUsd) || 0) : 0;
  const netoDesembolsar = Math.max(0, montoBrutoNum - descuentoNum);
  const bloqueadoPorQuincena =
    tipoPago === "QUINCENA" &&
    Boolean(estadoQuincena?.bloqueado_doble_pago) &&
    !permitirExcedente;

  const manejarEnvio = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!seleccionado) {
      setError("Selecciona un colaborador de la lista.");
      return;
    }
    if (!instrumentoId) {
      setError("Selecciona la caja o banco de salida.");
      return;
    }
    if (montoBrutoNum <= 0) {
      setError("Indica un monto en USD mayor a 0.");
      return;
    }
    if (bloqueadoPorQuincena) {
      setError(
        `La quincena ${quincena} ya figura pagada para ${seleccionado.nombre}. Marca "Permitir excedente" solo si deseas registrar un complemento.`
      );
      return;
    }
    if (
      tipoPago === "QUINCENA" &&
      descuentoNum > seleccionado.saldo_prestamos_adelantos_usd + 0.001
    ) {
      setError("El descuento excede la deuda pendiente del colaborador.");
      return;
    }
    if (tipoPago === "QUINCENA" && descuentoNum > montoBrutoNum + 0.001) {
      setError("El descuento no puede superar el monto de la quincena.");
      return;
    }

    setEnviando(true);
    setError(null);
    setExito(null);
    setUltimoPdfUrl(null);
    try {
      const resp = await solicitarApi<{
        mensaje?: string;
        comprobante_pdf_url?: string | null;
      }>("/api/admin/nominas/pago-rapido", {
        method: "POST",
        body: JSON.stringify({
          usuario_id: seleccionado.usuario_id,
          tipo_pago: tipoPago,
          monto_usd: montoBrutoNum,
          descuento_deuda_usd: tipoPago === "QUINCENA" ? descuentoNum : 0,
          instrumento_id: Number(instrumentoId),
          referencia_pago: referencia.trim(),
          fecha_pago: fechaPago || undefined,
          quincena: tipoPago === "QUINCENA" ? quincena : undefined,
          permitir_excedente: permitirExcedente,
          notas: notas.trim(),
        }),
      });
      setExito(
        resp.mensaje ||
          `Operación registrada (${tipoPago}) para ${seleccionado.nombre}.`
      );
      setUltimoPdfUrl(resp.comprobante_pdf_url || null);
      setReferencia("");
      setNotas("");
      setDescuentoDeudaUsd("0");
      setPermitirExcedente(false);
      await cargarPersonal();
      await cargarEstadoQuincena(seleccionado.usuario_id, quincena);
      await onPagoRegistrado();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar el pago rápido de nómina."
      );
    } finally {
      setEnviando(false);
    }
  };

  if (!esAdmin) return null;

  return (
    <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden shadow-xs">
      <div className="px-5 py-3.5 bg-[#EDF3FA] border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-black text-[#001D3D] flex items-center gap-2">
            <Banknote className="h-4 w-4 text-[#003566]" />
            Pago Rápido Quincenal, Adelanto de Sueldo y Préstamos al Personal
          </h3>
          <p className="text-[11px] text-slate-600">
            Control quincenal con bloqueo anti-doble pago, descuento FIFO de préstamos/adelantos, comprobante PDF y Ficha Integral.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setMostrarDeudas((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-bold text-amber-900 hover:bg-amber-100 cursor-pointer"
          >
            <HandCoins className="h-3.5 w-3.5" />
            Deudas Activas ({deudasResumen?.cantidad_empleados ?? 0}) ·{" "}
            {formatearUsd(deudasResumen?.total_deudas_usd ?? 0)}
          </button>
          <button
            type="button"
            onClick={() => {
              setDatosIngresoEditar(null);
              setModalIngresoAbierto(true);
            }}
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-emerald-700 cursor-pointer"
          >
            <UserPlus className="h-3.5 w-3.5" />
            Nuevo Ingreso Integral
          </button>
        </div>
      </div>

      {/* Panel colapsable de Deudas y Adelantos */}
      {mostrarDeudas && deudasResumen && (
        <div className="mx-5 mt-4 rounded-xl border border-amber-200 bg-amber-50/50 p-4 space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="font-bold text-amber-900">
              Resumen de Préstamos ({formatearUsd(deudasResumen.total_prestamos_usd)}) y Adelantos (
              {formatearUsd(deudasResumen.total_adelantos_usd)})
            </span>
            <span className="font-black text-amber-950">
              Total por recuperar: {formatearUsd(deudasResumen.total_deudas_usd)}
            </span>
          </div>
          {deudasResumen.empleados.length === 0 ? (
            <p className="text-xs text-slate-500">No hay préstamos ni adelantos pendientes por descontar.</p>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
              {deudasResumen.empleados.map((emp) => (
                <div
                  key={emp.usuario_id}
                  className="flex items-center justify-between rounded-lg border border-amber-200 bg-white px-3 py-2 text-xs"
                >
                  <div className="min-w-0">
                    <p className="font-bold text-[#001D3D] truncate">{emp.nombre}</p>
                    <p className="text-[10px] text-slate-500 truncate">
                      {emp.cargo} · {emp.sucursal}
                    </p>
                  </div>
                  <div className="text-right shrink-0 ml-2">
                    <p className="font-black text-amber-800">{formatearUsd(emp.saldo_total_usd)}</p>
                    <button
                      type="button"
                      onClick={() => setFichaUsuarioId(emp.usuario_id)}
                      className="text-[10px] font-bold text-[#003566] underline cursor-pointer"
                    >
                      Ver Ficha
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {error && (
        <div className="mx-5 mt-4 flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-semibold text-red-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="mx-5 mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs font-semibold text-emerald-700">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>{exito}</span>
          </div>
          {ultimoPdfUrl && (
            <button
              type="button"
              onClick={() => void descargarComprobantePdf(ultimoPdfUrl)}
              className="inline-flex items-center gap-1 rounded-lg bg-[#003566] px-3 py-1 text-[11px] font-bold text-white hover:bg-[#001D3D] cursor-pointer"
            >
              <FileText className="h-3.5 w-3.5" /> Descargar Comprobante PDF
            </button>
          )}
        </div>
      )}

      <div className="p-5 grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Columna izquierda: Buscador y lista de personal */}
        <div className="lg:col-span-5 space-y-3">
          <div className="relative">
            <Search className="h-4 w-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={busqueda}
              onChange={(e) => setBusqueda(e.target.value)}
              placeholder="Buscar colaborador por nombre o cédula..."
              className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 text-xs focus:outline-none focus:border-[#003566]"
            />
          </div>

          <div className="max-h-80 overflow-y-auto divide-y divide-slate-100 rounded-xl border border-slate-200">
            {cargandoPersonal ? (
              <div className="p-6 text-center text-xs text-slate-500 flex items-center justify-center gap-2">
                <Loader2 className="h-4 w-4 animate-spin text-[#003566]" />
                Cargando personal...
              </div>
            ) : personalFiltrado.length === 0 ? (
              <p className="p-6 text-center text-xs text-slate-500">
                No se encontraron colaboradores con ese filtro.
              </p>
            ) : (
              personalFiltrado.map((emp) => {
                const activo = emp.usuario_id === seleccionadoId;
                return (
                  <button
                    key={emp.usuario_id}
                    type="button"
                    onClick={() => seleccionarColaborador(emp)}
                    className={`w-full text-left px-3.5 py-2.5 transition cursor-pointer ${
                      activo
                        ? "bg-[#EDF3FA] border-l-4 border-l-[#003566]"
                        : "hover:bg-slate-50"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-bold text-[#001D3D] truncate">
                        {emp.nombre}
                      </span>
                      <span className="text-[11px] font-black text-[#003566] cifra-tabular shrink-0">
                        Qnc: {formatearUsd(emp.quincena_sugerida_usd)}
                      </span>
                    </div>
                    <div className="flex items-center justify-between gap-2 mt-0.5 text-[10px] text-slate-500">
                      <span className="truncate">
                        {emp.cedula || "Sin cédula"} · {emp.cargo} ({emp.sucursal})
                      </span>
                      {emp.saldo_prestamos_adelantos_usd > 0 && (
                        <span className="px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 font-bold shrink-0">
                          Deuda: {formatearUsd(emp.saldo_prestamos_adelantos_usd)}
                        </span>
                      )}
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </div>

        {/* Columna derecha: Formulario de pago rápido */}
        <form onSubmit={manejarEnvio} className="lg:col-span-7 space-y-4">
          {!seleccionado ? (
            <div className="h-full min-h-[220px] rounded-xl border border-dashed border-slate-300 bg-slate-50/60 flex flex-col items-center justify-center p-6 text-center">
              <UserCheck className="h-8 w-8 text-slate-400 mb-2" />
              <p className="text-xs font-bold text-slate-600">
                Selecciona un colaborador de la lista izquierda
              </p>
              <p className="text-[11px] text-slate-500 mt-1">
                Podrás emitir su pago quincenal con control anti-doble pago, adelanto, préstamo o consultar su Ficha Integral.
              </p>
            </div>
          ) : (
            <>
              {/* Cabecera del empleado seleccionado */}
              <div className="rounded-xl bg-[#EDF3FA]/60 border border-[#003566]/20 p-3.5 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="text-sm font-black text-[#001D3D]">
                    {seleccionado.nombre}
                  </p>
                  <p className="text-[11px] text-slate-600">
                    C.I.: {seleccionado.cedula || "No registrada"} · {seleccionado.cargo} · {seleccionado.sucursal}
                  </p>
                </div>
                <div className="flex items-center gap-3">
                  <div className="text-right text-[11px] cifra-tabular">
                    <p className="font-bold text-[#003566]">
                      Quincena sugerida: {formatearUsd(seleccionado.quincena_sugerida_usd)}
                    </p>
                    {seleccionado.saldo_prestamos_adelantos_usd > 0 && (
                      <p className="font-bold text-amber-700">
                        Deudas abiertas: {formatearUsd(seleccionado.saldo_prestamos_adelantos_usd)}
                      </p>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={() => setFichaUsuarioId(seleccionado.usuario_id)}
                    className="inline-flex items-center gap-1 rounded-lg bg-[#003566] px-2.5 py-1.5 text-[11px] font-bold text-white hover:bg-[#001D3D] cursor-pointer"
                  >
                    <FileText className="h-3.5 w-3.5" /> Ver Ficha
                  </button>
                </div>
              </div>

              {/* Selector de Tipo de Pago */}
              <div className="grid grid-cols-3 gap-2">
                {(
                  [
                    { id: "QUINCENA", label: "Pago Quincenal", icon: Wallet },
                    { id: "ADELANTO", label: "Adelanto Sueldo", icon: HandCoins },
                    { id: "PRESTAMO", label: "Préstamo Personal", icon: Banknote },
                  ] as const
                ).map((op) => {
                  const Icon = op.icon;
                  const activo = tipoPago === op.id;
                  return (
                    <button
                      key={op.id}
                      type="button"
                      onClick={() => cambiarTipoPago(op.id)}
                      className={`flex items-center justify-center gap-1.5 rounded-xl px-3 py-2 text-xs font-bold border transition cursor-pointer ${
                        activo
                          ? "bg-[#003566] text-white border-[#003566] shadow-xs"
                          : "bg-white text-slate-700 border-slate-200 hover:border-[#003566]/50"
                      }`}
                    >
                      <Icon className="h-3.5 w-3.5" />
                      {op.label}
                    </button>
                  );
                })}
              </div>

              {/* Control de Quincena y Bloqueo Anti-Doble Pago */}
              {tipoPago === "QUINCENA" && (
                <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <label className="text-[11px] font-bold uppercase text-slate-600">
                      Quincena a Pagar
                    </label>
                    <select
                      value={quincena}
                      onChange={(e) => setQuincena(e.target.value)}
                      className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-bold text-[#001D3D]"
                    >
                      {opcionesQuincena.map((op) => (
                        <option key={op.value} value={op.value}>
                          {op.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  {estadoQuincena && (
                    <div
                      className={`flex flex-wrap items-center justify-between gap-2 rounded-lg px-3 py-2 text-[11px] ${
                        estadoQuincena.bloqueado_doble_pago
                          ? "bg-amber-100 text-amber-900 border border-amber-300"
                          : "bg-emerald-50 text-emerald-800 border border-emerald-200"
                      }`}
                    >
                      <div className="flex items-center gap-1.5 font-bold">
                        {estadoQuincena.bloqueado_doble_pago ? (
                          <Lock className="h-3.5 w-3.5" />
                        ) : (
                          <CheckCircle2 className="h-3.5 w-3.5" />
                        )}
                        <span>
                          Pagado: {formatearUsd(estadoQuincena.pagado_quincena_usd)} /{" "}
                          {formatearUsd(estadoQuincena.quincena_base_usd)} · Disponible:{" "}
                          {formatearUsd(estadoQuincena.disponible_quincena_usd)}
                        </span>
                      </div>
                      {estadoQuincena.bloqueado_doble_pago && (
                        <label className="inline-flex items-center gap-1.5 font-semibold cursor-pointer">
                          <input
                            type="checkbox"
                            checked={permitirExcedente}
                            onChange={(e) => setPermitirExcedente(e.target.checked)}
                            className="h-3.5 w-3.5 rounded"
                          />
                          Permitir excedente
                        </label>
                      )}
                    </div>
                  )}
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-bold uppercase text-slate-600 mb-1">
                    {tipoPago === "QUINCENA"
                      ? "Monto Bruto Quincena (USD) *"
                      : tipoPago === "ADELANTO"
                      ? "Monto Adelanto (USD) *"
                      : "Monto Préstamo (USD) *"}
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    required
                    value={montoUsd}
                    onChange={(e) => setMontoUsd(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-bold"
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
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-bold bg-white"
                  >
                    {instrumentos.map((inst) => (
                      <option key={inst.id} value={String(inst.id)}>
                        {inst.nombre} ({inst.moneda})
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {/* Control de descuento total o parcial de préstamos/adelantos en QUINCENA */}
              {tipoPago === "QUINCENA" &&
                seleccionado.saldo_prestamos_adelantos_usd > 0 && (
                  <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3 space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-[11px] font-bold text-amber-900">
                        Descuento de Préstamo / Adelanto (Saldo:{" "}
                        {formatearUsd(seleccionado.saldo_prestamos_adelantos_usd)})
                      </span>
                      <div className="flex flex-wrap gap-1.5">
                        <button
                          type="button"
                          onClick={() => setDescuentoDeudaUsd("0")}
                          className="px-2 py-0.5 rounded bg-white border border-amber-300 text-[10px] font-bold text-amber-900 cursor-pointer"
                        >
                          $0
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            const mitad = Math.min(
                              seleccionado.saldo_prestamos_adelantos_usd / 2,
                              montoBrutoNum
                            );
                            setDescuentoDeudaUsd(mitad.toFixed(2));
                          }}
                          className="px-2 py-0.5 rounded bg-white border border-amber-300 text-[10px] font-bold text-amber-900 cursor-pointer"
                        >
                          50% Parcial
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            const total = Math.min(
                              seleccionado.saldo_prestamos_adelantos_usd,
                              montoBrutoNum
                            );
                            setDescuentoDeudaUsd(total.toFixed(2));
                          }}
                          className="px-2 py-0.5 rounded bg-amber-600 text-[10px] font-bold text-white cursor-pointer"
                        >
                          Descuento Total
                        </button>
                      </div>
                    </div>
                    <div className="grid grid-cols-2 gap-3 items-center">
                      <input
                        type="number"
                        step="0.01"
                        min="0"
                        max={Math.min(
                          seleccionado.saldo_prestamos_adelantos_usd,
                          montoBrutoNum || seleccionado.saldo_prestamos_adelantos_usd
                        )}
                        value={descuentoDeudaUsd}
                        onChange={(e) => setDescuentoDeudaUsd(e.target.value)}
                        className="w-full px-3 py-1.5 rounded-lg border border-amber-300 bg-white text-xs font-bold"
                      />
                      <div className="text-right text-xs cifra-tabular">
                        <span className="text-slate-600">Neto a desembolsar: </span>
                        <span className="font-black text-emerald-700">
                          {formatearUsd(netoDesembolsar)}
                        </span>
                      </div>
                    </div>
                  </div>
                )}

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block text-[11px] font-bold uppercase text-slate-600 mb-1">
                    Fecha
                  </label>
                  <input
                    type="date"
                    value={fechaPago}
                    onChange={(e) => setFechaPago(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold uppercase text-slate-600 mb-1">
                    Referencia
                  </label>
                  <input
                    type="text"
                    value={referencia}
                    onChange={(e) => setReferencia(e.target.value)}
                    placeholder="Opcional (auto)"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold uppercase text-slate-600 mb-1">
                    Nota / Concepto
                  </label>
                  <input
                    type="text"
                    value={notas}
                    onChange={(e) => setNotas(e.target.value)}
                    placeholder="Ej. 1ra quincena"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
                  />
                </div>
              </div>

              <div className="flex items-center justify-between pt-2 border-t border-slate-100">
                <div className="text-xs cifra-tabular">
                  <span className="text-slate-500">Desembolso caja: </span>
                  <span className="font-black text-[#001D3D]">
                    {formatearUsd(netoDesembolsar)}
                  </span>
                </div>
                <button
                  type="submit"
                  disabled={enviando || bloqueadoPorQuincena}
                  className="inline-flex items-center gap-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] disabled:opacity-50 px-4 py-2 text-xs font-bold text-white cursor-pointer"
                >
                  {enviando && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  {bloqueadoPorQuincena
                    ? "Quincena ya pagada (Bloqueado)"
                    : tipoPago === "QUINCENA"
                    ? "Registrar Pago Quincenal"
                    : tipoPago === "ADELANTO"
                    ? "Registrar Adelanto de Sueldo"
                    : "Registrar Préstamo Personal"}
                </button>
              </div>
            </>
          )}
        </form>
      </div>

      <ModalNuevoIngresoPersonal
        abierto={modalIngresoAbierto}
        alCerrar={() => {
          setModalIngresoAbierto(false);
          setDatosIngresoEditar(null);
        }}
        alGuardar={() => {
          void cargarPersonal();
          void onPagoRegistrado();
        }}
        datosIniciales={datosIngresoEditar}
      />

      <ModalFichaEmpleado
        usuarioId={fichaUsuarioId}
        alCerrar={() => setFichaUsuarioId(null)}
        alEditar={(datos) => {
          setFichaUsuarioId(null);
          setDatosIngresoEditar(datos);
          setModalIngresoAbierto(true);
        }}
      />
    </div>
  );
}
