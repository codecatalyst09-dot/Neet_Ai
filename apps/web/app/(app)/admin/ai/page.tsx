"use client";

import { useState } from "react";
import type { AdminFeatures, AiLog, ModelSettings, Page } from "@neet/shared-types";
import { Badge, Button, Empty, Failed, Field, Input, Loading, PageHeader, Pager, Panel, PanelTitle, Select, type Tone } from "@/components/ui";
import { toast } from "@/components/ui/toast";
import { api, messageOf, query, useApi } from "@/lib/api";
import { num, when } from "@/lib/utils";

const RUN: Record<AiLog["status"], [string, Tone]> = { running: ["Running", "accent"], succeeded: ["Done", "good"], disagreed: ["Disagreed with the key", "warn"], failed: ["Failed", "bad"] };
const KIND: Record<string, string> = { mock_test: "Test", questions: "New questions", evaluation: "Evaluation", chat: "Follow-up question", explain: "Explanation" };

export default function AiPage() {
  const { data, error, mutate } = useApi<ModelSettings>("/admin/settings/model", { refreshInterval: (d) => (d?.check.status === "running" ? 2000 : 0) });
  return (
    <>
      <PageHeader title="AI model" note="It only explains solutions. Questions always come from past papers and the question bank. Any service with an OpenAI-compatible API works." />
      {error ? <Failed error={error} retry={() => void mutate()} /> : !data ? <Loading rows={2} /> : <ModelForm key={`${data.base_url}${data.model}`} s={data} onSaved={() => void mutate()} />}
      {data?.available && <AccuracyCheck s={data} onStart={() => void mutate()} />}
      <Logs />
    </>
  );
}

function ModelForm({ s, onSaved }: { s: ModelSettings; onSaved: () => void }) {
  const [v, setV] = useState({ base_url: s.base_url, model: s.model });
  const [busy, setBusy] = useState<"save" | "test">();
  const [test, setTest] = useState<{ ok: boolean; model: string; reply: string }>();
  const changed = v.base_url !== s.base_url || v.model !== s.model;
  async function save() {
    setBusy("save");
    try { await api("/admin/settings/model", { method: "PUT", json: v }); toast.ok("Model settings saved"); onSaved(); } catch (e) { toast.fail(messageOf(e)); }
    setBusy(undefined);
  }
  async function check() {
    setBusy("test");
    setTest(undefined);
    try { setTest(await api("/admin/settings/model/test", { method: "POST" })); } catch (e) { toast.fail(messageOf(e)); }
    setBusy(undefined);
  }
  return (
    <Panel className="mb-8">
      <PanelTitle action={<Badge tone={s.available ? "good" : "warn"}>{s.available ? "Configured" : "Not configured"}</Badge>}>Language model</PanelTitle>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Service address"><Input type="url" value={v.base_url} onChange={(e) => setV({ ...v, base_url: e.target.value })} /></Field>
        <Field label="Model"><Input value={v.model} onChange={(e) => setV({ ...v, model: e.target.value })} /></Field>
      </div>
      <p className="mt-4 text-sm text-muted">{s.api_key_set ? "An API key is set on the server." : "No API key is set."} Keys are read only from LLM_API_KEY in the server environment and are never shown here.</p>
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <Button variant="primary" disabled={!changed} loading={busy === "save"} onClick={() => void save()}>Save</Button>
        <Button disabled={changed || !s.available} loading={busy === "test"} onClick={() => void check()}>Send a test request</Button>
        {test && <p role="status" className={test.ok ? "text-good" : "text-bad"}>{test.ok ? `${test.model} replied: “${test.reply}”` : test.reply}</p>}
      </div>
      <dl className="mt-6 grid gap-1 border-t pt-4 text-sm sm:grid-cols-2"><div><dt className="text-muted">Search embeddings</dt><dd>{s.embedding_model}</dd></div><div><dt className="text-muted">Result ranking</dt><dd>{s.reranker_model || "Off"}</dd></div></dl>
    </Panel>
  );
}

