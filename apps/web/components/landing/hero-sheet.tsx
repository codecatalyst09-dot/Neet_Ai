"use client";

import { motion, useMotionValueEvent, useScroll, useSpring, useTransform } from "motion/react";
import { useCallback, useEffect, useRef, useState } from "react";
import counts from "@/components/landing/sheet-counts.json";
import { ButtonLink } from "@/components/ui";
import { springs } from "@/lib/motion";
import { useStill } from "@/lib/use-still";

const LAST = counts.length - 1;
const RATIO = 16 / 9;
const src = (i: number, small: boolean) => `/art/sheet/${small ? "s" : "l"}/${String(i).padStart(3, "0")}.webp`;
const mix = (a: number, b: number, t: number) => a + (b - a) * t;

const HORIZON = 0.53; // how far down the first frame the far edge of the sheet is

/** Where a frame sits: cropped close-up at the start, the whole sheet at the end. `.hero-poster` in globals.css repeats the start. */
function place(w: number, h: number, t: number) {
  const close = Math.max(w * 1.02, h * RATIO * (w < 700 ? 0.92 : 1.02)); // wide screens show the top edge, so the pen must run off it
  const whole = Math.min(w * 1.04, h * RATIO * 0.86);
  // the frame's lower edge cuts through the sheet until frame 42, so it stays against the bottom of the screen until then
  const k = Math.min(1, Math.max(0, (t - 0.6) / 0.4));
  const u = k * k * (3 - 2 * k);
  const width = mix(close, whole, u);
  const height = width / RATIO;
  // the headline ends here, so the sheet begins below it
  const text = h < 760 ? 335 : 455;
  const top = w < 700 ? h - (close / RATIO) : Math.min(0, Math.max(h - close / RATIO, text - (close / RATIO) * HORIZON));
  return { x: mix((w - width) * (w < 700 ? 0.7 : 0.5), (w - width) / 2, u), y: mix(mix(top, h - close / RATIO, Math.min(1, t / 0.4)), Math.min((h - height) / 2, h - 150 - height * 0.875), u), width, height };
}

/**
 * The answer sheet fills as the page scrolls. Frames are Blender renders drawn on a canvas; the first is a normal
 * image, so the page looks right before any script runs. With reduced motion there is no long scroll, only the picture.
 */
