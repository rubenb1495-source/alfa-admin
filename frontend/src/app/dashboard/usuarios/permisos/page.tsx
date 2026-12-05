"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  Check,
  Eye,
  Lock,
  Pencil,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  Shield,
  Users,
} from "lucide-react";
import { claveEditar } from "@/lib/permisos";
import { ErrorApi, solicitarApi } from "@/servicios/api";

import { usarAutoRefresco } from "@/lib/autoSync";
interface PermisoCatalogoItem {
  clave: string;
  nombre: string;
  ruta?: string;
  descripcion: string;
  soporta_edicion?: boolean;
}

interface GrupoPermisos {
  grupo: string;
  titulo: string;
  permisos: PermisoCatalogoItem[];
}

interface UsuarioPermisosItem {
  id: number;
  nombre: string;
  username: string | null;
  usuario?: string | null;
  correo: string | null;
  rol: string;
  sucursal: string;
  tiene_acceso_sistema: boolean;
  es_personalizado: boolean;
  es_cuenta_protegida: boolean;
  permisos_rol_defecto: string[];
  permisos_efectivos: string[];
}

function EstadoBadge({
  estado,
  variante = "neutro",
}: {
  estado: string;
  variante?: "neutro" | "ok" | "pendiente" | "alerta";
}) {
  const estilos: Record<NonNullable<typeof variante>, string> = {
    neutro: "bg-slate-100 text-slate-600 border-slate-200",
    ok: "bg-emerald-50 text-emerald-700 border-emerald-200",
    pendiente: "bg-[#EDF3FA] text-[#003566] border-[#003566]/25",
    alerta: "bg-red-50 text-red-700 border-red-200",
  };
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-bold border whitespace-nowrap ${estilos[variante]}`}
    >
      {estado}
    </span>
  );
}

export default function PaginaControlAccesos() {
  const [grupos, setGrupos] = useState<GrupoPermisos[]>([]);
  const [usuarios, setUsuarios] = useState<UsuarioPermisosItem[]>([]);
  const [seleccionadoId, setSeleccionadoId] = useState<number | null>(null);
  const [seleccionados, setSeleccionados] = useState<Set<string>>(new Set());
  const [busquedaPanel, setBusquedaPanel] = useState("");
  const [cargando, setCargando] = useState(true);
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const [cat, usrs] = await Promise.all([
        solicitarApi<{ grupos: GrupoPermisos[] }>("/api/usuarios/permisos/catalogo"),
        solicitarApi<UsuarioPermisosItem[]>("/api/usuarios/permisos"),
      ]);
      setGrupos(cat.grupos ?? []);
      setUsuarios(usrs);
      if (usrs.length > 0) {
        setSeleccionadoId((prev) => {
          const existe = usrs.find((u) => u.id === prev);
          const activo = existe ?? usrs[0];
          setSeleccionados(new Set(activo.permisos_efectivos));
          return activo.id;
        });
      }
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el control de accesos."
      );
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar);

  const usuarioActivo = usuarios.find((u) => u.id === seleccionadoId) ?? null;

  const seleccionarUsuario = (u: UsuarioPermisosItem) => {
    setSeleccionadoId(u.id);
    setSeleccionados(new Set(u.permisos_efectivos));
    setExito(null);
    setError(null);
  };

  const tieneVer = (clave: string) =>
    seleccionados.has(clave) || seleccionados.has(claveEditar(clave));

  const tieneEditar = (clave: string) => seleccionados.has(claveEditar(clave));

  const toggleVer = (item: PermisoCatalogoItem) => {
    if (usuarioActivo?.es_cuenta_protegida && item.clave === "usuarios_permisos") return;
    setSeleccionados((prev) => {
      const next = new Set(prev);
      const ce = claveEditar(item.clave);
      if (next.has(item.clave) || next.has(ce)) {
        next.delete(item.clave);
        next.delete(ce);
      } else {
        next.add(item.clave);
      }
      return next;
    });
  };

  const toggleEditar = (item: PermisoCatalogoItem) => {
    if (item.soporta_edicion === false) return;
    if (usuarioActivo?.es_cuenta_protegida && item.clave === "usuarios_permisos") return;
    setSeleccionados((prev) => {
      const next = new Set(prev);
      const ce = claveEditar(item.clave);
      if (next.has(ce)) {
        next.delete(ce);
      } else {
        next.add(item.clave);
        next.add(ce);
      }
      return next;
    });
  };

  const aplicarGrupo = (grupo: GrupoPermisos, modo: "editar" | "ver" | "ninguno") => {
    setSeleccionados((prev) => {
      const next = new Set(prev);
      for (const p of grupo.permisos) {
        const esProtegido =
          usuarioActivo?.es_cuenta_protegida && p.clave === "usuarios_permisos";
        const ce = claveEditar(p.clave);

        if (modo === "ninguno") {
          if (esProtegido) continue;
          next.delete(p.clave);
          next.delete(ce);
        } else if (modo === "ver") {
          next.add(p.clave);
          if (!esProtegido) {
            next.delete(ce);
          }
        } else {
          next.add(p.clave);
          if (p.soporta_edicion !== false) {
            next.add(ce);
          }
        }
      }
      return next;
    });
  };

  const guardarPermisos = async () => {
    if (!usuarioActivo) return;
    setGuardando(true);
    setError(null);
    setExito(null);
    try {
      const resp = await solicitarApi<{
        mensaje: string;
        permisos_efectivos: string[];
        es_personalizado: boolean;
      }>(`/api/usuarios/${usuarioActivo.id}/permisos`, {
        method: "PUT",
        body: JSON.stringify({
          permisos: Array.from(seleccionados),
          restaurar_defecto: false,
        }),
      });
      setExito(resp.mensaje);
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudieron guardar los permisos."
      );
    } finally {
      setGuardando(false);
    }
  };

  const restaurarDefecto = async () => {
    if (!usuarioActivo) return;
    setGuardando(true);
    setError(null);
    setExito(null);
    try {
      const resp = await solicitarApi<{
        mensaje: string;
        permisos_efectivos: string[];
      }>(`/api/usuarios/${usuarioActivo.id}/permisos`, {
        method: "PUT",
        body: JSON.stringify({ restaurar_defecto: true }),
      });
      setExito(resp.mensaje);
      setSeleccionados(new Set(resp.permisos_efectivos));
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudieron restaurar los permisos del rol."
      );
    } finally {
      setGuardando(false);
    }
  };

  const resumenConteos = useMemo(() => {
    let totalPaneles = 0;
    let conVer = 0;
    let conEditar = 0;
    for (const g of grupos) {
      for (const p of g.permisos) {
        totalPaneles += 1;
        if (seleccionados.has(p.clave) || seleccionados.has(claveEditar(p.clave))) {
          conVer += 1;
        }
        if (p.soporta_edicion !== false && seleccionados.has(claveEditar(p.clave))) {
          conEditar += 1;
        }
      }
    }
    return { totalPaneles, conVer, conEditar };
  }, [grupos, seleccionados]);

  const gruposFiltrados = useMemo(() => {
    const q = busquedaPanel.trim().toLowerCase();
    if (!q) return grupos;
    return grupos
      .map((g) => ({
        ...g,
        permisos: g.permisos.filter(
          (p) =>
            p.nombre.toLowerCase().includes(q) ||
            p.descripcion.toLowerCase().includes(q) ||
            (p.ruta ?? "").toLowerCase().includes(q) ||
            g.titulo.toLowerCase().includes(q)
        ),
      }))
      .filter((g) => g.permisos.length > 0);
  }, [grupos, busquedaPanel]);

  return (
    <div className="space-y-6">
      {/* Encabezado unificado */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <Shield className="w-5 h-5 text-[#003566]" />
            <h1 className="text-xl font-black text-[#000814]">
              Control de Accesos y Permisos (Ver / Editar)
            </h1>
          </div>
          <p className="text-xs text-slate-500">
            Matriz detallada de todos los paneles de Alfa Importaciones. Define para cada usuario si tiene acceso de{" "}
            <strong className="text-[#000814]">Ver (Solo Lectura)</strong> o{" "}
            <strong className="text-[#000814]">Ver y Editar</strong>. Exclusivo Dirección.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Link
            href="/dashboard/usuarios"
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 hover:bg-slate-50 text-xs font-semibold text-slate-700"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            Volver a Usuarios
          </Link>
          <button
            type="button"
            onClick={() => void cargar()}
            disabled={cargando}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${cargando ? "animate-spin" : ""}`} />
            Actualizar
          </button>
        </div>
      </div>

      {error && (
        <div className="bg-red-50 border border-red-200 text-red-700 rounded-xl px-4 py-3 text-xs font-semibold">
          {error}
        </div>
      )}
      {exito && (
        <div className="bg-emerald-50 border border-emerald-200 text-emerald-700 rounded-xl px-4 py-3 text-xs font-semibold flex items-center gap-2">
          <Check className="w-4 h-4 shrink-0" />
          {exito}
        </div>
      )}

      {/* Layout 2 columnas: Lista de usuarios activos + Matriz de permisos Ver/Editar */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Lista lateral de usuarios con acceso al sistema */}
        <div className="lg:col-span-4 bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden flex flex-col">
          <div className="px-4 py-3 border-b border-slate-100 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Users className="w-4 h-4 text-[#003566]" />
              <h2 className="text-sm font-bold text-[#000814]">
                Usuarios con Acceso ({usuarios.length})
              </h2>
            </div>
          </div>

          <div className="divide-y divide-slate-100 max-h-[75vh] overflow-y-auto">
            {cargando ? (
              <p className="p-5 text-xs text-slate-400 text-center">
                Cargando usuarios activos...
              </p>
            ) : usuarios.length === 0 ? (
              <p className="p-5 text-xs text-slate-400 text-center">
                No hay usuarios activos con acceso al sistema.
              </p>
            ) : (
              usuarios.map((u) => {
                const activo = u.id === seleccionadoId;
                const handle = u.username || u.usuario;
                return (
                  <button
                    key={u.id}
                    type="button"
                    onClick={() => seleccionarUsuario(u)}
                    className={`w-full text-left px-4 py-3.5 transition cursor-pointer ${
                      activo
                        ? "bg-[#EDF3FA] border-l-4 border-l-[#003566]"
                        : "hover:bg-slate-50 border-l-4 border-l-transparent"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="text-sm font-bold text-[#000814] truncate">
                          {u.nombre}
                        </p>
                        <p className="text-[11px] text-slate-500 truncate">
                          {u.rol} · {u.sucursal}
                        </p>
                        {(handle || u.correo) && (
                          <p className="text-[10px] text-slate-400 truncate mt-0.5">
                            {handle ? `@${handle}` : u.correo}
                          </p>
                        )}
                      </div>
                      <EstadoBadge
                        estado={u.es_personalizado ? "Personalizado" : "Permisos del Rol"}
                        variante={u.es_personalizado ? "pendiente" : "neutro"}
                      />
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </div>

        {/* Panel derecho: Matriz Ver / Editar de todos los paneles */}
        <div className="lg:col-span-8 space-y-4">
          {!usuarioActivo ? (
            <div className="bg-white rounded-2xl border border-slate-200 p-10 text-center text-xs text-slate-400">
              Selecciona un usuario de la lista para gestionar sus permisos por panel.
            </div>
          ) : (
            <>
              {/* Barra del usuario seleccionado + acciones + buscador */}
              <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm space-y-3">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="text-base font-black text-[#000814]">
                        {usuarioActivo.nombre}
                      </h2>
                      <EstadoBadge
                        estado={
                          usuarioActivo.es_personalizado
                            ? "Personalizado"
                            : "Permisos del Rol"
                        }
                        variante={usuarioActivo.es_personalizado ? "pendiente" : "ok"}
                      />
                      {usuarioActivo.es_cuenta_protegida && (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-slate-100 text-[10px] font-bold text-slate-600">
                          <Lock className="w-3 h-3" /> Cuenta Protegida
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-slate-500 mt-0.5">
                      Rol: <strong>{usuarioActivo.rol}</strong> · Sucursal:{" "}
                      <strong>{usuarioActivo.sucursal}</strong> ·{" "}
                      <span className="text-sky-700 font-semibold">
                        {resumenConteos.conVer}/{resumenConteos.totalPaneles} con acceso
                      </span>{" "}
                      ·{" "}
                      <span className="text-[#003566] font-semibold">
                        {resumenConteos.conEditar} con edición
                      </span>
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => void restaurarDefecto()}
                      disabled={guardando}
                      className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer disabled:opacity-50"
                    >
                      <RotateCcw className="w-3.5 h-3.5" />
                      Restaurar del rol
                    </button>
                    <button
                      type="button"
                      onClick={() => void guardarPermisos()}
                      disabled={guardando}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-xs font-bold shadow-sm cursor-pointer disabled:opacity-50"
                    >
                      <Save className="w-3.5 h-3.5" />
                      {guardando ? "Guardando..." : "Guardar Permisos"}
                    </button>
                  </div>
                </div>

                {/* Buscador de paneles */}
                <div className="relative">
                  <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={busquedaPanel}
                    onChange={(e) => setBusquedaPanel(e.target.value)}
                    placeholder="Buscar panel, módulo o ruta (ej. Cashea, Inventario, POS, Nómina...)"
                    className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-200 text-xs focus:outline-none focus:border-[#003566]"
                  />
                </div>
              </div>

              {/* Grupos con tabla detallada Ver / Editar */}
              <div className="space-y-4">
                {gruposFiltrados.map((grupo) => {
                  const esGrupoAcciones = grupo.permisos.every(
                    (p) => p.soporta_edicion === false
                  );
                  return (
                    <div
                      key={grupo.grupo}
                      className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden"
                    >
                      <div className="px-4 py-3 bg-[#F7F9FC] border-b border-slate-100 flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <h3 className="text-xs font-black uppercase tracking-wider text-[#000814]">
                            {grupo.titulo}{" "}
                            <span className="text-slate-400 font-semibold">
                              ({grupo.permisos.length})
                            </span>
                          </h3>
                        </div>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => aplicarGrupo(grupo, "editar")}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white border border-slate-200 hover:border-[#003566] text-[11px] font-semibold text-slate-700 cursor-pointer"
                          >
                            <Pencil className="w-3 h-3 text-[#003566]" />
                            {esGrupoAcciones ? "Activar todo" : "Todo Ver + Editar"}
                          </button>
                          {!esGrupoAcciones && (
                            <button
                              type="button"
                              onClick={() => aplicarGrupo(grupo, "ver")}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white border border-slate-200 hover:border-sky-500 text-[11px] font-semibold text-sky-700 cursor-pointer"
                            >
                              <Eye className="w-3 h-3" />
                              Solo Ver
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => aplicarGrupo(grupo, "ninguno")}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white border border-slate-200 hover:border-slate-400 text-[11px] font-semibold text-slate-500 cursor-pointer"
                          >
                            Quitar todo
                          </button>
                        </div>
                      </div>

                      <div className="overflow-x-auto">
                        <table className="w-full text-left border-collapse">
                          <thead>
                            <tr className="border-b border-slate-100 text-[10px] uppercase tracking-wider text-slate-400 bg-white">
                              <th className="py-2 px-4 font-bold">Panel / Módulo</th>
                              <th className="py-2 px-3 font-bold text-center w-32">
                                Estado
                              </th>
                              <th className="py-2 px-3 font-bold text-center w-24">
                                {esGrupoAcciones ? "Permitir" : "Ver"}
                              </th>
                              {!esGrupoAcciones && (
                                <th className="py-2 px-3 font-bold text-center w-24">
                                  Editar
                                </th>
                              )}
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {grupo.permisos.map((perm) => {
                              const puedeVer = tieneVer(perm.clave);
                              const puedeEdit = tieneEditar(perm.clave);
                              const soportaEdicion = perm.soporta_edicion !== false;
                              const bloqueado =
                                usuarioActivo.es_cuenta_protegida &&
                                perm.clave === "usuarios_permisos";

                              const etiquetaEstado = !puedeVer
                                ? "Sin acceso"
                                : !soportaEdicion
                                  ? "Permitido"
                                  : puedeEdit
                                    ? "Ver y Editar"
                                    : "Solo Ver";

                              const varianteEstado: "neutro" | "ok" | "pendiente" | "alerta" = !puedeVer
                                ? "neutro"
                                : !soportaEdicion || puedeEdit
                                  ? "ok"
                                  : "pendiente";

                              return (
                                <tr
                                  key={perm.clave}
                                  className={`transition ${
                                    puedeVer ? "bg-white" : "bg-slate-50/40"
                                  } hover:bg-[#F7F9FC]`}
                                >
                                  <td className="py-2.5 px-4">
                                    <div className="flex items-center gap-1.5 flex-wrap">
                                      <span className="text-xs font-bold text-[#000814]">
                                        {perm.nombre}
                                      </span>
                                      {bloqueado && (
                                        <Lock className="w-3 h-3 text-slate-400" />
                                      )}
                                      {perm.ruta && (
                                        <span className="text-[10px] font-mono text-slate-400 bg-slate-100 px-1.5 py-0.5 rounded">
                                          {perm.ruta}
                                        </span>
                                      )}
                                    </div>
                                    <p className="text-[11px] text-slate-500 leading-snug mt-0.5">
                                      {perm.descripcion}
                                    </p>
                                  </td>

                                  <td className="py-2.5 px-3 text-center">
                                    <EstadoBadge
                                      estado={etiquetaEstado}
                                      variante={varianteEstado}
                                    />
                                  </td>

                                  <td className="py-2.5 px-3 text-center">
                                    <button
                                      type="button"
                                      disabled={bloqueado}
                                      onClick={() => toggleVer(perm)}
                                      aria-label={`Ver ${perm.nombre}`}
                                      className={`inline-flex items-center justify-center w-8 h-8 rounded-lg border transition ${
                                        puedeVer
                                          ? "bg-sky-600 border-sky-600 text-white shadow-xs"
                                          : "bg-white border-slate-200 text-slate-300 hover:border-sky-400 hover:text-sky-500"
                                      } ${
                                        bloqueado
                                          ? "opacity-60 cursor-not-allowed"
                                          : "cursor-pointer"
                                      }`}
                                    >
                                      <Eye className="w-4 h-4" />
                                    </button>
                                  </td>

                                  {!esGrupoAcciones && (
                                    <td className="py-2.5 px-3 text-center">
                                      {soportaEdicion ? (
                                        <button
                                          type="button"
                                          disabled={bloqueado}
                                          onClick={() => toggleEditar(perm)}
                                          aria-label={`Editar ${perm.nombre}`}
                                          className={`inline-flex items-center justify-center w-8 h-8 rounded-lg border transition ${
                                            puedeEdit
                                              ? "bg-[#003566] border-[#003566] text-white shadow-xs"
                                              : "bg-white border-slate-200 text-slate-300 hover:border-[#003566] hover:text-[#003566]"
                                          } ${
                                            bloqueado
                                              ? "opacity-60 cursor-not-allowed"
                                              : "cursor-pointer"
                                          }`}
                                        >
                                          <Pencil className="w-4 h-4" />
                                        </button>
                                      ) : (
                                        <span className="text-[10px] text-slate-300">
                                          —
                                        </span>
                                      )}
                                    </td>
                                  )}
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  );
                })}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
