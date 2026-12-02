"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
export default function RedirectFiscal() {
  const router = useRouter();
  useEffect(() => { router.replace("/dashboard/fiscal"); }, [router]);
  return null;
}
