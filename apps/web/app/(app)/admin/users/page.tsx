"use client";

import { useState } from "react";
import type { AdminUser, Page } from "@neet/shared-types";
import { useSession } from "@/components/session";
import { Badge, Button, Dialog, Failed, Loading, PageHeader, Pager } from "@/components/ui";
import { toast } from "@/components/ui/toast";
import { api, messageOf, useApi } from "@/lib/api";
import { when } from "@/lib/utils";

const WAYS = { password: " with a password", email: " with email and password", google: " with Google" };

export default function UsersPage() {
  const { user: me } = useSession();
  const [page, setPage] = useState(1);
  const { data, error, mutate } = useApi<Page<AdminUser>>(`/admin/users?page=${page}`, { keepPreviousData: true });
  const [target, setTarget] = useState<AdminUser | null>(null);
  async function set(u: AdminUser, is_active: boolean) {
    try { await api(`/admin/users/${u.id}`, { method: "PATCH", json: { is_active } }); setTarget(null); await mutate(); } catch (e) { toast.fail(messageOf(e)); }
  }
  return (
    <>
      <PageHeader title="Users" note="Everyone who has created an account. You can see how many tests they finished, not their answers." />
      {error ? <Failed error={error} retry={() => void mutate()} /> : !data ? <Loading /> : (
        <ul className="divide-y overflow-hidden rounded-lg bg-surface shadow-lift">
          {data.items.map((u) => (
            <li key={u.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
              <div className="min-w-0 flex-1 basis-60"><p className="truncate font-medium">{u.full_name || u.email}</p><p className="truncate text-sm text-muted">{u.email}. {u.last_login_at ? `Last sign-in ${when(u.last_login_at)}${u.sign_in_method ? WAYS[u.sign_in_method] : ""}` : "Never signed in"}</p></div>
              <span className="text-sm text-muted tabular-nums">{u.tests_finished} test{u.tests_finished === 1 ? "" : "s"}</span>
              {u.verified && <Badge>Email confirmed{u.email_verified_at && ` ${when(u.email_verified_at)}`}</Badge>}
              {u.role === "admin" && <Badge tone="accent">Administrator</Badge>}
              {!u.is_active && <Badge tone="bad">Blocked</Badge>}
              {u.id !== me.id && (u.is_active ? <Button size="sm" onClick={() => setTarget(u)}>Block</Button> : <Button size="sm" onClick={() => void set(u, true)}>Unblock</Button>)}
            </li>
          ))}
        </ul>
      )}
      {data && <Pager {...data} onPage={setPage} />}
      <Dialog open={!!target} onClose={() => setTarget(null)} title={`Block ${target?.email}?`} description="They are signed out at once and can't sign in until you unblock them. Their results are kept.">
        <div className="flex justify-end gap-2"><Button onClick={() => setTarget(null)}>Cancel</Button><Button variant="danger" onClick={() => target && void set(target, false)}>Block account</Button></div>
      </Dialog>
    </>
  );
}
