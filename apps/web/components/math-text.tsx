"use client";

import katex from "katex";
import { Fragment, memo, type ReactNode } from "react";

const cache = new Map<string, string>();

function tex(src: string, display: boolean): string {
  const key = (display ? "D" : "I") + src;
  let html = cache.get(key);
  if (html === undefined) {
    // trust stays off: \href, \htmlData and friends are refused, so model output cannot inject markup
    html = katex.renderToString(src, { displayMode: display, throwOnError: false, strict: "ignore", trust: false });
    if (cache.size > 4000) cache.clear();
    cache.set(key, html);
  }
  return html;
}

const INLINE = /(\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|\$(?:\\.|[^$\\])+\$|\\\([\s\S]+?\\\)|\*\*[^*]+\*\*|\[\[figure\]\]|\[\d+\])/g;

function inline(text: string, figure: () => ReactNode, cite?: (n: number) => ReactNode): ReactNode[] {
  return text.split(INLINE).map((part, i) => {
    if (i % 2 === 0) return <Fragment key={i}>{part}</Fragment>;
    if (part === "[[figure]]") return <Fragment key={i}>{figure()}</Fragment>;
    if (part.startsWith("**")) return <strong key={i} className="font-semibold">{inline(part.slice(2, -2), figure, cite)}</strong>;
    const ref = /^\[(\d+)\]$/.exec(part);
    if (ref) return <Fragment key={i}>{cite?.(Number(ref[1])) ?? part}</Fragment>;
    const display = part.startsWith("$$") || part.startsWith("\\[");
    const body = part.startsWith("$$") || part.startsWith("\\") ? part.slice(2, -2) : part.slice(1, -1);
    return <span key={i} className={display ? "scroll-x block" : undefined} dangerouslySetInnerHTML={{ __html: tex(body, display) }} />;
  });
}

const isRow = (l: string) => /^\s*\|.*\|\s*$/.test(l);
const cells = (l: string) => l.trim().slice(1, -1).split(/(?<!\\)\|/).map((c) => c.trim().replaceAll("\\|", "|"));
const isRule = (l: string) => cells(l).every((c) => /^:?-{2,}:?$/.test(c));

/**
 * Renders question text and assistant replies: paragraphs, $maths$, | tables |, **bold**, bullet and numbered lists,
 * [[figure]] slots and [n] citations. Everything else is plain text, never HTML.
 */
export const MathText = memo(function MathText({ text, figures = [], cite }: {
  text: string; figures?: string[]; cite?: (n: number) => ReactNode;
}) {
  let used = 0;
  // eslint-disable-next-line @next/next/no-img-element -- private, cookie-protected images of unknown size
  const image = (src: string) => <img key={src} src={src} alt="Figure for this question" loading="lazy" className="figure my-2 block" />;
  const figure = () => (used < figures.length ? image(figures[used++]) : null);
  const lines = text.split("\n");
  const out: ReactNode[] = [];
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (isRow(line)) {
      const rows: string[] = [];
      while (i < lines.length && isRow(lines[i])) rows.push(lines[i++]);
      i--;
      const head = rows.length > 1 && isRule(rows[1]);
      const body = rows.filter((r) => !isRule(r));
      out.push(
        <div key={i} className="scroll-x my-3">
          <table className="border-collapse text-[0.95em]">
            <tbody>
              {body.map((r, k) => (
                <tr key={k}>
                  {cells(r).map((c, j) => head && k === 0
                    ? <th key={j} className="border border-line-strong px-3 py-1.5 text-left font-semibold">{inline(c, figure, cite)}</th>
                    : <td key={j} className="border border-line-strong px-3 py-1.5 align-top">{inline(c, figure, cite)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
    } else if (/^#{1,4}\s/.test(line)) {
      out.push(<p key={i} className="mt-3 font-semibold">{inline(line.replace(/^#+\s/, ""), figure, cite)}</p>);
    } else if (/^\s*[-*•]\s+/.test(line)) {
      out.push(<p key={i} className="relative pl-5 before:absolute before:left-1.5 before:content-['•']">{inline(line.replace(/^\s*[-*•]\s+/, ""), figure, cite)}</p>);
    } else if (line.trim()) {
      out.push(<p key={i} className="my-1.5 first:mt-0 last:mb-0">{inline(line, figure, cite)}</p>);
    }
  }
  const rest = figures.slice(used).map(image); // figures the text does not place go after it
  return <>{out}{rest}</>;
});
