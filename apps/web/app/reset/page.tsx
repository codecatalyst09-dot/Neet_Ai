import type { Metadata } from "next";
import { Suspense } from "react";
import { AuthFrame } from "@/components/auth/frame";
import { ResetForm } from "./form";

export const metadata: Metadata = { title: "Forgot your password?" };

export default function ResetPage() {
  return <AuthFrame><Suspense><ResetForm /></Suspense></AuthFrame>;
}
