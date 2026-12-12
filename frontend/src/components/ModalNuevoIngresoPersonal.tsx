"use client";

import React, { useEffect, useState } from "react";
import {
  AlertCircle,
  Briefcase,
  CheckCircle2,
  KeyRound,
  Loader2,
  UserPlus,
  X,
} from "lucide-react";
import { ErrorApi, fechaHoyCaracas, solicitarApi } from "@/servicios/api";

export interface SucursalBasica {
  id: number;
  nombre: string;
}

export interface DatosInicialesPersonal {
  usuario_id?: number;
  nombre?: string;
  cedula?: string;
  telefono?: string;
  correo?: string;
  usuario?: string;
  tiene_acceso?: boolean;
  rol?: string;
  modalidad?: string;
  sucursal_id?: number | null;
  cargo?: string;
  categoria_laboral?: string;
  fecha_ingreso?: string | null;
  fecha_egreso?: string | null;
  horas_jornada_diaria?: number;
  salario_base_usd?: number;
  bono_alimentacion_usd?: number;
  bonos_fijos_usd?: number;
  tipo_contrato?: string;
  cuenta_bancaria_pago?: string;
  esquema_comision?: string;
  porcentaje_comision?: number;
  comision_pasillo_pct?: number;
  comision_leads_pct?: number;
  comision_liderazgo_pct?: number;
  meta_mensual_usd?: number;
  notas_laborales?: string;
}

interface Props {
  abierto: boolean;
  alCerrar: () => void;
  alGuardar?: () => void;
  sucursales?: SucursalBasica[];
  datosIniciales?: DatosInicialesPersonal | null;
}

const ROLES_ALFA = [
  { value: "ASESORA", label: "Asesora de Ventas" },
  { value: "LIDER_VENTAS", label: "Líder de Ventas" },
  { value: "ENCARGADO_TIENDA", label: "Encargado de Tienda" },
  { value: "TECNICO", label: "Técnico de Taller" },
  { value: "LOGISTICA", label: "Logística / Almacén" },
  { value: "ADMINISTRACION", label: "Administración" },
  { value: "DIRECCION", label: "Dirección" },
  { value: "OTRO", label: "Otro / Personal Operativo" },
];

const CATEGORIAS_LABORALES = [
  "ASESOR",
  "TECNICO",
  "ENCARGADO",
  "LOGISTICA",
  "ADMINISTRACION",
  "DIRECCION",
  "OPERATIVO",
];

