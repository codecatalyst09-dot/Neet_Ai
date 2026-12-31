import type { Citation } from "@neet/shared-types";

/** Only web links ever become links; a stored "javascript:" address would stay plain text. */
export const webUrl = (u: string | null) => (u && /^https?:\/\//i.test(u) ? u : null);

/** A past paper is named by its exam and question number. `full` adds whose copy it is and links to it, for administrators. */
export function SourceLine({ c, full }: { c: Citation; full?: boolean }) {
  const short = c.origin === "pyq" && !full;
  const url = short ? null : webUrl(c.url);
  const detail = short ? "" : [c.publisher && c.origin === "pyq" ? `copy by ${c.publisher}` : c.publisher, c.page && (c.origin === "pyq" || c.origin === "bank") ? `page ${c.page}` : null].filter(Boolean).join(", ");
  return <>{url ? <a href={url} target="_blank" rel="noreferrer noopener" className="font-medium underline underline-offset-4">{c.label}</a> : <span className="font-medium">{c.label}</span>}{detail && <span className="text-muted"> ({detail})</span>}</>;
}
