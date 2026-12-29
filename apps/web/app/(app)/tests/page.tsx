"use client";

import { Trash2 } from "lucide-react";
import { useState } from "react";
import type { MockTest, Page } from "@neet/shared-types";
import { TestRow } from "@/components/test-row";
import { Button, ButtonLink, Dialog, Empty, Failed, Loading, PageHeader, Pager } from "@/components/ui";
import { toast } from "@/components/ui/toast";
import { api, messageOf, useApi } from "@/lib/api";

export default function TestsPage() {
  const [page, setPage] = useState(1);
  const { data, error, mutate } = useApi<Page<MockTest>>(`/mock-tests?page=${page}`, { keepPreviousData: true, refreshInterval: (d) => (d?.items.some((t) => t.status === "generating") ? 3000 : 0) });
  const [gone, setGone] = useState<MockTest | null>(null);
  const [busy, setBusy] = useState(false);

  async function remove() {
    if (!gone) return;
    setBusy(true);
    try {
      await api(`/mock-tests/${gone.id}`, { method: "DELETE" });
      setGone(null);
      await mutate();
    } catch (e) { toast.fail(messageOf(e)); }
    setBusy(false);
  }

  return (
    <>
      <PageHeader title="Tests" action={<ButtonLink href="/tests/new" variant="primary">New test</ButtonLink>} />
      {error ? <Failed error={error} retry={() => void mutate()} /> : !data ? <Loading /> : !data.items.length ? (
        <Empty title="No tests yet" action={<ButtonLink href="/tests/new" variant="primary">Create your first test</ButtonLink>}>Build a full mock, or practise one chapter at a time.</Empty>
      ) : (
        <>
          <ul className="divide-y overflow-hidden rounded-lg bg-surface shadow-lift">
            {data.items.map((t) => <TestRow key={t.id} t={t} action={<Button variant="ghost" size="icon" aria-label={`Delete ${t.title}`} onClick={() => setGone(t)}><Trash2 /></Button>} />)}
          </ul>
          <Pager {...data} onPage={setPage} />
        </>
      )}
      <Dialog open={!!gone} onClose={() => setGone(null)} title="Delete this test?" description={`“${gone?.title}” leaves your list. Results you already have still count in your progress.`}>
        <div className="flex justify-end gap-2"><Button onClick={() => setGone(null)}>Keep it</Button><Button variant="danger" loading={busy} onClick={() => void remove()}>Delete test</Button></div>
      </Dialog>
    </>
  );
}
