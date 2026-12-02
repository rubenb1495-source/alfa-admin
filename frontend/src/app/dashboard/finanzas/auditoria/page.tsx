"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
export default function RedirectAuditoria() {
  const router = useRouter();
  useEffect(() => { router.replace("/dashboard/administracion?tab=auditoria"); }, [router]);
  return null;
}
