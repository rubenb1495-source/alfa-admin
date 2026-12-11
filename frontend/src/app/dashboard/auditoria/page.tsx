"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Database,
  Loader2,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import ModulePanelLayout from "@/components/ModulePanelLayout";
import TarjetaRespaldoBD from "@/components/TarjetaRespaldoBD";
import { usarSesion } from "@/contexto/SesionContexto";
import { usarAutoRefresco } from "@/lib/autoSync";
import {
  ErrorApi,
  esRolAdministrativo,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";

interface AuditItem {
  id: number;
  fecha_hora: string | null;
  usuario_nombre: string;
  rol: string;
  modulo: string;
  accion: string;
  entidad_id: string;
}

interface AuditoriaOperativaResp {
  totales: {
    ventas_anuladas: number;
    ventas_sin_cargador: number;
    cuentas_bloqueadas: number;
    movimientos_activos: number;
  };
  ventas_anuladas: Array<{
    id: number;
    numero_venta: string;
    fecha: string;
    sucursal: string;
    asesor: string;
    monto_usd: number;
    motivo: string;
  }>;
  ventas_sin_cargador: Array<{
    id: number;
    numero_venta: string;
    fecha: string;
    sucursal: string;
    asesor: string;
    monto_usd: number;
    motivo: string;
  }>;
  cuentas_bloqueadas: Array<{
    id: number;
    nombre: string;
    correo: string;
    rol: string;
    intentos_fallidos: number;
  }>;
  movimientos_activos: Array<{
    id: number;
    codigo_activo: string;
    tipo_movimiento: string;
    origen: string;
    destino: string;
    usuario: string;
    motivo: string;
    fecha: string | null;
  }>;
}

export default function PaginaAuditoria() {
  const { usuario } = usarSesion();
  const permitido = Boolean(usuario && (esRolAdministrativo(usuario.rol) || usuario.rol === "DIRECTOR"));

  const [tab, setTab] = useState("sistema");
  const [logs, setLogs] = useState<AuditItem[]>([]);
  const [operativa, setOperativa] = useState<AuditoriaOperativaResp | null>(null);
  const [integridad, setIntegridad] = useState<{
    fecha_inicio: string;
    fecha_fin: string;
    verificado_en: string;
    estado_general: "INTEGRO" | "CON_OBSERVACIONES";
    checks: { nombre: string; estado: "OK" | "ALERTA"; detalle: string }[];
    resumen: Record<string, unknown>;
  } | null>(null);
  const [cargandoIntegridad, setCargandoIntegridad] = useState(false);

  const cargarIntegridad = useCallback(async () => {
    setCargandoIntegridad(true);
    try {
      const res = await solicitarApi<{
        fecha_inicio: string;
        fecha_fin: string;
        verificado_en: string;
        estado_general: "INTEGRO" | "CON_OBSERVACIONES";
        checks: { nombre: string; estado: "OK" | "ALERTA"; detalle: string }[];
        resumen: Record<string, unknown>;
      }>("/api/finanzas/auditoria/integridad-mensual");
      setIntegridad(res);
    } catch {
      // silencioso
    } finally {
      setCargandoIntegridad(false);
    }
  }, []);
  const [busqueda, setBusqueda] = useState("");
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    if (!permitido) return;
    setCargando(true);
    setError(null);
    try {
      const [rLogs, rOp] = await Promise.all([
        solicitarApi<AuditItem[]>("/api/admin/auditoria").catch(() => []),
        solicitarApi<AuditoriaOperativaResp>("/api/admin/auditoria-operativa").catch(() => null),
      ]);
      setLogs(Array.isArray(rLogs) ? rLogs : []);
      setOperativa(rOp);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo cargar la auditoría.");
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
          Auditoría y Seguridad es exclusivo para Dirección y Administración.
        </p>
      </div>
    );
  }

  const logsFiltrados = logs.filter(
    (l) =>
      !busqueda.trim() ||
      l.usuario_nombre.toLowerCase().includes(busqueda.toLowerCase()) ||
      l.modulo.toLowerCase().includes(busqueda.toLowerCase()) ||
      l.accion.toLowerCase().includes(busqueda.toLowerCase())
  );

  return (
    <ModulePanelLayout
      title="Auditoría y Seguridad"
      subtitle="Registro inmutable de accesos (clave, Passkey, Google, Magic Link), auditoría operativa y respaldos de base de datos."
      icon={<ShieldCheck className="h-5 w-5" />}
      primaryAction={{
        label: "Actualizar Bitácora",
        onClick: () => void cargar(),
        icon: <RefreshCw className="h-4 w-4" />,
      }}
      kpis={[
        {
          label: "Eventos Registrados",
          value: String(logs.length),
          sublabel: "Bitácora inmutable audit_logs",
          tone: "brand",
        },
        {
          label: "Cuentas Bloqueadas",
          value: String(operativa?.totales.cuentas_bloqueadas || 0),
          sublabel: "Intentos fallidos / seguridad",
          tone: (operativa?.totales.cuentas_bloqueadas || 0) > 0 ? "danger" : "success",
        },
        {
          label: "Ventas Anuladas",
          value: String(operativa?.totales.ventas_anuladas || 0),
          sublabel: "Anulaciones auditadas",
          tone: (operativa?.totales.ventas_anuladas || 0) > 0 ? "warning" : "default",
        },
        {
          label: "Alertas Sin Cargador",
          value: String(operativa?.totales.ventas_sin_cargador || 0),
          sublabel: `Movs. Activos Fijos: ${operativa?.totales.movimientos_activos || 0}`,
        },
      ]}
      tabs={[
        { id: "sistema", label: "Actividad del Sistema", icon: <Activity className="h-3.5 w-3.5" />, badge: logs.length },
        { id: "operativa", label: "Auditoría Operativa", icon: <AlertTriangle className="h-3.5 w-3.5" /> },
        { id: "integridad", label: "Integridad Mensual", icon: <ShieldCheck className="h-3.5 w-3.5" /> },
        { id: "respaldos", label: "Respaldos de Base de Datos", icon: <Database className="h-3.5 w-3.5" /> },
      ]}
      activeTab={tab}
      onTabChange={(nextTab) => {
        setTab(nextTab);
        if (nextTab === "integridad" && !integridad) {
          void cargarIntegridad();
        }
      }}
    >
      {error && (
        <div className="mb-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-semibold text-red-700">
          {error}
        </div>
      )}

      {cargando ? (
        <div className="flex items-center justify-center gap-2 py-16 text-sm text-slate-500">
          <Loader2 className="h-5 w-5 animate-spin text-[#003566]" /> Cargando bitácora...
        </div>
      ) : (
        <>
          {tab === "integridad" && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4">
                <div>
                  <h3 className="text-sm font-black text-[#001D3D]">
                    Verificación de Integridad Mensual en Vivo
                  </h3>
                  <p className="text-xs text-slate-500">
                    {integridad
                      ? `Período ${integridad.fecha_inicio} al ${integridad.fecha_fin} · Verificado: ${integridad.verificado_en}`
                      : "Audita consistencia de ventas, pagos, compras, inventario, traslados y CxC."}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  {integridad && (
                    <span
                      className={`px-3 py-1 rounded-full text-xs font-black ${
                        integridad.estado_general === "INTEGRO"
                          ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                          : "bg-amber-50 text-amber-800 border border-amber-200"
                      }`}
                    >
                      {integridad.estado_general === "INTEGRO" ? "ÍNTEGRO" : "CON OBSERVACIONES"}
                    </span>
                  )}
                  <button
                    type="button"
                    disabled={cargandoIntegridad}
                    onClick={() => void cargarIntegridad()}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-[#003566] hover:bg-[#001D3D] px-3.5 py-2 text-xs font-bold text-white cursor-pointer disabled:opacity-50"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${cargandoIntegridad ? "animate-spin" : ""}`} />
                    {cargandoIntegridad ? "Verificando..." : "Re-verificar"}
                  </button>
                </div>
              </div>

              {integridad && (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  {integridad.checks.map((chk, idx) => (
                    <div
                      key={idx}
                      className={`rounded-2xl border p-4 ${
                        chk.estado === "OK"
                          ? "border-emerald-200 bg-emerald-50/40"
                          : "border-amber-200 bg-amber-50/50"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <p className="text-xs font-black text-[#001D3D]">{chk.nombre}</p>
                        <span
                          className={`px-2 py-0.5 rounded-full text-[10px] font-black ${
                            chk.estado === "OK"
                              ? "bg-emerald-100 text-emerald-800"
                              : "bg-amber-100 text-amber-900"
                          }`}
                        >
                          {chk.estado}
                        </span>
                      </div>
                      <p className="mt-1 text-xs text-slate-600">{chk.detalle}</p>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {tab === "sistema" && (
            <div className="space-y-3">
              <input
                type="text"
                value={busqueda}
                onChange={(e) => setBusqueda(e.target.value)}
                placeholder="Filtrar por usuario, módulo o acción (ej. LOGIN_PASSKEY, NOMINA)..."
                className="w-full max-w-md rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs"
              />
              <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-500">
                    <tr>
                      <th className="px-4 py-2.5">Fecha / Hora</th>
                      <th className="px-4 py-2.5">Usuario (Rol)</th>
                      <th className="px-4 py-2.5">Módulo</th>
                      <th className="px-4 py-2.5">Acción</th>
                      <th className="px-4 py-2.5">Entidad</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {logsFiltrados.slice(0, 100).map((a) => (
                      <tr key={a.id} className="hover:bg-slate-50">
                        <td className="px-4 py-2.5 font-mono text-[11px]">
                          {a.fecha_hora ? new Date(a.fecha_hora).toLocaleString("es-VE") : "—"}
                        </td>
                        <td className="px-4 py-2.5 font-semibold">
                          {a.usuario_nombre} <span className="text-slate-400">({a.rol})</span>
                        </td>
                        <td className="px-4 py-2.5 font-bold text-[#003566]">{a.modulo}</td>
                        <td className="px-4 py-2.5">
                          <span className="rounded-full bg-[#EDF3FA] px-2 py-0.5 text-[10px] font-bold text-[#003566]">
                            {a.accion}
                          </span>
                        </td>
                        <td className="px-4 py-2.5 font-mono">#{a.entidad_id}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {tab === "operativa" && operativa && (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
                <div className="border-b border-slate-100 bg-slate-50 px-4 py-3 text-xs font-black uppercase text-red-700">
                  Ventas Anuladas ({operativa.ventas_anuladas.length})
                </div>
                <table className="w-full text-left text-xs tabular-nums">
                  <thead className="bg-slate-50 text-slate-500">
                    <tr>
                      <th className="px-3 py-2">Nota</th>
                      <th className="px-3 py-2">Asesor / Sede</th>
                      <th className="px-3 py-2 text-right">Monto</th>
                      <th className="px-3 py-2">Motivo</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {operativa.ventas_anuladas.length === 0 ? (
                      <tr><td colSpan={4} className="px-3 py-6 text-center text-slate-400">Sin ventas anuladas.</td></tr>
                    ) : (
                      operativa.ventas_anuladas.map((v) => (
                        <tr key={v.id}>
                          <td className="px-3 py-2 font-mono font-bold">{v.numero_venta}</td>
                          <td className="px-3 py-2">{v.asesor} · {v.sucursal}</td>
                          <td className="px-3 py-2 text-right font-bold">{formatearUsd(v.monto_usd)}</td>
                          <td className="px-3 py-2 text-slate-500">{v.motivo}</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>

              <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
                <div className="border-b border-slate-100 bg-slate-50 px-4 py-3 text-xs font-black uppercase text-amber-800">
                  Ventas Sin Cargador ({operativa.ventas_sin_cargador.length})
                </div>
                <table className="w-full text-left text-xs tabular-nums">
                  <thead className="bg-slate-50 text-slate-500">
                    <tr>
                      <th className="px-3 py-2">Nota</th>
                      <th className="px-3 py-2">Asesor</th>
                      <th className="px-3 py-2 text-right">Monto</th>
                      <th className="px-3 py-2">Motivo</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {operativa.ventas_sin_cargador.length === 0 ? (
                      <tr><td colSpan={4} className="px-3 py-6 text-center text-slate-400">Sin ventas marcadas sin cargador.</td></tr>
                    ) : (
                      operativa.ventas_sin_cargador.map((v) => (
                        <tr key={v.id}>
                          <td className="px-3 py-2 font-mono font-bold">{v.numero_venta}</td>
                          <td className="px-3 py-2">{v.asesor}</td>
                          <td className="px-3 py-2 text-right font-bold">{formatearUsd(v.monto_usd)}</td>
                          <td className="px-3 py-2 text-slate-500">{v.motivo}</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {tab === "respaldos" && (
            <div className="max-w-2xl">
              <TarjetaRespaldoBD />
            </div>
          )}
        </>
      )}
    </ModulePanelLayout>
  );
}
