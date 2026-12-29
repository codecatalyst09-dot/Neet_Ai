"use client";

import { ArrowUp, Loader2, Trash2 } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import type { AiStatus, ChatMessage, ChatReply, Citation } from "@neet/shared-types";
import { SourceLine } from "@/components/citations";
import { MathText } from "@/components/math-text";
import { Button, ButtonLink, Empty } from "@/components/ui";
import { toast } from "@/components/ui/toast";
import { api, messageOf, useApi } from "@/lib/api";
import { cn } from "@/lib/utils";

const IDEAS = ["Explain this question step by step", "Why are the other options wrong?", "Which idea does this question test?", "Is there a quicker way to solve it?"];
type Thread = { id: string; title: string; updated_at: string };

export function Assistant() {
  const question = useSearchParams().get("question");
  const [thread, setThread] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [text, setText] = useState("");
  const ready = thread !== null || question !== null; // every conversation is about one question
  const [busy, setBusy] = useState(false);
  const { data: threads, mutate } = useApi<Thread[]>("/ai/threads");
  const { data: ai } = useApi<AiStatus>("/ai/status");
  const end = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { if (messages.length) end.current?.scrollIntoView({ block: "end" }); }, [messages, busy]);

  async function send(message: string) {
    message = message.trim();
    if (!message || busy) return;
    setBusy(true);
    setText("");
    setMessages((m) => [...m, { id: `me-${m.length}`, role: "user", content: message, citations: [], actions: [] }]);
    try {
      const r = await api<ChatReply>("/ai/chat", { json: { message, thread_id: thread, question_id: thread ? null : question } });
      setThread(r.thread_id);
      setMessages((m) => [...m, { id: r.id, role: "assistant", content: r.reply, citations: r.citations, actions: r.actions }]);
      void mutate();
    } catch (e) {
      toast.fail(messageOf(e));
      setMessages((m) => m.slice(0, -1));
      setText(message);
    }
    setBusy(false);
    box.current?.focus();
  }
  async function open(id: string) {
    try { setMessages(await api<ChatMessage[]>(`/ai/threads/${id}`)); setThread(id); } catch (e) { toast.fail(messageOf(e)); }
  }
  function fresh() { setThread(null); setMessages([]); setText(""); }
  async function remove(id: string) {
    try { await api(`/ai/threads/${id}`, { method: "DELETE" }); if (id === thread) fresh(); void mutate(); } catch (e) { toast.fail(messageOf(e)); }
  }

  return (
    <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_14rem]">
      <div className="flex min-h-[calc(100dvh-7.5rem)] flex-col">
        <h1 className="text-3xl font-semibold sm:text-4xl">Ask about a solution</h1>
        {ai && !ai.model_available && <p className="mt-3 rounded-md bg-warn-soft px-4 py-3 text-warn">No language model is connected, so it can&apos;t write explanations. It can still find matching questions and syllabus text.</p>}
        {ai?.model_available && !ai.trusted && <p className="mt-3 rounded-md bg-warn-soft px-4 py-3 text-warn">The connected model hasn&apos;t passed its accuracy check on past questions. Its working can be wrong, so go by the answer keys and sources it lists.</p>}
        {!ready ? (
          <div className="mt-6"><Empty title="Pick a question first" action={<ButtonLink href="/tests">Your tests</ButtonLink>}>Open a finished test, go to its questions, and choose “Ask about this” on the one you want explained.</Empty></div>
        ) : !messages.length ? (
          <div className="mt-6 flex-1">
            <p className="max-w-[55ch] text-muted">About the question you were reviewing. Answers list the past questions and syllabus passages they came from.</p>
            <ul className="mt-5 grid gap-2 sm:grid-cols-2">{IDEAS.map((i) => <li key={i}><button type="button" onClick={() => void send(i)} className="h-full w-full rounded-lg bg-surface px-5 py-4 text-left shadow-lift transition-shadow duration-300 hover:shadow-lift-2">{i}</button></li>)}</ul>
          </div>
        ) : (
          <ol className="mt-6 flex-1 space-y-7" aria-live="polite">
            {messages.map((m) => m.role === "user"
              ? <li key={m.id} className="ml-auto w-fit max-w-[85%] rounded-lg bg-accent-soft px-4 py-2.5 whitespace-pre-wrap">{m.content}</li>
              : <li key={m.id}><Reply m={m} /></li>)}
            {busy && <li role="status" className="flex items-center gap-2 text-muted"><Loader2 className="size-4 animate-spin" aria-hidden />Looking through the sources…</li>}
          </ol>
        )}
        <div ref={end} />
        {ready && <form onSubmit={(e) => { e.preventDefault(); void send(text); }} className="sticky bottom-0 mt-6 bg-bg pb-5">
          <div className="flex items-end gap-2 rounded-[28px] border border-line-strong bg-surface p-2 pl-3 shadow-lift transition-colors focus-within:border-accent">
            <textarea ref={box} rows={1} value={text} maxLength={2000} aria-label="Message" placeholder="Ask a question" onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(text); } }}
              className="field-sizing-content max-h-40 min-h-10 flex-1 resize-none bg-transparent px-2 py-2 outline-none placeholder:text-muted" />
            <Button type="submit" variant="primary" size="icon" aria-label="Send" disabled={!text.trim() || busy}><ArrowUp /></Button>
          </div>
        </form>}
      </div>
      <aside className="max-lg:order-first">
        {!!threads?.length && <h2 className="px-2.5 text-sm font-medium text-muted max-lg:hidden">Earlier</h2>}
        <ul className="mt-1 max-lg:hidden">
          {threads?.map((t) => (
            <li key={t.id} className={cn("group flex items-center rounded-md hover:bg-sunken", t.id === thread && "bg-sunken")}>
              <button type="button" className="min-w-0 flex-1 truncate px-2.5 py-1.5 text-left text-sm" title={t.title} onClick={() => void open(t.id)}>{t.title}</button>
              <Button variant="ghost" size="icon" className="size-8 opacity-0 pointer-coarse:opacity-100 group-hover:opacity-100 focus-visible:opacity-100" aria-label={`Delete conversation: ${t.title}`} onClick={() => void remove(t.id)}><Trash2 /></Button>
            </li>
          ))}
        </ul>
      </aside>
    </div>
  );
}