export default function ModalNuevoIngresoPersonal({
  abierto,
  alCerrar,
  alGuardar,
  sucursales: sucursalesProp,
  datosIniciales,
}: Props) {
  const [sucursales, setSucursales] = useState<SucursalBasica[]>(sucursalesProp || []);
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  const [nombre, setNombre] = useState("");
  const [cedula, setCedula] = useState("");
  const [telefono, setTelefono] = useState("");
  const [correo, setCorreo] = useState("");
  const [usuario, setUsuario] = useState("");
  const [claveTemporal, setClaveTemporal] = useState("");
  const [tieneAcceso, setTieneAcceso] = useState(true);
  const [rol, setRol] = useState("ASESORA");
  const [modalidad, setModalidad] = useState("PRESENCIAL");
  const [sucursalId, setSucursalId] = useState<string>("");
  const [cargo, setCargo] = useState("");
  const [categoriaLaboral, setCategoriaLaboral] = useState("ASESOR");
  const [fechaIngreso, setFechaIngreso] = useState(fechaHoyCaracas());
  const [fechaEgreso, setFechaEgreso] = useState("");
  const [horasJornada, setHorasJornada] = useState("8");
  const [salarioBase, setSalarioBase] = useState("0");
  const [bonoAlim, setBonoAlim] = useState("0");
  const [bonosFijos, setBonosFijos] = useState("0");
  const [tipoContrato, setTipoContrato] = useState("TIEMPO_INDETERMINADO");
  const [cuentaBancaria, setCuentaBancaria] = useState("");
  const [esquemaComision, setEsquemaComision] = useState("");
  const [porcentajeComision, setPorcentajeComision] = useState("");
  const [comisionPasilloPct, setComisionPasilloPct] = useState("1");
  const [comisionLeadsPct, setComisionLeadsPct] = useState("8");
  const [comisionLiderazgoPct, setComisionLiderazgoPct] = useState("0");
  const [metaMensual, setMetaMensual] = useState("0");
  const [notasLaborales, setNotasLaborales] = useState("");

  useEffect(() => {
    if (!abierto) return;
    setError(null);
    setExito(null);

    if (sucursalesProp && sucursalesProp.length > 0) {
      setSucursales(sucursalesProp);
    } else {
      solicitarApi<SucursalBasica[]>("/api/usuarios/sucursales")
        .then((res) => setSucursales(Array.isArray(res) ? res : []))
        .catch(() => {});
    }

    const d = datosIniciales;
    setNombre(d?.nombre || "");
    setCedula(d?.cedula || "");
    setTelefono(d?.telefono || "");
    setCorreo(d?.correo || "");
    setUsuario(d?.usuario || "");
    setClaveTemporal("");
    setTieneAcceso(d?.tiene_acceso ?? true);
    setRol(d?.rol || "ASESORA");
    setModalidad(d?.modalidad || "PRESENCIAL");
    setSucursalId(d?.sucursal_id ? String(d.sucursal_id) : "");
    setCargo(d?.cargo || "");
    setCategoriaLaboral(d?.categoria_laboral || "ASESOR");
    setFechaIngreso(d?.fecha_ingreso || fechaHoyCaracas());
    setFechaEgreso(d?.fecha_egreso || "");
    setHorasJornada(String(d?.horas_jornada_diaria ?? 8));
    setSalarioBase(String(d?.salario_base_usd ?? 0));
    setBonoAlim(String(d?.bono_alimentacion_usd ?? 0));
    setBonosFijos(String(d?.bonos_fijos_usd ?? 0));
    setTipoContrato(d?.tipo_contrato || "TIEMPO_INDETERMINADO");
    setCuentaBancaria(d?.cuenta_bancaria_pago || "");
    setEsquemaComision(d?.esquema_comision || "");
    setPorcentajeComision(
      d?.porcentaje_comision !== undefined && d?.porcentaje_comision !== null
        ? String(d.porcentaje_comision)
        : ""
    );
    const rolInit = (d?.rol || "ASESORA").toUpperCase();
    const defPasillo = ["ENCARGADO_TIENDA", "LIDER", "LIDER_VENTAS"].includes(rolInit) ? "5" : rolInit === "ASESORA" ? "1" : "0";
    const defLeads = ["ASESORA", "ENCARGADO_TIENDA", "LIDER", "LIDER_VENTAS"].includes(rolInit) ? "8" : "0";
    setComisionPasilloPct(
      d?.comision_pasillo_pct !== undefined && d?.comision_pasillo_pct !== null
        ? String(d.comision_pasillo_pct)
        : defPasillo
    );
    setComisionLeadsPct(
      d?.comision_leads_pct !== undefined && d?.comision_leads_pct !== null
        ? String(d.comision_leads_pct)
        : defLeads
    );
    const lidRaw = Number(d?.comision_liderazgo_pct ?? 0);
    setComisionLiderazgoPct(
      lidRaw > 0 ? String(lidRaw <= 1 ? Number((lidRaw * 100).toFixed(2)) : lidRaw) : "0"
    );
    setMetaMensual(String(d?.meta_mensual_usd ?? 0));
    setNotasLaborales(d?.notas_laborales || "");
  }, [abierto, datosIniciales, sucursalesProp]);

  if (!abierto) return null;

  const esEdicion = Boolean(datosIniciales?.usuario_id);
  const totalMensual =
    (Number(salarioBase) || 0) + (Number(bonoAlim) || 0) + (Number(bonosFijos) || 0);
  const quincenaEstimada = totalMensual / 2;

  async function manejarGuardar(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setExito(null);
    if (nombre.trim().length < 2) {
      setError("Ingresa el nombre completo del colaborador.");
      return;
    }
    if (!esEdicion && tieneAcceso && claveTemporal.trim().length < 6) {
      setError("Para personal con acceso al sistema indica una clave temporal de al menos 6 caracteres.");
      return;
    }

    setGuardando(true);
    try {
      const payload = {
        usuario_id: datosIniciales?.usuario_id || null,
        nombre: nombre.trim(),
        cedula: cedula.trim(),
        telefono: telefono.trim(),
        correo: correo.trim(),
        usuario: usuario.trim(),
        clave_temporal: claveTemporal.trim(),
        tiene_acceso: tieneAcceso,
        rol,
        modalidad,
        sucursal_id: sucursalId ? Number(sucursalId) : null,
        cargo: cargo.trim(),
        categoria_laboral: categoriaLaboral,
        fecha_ingreso: fechaIngreso || null,
        fecha_egreso: fechaEgreso || null,
        horas_jornada_diaria: Number(horasJornada) || 8,
        salario_base_usd: Number(salarioBase) || 0,
        sueldo_base_usd: Number(salarioBase) || 0,
        bono_alimentacion_usd: Number(bonoAlim) || 0,
        bonos_fijos_usd: Number(bonosFijos) || 0,
        tipo_contrato: tipoContrato,
        cuenta_bancaria_pago: cuentaBancaria.trim(),
        esquema_comision: esquemaComision.trim(),
        porcentaje_comision: porcentajeComision.trim() ? Number(porcentajeComision) : null,
        comision_pasillo_pct: Number(comisionPasilloPct) || 0,
        comision_leads_pct: Number(comisionLeadsPct) || 0,
        comision_liderazgo_pct: (Number(comisionLiderazgoPct) || 0) / 100,
        meta_mensual_usd: Number(metaMensual) || 0,
        notas_laborales: notasLaborales.trim(),
      };
      const res = await solicitarApi<{ mensaje: string }>("/api/admin/nominas/nuevo-ingreso", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      setExito(res.mensaje || "Colaborador guardado correctamente.");
      alGuardar?.();
      setTimeout(() => {
        alCerrar();
      }, 650);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo guardar el nuevo ingreso.");
    } finally {
      setGuardando(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm">
      <div className="flex max-h-[92vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-[#003566]/20 bg-white shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between bg-gradient-to-r from-[#001D3D] to-[#003566] px-6 py-4 text-white">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-white/15">
              <UserPlus className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-lg font-bold">
                {esEdicion ? "Actualizar Ficha Integral del Personal" : "Registro Unificado de Nuevo Ingreso"}
              </h2>
              <p className="text-xs text-blue-100">
                Crea o actualiza en un solo paso el perfil de sistema, ficha RRHH, salario y esquema de comisiones.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={alCerrar}
            className="rounded-lg p-1.5 text-white/80 hover:bg-white/15 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <form onSubmit={manejarGuardar} className="flex-1 space-y-5 overflow-y-auto p-6">
          {error && (
            <div className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}
          {exito && (
            <div className="flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-700">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{exito}</span>
            </div>
          )}

          {/* Bloque 1: Datos personales */}
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4">
            <h3 className="mb-3 text-xs font-bold uppercase tracking-wider text-[#003566]">
              1. Datos Personales y Ubicación
            </h3>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="sm:col-span-2">
                <label className="mb-1 block text-xs font-semibold text-slate-700">
                  Nombre y Apellido *
                </label>
                <input
                  type="text"
                  required
                  value={nombre}
                  onChange={(e) => setNombre(e.target.value)}
                  placeholder="Ej. María Fernanda Pérez"
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-[#003566] focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Cédula</label>
                <input
                  type="text"
                  value={cedula}
                  onChange={(e) => setCedula(e.target.value)}
                  placeholder="V-25.123.456"
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-[#003566] focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Teléfono</label>
                <input
                  type="text"
                  value={telefono}
                  onChange={(e) => setTelefono(e.target.value)}
                  placeholder="0414-1234567"
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-[#003566] focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Sede / Tienda</label>
                <select
                  value={sucursalId}
                  onChange={(e) => setSucursalId(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-[#003566] focus:outline-none"
                >
                  <option value="">General / Todas</option>
                  {sucursales.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.nombre}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Modalidad</label>
                <select
                  value={modalidad}
                  onChange={(e) => setModalidad(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-[#003566] focus:outline-none"
                >
                  <option value="PRESENCIAL">Presencial</option>
                  <option value="ONLINE">Online / Remoto</option>
                </select>
              </div>
            </div>
          </div>

          {/* Bloque 2: Acceso al sistema */}
          <div className="rounded-xl border border-slate-200 bg-[#EDF3FA]/60 p-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h3 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[#003566]">
                <KeyRound className="h-3.5 w-3.5" /> 2. Acceso al Sistema y Rol
              </h3>
              <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-semibold text-slate-700">
                <input
                  type="checkbox"
                  checked={tieneAcceso}
                  onChange={(e) => setTieneAcceso(e.target.checked)}
                  className="h-4 w-4 rounded border-slate-300 text-[#003566]"
                />
                Habilitar acceso al sistema
              </label>
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Rol RBAC</label>
                <select
                  value={rol}
                  onChange={(e) => setRol(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-[#003566] focus:outline-none"
                >
                  {ROLES_ALFA.map((r) => (
                    <option key={r.value} value={r.value}>
                      {r.label}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Correo electrónico</label>
                <input
                  type="email"
                  value={correo}
                  onChange={(e) => setCorreo(e.target.value)}
                  placeholder="colaborador@alfaimportaciones.com"
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-[#003566] focus:outline-none"
                />
              </div>
              {tieneAcceso && (
                <>
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-700">
                      Usuario de acceso (opcional)
                    </label>
                    <input
                      type="text"
                      value={usuario}
                      onChange={(e) => setUsuario(e.target.value)}
                      placeholder="Se genera del nombre si queda vacío"
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-[#003566] focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-700">
                      {esEdicion ? "Nueva clave temporal (dejar vacío para no cambiar)" : "Clave temporal *"}
                    </label>
                    <input
                      type="password"
                      value={claveTemporal}
                      onChange={(e) => setClaveTemporal(e.target.value)}
                      placeholder="Mínimo 6 caracteres"
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-[#003566] focus:outline-none"
                    />
                  </div>
                </>
              )}
            </div>
          </div>

          {/* Bloque 3: Nómina, Salario y Comisiones */}
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h3 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[#003566]">
                <Briefcase className="h-3.5 w-3.5" /> 3. Condiciones Laborales, Salario y Comisiones
              </h3>
              <span className="rounded-full bg-[#003566]/10 px-3 py-1 text-xs font-bold text-[#003566]">
                Total mensual: ${totalMensual.toFixed(2)} · Quincena: ${quincenaEstimada.toFixed(2)}
              </span>
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Cargo</label>
                <input
                  type="text"
                  value={cargo}
                  onChange={(e) => setCargo(e.target.value)}
                  placeholder="Ej. Asesora Senior"
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-[#003566] focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Categoría Laboral</label>
                <select
                  value={categoriaLaboral}
                  onChange={(e) => setCategoriaLaboral(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-[#003566] focus:outline-none"
                >
                  {CATEGORIAS_LABORALES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Fecha de Ingreso</label>
                <input
                  type="date"
                  value={fechaIngreso}
                  onChange={(e) => setFechaIngreso(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-[#003566] focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Fecha de Egreso (opcional)</label>
                <input
                  type="date"
                  value={fechaEgreso}
                  onChange={(e) => setFechaEgreso(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-[#003566] focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Horas Jornada Diaria</label>
                <input
                  type="number"
                  min="1"
                  max="24"
                  step="0.5"
                  value={horasJornada}
                  onChange={(e) => setHorasJornada(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-[#003566] focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Salario Base (USD/mes)</label>
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  value={salarioBase}
                  onChange={(e) => setSalarioBase(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-[#003566] focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Cestaticket / Alim. (USD)</label>
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  value={bonoAlim}
                  onChange={(e) => setBonoAlim(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-[#003566] focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Bonos Fijos (USD)</label>
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  value={bonosFijos}
                  onChange={(e) => setBonosFijos(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-[#003566] focus:outline-none"
                />
              </div>
              <div className="sm:col-span-3 rounded-xl border border-[#003566]/20 bg-[#EDF3FA]/60 p-3">
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-black uppercase text-[#003566]">
                    Esquema de Remuneración (Sueldo + Doble Escala Comisiones)
                  </span>
                  <span className="text-[11px] font-bold text-slate-600 tabular-nums">
                    Diario: ${(totalMensual / 30).toFixed(2)} · Quincena: ${quincenaEstimada.toFixed(2)}
                  </span>
                </div>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-700">
                      % Comisión Ventas por Pasillo {["ASESORA", "ENCARGADO_TIENDA", "LIDER", "LIDER_VENTAS"].includes(rol) ? "*" : "(opcional)"}
                    </label>
                    <input
                      type="number"
                      min="0"
                      max="100"
                      step="0.01"
                      value={comisionPasilloPct}
                      onChange={(e) => setComisionPasilloPct(e.target.value)}
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-bold text-[#003566] focus:border-[#003566] focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-700">
                      % Comisión Ventas por Leads {["ASESORA", "ENCARGADO_TIENDA", "LIDER", "LIDER_VENTAS"].includes(rol) ? "*" : "(opcional)"}
                    </label>
                    <input
                      type="number"
                      min="0"
                      max="100"
                      step="0.01"
                      value={comisionLeadsPct}
                      onChange={(e) => setComisionLeadsPct(e.target.value)}
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-bold text-emerald-700 focus:border-[#003566] focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-slate-700">Meta Mensual (USD)</label>
                    <input
                      type="number"
                      min="0"
                      step="0.01"
                      value={metaMensual}
                      onChange={(e) => setMetaMensual(e.target.value)}
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-[#003566] focus:outline-none"
                    />
                  </div>
                  <div className="sm:col-span-3">
                    <label className="mb-1 block text-xs font-bold text-[#003566]">
                      % Comisión Liderazgo (sobre ventas del equipo — ej. 2 para 2%)
                    </label>
                    <input
                      type="number"
                      min="0"
                      max="100"
                      step="0.01"
                      value={comisionLiderazgoPct}
                      onChange={(e) => setComisionLiderazgoPct(e.target.value)}
                      placeholder="0"
                      className="w-full max-w-xs rounded-lg border border-[#003566]/30 bg-white px-3 py-2 text-sm font-bold text-[#003566] focus:border-[#003566] focus:outline-none"
                    />
                  </div>
                </div>
              </div>
              <div className="sm:col-span-3">
                <label className="mb-1 block text-xs font-semibold text-slate-700">
                  Datos Bancarios / Pago Móvil / Zelle
                </label>
                <input
                  type="text"
                  value={cuentaBancaria}
                  onChange={(e) => setCuentaBancaria(e.target.value)}
                  placeholder="Banco, teléfono Pago Móvil o cuenta"
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-[#003566] focus:outline-none"
                />
              </div>
              <div className="sm:col-span-3">
                <label className="mb-1 block text-xs font-semibold text-slate-700">Notas Laborales / Expediente</label>
                <textarea
                  rows={2}
                  value={notasLaborales}
                  onChange={(e) => setNotasLaborales(e.target.value)}
                  placeholder="Horario, acuerdos especiales, observaciones de ingreso..."
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-[#003566] focus:outline-none"
                />
              </div>
            </div>
          </div>

          <div className="flex justify-end gap-2 border-t border-slate-200 pt-4">
            <button
              type="button"
              onClick={alCerrar}
              className="rounded-xl border border-slate-300 px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={guardando}
              className="inline-flex items-center gap-2 rounded-xl bg-[#003566] px-5 py-2 text-sm font-semibold text-white hover:bg-[#001D3D] disabled:opacity-60"
            >
              {guardando ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />}
              {esEdicion ? "Guardar Cambios" : "Registrar Nuevo Ingreso"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
