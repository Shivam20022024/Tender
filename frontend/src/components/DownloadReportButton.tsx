import { FileDown, Loader2 } from "lucide-react";
import { useEffect, useId, useLayoutEffect, useRef, useState, type MouseEvent } from "react";
import { createPortal } from "react-dom";
import type { EligibilityReport, GailExtras, MatchResult } from "../api/client";
import { buildTenderReportModel, findStoredAssessment, safeReportFilename, type ReportPortal } from "../reports/tenderReportModel";
import { useToast } from "./Toast";

interface Props {
  row: MatchResult & Partial<GailExtras>;
  portal: ReportPortal;
  report: Pick<EligibilityReport, "company_name" | "generated_at" | "method">;
}

/** Discovery lists may expose an export only when a unique stored assessment matches its portal ID. */
export function StoredAssessmentReportButton({ assessments, tenderId, portal, report }: {
  assessments: readonly (MatchResult & Partial<GailExtras>)[];
  tenderId?: string | null;
  portal: ReportPortal;
  report: Props["report"];
}) {
  const row = findStoredAssessment(assessments, portal, tenderId);
  return row ? <DownloadReportButton row={row} portal={portal} report={report} /> : null;
}

export function DownloadReportButton({ row, portal, report }: Props) {
  const [busy, setBusy] = useState(false);
  const [tooltip, setTooltip] = useState<{ left: number; top: number } | null>(null);
  const tooltipId = useId();
  const tooltipRef = useRef<HTMLSpanElement>(null);
  const inFlight = useRef(false);
  const mounted = useRef(true);
  const toast = useToast();
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  const identity = portal === "gail" ? row.gail_tender_id || row.bid_id : row.bid_id;
  useLayoutEffect(() => {
    const bounds = tooltipRef.current?.getBoundingClientRect();
    if (!bounds || !tooltip) return;
    const offset = bounds.left < 8 ? 8 - bounds.left : bounds.right > window.innerWidth - 8 ? window.innerWidth - 8 - bounds.right : 0;
    if (Math.abs(offset) > 0.5) setTooltip({ ...tooltip, left: tooltip.left + offset });
  }, [tooltip]);
  const showTooltip = (button: HTMLButtonElement) => {
    const bounds = button.getBoundingClientRect();
    setTooltip({ left: Math.max(62, Math.min(window.innerWidth - 62, bounds.left + bounds.width / 2)), top: bounds.top > 42 ? bounds.top - 34 : bounds.bottom + 6 });
  };

  const download = async (event: MouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setTooltip(null);
    try {
      // Synchronous, allowlisted snapshot before the first await. No aggregate result or current profile is retained.
      const model = buildTenderReportModel({ row, portal, assessment: { company_name: report.company_name, generated_at: report.generated_at, method: report.method }, exportedAt: new Date().toISOString() });
      await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
      const { createTenderReportBlob } = await import("../reports/tenderReportPdf");
      const blob = await createTenderReportBlob(model);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = safeReportFilename(model);
      try { document.body.appendChild(link); link.click(); }
      finally { link.remove(); window.setTimeout(() => URL.revokeObjectURL(url), 30_000); }
      toast.push({ tone: "success", title: "Report download started", body: `${model.portal} · ${model.identity}` });
    } catch (error) {
      toast.push({ tone: "error", title: "PDF report could not be generated", body: `${error instanceof Error ? error.message : "The renderer could not create this document."} Retry Download Report; reload the page if the problem persists.` });
    } finally {
      inFlight.current = false;
      if (mounted.current) setBusy(false);
    }
  };

  return (
    <>
    <button
      type="button"
      className="report-download"
      aria-label={`Download Eligibility Report for ${identity || "this assessment"}`}
      aria-busy={busy}
      disabled={busy}
      title="Download Eligibility Report"
      aria-describedby={tooltip ? tooltipId : undefined}
      data-report-key={`${portal}:${identity ?? ""}`}
      onClick={(event) => { void download(event); }}
      onKeyDown={(event) => event.stopPropagation()}
      onMouseEnter={(event) => showTooltip(event.currentTarget)}
      onMouseLeave={() => setTooltip(null)}
      onFocus={(event) => showTooltip(event.currentTarget)}
      onBlur={() => setTooltip(null)}
    >
      {busy ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <FileDown size={16} aria-hidden="true" />}
      {busy && <span className="sr-only">Generating PDF…</span>}
    </button>
    {tooltip && createPortal(<span ref={tooltipRef} id={tooltipId} role="tooltip" className="report-download-tooltip" style={{ ...tooltip, width: "max-content", maxWidth: "calc(100vw - 16px)", whiteSpace: "normal" }}>Download Eligibility Report</span>, document.body)}
    </>
  );
}