function Reply({ m }: { m: ChatMessage }) {
  const used = m.citations.filter((c) => c.used);
  const other = m.citations.filter((c) => !c.used);
  const cite = (n: number) => {
    const c = m.citations.find((x) => x.n === n);
    return c && <a href={`#${m.id}-${n}`} title={c.label} className="mx-0.5 rounded bg-accent-soft px-1.5 text-[0.8em] font-medium text-accent">{n}</a>;
  };
  const list = (cs: Citation[]) => <ol className="mt-1.5 space-y-1">{cs.map((c) => <li key={c.n} id={`${m.id}-${c.n}`} className="flex gap-2 target:bg-accent-soft"><span className="w-5 shrink-0 text-right text-muted tabular-nums">{c.n}</span><span className="min-w-0"><SourceLine c={c} /> <span className="text-muted">{c.chapter}</span></span></li>)}</ol>;
  return (
    <div>
      <div className="prose-reply max-w-[72ch]"><MathText text={m.content} cite={cite} /></div>
      {m.actions.length > 0 && <div className="mt-3 flex flex-wrap gap-2">{m.actions.map((a) => <ButtonLink key={a.href + a.label} href={a.href} size="sm">{a.label}</ButtonLink>)}</div>}
      {used.length > 0 && <div className="mt-4 border-t pt-3 text-sm"><h2 className="font-medium">Sources</h2>{list(used)}</div>}
      {other.length > 0 && (used.length > 0
        ? <details className="mt-2 text-sm"><summary className="text-muted">{other.length} more found, not cited in the answer</summary>{list(other)}</details>
        : <div className="mt-4 border-t pt-3 text-sm"><h2 className="font-medium">Found for this answer</h2><p className="text-muted">The answer doesn&apos;t say which of these it used, so check it against them.</p>{list(other)}</div>)}
    </div>
  );
}
