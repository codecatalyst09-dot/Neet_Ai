import type { Metadata } from "next";
import { Suspense } from "react";
import { Art } from "@/components/art";
import { Brand } from "@/components/brand";
import { LoginForm } from "./form";

export const metadata: Metadata = { title: "Sign in" };

export default function LoginPage() {
  return (
    <main className="grid min-h-dvh p-3 lg:grid-cols-[1fr_1.1fr]">
      <div className="enter mx-auto flex w-full max-w-sm flex-col justify-center px-3 py-12">
        <Brand />
        <h1 className="mt-10 text-4xl font-semibold">Sign in</h1>
        <p className="mt-2 text-muted">Use the account your administrator gave you.</p>
        <Suspense><LoginForm /></Suspense>
        {process.env.NODE_ENV === "development" && (
          <p className="mt-8 border-t pt-4 text-sm text-muted">
            Development accounts: student@neet.ai / student123 and admin@neet.ai / admin123
          </p>
        )}
      </div>
      <div aria-hidden className="relative overflow-hidden rounded-xl bg-sunken max-lg:hidden">
        <Art name="macro" sizes="55vw" priority className="absolute inset-0 size-full animate-[drift_24s_ease-in-out_infinite_alternate] object-cover" />
      </div>
    </main>
  );
}
