import { ArrowUpRight, Download } from "lucide-react";
import { useState } from "react";
import { gailDocumentUrl, pdfUrl, type GailExtras, type MatchResult } from "../api/client";

export function TenderBidSummary({ row, portal, filename }: { row: MatchResult & GailExtras; portal: "gem" | "gail"; filename?: string }) {
  const [downloading, setDownloading] = useState(false);
  const [error, setError] = useState("");
  const document = row.gail_documents?.find(doc => doc.category === "tender" && doc.available && doc.filename);
  const file = portal === "gail" ? document?.filename : filename;
  const href = file ? portal === "gail" ? row.gail_tender_id ? gailDocumentUrl(row.gail_tender_id, "tender", file) : undefined : pdfUrl(file) : undefined;

  async function download() {
    if (!href || !file) return;
    setDownloading(true);
    setError("");
    try {
      const response = await fetch(href);
      if (!response.ok) throw new Error("Bid PDF could not be downloaded. Please try again.");
      const url = URL.createObjectURL(await response.blob());
      const link = window.document.createElement("a");
      link.href = url;
      link.download = file;
      window.document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch {
      setError("Bid PDF could not be downloaded. Please try again.");
    } finally {
      setDownloading(false);
    }
  }

  return (
    <section aria-label="Tender summary" className="rounded-2xl border border-hairline bg-white px-4 py-3">
      <p className="text-[11px] font-medium uppercase tracking-wide text-muted">Tender ID</p>
      <p className="break-words text-[13px] font-semibold">{row.bid_id || row.gail_reference_no || row.gail_tender_id || "Not recorded"}</p>
      <p className="mt-1 line-clamp-2 text-[13px] text-muted" title={row.item_description || undefined}>{row.item_description || "Tender name not recorded"}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        {href ? <a href={href} target="_blank" rel="noopener noreferrer" className="pill-secondary pill-sm">View bid PDF <ArrowUpRight size={13} /></a> : <button type="button" className="pill-secondary pill-sm" disabled>View bid PDF <ArrowUpRight size={13} /></button>}
        <button type="button" className="pill-primary pill-sm" disabled={!href || downloading} onClick={() => void download()}><Download size={13} />{downloading ? "Downloading…" : "Download bid PDF"}</button>
      </div>
      {!href && <p className="meta mt-2">Bid PDF has not been downloaded yet.</p>}
      {error && <p role="alert" className="meta mt-2 text-red-700">{error}</p>}
    </section>
  );
}
