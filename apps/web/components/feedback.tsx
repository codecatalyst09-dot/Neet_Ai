"use client";

import { Check } from "lucide-react";
import { useState } from "react";
import type { Hardness, TestFeedback } from "@neet/shared-types";
import { Button, Field, Panel, PanelTitle, Textarea } from "@/components/ui";
import { toast } from "@/components/ui/toast";
import { api, messageOf } from "@/lib/api";
import { cn } from "@/lib/utils";

export const RATINGS = ["Poor", "Fair", "Okay", "Good", "Great"] as const;
export const HARDNESS: Record<Hardness, string> = { easy: "Too easy", right: "About right", hard: "Too hard" };

function Choices<T extends string | number>({ legend, name, options, value, onChange }: {
  legend: string; name: string; options: { value: T; label: string }[]; value: T | undefined; onChange: (v: T) => void;
}) {
  return (
    <fieldset>
      <legend className="mb-2 text-sm font-medium">{legend}</legend>
      <div className="flex flex-wrap gap-2">
        {options.map((o) => (
          <label key={o.value} className={cn(
            "flex min-h-11 items-center rounded-full border border-line-strong px-5 text-[15px] font-medium transition-colors duration-200 hover:border-accent has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-accent",
            o.value === value && "border-accent bg-accent-soft text-accent",
          )}>
            <input type="radio" name={name} className="sr-only" checked={o.value === value} onChange={() => onChange(o.value)} />{o.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

/** Asked after every finished test. The rest of the form appears once a rating is chosen. */
export function Feedback({ attemptId, given, className }: { attemptId: string; given: TestFeedback | null; className?: string }) {
  const [sent, setSent] = useState(given);
  const [editing, setEditing] = useState(!given);
  const [rating, setRating] = useState(given?.rating);
  const [hardness, setHardness] = useState(given?.difficulty ?? undefined);
  const [note, setNote] = useState(given?.note ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  async function send() {
    setBusy(true);
    setError(undefined);
    try {
      setSent(await api<TestFeedback>(`/attempts/${attemptId}/feedback`, { json: { rating, difficulty: hardness ?? null, note: note.trim() } }));
      setEditing(false);
      toast.ok("Thank you for the feedback");
    } catch (e) { setError(messageOf(e)); }
    setBusy(false);
  }
  if (sent && !editing) {
    return (
      <Panel className={cn("flex flex-wrap items-center gap-x-4 gap-y-2", className)}>
        <span className="grid size-9 shrink-0 place-items-center rounded-full bg-good-soft text-good"><Check className="size-5" aria-hidden /></span>
        <p className="min-w-0 flex-1 basis-52">You rated this test <b className="font-semibold">{RATINGS[sent.rating - 1]}</b>{sent.difficulty && <span className="text-muted">, {HARDNESS[sent.difficulty].toLowerCase()}</span>}{sent.note && <span className="block text-sm break-words text-muted">{sent.note}</span>}</p>
        <Button size="sm" variant="ghost" onClick={() => setEditing(true)}>Change</Button>
      </Panel>
    );
  }
  return (
    <Panel className={className}>
      <PanelTitle note="It helps us improve the tests. Your name isn't shown with it.">How was this test?</PanelTitle>
      <div className="space-y-5">
        <Choices legend="Your rating" name={`rating-${attemptId}`} value={rating} onChange={setRating} options={RATINGS.map((label, i) => ({ value: i + 1, label }))} />
        {rating && (
          <>
            <Choices legend="How hard was it? (optional)" name={`hardness-${attemptId}`} value={hardness} onChange={setHardness} options={(Object.keys(HARDNESS) as Hardness[]).map((value) => ({ value, label: HARDNESS[value] }))} />
            <Field label="What should we improve? (optional)"><Textarea maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
            {error && <p role="alert" className="text-bad">{error}</p>}
            <div className="flex flex-wrap gap-2">
              <Button variant="primary" loading={busy} onClick={() => void send()}>Send feedback</Button>
              {sent && <Button onClick={() => { setEditing(false); setError(undefined); setRating(sent.rating); setHardness(sent.difficulty ?? undefined); setNote(sent.note); }}>Cancel</Button>}
            </div>
          </>
        )}
      </div>
    </Panel>
  );
}
