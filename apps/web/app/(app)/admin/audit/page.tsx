"use client";

import { useState } from "react";
import type { AuditEntry, Page } from "@neet/shared-types";
import { Empty, Failed, Loading, PageHeader, Pager } from "@/components/ui";
import { useApi } from "@/lib/api";
import { when } from "@/lib/utils";

export default function AuditPage() {
  const [page, setPage] = useState(1);
  const { data, error, mutate } = useApi<Page<AuditEntry>>(`/admin/audit-log?page=${page}`, { keepPreviousData: true });
  return (
    <>
      <PageHeader title="Audit log" note="Every change made by an administrator." />
      {error ? <Failed error={error} retry={() => void mutate()} /> : !data ? <Loading rows={6} /> : !data.items.length ? <Empty title="No changes recorded yet" /> : (
        <ul className="divide-y overflow-hidden rounded-lg bg-surface shadow-lift">
          {data.items.map((x) => (
            <li key={x.id} className="px-4 py-3">
              <p><span className="font-medium first-letter:uppercase">{x.action}</span> {x.entity.replaceAll("_", " ")} <span className="text-muted">{x.entity_id}</span></p>
              <p className="text-sm text-muted">{x.actor ?? "Removed account"}, {when(x.created_at)}</p>
              {Object.keys(x.changes).length > 0 && <details className="mt-1 text-sm"><summary className="text-muted">Details</summary><pre className="mt-1 max-h-72 overflow-auto rounded bg-sunken p-3 whitespace-pre-wrap">{JSON.stringify(x.changes, null, 2)}</pre></details>}
            </li>
          ))}
        </ul>
      )}
      {data && <Pager {...data} onPage={setPage} />}
    </>
  );
}
