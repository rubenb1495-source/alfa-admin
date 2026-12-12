"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Award,
  Banknote,
  FileText,
  HandCoins,
  Loader2,
  ShieldAlert,
  Trash2,
  UserPlus,
  Users,
} from "lucide-react";
import ModalFichaEmpleado from "@/components/ModalFichaEmpleado";
import ModalNuevoIngresoPersonal, {
  type DatosInicialesPersonal,
} from "@/components/ModalNuevoIngresoPersonal";
import ModulePanelLayout from "@/components/ModulePanelLayout";
import PanelNominaPagoRapido from "@/components/PanelNominaPagoRapido";
import { usarSesion } from "@/contexto/SesionContexto";
import { usarAutoRefresco } from "@/lib/autoSync";
import {
  ErrorApi,
  esInstrumentoLiquido,
  esRolAdministrativo,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";

interface PersonalLaboral {
  usuario_id: number;
  nombre: string;
  cedula: string;
  rol: string;
  cargo: string;
  sucursal: string;
  fecha_ingreso?: string | null;
  fecha_egreso?: string | null;
  salario_base_usd: number;
  sueldo_base_usd?: number;
  bonos_mensuales_usd: number;
  comision_pasillo_pct?: number;
  comision_leads_pct?: number;
  quincena_sugerida_usd: number;
  saldo_prestamos_adelantos_usd: number;
}

interface DeudasResp {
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
  }>;
}

interface InstrumentoSimple {
  id: number;
  nombre: string;
  moneda: string;
  activo?: boolean;
  es_liquido?: boolean;
  activo_tesoreria?: boolean;
}

