import { render } from "@testing-library/react";
import { SWRConfig } from "swr";
import { vi } from "vitest";

export type Call = { method: string; path: string; body: Record<string, unknown> | undefined };
type Reply = unknown | ((call: Call) => unknown);
export class Status { constructor(readonly status: number, readonly detail: string) {} }

/** Answers fetch() from a table of "METHOD /path" → JSON, and records every call. */
export function serve(routes: Record<string, Reply>) {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit = {}) => {
    const call: Call = { method: init.method ?? "GET", path: url.replace(/^\/api/, ""), body: typeof init.body === "string" ? JSON.parse(init.body) : undefined };
    calls.push(call);
    const key = `${call.method} ${call.path}`;
    if (!(key in routes)) return new Response(JSON.stringify({ detail: `no route ${key}` }), { status: 404 });
    const r = routes[key];
    const v = typeof r === "function" ? await r(call) : r;
    return v instanceof Status ? new Response(JSON.stringify({ detail: v.detail }), { status: v.status }) : new Response(JSON.stringify(v), { status: 200 });
  });
  return calls;
}

export const show = (ui: React.ReactNode) => render(<SWRConfig value={{ provider: () => new Map(), dedupingInterval: 0 }}>{ui}</SWRConfig>);
