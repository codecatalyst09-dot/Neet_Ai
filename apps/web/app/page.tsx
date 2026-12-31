import type { Metadata } from "next";
import Link from "next/link";
import type { SubjectCode } from "@neet/shared-types";
import { Art, Spin } from "@/components/art";
import { Brand } from "@/components/brand";
import { BankSize } from "@/components/landing/bank-size";
import { HeroSheet } from "@/components/landing/hero-sheet";
import { SmoothScroll } from "@/components/landing/smooth-scroll";
import { TryOne } from "@/components/landing/try-one";
import { ThemeToggle } from "@/components/theme-toggle";
import { ButtonLink } from "@/components/ui";

export const metadata: Metadata = { title: { absolute: "NEET AI: mock tests from real papers" } };

// Counted from the 2024 to 2026 papers in the bank; the Paper pattern page shows the live figures.
const SUBJECTS: { code: SubjectCode; name: string; count: number; text: string }[] = [
  { code: "physics", name: "Physics", count: 45, text: "Six in ten are numericals. Direct concepts and diagrams make up most of the rest." },
  { code: "chemistry", name: "Chemistry", count: 45, text: "Direct concepts and numericals lead equally, then diagrams and statements." },
  { code: "biology", name: "Biology", count: 90, text: "Half are statements or match-the-lists. Both were rare before 2019." },
];