export default function PaginaGestionLaboral() {
  const { usuario } = usarSesion();
  const esAdmin = Boolean(usuario && esRolAdministrativo(usuario.rol));
  const permitido = Boolean(usuario && (esAdmin || usuario.rol === "DIRECTOR"));

  const [tab, setTab] = useState("fichas");

  useEffect(() => {
    if (typeof window === "undefined") return;
    const t = new URLSearchParams(window.location.search).get("tab");
    if (t && ["fichas", "nomina", "deudas", "comisiones"].includes(t)) {
      setTab(t);
    }
  }, []);
  const [personal, setPersonal] = useState<PersonalLaboral[]>([]);
  const [deudas, setDeudas] = useState<DeudasResp | null>(null);
  const [instrumentos, setInstrumentos] = useState<InstrumentoSimple[]>([]);
  const [sucursales, setSucursales] = useState<Array<{ id: number; nombre: string }>>([]);
  const [sucursalFiltro, setSucursalFiltro] = useState("");
  const [busqueda, setBusqueda] = useState("");

  const [modalIngreso, setModalIngreso] = useState(false);
  const [datosEditar, setDatosEditar] = useState<DatosInicialesPersonal | null>(null);
  const [fichaUid, setFichaUid] = useState<number | null>(null);

  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    if (!permitido) return;
    setCargando(true);
    setError(null);
    try {
      const [rPer, rDeu, rInst, rSuc] = await Promise.all([
        solicitarApi<PersonalLaboral[]>("/api/admin/nominas/personal-rapido"),
        solicitarApi<DeudasResp>("/api/admin/nominas/deudas-empleados").catch(() => null),
        solicitarApi<InstrumentoSimple[]>("/api/finanzas/instrumentos").catch(() => []),
        solicitarApi<Array<{ id: number; nombre: string }>>("/api/sucursales").catch(() => []),
      ]);
      setPersonal(Array.isArray(rPer) ? rPer : []);
      setDeudas(rDeu);
      setInstrumentos(
        (Array.isArray(rInst) ? rInst : []).filter((i) => i.activo !== false && esInstrumentoLiquido(i))
      );
      setSucursales(Array.isArray(rSuc) ? rSuc : []);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudieron cargar los datos laborales.");
    } finally {
      setCargando(false);
    }
  }, [permitido]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar, { deshabilitado: !permitido });

  if (!permitido) {
    return (
      <div className="mx-auto mt-10 max-w-lg rounded-2xl border border-red-200 bg-white p-8 text-center">
        <ShieldAlert className="mx-auto mb-3 h-10 w-10 text-red-500" />
        <h2 className="text-lg font-bold text-slate-900">Acceso restringido (403)</h2>
        <p className="mt-1 text-sm text-slate-600">
          Gestión Laboral es exclusivo para Dirección y Administración.
        </p>
      </div>
    );
  }

  const personalFiltrado = personal.filter((p) => {
    if (sucursalFiltro) {
      const sObj = sucursales.find((s) => String(s.id) === sucursalFiltro);
      if (sObj && p.sucursal !== sObj.nombre) return false;
    }
    if (!busqueda.trim()) return true;
    const q = busqueda.toLowerCase();
    return (
      p.nombre.toLowerCase().includes(q) ||
      (p.cedula || "").toLowerCase().includes(q) ||
      (p.cargo || "").toLowerCase().includes(q)
    );
  });

  const nominaMensualTotal = personal.reduce(
    (acc, p) => acc + (p.salario_base_usd || 0) + (p.bonos_mensuales_usd || 0),
    0
  );

  const manejarEliminarColaborador = async (p: PersonalLaboral) => {
    const ok = window.confirm(
      `¿Eliminar a "${p.nombre}"?\n\n` +
        `• Si no tiene ventas, nómina ni auditoría previa, se borrará permanentemente.\n` +
        `• Si tiene historial registrado, quedará dado de baja definitiva (sin acceso y fuera de POS, metas y nómina).`
    );
    if (!ok) return;
    setError(null);
    try {
      const resp = await solicitarApi<{ mensaje?: string }>(
        `/api/usuarios/${p.usuario_id}`,
        { method: "DELETE" }
      );
      if (resp?.mensaje) {
        window.alert(resp.mensaje);
      }
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo eliminar al colaborador."
      );
    }
  };

  return (
    <ModulePanelLayout
      title="Gestión Laboral"
      subtitle="Fichas de empleados (sueldo + doble escala Pasillo/Leads), nómina quincenal con prorrateo, adelantos, deudas y comisiones."
      icon={<Users className="h-5 w-5" />}
      sucursales={sucursales}
      selectedSucursal={sucursalFiltro}
      onSucursalChange={setSucursalFiltro}
      primaryAction={
        esAdmin
          ? {
              label: "Nuevo Ingreso Integral",
              onClick: () => {
                setDatosEditar(null);
                setModalIngreso(true);
              },
              icon: <UserPlus className="h-4 w-4" />,
            }
          : undefined
      }
      kpis={[
        {
          label: "Personal Activo",
          value: String(personal.length),
          sublabel: "Colaboradores en nómina",
          tone: "brand",
        },
        {
          label: "Nómina Mensual Base",
          value: formatearUsd(nominaMensualTotal),
          sublabel: `Quincena est.: ${formatearUsd(nominaMensualTotal / 2)}`,
        },
        {
          label: "Deudas y Adelantos",
          value: formatearUsd(deudas?.total_deudas_usd || 0),
          sublabel: `${deudas?.cantidad_empleados || 0} colaboradores con saldo`,
          tone: (deudas?.total_deudas_usd || 0) > 0 ? "warning" : "success",
        },
        {
          label: "Doble Escala Activa",
          value: `${personal.filter((p) => ["ASESORA", "ENCARGADO_TIENDA", "LIDER", "LIDER_VENTAS"].includes(p.rol)).length}`,
          sublabel: "Asesores / Encargados / Líderes",
          tone: "success",
        },
      ]}
      tabs={[
        { id: "fichas", label: "Fichas de Empleados", icon: <Users className="h-3.5 w-3.5" />, badge: personal.length },
        { id: "nomina", label: "Nómina Quincenal y Prorrateos", icon: <Banknote className="h-3.5 w-3.5" /> },
        { id: "deudas", label: "Adelantos y Deudas", icon: <HandCoins className="h-3.5 w-3.5" />, badge: deudas?.cantidad_empleados || 0 },
        { id: "comisiones", label: "Liquidación de Comisiones", icon: <Award className="h-3.5 w-3.5" /> },
      ]}
      activeTab={tab}
      onTabChange={setTab}
    >
      {error && (
        <div className="mb-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-semibold text-red-700">
          {error}
        </div>
      )}

      {cargando ? (
        <div className="flex items-center justify-center gap-2 py-16 text-sm text-slate-500">
          <Loader2 className="h-5 w-5 animate-spin text-[#003566]" /> Cargando gestión laboral...
        </div>
      ) : (
        <>
          {tab === "fichas" && (
            <div className="space-y-3">
              <input
                type="text"
                value={busqueda}
                onChange={(e) => setBusqueda(e.target.value)}
                placeholder="Buscar colaborador por nombre, cédula o cargo..."
                className="w-full max-w-sm rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs"
              />
              <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
                <table className="w-full text-left text-xs tabular-nums">
                  <thead className="bg-slate-50 text-slate-500">
                    <tr>
                      <th className="px-4 py-2.5">Colaborador / Cédula</th>
                      <th className="px-4 py-2.5">Rol / Sede</th>
                      <th className="px-4 py-2.5">Ingreso / Egreso</th>
                      <th className="px-4 py-2.5">Esquema de Remuneración</th>
                      <th className="px-4 py-2.5 text-right">Deuda Activa</th>
                      <th className="px-4 py-2.5 text-right">Acciones</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {personalFiltrado.map((p) => {
                      const pasPct =
                        p.comision_pasillo_pct ||
                        (["ENCARGADO_TIENDA", "LIDER"].includes(p.rol) ? 5 : ["ASESORA", "LIDER_VENTAS"].includes(p.rol) ? 1 : 0);
                      const leadPct =
                        p.comision_leads_pct ||
                        (["ASESORA", "ENCARGADO_TIENDA", "LIDER", "LIDER_VENTAS"].includes(p.rol) ? 8 : 0);
                      return (
                        <tr key={p.usuario_id} className="hover:bg-slate-50">
                          <td className="px-4 py-2.5">
                            <div className="font-bold text-[#001D3D]">{p.nombre}</div>
                            <div className="text-[10px] text-slate-500">{p.cedula || "Sin cédula"} · {p.cargo}</div>
                          </td>
                          <td className="px-4 py-2.5">
                            <span className="rounded-full bg-[#EDF3FA] px-2 py-0.5 text-[10px] font-bold text-[#003566]">
                              {p.rol}
                            </span>
                            <div className="mt-0.5 text-[10px] text-slate-500">{p.sucursal}</div>
                          </td>
                          <td className="px-4 py-2.5 font-mono text-[11px]">
                            <div>{p.fecha_ingreso || "—"}</div>
                            {p.fecha_egreso && <div className="text-red-600">Egreso: {p.fecha_egreso}</div>}
                          </td>
                          <td className="px-4 py-2.5">
                            <span className="inline-flex flex-wrap items-center gap-1 rounded-lg bg-slate-50 border border-slate-200 px-2.5 py-1 text-[11px] font-bold text-[#001D3D]">
                              <span>${p.salario_base_usd.toFixed(0)}/mes</span>
                              <span className="text-slate-300">·</span>
                              <span className="text-[#003566]">Pasillo {pasPct}%</span>
                              <span className="text-slate-300">·</span>
                              <span className="text-emerald-700">Leads {leadPct}%</span>
                            </span>
                          </td>
                          <td className="px-4 py-2.5 text-right font-bold text-amber-700">
                            {p.saldo_prestamos_adelantos_usd > 0 ? formatearUsd(p.saldo_prestamos_adelantos_usd) : "—"}
                          </td>
                          <td className="px-4 py-2.5 text-right whitespace-nowrap space-x-1.5">
                            <button
                              type="button"
                              onClick={() => setFichaUid(p.usuario_id)}
                              className="inline-flex items-center gap-1 rounded-lg bg-[#EDF3FA] px-2.5 py-1 text-[11px] font-bold text-[#003566] hover:bg-[#003566] hover:text-white cursor-pointer"
                            >
                              <FileText className="h-3.5 w-3.5" /> Ver Ficha
                            </button>
                            {esAdmin && p.usuario_id !== usuario?.id && (
                              <button
                                type="button"
                                onClick={() => void manejarEliminarColaborador(p)}
                                title="Eliminar colaborador (borrado físico si no tiene historial, o baja definitiva si tiene movimientos)"
                                className="inline-flex items-center gap-1 rounded-lg bg-red-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-red-700 cursor-pointer"
                              >
                                <Trash2 className="h-3.5 w-3.5" /> Eliminar
                              </button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {tab === "nomina" && (
            <PanelNominaPagoRapido
              instrumentos={instrumentos}
              esAdmin={esAdmin}
              onPagoRegistrado={() => void cargar()}
            />
          )}

          {tab === "deudas" && (
            <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
              <table className="w-full text-left text-xs tabular-nums">
                <thead className="bg-slate-50 text-slate-500">
                  <tr>
                    <th className="px-4 py-2.5">Colaborador</th>
                    <th className="px-4 py-2.5">Cargo / Sede</th>
                    <th className="px-4 py-2.5 text-right">Saldo Pendiente</th>
                    <th className="px-4 py-2.5 text-right">Ficha</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {!deudas || deudas.empleados.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="px-4 py-8 text-center text-slate-400">
                        Sin préstamos ni adelantos pendientes por descontar.
                      </td>
                    </tr>
                  ) : (
                    deudas.empleados.map((e) => (
                      <tr key={e.usuario_id} className="hover:bg-slate-50">
                        <td className="px-4 py-2.5 font-bold text-[#001D3D]">{e.nombre}</td>
                        <td className="px-4 py-2.5 text-slate-600">{e.cargo} · {e.sucursal}</td>
                        <td className="px-4 py-2.5 text-right font-black text-amber-700">
                          {formatearUsd(e.saldo_total_usd)}
                        </td>
                        <td className="px-4 py-2.5 text-right">
                          <button
                            type="button"
                            onClick={() => setFichaUid(e.usuario_id)}
                            className="rounded-lg bg-[#EDF3FA] px-2.5 py-1 text-[11px] font-bold text-[#003566] cursor-pointer"
                          >
                            Ver Ficha
                          </button>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          )}

          {tab === "comisiones" && (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 flex flex-wrap items-center justify-between gap-4">
              <div>
                <h3 className="text-sm font-black text-[#001D3D]">
                  Liquidación de Comisiones (Pasillo vs. Leads desde la Ficha del Empleado)
                </h3>
                <p className="mt-1 text-xs text-slate-500">
                  El cálculo lee dinámicamente el % de Pasillo y el % de Leads configurado en la ficha de cada asesor, encargado o líder.
                </p>
              </div>
              <Link
                href="/dashboard/finanzas/comisiones"
                className="rounded-xl bg-[#003566] px-4 py-2.5 text-xs font-bold text-white hover:bg-[#001D3D]"
              >
                Abrir Módulo de Liquidación de Comisiones →
              </Link>
            </div>
          )}
        </>
      )}

      <ModalNuevoIngresoPersonal
        abierto={modalIngreso}
        alCerrar={() => {
          setModalIngreso(false);
          setDatosEditar(null);
        }}
        alGuardar={() => void cargar()}
        sucursales={sucursales}
        datosIniciales={datosEditar}
      />

      <ModalFichaEmpleado
        usuarioId={fichaUid}
        alCerrar={() => setFichaUid(null)}
        alEditar={(datos) => {
          setFichaUid(null);
          setDatosEditar(datos);
          setModalIngreso(true);
        }}
      />
    </ModulePanelLayout>
  );
}
