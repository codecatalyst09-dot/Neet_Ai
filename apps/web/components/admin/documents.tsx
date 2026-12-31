"use client";

import { Upload } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import type { AdminDocument, AdminFeatures, DocumentKind, IngestionJob, JobStatus, Page } from "@neet/shared-types";
import { Badge, Button, Empty, Failed, Field, Input, Loading, Meter, PageHeader, Pager, Panel, Segmented, Select, type Tone } from "@/components/ui";
import { toast } from "@/components/ui/toast";
import { api, messageOf, query, useApi } from "@/lib/api";
import { num, when } from "@/lib/utils";

/** Read from their own folders by the seed command, so they are listed but not offered for upload. */
const FROM_FOLDER: string[] = ["question_bank", "formula_sheet"];
export const DOC_KINDS: Record<DocumentKind, string> = {
  question_bank: "Question bank", formula_sheet: "Formula sheet",
  question_paper: "Question paper", answer_key: "Answer key", syllabus: "Syllabus", ncert: "NCERT book", official_notice: "Official notice",
};
const JOB: Record<JobStatus, [string, Tone]> = { queued: ["Waiting", "neutral"], running: ["Running", "accent"], succeeded: ["Done", "good"], failed: ["Failed", "bad"] };
type Tab = "documents" | "jobs";
type Bulk = { results: { filename: string; error: string | null; duplicate: boolean }[] };

export function Documents() {
  const asked = useSearchParams().get("tab");
  const [tab, setTab] = useState<Tab>(asked === "jobs" ? "jobs" : "documents");
  const { data: can } = useApi<AdminFeatures>("/admin/features");
  return (
    <>
      <PageHeader title="Documents" note={can?.long_jobs === false ? "This website can't import PDFs. Import them on the computer that holds the papers, then publish." : "Upload PDFs you have the right to use. Scanned pages are read with OCR."} />
      {can?.long_jobs && <UploadPanel onDone={() => setTab("jobs")} />}
      <Segmented label="Show" className="mt-8 mr-3 mb-4" value={tab} onChange={setTab} options={[{ value: "documents", label: "Library" }, { value: "jobs", label: "Imports" }]} />
      {tab === "documents" ? <Library /> : <Jobs canRetry={!!can?.long_jobs} />}
    </>
  );
}