export default function Landing() {
  return (
    <>
      <SmoothScroll />
      <header className="fixed inset-x-0 top-0 z-30 px-3 pt-3 sm:px-6">
        <div className="mx-auto flex h-14 max-w-6xl items-center gap-2 rounded-full bg-surface/80 pr-2 pl-5 shadow-lift backdrop-blur-xl">
          <Brand />
          <nav aria-label="Page" className="ml-8 hidden gap-6 text-[15px] text-muted md:flex">
            {[["#papers", "Previous papers"], ["#pattern", "How mocks are built"], ["#analysis", "Analysis"], ["#price", "Price"]].map(([href, label]) => <a key={href} className="transition-colors hover:text-ink" href={href}>{label}</a>)}
          </nav>
          <span className="ml-auto"><ThemeToggle /></span>
          <ButtonLink href="/login" variant="ghost" size="sm">Sign in</ButtonLink>
          <ButtonLink href="/signup" variant="primary" size="sm" className="max-sm:hidden">Create an account</ButtonLink>
        </div>
      </header>

      <main>
        <HeroSheet />

        <section className="mx-auto grid max-w-6xl items-center gap-x-16 gap-y-10 px-4 py-24 sm:px-8 lg:grid-cols-[1fr_1.15fr] lg:py-36 lg:short:py-24">
          <div className="reveal">
            <h2 className="max-w-[14ch] text-4xl font-semibold sm:text-5xl">Go on, fill one in</h2>
            <p className="mt-5 max-w-[42ch] text-lg text-muted">Right is +4, wrong is −1, blank is 0. In a test the clock runs on the server. If your connection drops, your answers wait on your device and are sent when it returns.</p>
          </div>
          <div className="reveal"><TryOne /></div>
        </section>

        <section id="papers" className="scroll-mt-20 overflow-hidden bg-surface">
          <div className="mx-auto grid max-w-6xl items-center gap-x-14 px-4 py-24 sm:px-8 lg:grid-cols-[1.25fr_1fr] lg:py-32 lg:short:py-24">
            <div className="reveal">
              <h2 className="max-w-[18ch] text-4xl font-semibold sm:text-5xl lg:short:max-w-none lg:short:text-4xl">Two decades of questions, minus what the syllabus dropped</h2>
              <p className="mt-5 max-w-[54ch] text-pretty text-lg text-muted">Past papers and coaching question banks, filed by chapter, matched to the NCERT books and checked against the NMC syllabus. Repeats count once, and removed topics stay out.</p>
              <BankSize />
            </div>
            <Art name="papers" sizes="(min-width: 1024px) 34rem, 90vw" className="reveal mx-auto w-full max-w-md max-lg:mt-12 lg:max-w-none lg:scale-115" />
          </div>
        </section>

        <section id="pattern" className="mx-auto max-w-6xl scroll-mt-20 px-4 py-24 sm:px-8 lg:py-36 lg:short:py-20">
          <div className="reveal grid items-end gap-6 lg:grid-cols-[1.3fr_1fr]">
            <h2 className="max-w-[16ch] text-4xl font-semibold sm:text-5xl">A mock should look like this year&apos;s paper</h2>
            <p className="max-w-[48ch] text-lg text-muted">So we count what the last three years really asked, chapter by chapter, and build yours to match. Every question comes from a past paper or a coaching question bank. AI never writes one.</p>
          </div>
          <ul className="reveal-group mt-14 grid short:mt-8 gap-5 md:grid-cols-[1fr_1fr_1.35fr]">
            {SUBJECTS.map((s) => (
              <li key={s.code} className="flex flex-col rounded-xl bg-surface p-6 shadow-lift">
                <Spin subject={s.code} className="mx-auto w-full max-w-60 short:max-w-48" />
                <p className="mt-4 flex items-baseline justify-between gap-3"><b className="font-display text-2xl font-semibold">{s.name}</b><span className="font-display text-4xl font-semibold tabular-nums">{s.count}</span></p>
                <p className="mt-2 text-muted">{s.text}</p>
              </li>
            ))}
          </ul>
        </section>

        <section id="analysis" className="scroll-mt-20 px-3 sm:px-6">
          <div className="mx-auto grid max-w-[84rem] overflow-hidden rounded-xl bg-surface shadow-lift lg:grid-cols-2">
            <div className="relative min-h-80 overflow-hidden"><Art name="macro" sizes="(min-width: 1024px) 42rem, 100vw" className="absolute inset-0 size-full object-cover" /></div>
            <div className="space-y-14 px-6 py-14 sm:px-14 lg:py-28">
              <div className="reveal">
                <h2 className="max-w-[16ch] text-3xl font-semibold sm:text-4xl">Know which chapter cost you the marks</h2>
                <p className="mt-4 max-w-[46ch] text-lg text-muted">After each test you see your accuracy and time for every chapter, the topics you miss again and again, and a short test ready to fix them.</p>
              </div>
              <div className="reveal">
                <h2 className="max-w-[16ch] text-3xl font-semibold sm:text-4xl">See why the answer is right</h2>
                <p className="mt-4 max-w-[46ch] text-lg text-muted">After you submit, AI can work through a solution from your NCERT books and the chapter&apos;s formula sheet, and answer follow-up questions, with numbered sources to check. If its working doesn&apos;t reach the answer key, it says so instead of guessing.</p>
              </div>
            </div>
          </div>
        </section>

        <section id="price" className="mx-auto max-w-6xl scroll-mt-20 px-4 py-24 text-center sm:px-8 lg:py-36">
          <Art name="mark" sizes="16rem" className="reveal mx-auto size-56" />
          <h2 className="reveal mt-2 text-4xl font-semibold sm:text-6xl">Free during early access</h2>
          <p className="reveal mx-auto mt-5 max-w-[52ch] text-lg text-muted">Every feature is included. We don&apos;t take payments yet.</p>
          <ButtonLink href="/signup" variant="primary" size="lg" className="mt-8">Create an account</ButtonLink>
        </section>
      </main>

      <footer className="mx-auto max-w-6xl px-4 pb-10 text-sm text-muted sm:px-8">
        <div aria-hidden className="timing mb-6 opacity-80" />
        <div className="flex flex-wrap gap-x-8 gap-y-3">
          <p className="max-w-[70ch] flex-1 basis-72">NEET AI is an independent practice tool. It is not affiliated with the National Testing Agency or the National Medical Commission. Question text comes from third-party copies and coaching question banks, credited beside each question.</p>
          <Link href="/syllabus" className="hover:text-ink">Syllabus</Link>
          <Link href="/login" className="hover:text-ink">Sign in</Link>
        </div>
      </footer>
    </>
  );
}
