import { ArrowUpRight, FileText } from "lucide-react";
import { pdfUrl, type Tender } from "../api/client";

/** First column: dark thumbnail, bid id and a grey sub-line. */
export function BidCell({ tender, sub }: { tender: Tender; sub?: string | null }) {
  return (
    <div className="flex min-w-0 items-center gap-3">
      <span className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-ink text-white shadow-pill">
        <FileText size={15} strokeWidth={1.75} />
      </span>
      <div className="min-w-0">
        <p className="truncate font-medium">{tender.bid_id || "—"}</p>
        {sub && <p className="meta truncate">{sub}</p>}
      </div>
    </div>
  );
}

export function TenderActions({ tender, pdfFile, stacked = false }: { tender: Tender; pdfFile?: string; stacked?: boolean }) {
  return (
    <div className={`flex gap-1.5 ${stacked ? "flex-col items-start" : "items-center"}`} onClick={(event) => event.stopPropagation()}>
      {tender.bid_url ? (
        <a href={tender.bid_url} target="_blank" rel="noopener noreferrer" className="pill-secondary pill-sm">
          Open bid <ArrowUpRight size={12} />
        </a>
      ) : (
        <span className="meta">No link</span>
      )}
      {pdfFile && (
        <a href={pdfUrl(pdfFile)} target="_blank" rel="noopener noreferrer" className="pill-secondary pill-sm" title={pdfFile}>
          View PDF
        </a>
      )}
    </div>
  );
}

/** GeM date-time on two lines: "28-10-2026" over a muted "5:00 PM". */
export function DateCell({ value }: { value?: string | null }) {
  if (!value) return <span className="text-muted">—</span>;
  const [date, ...time] = value.trim().split(/\s+/);
  return (
    <span className="block whitespace-nowrap leading-tight">
      {date}
      {time.length > 0 && <span className="meta block">{time.join(" ")}</span>}
    </span>
  );
}

export function Truncated({ value, className = "max-w-[320px]" }: { value?: string | null; className?: string }) {
  if (!value) return <span className="text-muted">—</span>;
  return (
    <span className={`block truncate ${className}`} title={value}>
      {value}
    </span>
  );
}
