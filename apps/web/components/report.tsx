"use client";

import { CircleAlert } from "lucide-react";
import { useState } from "react";
import type { MyReport, ReportKind } from "@neet/shared-types";
import { Button, Dialog, Field, Textarea } from "@/components/ui";
import { toast } from "@/components/ui/toast";
import { api, messageOf } from "@/lib/api";
import { cn } from "@/lib/utils";

export const REPORT_KINDS: Record<ReportKind, string> = {
  answer: "The answer is wrong",
  text: "Words or numbers are wrong or missing",
  figure: "The picture is wrong, missing or unclear",
  place: "The topic or book page is wrong",
  syllabus: "It isn't in the syllabus",
  other: "Something else",
};

/** `during`: the test is still running, so the answer is not known yet. */
export function ReportDialog({ questionId, open, during, onClose, onSent }: {
  questionId: string; open: boolean; during?: boolean; onClose: () => void; onSent: (r: MyReport) => void;
}) {
  const [kind, setKind] = useState<ReportKind>();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  async function send() {
    setBusy(true);
    setError(undefined);
    try {
      const r = await api<MyReport>(`/questions/${questionId}/report`, { json: { kind, note: note.trim() } });
      toast.ok("Reported. An administrator will check it.");
      setKind(undefined);
      setNote("");
      onSent(r);
      onClose();
    } catch (e) { setError(messageOf(e)); }
    setBusy(false);
  }
  return (
    <Dialog open={open} onClose={onClose} title="Report a mistake" description={during ? "Your test keeps running while you write." : "The reply appears under this question."}>
      <fieldset>
        <legend className="mb-2 text-sm font-medium">What is wrong?</legend>
        <div className="space-y-1">
          {(Object.keys(REPORT_KINDS) as ReportKind[]).filter((k) => !(during && k === "answer")).map((k) => (
            <label key={k} className={cn("flex min-h-11 items-center gap-3 rounded-md px-3 py-2 transition-colors duration-200 hover:bg-sunken", k === kind && "bg-accent-soft hover:bg-accent-soft")}>
              <input type="radio" name={`report-${questionId}`} className="size-4 shrink-0 accent-(--accent)" checked={k === kind} onChange={() => setKind(k)} />{REPORT_KINDS[k]}
            </label>
          ))}
        </div>
      </fieldset>
      <Field className="mt-4" label={kind === "other" ? "What did you find?" : "Details (optional)"}><Textarea maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
      {error && <p role="alert" className="mt-3 text-bad">{error}</p>}
      <div className="mt-5 flex justify-end gap-2">
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="primary" loading={busy} disabled={!kind || (kind === "other" && !note.trim())} onClick={() => void send()}>Send report</Button>
      </div>
    </Dialog>
  );
}

const STATUS = { open: "Being checked", fixed: "Fixed", dismissed: "Checked, no mistake found" };

/** The button, and what became of the student's own report, which takes a line of its own. */
export function Report({ questionId, report, className }: { questionId: string; report?: MyReport | null; className?: string }) {
  const [open, setOpen] = useState(false);
  const [sent, setSent] = useState<MyReport>();
  const r = sent ?? report;
  return (
    <div className={cn("flex flex-wrap items-center gap-x-3 gap-y-1 text-sm", r && "w-full", className)}>
      {r && <p className="mr-auto min-w-0 flex-1 basis-60 text-muted">You reported: {REPORT_KINDS[r.kind].toLowerCase()}. <b className="font-medium text-ink">{STATUS[r.status]}</b>{r.reply && `: ${r.reply}`}</p>}
      <Button size="sm" variant="ghost" onClick={() => setOpen(true)}><CircleAlert />{r?.status === "open" ? "Change report" : "Report a mistake"}</Button>
      <ReportDialog questionId={questionId} open={open} onClose={() => setOpen(false)} onSent={setSent} />
    </div>
  );
}