function UploadPanel({ onDone }: { onDone: () => void }) {
  const [from, setFrom] = useState<"file" | "url">("file");
  const [files, setFiles] = useState<File[]>([]);
  const [kind, setKind] = useState<DocumentKind>("question_paper");
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<string[]>([]);
  const [round, setRound] = useState(0); // remounts the form to clear it
  const single = from === "url" || files.length === 1;
  const paper = kind === "question_paper" || kind === "answer_key";

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const text = (k: string) => String(form.get(k) ?? "").trim();
    setBusy(true);
    setErrors([]);
    try {
      if (from === "url") {
        const r = await api<{ duplicate: boolean }>("/admin/documents/from-url", { json: {
          url: text("url"), kind, permission_confirmed: true, is_official: !!form.get("is_official"), publisher: text("publisher"),
          ...(text("exam") && { exam: text("exam") }), ...(text("year") && { year: +text("year") }), ...(text("paper_code") && { paper_code: text("paper_code") }),
        } });
        toast.ok(r.duplicate ? "That file is already in the library." : "Downloaded. Import started.");
      } else if (single) {
        const f = new FormData();
        f.set("file", files[0]);
        f.set("kind", kind);
        for (const k of ["exam", "year", "paper_code", "title", "publisher", "rights_note"]) if (text(k)) f.set(k, text(k));
        if (form.get("is_official")) f.set("is_official", "true");
        const r = await api<{ duplicate: boolean }>("/admin/documents/upload", { form: f });
        toast.ok(r.duplicate ? "That file is already in the library." : "Uploaded. Import started.");
      } else {
        const f = new FormData();
        files.forEach((x) => f.append("files", x));
        f.set("kind", kind);
        const { results } = await api<Bulk>("/admin/documents/bulk-upload", { form: f });
        const bad = results.filter((r) => r.error);
        const repeat = results.filter((r) => r.duplicate).length;
        setErrors(bad.map((r) => `${r.filename}: ${r.error}`));
        const started = results.length - bad.length - repeat;
        toast.ok(`${started} import${started === 1 ? "" : "s"} started${repeat ? `, ${repeat} already in the library` : ""}.`);
      }
      setFiles([]);
      setRound(round + 1);
      onDone();
    } catch (err) {
      setErrors([messageOf(err)]);
    }
    setBusy(false);
  }

  return (
    <Panel>
      <Segmented label="Add from" value={from} onChange={setFrom} options={[{ value: "file", label: "From this computer" }, { value: "url", label: "From an official website" }]} />
      <form key={round} onSubmit={submit} className="mt-5 space-y-4">
        {from === "file" ? (
          <label onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); setFiles([...e.dataTransfer.files].filter((f) => /\.pdf$/i.test(f.name))); }}
            className="flex cursor-pointer flex-col items-center rounded-lg border border-dashed border-line-strong px-4 py-8 text-center hover:bg-sunken has-focus-visible:outline-2 has-focus-visible:outline-accent">
            <Upload className="size-5 text-muted" aria-hidden />
            <span className="mt-2 font-medium">{files.length ? (files.length === 1 ? files[0].name : `${files.length} files chosen`) : "Choose PDFs or drop them here"}</span>
            <span className="text-sm text-muted">Up to 50 files, 40 MB each</span>
            <input type="file" accept="application/pdf,.pdf" multiple className="sr-only" aria-label="PDF files" onChange={(e) => setFiles([...(e.target.files ?? [])])} />
          </label>
        ) : <Field label="PDF address" hint="Only NTA, NMC and NCERT sites are allowed, and only where their robots.txt permits it."><Input name="url" type="url" required pattern="https://.*" placeholder="https://" /></Field>}
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Type"><Select value={kind} onChange={(e) => setKind(e.target.value as DocumentKind)}>{Object.entries(DOC_KINDS).filter(([k]) => !FROM_FOLDER.includes(k)).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select></Field>
          {single && paper && (
            <>
              <Field label="Exam"><Select name="exam" defaultValue=""><option value="">Read from the file name</option><option>NEET</option><option>AIPMT</option></Select></Field>
              <Field label="Year"><Input name="year" type="number" min={1990} max={2040} placeholder="From the file name" /></Field>
              <Field label="Paper code"><Input name="paper_code" maxLength={40} pattern="[A-Za-z0-9 _\-]*" placeholder="Optional" /></Field>
            </>
          )}
        </div>
        {single && (
          <div className="grid gap-4 sm:grid-cols-3">
            {from === "file" && <Field label="Title"><Input name="title" maxLength={200} placeholder="Optional" /></Field>}
            <Field label="Publisher"><Input name="publisher" maxLength={120} placeholder="Who made this copy" /></Field>
            {from === "file" && <Field label="Rights"><Input name="rights_note" maxLength={1000} placeholder="Licence or permission" /></Field>}
          </div>
        )}
        {single && <label className="flex items-center gap-2.5"><input type="checkbox" name="is_official" className="size-4 accent-(--accent)" />Published by NTA, NMC or NCERT itself</label>}
        <label className="flex items-start gap-2.5"><input type="checkbox" required className="mt-1 size-4 accent-(--accent)" />I have permission to store and use {files.length > 1 ? "these documents" : "this document"} here</label>
        {!!errors.length && <ul role="alert" className="space-y-1 text-bad">{errors.map((x) => <li key={x}>{x}</li>)}</ul>}
        <Button type="submit" variant="primary" loading={busy} disabled={from === "file" && !files.length}>Import</Button>
      </form>
    </Panel>
  );
}