export function HeroSheet() {
  const track = useRef<HTMLElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const frames = useRef<HTMLImageElement[]>([]);
  const at = useRef(0);
  const still = useStill();
  const [ready, setReady] = useState(false);
  const { scrollYProgress } = useScroll({ target: track, offset: ["start start", "end end"] });
  const p = useSpring(scrollYProgress, springs.follow);

  const draw = useCallback((t: number) => {
    at.current = t;
    const c = canvas.current;
    const g = c?.getContext("2d");
    if (!c || !g) return;
    const f = Math.min(1, t / 0.86) * LAST;
    let i = Math.round(f);
    while (i > 0 && !frames.current[i]?.naturalWidth) i--; // not downloaded yet: the closest earlier one
    const img = frames.current[i];
    if (!img?.naturalWidth) return;
    const dpr = Math.min(devicePixelRatio, 1.5);
    const [w, h] = [c.clientWidth, c.clientHeight];
    if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
    const b = place(w, h, f / LAST);
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    g.drawImage(img, b.x, b.y, b.width, b.height);
  }, []);

  useEffect(() => {
    if (still) return;
    let live = true;
    const small = innerWidth < 700;
    const load = (i: number) => new Promise<void>((done) => {
      const img = new window.Image();
      img.decoding = "async";
      img.onload = img.onerror = () => done();
      img.src = src(i, small);
      frames.current[i] = img;
    });
    void (async () => {
      await load(0);
      if (!live) return;
      draw(at.current);
      setReady(true);
      // every eighth frame first, so a fast scroll already has something close to show
      // phones skip every second frame, and data saver keeps only every fourth, to go easy on mobile data
      const saver = (navigator as Navigator & { connection?: { saveData?: boolean } }).connection?.saveData;
      const steps = saver ? [8, 4] : small ? [8, 4, 2] : [8, 4, 2, 1];
      const order = steps.flatMap((s) => Array.from({ length: Math.ceil(counts.length / s) }, (_, k) => k * s)).concat(LAST).filter((i, k, a) => i && a.indexOf(i) === k);
      for (let k = 0; k < order.length && live; k += 6) {
        await Promise.all(order.slice(k, k + 6).map(load));
        draw(at.current);
      }
    })();
    const onSize = () => draw(at.current);
    addEventListener("resize", onSize);
    return () => { live = false; removeEventListener("resize", onSize); };
  }, [draw, still]);
  useMotionValueEvent(p, "change", draw);

  const introY = useTransform(p, [0, 0.22], [0, -90]);
  const intro = useTransform(p, [0, 0.16], [1, 0]);
  const introOff = useTransform(p, (v) => (v > 0.16 ? "hidden" : "visible"));
  const filled = useTransform(p, (v) => String(counts[Math.round(Math.min(1, v / 0.86) * LAST)]));
  const counter = useTransform(p, [0.12, 0.2, 0.8, 0.86], [0, 1, 1, 0]);
  const outro = useTransform(p, [0.84, 0.93], [0, 1]);
  const outroY = useTransform(p, [0.84, 0.95], [30, 0]);

  return (
    <section ref={track} className={still ? "relative" : "relative h-[340svh]"} aria-label="Introduction">
      <div className="hero-stage sticky top-0 h-svh min-h-[36rem] overflow-hidden">
        {/* eslint-disable-next-line @next/next/no-img-element -- must match the canvas frame exactly */}
        <img src="/art/sheet/l/000.webp" alt="" fetchPriority="high"
          className="hero-poster" style={{ visibility: ready ? "hidden" : undefined }} />
        <canvas ref={canvas} aria-hidden className="absolute inset-0 size-full" />

        <motion.div style={{ opacity: intro, y: introY, visibility: introOff }} className="absolute inset-x-0 top-0 mx-auto max-w-6xl px-4 pt-28 sm:px-8 lg:pt-32 short:pt-22">
          <div className="enter">
            <h1 className="max-w-[21ch] text-[2.7rem] leading-[1.04] font-semibold tracking-[-0.035em] sm:text-7xl short:text-[3.4rem]">Practise on the papers NEET really set</h1>
            <p className="mt-5 max-w-[44ch] text-lg short:mt-3 text-muted short:max-w-[60ch] short:text-base">Full 180-question mocks from past papers and coaching question banks, kept to the current syllabus and marked the way the exam is.</p>
            <div className="mt-8 flex flex-wrap gap-3 short:mt-5">
              <ButtonLink href="/tests/new?kind=full" variant="primary" size="lg">Take a full mock</ButtonLink>
              <ButtonLink href="/papers" size="lg">Browse past papers</ButtonLink>
            </div>
          </div>
        </motion.div>

        {!still && (
          <>
            <motion.p aria-hidden style={{ opacity: counter }} className="absolute inset-x-0 bottom-6 mx-auto w-fit rounded-full bg-surface px-7 py-3 font-display text-3xl font-semibold tracking-tight tabular-nums shadow-lift-2 sm:bottom-8 sm:px-9 sm:text-5xl">
              <motion.span className="inline-block min-w-[3ch] text-right">{filled}</motion.span><span className="font-medium text-muted"> / 180</span>
            </motion.p>
            <motion.div style={{ opacity: outro, y: outroY }} className="absolute inset-x-0 bottom-0 mx-auto max-w-6xl px-4 pb-6 text-center sm:px-8 sm:pb-10">
              <Shape />
            </motion.div>
          </>
        )}
      </div>
      {still && <div className="mx-auto max-w-6xl px-4 py-10 text-center sm:px-8"><Shape /></div>}
    </section>
  );
}

function Shape() {
  return (
    <>
      <h2 className="text-2xl font-semibold sm:text-4xl">180 questions, three hours, 720 marks</h2>
      <ul className="mt-3 flex flex-wrap justify-center gap-x-6 gap-y-1 sm:text-lg">
        {[["Physics", 45], ["Chemistry", 45], ["Biology", 90]].map(([name, n]) => (
          <li key={name} className="flex items-center gap-2"><span aria-hidden className="size-3 rounded-full" style={{ background: `var(--${String(name).toLowerCase()})` }} />{name} <b>{n}</b></li>
        ))}
      </ul>
    </>
  );
}
