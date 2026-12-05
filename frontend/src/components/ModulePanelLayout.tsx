"use client";

import React from "react";
import { FileSpreadsheet, FileText } from "lucide-react";
import { usarAutoRefresco } from "@/lib/autoSync";

export interface KpiCardItem {
  label: string;
  value: string;
  sublabel?: string;
  tone?: "default" | "brand" | "success" | "warning" | "danger";
}

export interface ModuleTabItem {
  id: string;
  label: string;
  icon?: React.ReactNode;
  badge?: string | number;
}

export interface SucursalOption {
  id: number | string;
  nombre: string;
}

interface Props {
  title: string;
  subtitle: string;
  icon?: React.ReactNode;
  kpis: KpiCardItem[];
  tabs: ModuleTabItem[];
  activeTab: string;
  onTabChange: (id: string) => void;
  sucursales?: SucursalOption[];
  selectedSucursal?: string;
  onSucursalChange?: (val: string) => void;
  desde?: string;
  hasta?: string;
  onDesdeChange?: (val: string) => void;
  onHastaChange?: (val: string) => void;
  primaryAction?: {
    label: string;
    onClick: () => void;
    icon?: React.ReactNode;
  };
  onExportPdf?: () => void;
  onExportExcel?: () => void;
  onRefresh?: () => void | Promise<unknown>;
  children: React.ReactNode;
}

const TONE_CLASSES: Record<NonNullable<KpiCardItem["tone"]>, { card: string; val: string }> = {
  default: { card: "border-slate-200 bg-white", val: "text-[#001D3D]" },
  brand: { card: "border-[#003566]/20 bg-[#EDF3FA]/70", val: "text-[#003566]" },
  success: { card: "border-emerald-200 bg-emerald-50/50", val: "text-emerald-700" },
  warning: { card: "border-amber-200 bg-amber-50/50", val: "text-amber-700" },
  danger: { card: "border-red-200 bg-red-50/50", val: "text-red-700" },
};

export default function ModulePanelLayout({
  title,
  subtitle,
  icon,
  kpis,
  tabs,
  activeTab,
  onTabChange,
  sucursales,
  selectedSucursal,
  onSucursalChange,
  desde,
  hasta,
  onDesdeChange,
  onHastaChange,
  primaryAction,
  onExportPdf,
  onExportExcel,
  onRefresh,
  children,
}: Props) {
  usarAutoRefresco(onRefresh, { deshabilitado: !onRefresh });

  return (
    <div className="space-y-5">
      {/* 1. Encabezado Unificado */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-start gap-3">
            {icon && (
              <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-[#003566] text-white shadow-xs">
                {icon}
              </div>
            )}
            <div>
              <h1 className="text-xl font-black tracking-tight text-[#001D3D] sm:text-2xl">
                {title}
              </h1>
              <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {onExportPdf && (
              <button
                type="button"
                onClick={onExportPdf}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-bold text-slate-700 hover:bg-slate-50 cursor-pointer"
              >
                <FileText className="h-4 w-4 text-[#003566]" />
                Exportar PDF
              </button>
            )}
            {onExportExcel && (
              <button
                type="button"
                onClick={onExportExcel}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-bold text-slate-700 hover:bg-slate-50 cursor-pointer"
              >
                <FileSpreadsheet className="h-4 w-4 text-emerald-700" />
                Exportar Excel
              </button>
            )}
            {primaryAction && (
              <button
                type="button"
                onClick={primaryAction.onClick}
                className="inline-flex items-center gap-1.5 rounded-xl bg-[#003566] px-4 py-2 text-xs font-bold text-white shadow-xs hover:bg-[#001D3D] cursor-pointer"
              >
                {primaryAction.icon}
                {primaryAction.label}
              </button>
            )}
          </div>
        </div>

        {/* Filtros globales de encabezado (Sucursal / Rango de fechas) */}
        {(onSucursalChange || onDesdeChange || onHastaChange) && (
          <div className="flex flex-wrap items-end gap-3 border-t border-slate-100 pt-3 text-xs">
            {onSucursalChange && sucursales && (
              <div>
                <label className="mb-1 block text-[11px] font-bold uppercase text-slate-500">
                  Sucursal / Almacén
                </label>
                <select
                  value={selectedSucursal || ""}
                  onChange={(e) => onSucursalChange(e.target.value)}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700"
                >
                  <option value="">Todas las sedes</option>
                  {sucursales.map((s) => (
                    <option key={s.id} value={String(s.id)}>
                      {s.nombre}
                    </option>
                  ))}
                </select>
              </div>
            )}
            {onDesdeChange && (
              <div>
                <label className="mb-1 block text-[11px] font-bold uppercase text-slate-500">
                  Desde
                </label>
                <input
                  type="date"
                  value={desde || ""}
                  onChange={(e) => onDesdeChange(e.target.value)}
                  className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
                />
              </div>
            )}
            {onHastaChange && (
              <div>
                <label className="mb-1 block text-[11px] font-bold uppercase text-slate-500">
                  Hasta
                </label>
                <input
                  type="date"
                  value={hasta || ""}
                  onChange={(e) => onHastaChange(e.target.value)}
                  className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
                />
              </div>
            )}
          </div>
        )}
      </div>

      {/* 2. Fila de 4 Tarjetas KPI */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {kpis.slice(0, 4).map((kpi, i) => {
          const style = TONE_CLASSES[kpi.tone || "default"];
          return (
            <div
              key={i}
              className={`flex flex-col justify-between rounded-2xl border p-4 shadow-xs ${style.card}`}
            >
              <p className="text-[11px] font-bold uppercase tracking-wide text-slate-500">
                {kpi.label}
              </p>
              <p className={`mt-2 text-2xl font-black tabular-nums ${style.val}`}>
                {kpi.value}
              </p>
              {kpi.sublabel && (
                <p className="mt-1 text-[11px] font-medium text-slate-500">
                  {kpi.sublabel}
                </p>
              )}
            </div>
          );
        })}
      </div>

      {/* 3. Pestañas Internas (Tabs) */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
        {tabs.map((tab) => {
          const active = tab.id === activeTab;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => onTabChange(tab.id)}
              className={`inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-bold transition cursor-pointer ${
                active
                  ? "bg-[#003566] text-white shadow-xs"
                  : "border border-slate-200 bg-white text-slate-700 hover:bg-[#EDF3FA]"
              }`}
            >
              {tab.icon}
              <span>{tab.label}</span>
              {tab.badge !== undefined && (
                <span
                  className={`ml-1 rounded-full px-1.5 py-0.5 text-[10px] font-black ${
                    active ? "bg-white/20 text-white" : "bg-slate-100 text-slate-600"
                  }`}
                >
                  {tab.badge}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* 4. Contenido del módulo */}
      <div>{children}</div>
    </div>
  );
}