function Library() {
  const [kind, setKind] = useState("");
  const [page, setPage] = useState(1);
  const { data, error, mutate } = useApi<Page<AdminDocument>>(`/admin/documents${query({ kind, page })}`, { keepPreviousData: true });
  if (error) return <Failed error={error} retry={() => void mutate()} />;
  return (
    <>
      <Select className="mb-4 max-w-56" aria-label="Show documents of type" value={kind} onChange={(e) => { setKind(e.target.value); setPage(1); }}><option value="">All types</option>{Object.entries(DOC_KINDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>
      {!data ? <Loading /> : !data.items.length ? <Empty title="No documents of this type" /> : (
        <ul className="divide-y overflow-hidden rounded-lg bg-surface shadow-lift">
          {data.items.map((d) => (
            <li key={d.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3">
              <div className="min-w-0 flex-1 basis-72">
                <p className="truncate font-medium" title={d.filename}>{d.title || d.filename}</p>
                <p className="text-sm text-muted" title={d.rights_note}>{DOC_KINDS[d.kind]}, {d.pages} pages. {d.publisher ? `${d.is_official ? "Published" : "Copy"} by ${d.publisher}` : "Publisher not given"}</p>
              </div>
              <Badge tone={d.is_official ? "good" : "neutral"}>{d.is_official ? "Official" : "Third-party copy"}</Badge>
              {d.kind === "question_paper" && <span className="w-28 text-right text-sm text-muted tabular-nums">{num(d.questions)} questions</span>}
            </li>
          ))}
        </ul>
      )}
      {data && <Pager {...data} onPage={setPage} />}
    </>
  );
}

function Jobs({ canRetry }: { canRetry: boolean }) {
  const [status, setStatus] = useState<JobStatus | "">("");
  const [page, setPage] = useState(1);
  const { data, error, mutate } = useApi<Page<IngestionJob>>(`/admin/ingestion/jobs${query({ status, page })}`, {
    keepPreviousData: true, refreshInterval: (d) => (d?.items.some((j) => j.status === "queued" || j.status === "running") ? 1500 : 0),
  });
  async function retry(id: string) {
    try { await api(`/admin/ingestion/jobs/${id}/retry`, { method: "POST" }); toast.ok("Import started again"); void mutate(); } catch (e) { toast.fail(messageOf(e)); }
  }
  if (error) return <Failed error={error} retry={() => void mutate()} />;
  return (
    <>
      <Select className="mb-4 max-w-56" aria-label="Status" value={status} onChange={(e) => { setStatus(e.target.value as JobStatus | ""); setPage(1); }}><option value="">All imports</option>{Object.entries(JOB).map(([k, [v]]) => <option key={k} value={k}>{v}</option>)}</Select>
      {!data ? <Loading /> : !data.items.length ? <Empty title="No imports here" /> : (
        <ul className="divide-y overflow-hidden rounded-lg bg-surface shadow-lift">
          {data.items.map((j) => (
            <li key={j.id} className="px-4 py-3">
              <div className="flex flex-wrap items-center gap-3">
                <div className="min-w-0 flex-1 basis-72"><p className="truncate font-medium">{j.filename}</p><p className="text-sm text-muted">{DOC_KINDS[j.kind]}, {when(j.created_at)}{j.status === "running" && `. ${j.stage}`}</p></div>
                <Badge tone={JOB[j.status][1]}>{JOB[j.status][0]}</Badge>
                {canRetry && (j.status === "failed" || j.status === "succeeded") && <Button size="sm" onClick={() => void retry(j.id)}>{j.status === "failed" ? "Try again" : "Import again"}</Button>}
              </div>
              {j.status === "running" && <Meter className="mt-3" value={j.progress} label={`Import of ${j.filename}`} />}
              {j.error && <p className="mt-2 text-bad">{j.error}</p>}
              {(Object.keys(j.stats).length > 0 || j.warnings.length > 0) && (
                <details className="mt-2 text-sm">
                  <summary className="text-muted">Report{j.warnings.length > 0 && `, ${j.warnings.length} warning${j.warnings.length > 1 ? "s" : ""}`}</summary>
                  <dl className="mt-2 flex flex-wrap gap-x-6 gap-y-1">{Object.entries(j.stats).filter(([, v]) => typeof v !== "object").map(([k, v]) => <div key={k} className="flex gap-1.5"><dt className="text-muted">{k.replaceAll("_", " ")}</dt><dd className="font-medium tabular-nums">{String(v)}</dd></div>)}</dl>
                  <ul className="mt-2 list-disc space-y-1 pl-5">{j.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
                </details>
              )}
            </li>
          ))}
        </ul>
      )}
      {data && <Pager {...data} onPage={setPage} />}
    </>
  );
}
