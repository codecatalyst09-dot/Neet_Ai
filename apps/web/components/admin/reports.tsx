"use client";

import { useState } from "react";
import type { Chapter, Page, ReportedQuestion, ReportStatus } from "@neet/shared-types";
import { QuestionEditor } from "@/components/admin/question-editor";
import { SourceLine } from "@/components/citations";
import { MathText } from "@/components/math-text";
import { Original, Place } from "@/components/question";
import { REPORT_KINDS } from "@/components/report";
import { Badge, Button, Dialog, Empty, Failed, Field, Loading, PageHeader, Pager, Segmented, Textarea } from "@/components/ui";
import { toast } from "@/components/ui/toast";
import { api, messageOf, query, useApi } from "@/lib/api";
import { day } from "@/lib/utils";

const NONE: Record<ReportStatus, string> = { open: "No reports are waiting", fixed: "Nothing has been fixed yet", dismissed: "No report has been closed without a change" };

export function Reports() {
  const [status, setStatus] = useState<ReportStatus>("open");
  const [page, setPage] = useState(1);
  const [edit, setEdit] = useState<ReportedQuestion>();
  const [closing, setClosing] = useState<ReportedQuestion>();
  const { data, error, mutate } = useApi<Page<ReportedQuestion>>(`/admin/reports${query({ status, page })}`, { keepPreviousData: true });
  const { data: chapters } = useApi<Chapter[]>("/chapters");
  async function saved(r: ReportedQuestion) {
    setEdit(undefined);
    try { await api(`/admin/questions/${r.question.id}/reports/close`, { json: { status: "fixed" } }); } catch (e) { toast.fail(messageOf(e)); }
    void mutate();
  }
  return (
    <>
      <PageHeader title="Reported mistakes" note="Correct the question and its reports close by themselves. If nothing is wrong, close them with a reply. The students who reported it see the outcome." />
      <Segmented label="Reports" className="mb-5" value={status} onChange={(v) => { setStatus(v); setPage(1); }} options={[{ value: "open", label: "Waiting" }, { value: "fixed", label: "Fixed" }, { value: "dismissed", label: "No mistake found" }]} />
      {error ? <Failed error={error} retry={() => void mutate()} /> : !data ? <Loading /> : !data.items.length ? <Empty title={NONE[status]} /> : (
        <ul className="space-y-4">
          {data.items.map((r) => {
            const q = r.question;
            return (
              <li key={q.id} className="rounded-lg bg-surface p-5 shadow-lift sm:p-6">
                <div className="mb-3 flex flex-wrap items-center gap-2 text-sm text-muted">
                  <Badge tone={status === "open" ? "warn" : "neutral"}>{r.reports.length} {r.reports.length === 1 ? "report" : "reports"}</Badge>
                  {q.status !== "approved" && <Badge tone="bad">Not in use</Badge>}
                  <SourceLine full c={{ ...q.source, url: null }} />
                </div>
                {q.show_original && q.original_url ? <Original url={q.original_url} /> : <div className="line-clamp-4"><MathText text={q.stem} figures={q.figures} /></div>}
                <Place q={q} className="mt-3" />
                <p className="mt-1 text-sm text-muted">Answer on record: {q.correct_answers.join(", ") || "none"}</p>
                <ul className="mt-4 space-y-2.5 rounded-md bg-sunken p-4">
                  {r.reports.map((x) => (
                    <li key={x.id}><span className="font-medium">{REPORT_KINDS[x.kind]}</span><span className="text-sm text-muted">, {day(x.created_at)}</span>{x.note && <p className="break-words">{x.note}</p>}{x.reply && <p className="text-sm text-muted">Your reply: {x.reply}</p>}</li>
                  ))}
                </ul>
                <div className="mt-4 flex flex-wrap gap-2">
                  <Button size="sm" variant={status === "open" ? "primary" : "outline"} onClick={() => setEdit(r)} aria-label={`Correct ${q.public_id}`}>Correct the question</Button>
                  {status === "open" && <Button size="sm" onClick={() => setClosing(r)} aria-label={`Close the reports on ${q.public_id}`}>Close with a reply</Button>}
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {data && <Pager {...data} onPage={(p) => { setPage(p); window.scrollTo(0, 0); }} />}
      <Dialog wide open={!!edit} onClose={() => setEdit(undefined)} title={edit?.question.public_id ?? ""} description={edit && <SourceLine full c={edit.question.source} />}>
        {edit && <QuestionEditor key={edit.question.id} q={edit.question} chapters={chapters ?? []} onDone={() => { if (status === "open") void saved(edit); else { setEdit(undefined); void mutate(); } }} />}
      </Dialog>
      {closing && <CloseDialog r={closing} onClose={() => setClosing(undefined)} onDone={() => { setClosing(undefined); void mutate(); }} />}
    </>
  );
}

function CloseDialog({ r, onClose, onDone }: { r: ReportedQuestion; onClose: () => void; onDone: () => void }) {
  const [status, setStatus] = useState<"dismissed" | "fixed">("dismissed");
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState(false);
  async function close() {
    setBusy(true);
    try { await api(`/admin/questions/${r.question.id}/reports/close`, { json: { status, reply: reply.trim() } }); toast.ok("Closed"); onDone(); } catch (e) { toast.fail(messageOf(e)); setBusy(false); }
  }
  return (
    <Dialog open onClose={onClose} title="Close the reports" description={r.question.public_id}>
      <Segmented label="Outcome" value={status} onChange={setStatus} options={[{ value: "dismissed", label: "No mistake found" }, { value: "fixed", label: "Already fixed" }]} />
      <Field className="mt-4" label="Reply to the students (optional)"><Textarea maxLength={500} value={reply} onChange={(e) => setReply(e.target.value)} /></Field>
      <div className="mt-5 flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button variant="primary" loading={busy} onClick={() => void close()}>Close reports</Button></div>
    </Dialog>
  );
}
