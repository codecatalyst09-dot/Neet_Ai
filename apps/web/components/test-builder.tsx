"use client";

import { motion } from "motion/react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import type { Chapter, Collection, Dashboard, Difficulty, SubjectCode, Syllabus, TestConfig, TestKind, Topic } from "@neet/shared-types";
import { useCreateTest } from "@/components/create-test";
import { Badge, Button, Failed, Field, Input, Loading, PageHeader, Panel, Segmented, Select } from "@/components/ui";
import { useApi } from "@/lib/api";
import { springs } from "@/lib/motion";
import { cn, DIFFICULTY, duration, num, SUBJECT_ORDER, SUBJECTS } from "@/lib/utils";

type Kind = Exclude<TestKind, "pyq">;
const CHOICES: { value: Kind; label: string; note: string }[] = [
  { value: "full", label: "Full mock", note: "The complete exam pattern" },
  { value: "subject", label: "Subject", note: "One subject, all chapters" },
  { value: "chapter", label: "Chapter", note: "One or more chapters" },
  { value: "topic", label: "Topic", note: "Inside a single chapter" },
  { value: "custom", label: "Custom", note: "Mix subjects and difficulty" },
  { value: "adaptive", label: "Adaptive", note: "Leans on your weak chapters" },
];
const DEFAULT_COUNT: Record<Kind, number> = { full: 180, subject: 45, chapter: 20, topic: 10, custom: 60, adaptive: 45 };
const SOURCES: { value: Collection; label: string; note: string; what: string }[] = [
  { value: "all", label: "Both", note: "Past papers and the question bank together.", what: "questions" },
  { value: "past", label: "Past papers", note: "Every question was asked in a real NEET or AIPMT paper.", what: "past questions" },
  { value: "bank", label: "Question bank", note: "Only questions from the Allen and RankUp question banks.", what: "question-bank questions" },
];
const MIX: Record<Difficulty, number> = { easy: 30, medium: 30, hard: 40 }; // where a mix of your own starts

