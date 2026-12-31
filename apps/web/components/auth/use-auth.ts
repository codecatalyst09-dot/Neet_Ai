"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useSWRConfig } from "swr";
import type { SignInOptions, User } from "@neet/shared-types";
import { api, useApi } from "@/lib/api";

/** Only paths inside this site, so a crafted link cannot send someone elsewhere after signing in. */
export const safeNext = (next: string | null) => (next && /^\/(?![/\\])/.test(next) ? next : null);

/** Where to go after signing in, and the same address carried to the other sign-in pages. */
export function useNext() {
  const next = safeNext(useSearchParams().get("next"));
  return { next, keep: (path: string) => (next ? `${path}?next=${encodeURIComponent(next)}` : path) };
}

export const useSignInOptions = () => useApi<SignInOptions>("/auth/options").data;

/** Whether accounts live in Neon Auth, asked again if the page has not heard yet. No answer counts as no: the server refuses a
 *  sign-up that should have gone to Neon, and a wrong password keeps its own message. */
export function useUsesNeon() {
  const known = useSignInOptions();
  return async () => known?.neon ?? (await api<SignInOptions>("/auth/options").catch(() => null))?.neon ?? false;
}

/** Opens the site for an account that has just signed in. */
export function useEnter() {
  const router = useRouter();
  const { next } = useNext();
  const { mutate } = useSWRConfig();
  return async (user: User) => {
    // A session that ran out leaves the last account's tests in memory, and the next person may be someone else
    await mutate((key) => key !== "/auth/options", undefined, { revalidate: false });
    await mutate("/auth/me", user, { revalidate: false });
    router.replace(next ?? (user.role === "admin" ? "/admin" : "/dashboard"));
  };
}