function AccuracyCheck({ s, onStart }: { s: ModelSettings; onStart: () => void }) {
  const c = s.check;
  const { data: can } = useApi<AdminFeatures>("/admin/features");
  const [busy, setBusy] = useState(false);
  async function start() {
    setBusy(true);
    try { await api("/admin/settings/model/check", { method: "POST" }); onStart(); } catch (e) { toast.fail(messageOf(e)); }
    setBusy(false);
  }
  return (
    <Panel className="mb-8">
      <PanelTitle note={`The model answers past questions with known answers. It needs ${Math.round(c.required * 100)}% before its explanations are saved and shown to every student.`}
        action={<Badge tone={c.passed ? "good" : c.status === "running" ? "accent" : "warn"}>{c.passed ? "Passed" : c.status === "running" ? "Running" : c.status === "done" ? "Not accurate enough" : c.status === "failed" ? "Stopped" : "Not checked"}</Badge>}>Accuracy check</PanelTitle>
      {c.status === "done" && <p><b className="text-2xl">{c.correct} of {c.total}</b> <span className="text-muted">right{c.at && `, ${when(c.at)}`}</span></p>}
      {c.status === "failed" && <p className="text-bad">{c.error}</p>}
      {!c.passed && c.status !== "running" && <p className="mt-1 text-muted">Until it passes, explanations carry a warning and are not saved.</p>}
      {can?.long_jobs === false && <p className="mt-1 text-muted">The check takes too long for this server. Run it on the computer that holds the papers.</p>}
      {can?.long_jobs && <Button className="mt-4" loading={busy || c.status === "running"} onClick={() => void start()}>{c.status === "never" ? "Check accuracy" : "Check again"}</Button>}
    </Panel>
  );
}

function Logs() {
  const [kind, setKind] = useState("");
  const [page, setPage] = useState(1);
  const { data, error, mutate } = useApi<Page<AiLog>>(`/admin/ai-logs${query({ kind, page })}`, { keepPreviousData: true, refreshInterval: (d) => (d?.items.some((x) => x.status === "running") ? 4000 : 0) });
  return (
    <section>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3"><h2 className="text-lg font-semibold">Runs</h2><Select className="w-48" aria-label="Kind" value={kind} onChange={(e) => { setKind(e.target.value); setPage(1); }}><option value="">All kinds</option>{Object.entries(KIND).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select></div>
      {error ? <Failed error={error} retry={() => void mutate()} /> : !data ? <Loading /> : !data.items.length ? <Empty title="No runs yet" /> : (
        <ul className="divide-y overflow-hidden rounded-lg bg-surface shadow-lift">
          {data.items.map((x) => (
            <li key={x.id}>
              <details>
                <summary className="flex list-none flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 hover:bg-sunken">
                  <span className="min-w-0 flex-1 basis-60"><span className="font-medium">{KIND[x.kind] ?? x.kind}</span><span className="block text-sm text-muted">{when(x.created_at)}{x.model && `, ${x.model}`}</span></span>
                  <span className="text-sm text-muted tabular-nums">{num(x.tokens_in + x.tokens_out)} tokens, {(x.duration_ms / 1000).toFixed(1)} s</span>
                  <Badge tone={RUN[x.status]?.[1]}>{RUN[x.status]?.[0] ?? x.status}</Badge>
                </summary>
                <div className="space-y-3 border-t bg-bg px-4 py-3 text-sm">
                  {x.error && <p className="text-bad">{x.error}</p>}
                  <pre className="max-h-96 overflow-auto whitespace-pre-wrap">{JSON.stringify({ request: x.request, steps: x.trace }, null, 2)}</pre>
                </div>
              </details>
            </li>
          ))}
        </ul>
      )}
      {data && <Pager {...data} onPage={setPage} />}
    </section>
  );
}
