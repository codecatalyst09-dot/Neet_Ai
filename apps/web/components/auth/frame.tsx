import type { ReactNode } from "react";
import { Art } from "@/components/art";
import { Brand } from "@/components/brand";

/** The page around signing in, creating an account and choosing a new password. */
export function AuthFrame({ children }: { children: ReactNode }) {
  return (
    <main className="grid min-h-dvh p-3 lg:grid-cols-[1fr_1.1fr]">
      <div className="enter mx-auto flex w-full max-w-sm flex-col justify-center px-3 py-12">
        <Brand />
        {children}
      </div>
      <div aria-hidden className="relative overflow-hidden rounded-xl bg-sunken max-lg:hidden">
        <Art name="macro" sizes="55vw" priority className="absolute inset-0 size-full animate-[drift_24s_ease-in-out_infinite_alternate] object-cover" />
      </div>
    </main>
  );
}

export const AuthTitle = ({ title, children }: { title: string; children?: ReactNode }) => (
  <>
    <h1 className="mt-10 text-4xl font-semibold text-balance">{title}</h1>
    {children && <p className="mt-2 text-muted text-pretty">{children}</p>}
  </>
);
