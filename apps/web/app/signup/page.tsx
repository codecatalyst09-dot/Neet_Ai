import type { Metadata } from "next";
import { Suspense } from "react";
import { AuthFrame } from "@/components/auth/frame";
import { SignupForm } from "./form";

export const metadata: Metadata = { title: "Create an account" };

export default function SignupPage() {
  return (
    <AuthFrame>
      <Suspense><SignupForm /></Suspense>
    </AuthFrame>
  );
}
