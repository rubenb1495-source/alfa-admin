"use client";

import React from "react";
import { Wallet } from "lucide-react";
import PanelVueltosBs from "@/components/PanelVueltosBs";
import { usarSesion } from "@/contexto/SesionContexto";
import { esRolAdministrativo } from "@/servicios/api";

export default function PaginaVueltosPagoMovil() {
  const { usuario } = usarSesion();
  const esAdmin = usuario ? esRolAdministrativo(usuario.rol) : false;

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-black text-[#000814] flex items-center gap-2">
          <Wallet className="h-6 w-6 text-[#003566]" />
          Vueltos Pago Móvil (Bs)
        </h1>
        <p className="text-sm text-slate-500">
          Gestión de vueltos pendientes y pagados en Bolívares con selector de tasa USDT, BCV o monto exacto en Bs.
        </p>
      </div>
      <PanelVueltosBs esAdmin={esAdmin} />
    </div>
  );
}
