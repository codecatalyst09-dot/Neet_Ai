"use client";

import { usePathname, useRouter } from "next/navigation";
import { createContext, use, useEffect, type ReactNode } from "react";
import type { User } from "@neet/shared-types";
import { ButtonLink, Empty, Failed } from "@/components/ui";
import { useApi } from "@/lib/api";

const Ctx = createContext<{ user: User; reload: () => void } | null>(null);

export function useSession() {
  const s = use(Ctx);
  if (!s) throw new Error("useSession needs a signed-in page");
  return s;
}

/** Shows its children only to a signed-in user. The API enforces the same rules on every request. */
export function RequireSession({ role, children }: { role?: "admin"; children: ReactNode }) {
  const { data: user, error, mutate } = useApi<User>("/auth/me");
  const router = useRouter();
  const path = usePathname();
  const signedOut = error?.status === 401;
  useEffect(() => {
    if (signedOut) router.replace(`/login?next=${encodeURIComponent(path + window.location.search)}`);
  }, [signedOut, router, path]);
  if (error && !signedOut) return <main className="mx-auto max-w-xl p-8"><Failed error={error} retry={() => void mutate()} /></main>;
  if (!user || signedOut) return <p role="status" className="p-8 text-muted">Loading…</p>;
  if (role && user.role !== role)
    return (
      <main className="mx-auto max-w-xl p-8">
        <Empty title="This area is for administrators" action={<ButtonLink href="/dashboard">Go to your dashboard</ButtonLink>}>
          You are signed in as {user.email}.
        </Empty>
      </main>
    );
  return <Ctx value={{ user, reload: () => void mutate() }}>{children}</Ctx>;
}