export function Builder() {
  const params = useSearchParams();
  const asked = params.get("kind") as Kind | null;
  const [kind, setKind] = useState<Kind>(asked && CHOICES.some((c) => c.value === asked) ? asked : "full");
  const [subjects, setSubjects] = useState<SubjectCode[]>(["physics"]);
  const [chapterIds, setChapterIds] = useState<number[]>(() => (Number(params.get("chapter")) ? [Number(params.get("chapter"))] : []));
  const [topicIds, setTopicIds] = useState<number[]>([]);
  const [count, setCount] = useState(String(DEFAULT_COUNT[kind]));
  const [minutes, setMinutes] = useState("");
  const [from, setFrom] = useState<Collection>(() => SOURCES.find((s) => s.value === params.get("from"))?.value ?? "all");
  const [mix, setMix] = useState(MIX);
  const [ownMix, setOwnMix] = useState(false);
  const { data: syllabus, error, mutate } = useApi<Syllabus>("/syllabus");
  const { data: chapters } = useApi<Chapter[]>("/chapters");
  const { data: stats } = useApi<Dashboard>(kind === "adaptive" ? "/analytics/dashboard" : null);
  const oneChapter = kind === "topic" ? chapterIds[0] : undefined;
  const { data: topics } = useApi<Topic[]>(oneChapter ? `/topics?chapter_id=${oneChapter}` : null);
  const { create, busy } = useCreateTest();

  if (error) return <Failed error={error} retry={() => void mutate()} />;
  if (!syllabus || !chapters) return <Loading />;
  const p = syllabus.version.pattern;
  const n = kind === "full" ? p.total_questions : Number(count);
  const time = kind === "full" ? p.duration_minutes : Number(minutes) || Math.max(5, Math.round((n * p.duration_minutes) / p.total_questions));
  const sum = mix.easy + mix.medium + mix.hard;

  // how many stored questions the current choice has to draw on
  const stock = (c: Chapter) => (from === "past" ? 0 : c.bank_count) + (from === "bank" ? 0 : c.pyq_count);
  const topicStock = (t: Topic) => (from === "all" ? t.question_count : from === "bank" ? t.bank_count : t.question_count - t.bank_count);
  const source = SOURCES.find((s) => s.value === from)!;
  const inScope = chapters.filter((c) => (kind === "chapter" || kind === "topic" ? chapterIds.includes(c.id) : kind === "subject" || kind === "custom" ? subjects.includes(c.subject) : true));
  const available = kind === "topic" && topicIds.length ? (topics ?? []).filter((t) => topicIds.includes(t.id)).reduce((a, t) => a + topicStock(t), 0) : inScope.reduce((a, c) => a + stock(c), 0);

  const problem =
    (kind === "subject" || kind === "custom") && !subjects.length ? "Choose at least one subject."
      : kind === "chapter" && !chapterIds.length ? "Choose at least one chapter."
        : kind === "topic" && !topicIds.length ? "Choose a chapter, then at least one topic."
          : kind === "adaptive" && stats && !stats.tests_attempted ? "Take any test first. The adaptive test needs your results to work from."
            : !Number.isInteger(n) || n < 1 || n > 180 ? "The number of questions must be between 1 and 180."
              : time > 400 ? "The time limit can be at most 400 minutes."
                : ownMix && sum !== 100 ? `Difficulty adds up to ${sum}%. It must be 100%.`
                  : available < n ? `Only ${num(available)} ${source.what} match. Ask for fewer, or widen the choice.`
                    : null;

  function submit() {
    const c: TestConfig = { kind, ...(from !== "all" && { collection: from }) };
    if (kind !== "full") c.count = n;
    if (kind !== "full" && minutes) c.duration_minutes = Number(minutes);
    if (kind === "subject" || kind === "custom") c.subjects = subjects;
    if (kind === "chapter" || kind === "topic") c.chapter_ids = chapterIds;
    if (kind === "topic") c.topic_ids = topicIds;
    if (ownMix) c.difficulty_mix = mix;
    if (kind === "chapter" && chapterIds.length === 1) c.title = inScope[0]?.name;
    if (kind === "subject" && subjects.length === 1) c.title = SUBJECTS[subjects[0]].name;
    if (kind === "topic") c.title = topics?.find((t) => t.id === topicIds[0])?.name.slice(0, 150);
    void create(c);
  }
  const toggle = <T,>(list: T[], v: T) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);
  const pickKind = (k: Kind) => {
    setKind(k);
    setCount(String(DEFAULT_COUNT[k]));
    if (k === "topic") setChapterIds(chapterIds.slice(0, 1));
  };

  return (
    <>
      <PageHeader title="New test" note={<>Looking for a complete past paper? <Link className="font-medium text-accent" href="/papers">Choose one here</Link>.</>} />
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_18rem]">
        <div className="space-y-6">
          <div role="radiogroup" aria-label="Kind of test" className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            {CHOICES.map((c) => (
              <button key={c.value} type="button" role="radio" aria-checked={kind === c.value} onClick={() => pickKind(c.value)}
                className={cn("relative isolate rounded-lg bg-surface px-5 py-4 text-left shadow-lift transition-[box-shadow,color,transform] duration-300 ease-smooth hover:shadow-lift-2 active:scale-[0.98]", kind === c.value && "text-on-accent")}>
                {kind === c.value && <motion.span layoutId="kind" initial={false} transition={springs.snappy} className="absolute inset-0 -z-10 rounded-lg bg-accent shadow-gloss" />}
                <span className="block font-display text-[17px] font-medium">{c.label}</span><span className={cn("text-sm", kind === c.value ? "opacity-85" : "text-muted")}>{c.note}</span>
              </button>
            ))}
          </div>

          {(kind === "subject" || kind === "custom") && (
            <Panel>
              <fieldset>
                <legend className="mb-3 font-semibold">{kind === "subject" ? "Subject" : "Subjects"}</legend>
                <div className="flex flex-wrap gap-2">
                  {SUBJECT_ORDER.map((s) => (
                    <Chip key={s} on={subjects.includes(s)} radio={kind === "subject"} onChange={() => setSubjects(kind === "subject" ? [s] : toggle(subjects, s))}>
                      <span className="size-2 rounded-full" style={{ background: SUBJECTS[s].color }} aria-hidden /> {SUBJECTS[s].name}
                    </Chip>
                  ))}
                </div>
              </fieldset>
            </Panel>
          )}
          {kind === "chapter" && <Panel><ChapterPicker chapters={chapters} stock={stock} value={chapterIds} onChange={setChapterIds} /></Panel>}
          {kind === "topic" && (
            <Panel className="space-y-5">
              <Field label="Chapter">
                <Select value={oneChapter ?? ""} onChange={(e) => { setChapterIds(e.target.value ? [Number(e.target.value)] : []); setTopicIds([]); }}>
                  <option value="">Choose a chapter</option>
                  {SUBJECT_ORDER.map((s) => <optgroup key={s} label={SUBJECTS[s].name}>{chapters.filter((c) => c.subject === s).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</optgroup>)}
                </Select>
              </Field>
              {topics && (
                <fieldset>
                  <legend className="mb-2 text-sm font-medium">Topics</legend>
                  <div className="flex flex-wrap gap-2">
                    {topics.filter((t) => t.included).map((t) => <Chip key={t.id} on={topicIds.includes(t.id)} onChange={() => setTopicIds(toggle(topicIds, t.id))}>{t.name}<span className="text-muted tabular-nums">{topicStock(t)}</span></Chip>)}
                  </div>
                </fieldset>
              )}
            </Panel>
          )}

          <Panel className="space-y-6">
            {kind !== "full" && (
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Number of questions"><Input type="number" inputMode="numeric" min={1} max={180} value={count} onChange={(e) => setCount(e.target.value)} /></Field>
                <Field label="Time limit, minutes" hint="Leave empty for exam pace"><Input type="number" inputMode="numeric" min={1} max={400} value={minutes} placeholder={String(Number.isFinite(time) && !minutes ? time : "")} onChange={(e) => setMinutes(e.target.value)} /></Field>
              </div>
            )}
            <div>
              <h2 className="mb-2 text-sm font-medium">Questions from</h2>
              <Segmented label="Questions from" value={from} onChange={setFrom} options={SOURCES.map(({ value, label }) => ({ value, label }))} />
              <p className="mt-2 text-sm text-muted">{source.note}</p>
            </div>
            <div>
              <h2 className="mb-2 text-sm font-medium">Difficulty</h2>
              <Segmented label="Difficulty" value={ownMix ? "own" : "recent"} onChange={(v) => setOwnMix(v === "own")} options={[{ value: "recent", label: "Like recent papers" }, { value: "own", label: "My own mix" }]} />
              {ownMix && (
                <div className="mt-4 grid grid-cols-3 gap-3">
                  {(["easy", "medium", "hard"] as const).map((d) => (
                    <Field key={d} label={`${DIFFICULTY[d]}, %`}><Input type="number" inputMode="numeric" min={0} max={100} value={mix[d]} onChange={(e) => setMix({ ...mix, [d]: Math.max(0, Math.min(100, Number(e.target.value) || 0)) })} /></Field>
                  ))}
                </div>
              )}
              <p className="mt-2 text-sm text-muted">The kinds of question follow the last three years: <Link className="font-medium text-accent" href="/pattern">see the pattern</Link>.</p>
            </div>
          </Panel>
        </div>

        <Panel className="lg:sticky lg:top-6">
          <h2 className="text-xl font-semibold">{CHOICES.find((c) => c.value === kind)!.label}</h2>
          <dl className="mt-3 space-y-2">
            {[["Questions", Number.isFinite(n) ? n : "–"], ["Time", duration(time * 60)], ["Marks", Number.isFinite(n) ? n * p.marks_correct : "–"], ["Marking", `+${p.marks_correct} / −${Math.abs(p.marks_wrong)}`]].map(([k, v]) => (
              <div key={String(k)} className="flex justify-between"><dt className="text-muted">{k}</dt><dd className="font-medium tabular-nums">{v}</dd></div>
            ))}
          </dl>
          {kind === "full" && <div className="mt-3 flex flex-wrap gap-1.5">{p.sections.map((s) => <Badge key={s.subject}>{SUBJECTS[s.subject].name} {s.count}</Badge>)}</div>}
          <Button variant="primary" className="mt-5 w-full" disabled={!!problem} loading={busy} onClick={submit}>Create test</Button>
          {problem && <p role="status" className="mt-3 text-sm text-warn">{problem}</p>}
        </Panel>
      </div>
    </>
  );
}

