"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
export default function RedirectPrestamos() {
  const router = useRouter();
  useEffect(() => { router.replace("/dashboard/contabilidad?tab=prestamos"); }, [router]);
  return null;
}
