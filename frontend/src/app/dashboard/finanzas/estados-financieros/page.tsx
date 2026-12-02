"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
export default function RedirectEstadosFinancieros() {
  const router = useRouter();
  useEffect(() => { router.replace("/dashboard/contabilidad?tab=pnl"); }, [router]);
  return null;
}