function Chip({ on, radio, onChange, children }: { on: boolean; radio?: boolean; onChange: () => void; children: React.ReactNode }) {
  return (
    <label className={cn("inline-flex min-h-9 items-center gap-2 rounded-full border px-3.5 text-sm transition-colors hover:border-line-strong has-focus-visible:outline-2 has-focus-visible:outline-accent", on && "border-accent bg-accent-soft")}>
      <input type={radio ? "radio" : "checkbox"} name={radio ? "one" : undefined} className="sr-only" checked={on} onChange={onChange} />{children}
    </label>
  );
}

function ChapterPicker({ chapters, stock, value, onChange }: { chapters: Chapter[]; stock: (c: Chapter) => number; value: number[]; onChange: (v: number[]) => void }) {
  const first = chapters.find((c) => c.id === value[0])?.subject ?? "physics";
  const [subject, setSubject] = useState<SubjectCode>(first);
  const [text, setText] = useState("");
  const shown = chapters.filter((c) => (text ? c.name.toLowerCase().includes(text.toLowerCase()) : c.subject === subject));
  return (
    <fieldset>
      <legend className="mb-3 font-semibold">Chapters{value.length > 0 && <span className="font-normal text-muted">, {value.length} chosen</span>}</legend>
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <Segmented label="Subject" value={subject} onChange={(s) => { setSubject(s); setText(""); }} options={SUBJECT_ORDER.map((s) => ({ value: s, label: SUBJECTS[s].name }))} />
        <Input className="h-9 max-w-56" type="search" placeholder="Find a chapter" aria-label="Find a chapter" value={text} onChange={(e) => setText(e.target.value)} />
        {value.length > 0 && <Button size="sm" variant="ghost" onClick={() => onChange([])}>Clear</Button>}
      </div>
      <ul className="grid max-h-96 gap-x-4 overflow-y-auto sm:grid-cols-2">
        {shown.map((c) => (
          <li key={c.id}>
            <label className="flex min-h-10 items-center gap-2.5 rounded-md px-2 hover:bg-sunken">
              <input type="checkbox" className="size-4 shrink-0 accent-(--accent)" checked={value.includes(c.id)} onChange={() => onChange(value.includes(c.id) ? value.filter((x) => x !== c.id) : [...value, c.id])} />
              <span className="min-w-0 flex-1 truncate" title={c.name}>{c.name}</span><span className="text-sm text-muted tabular-nums">{stock(c)}</span>
            </label>
          </li>
        ))}
        {!shown.length && <li className="p-2 text-muted">No chapter matches “{text}”.</li>}
      </ul>
    </fieldset>
  );
}
