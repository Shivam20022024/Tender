import { ArrowUpRight, ClipboardList, Download, FileSearch, ListChecks, Quote, ScanSearch, ShieldCheck } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useGailEligibility, useGailStatus, useReloadGailWhenJobsFinish, type GailCorrigendum, type GailExtras, type MatchResult } from "../api/client";
import { Card } from "../components/Card";
import { Chip, RecommendationChip, StageChip } from "../components/Chip";
import { filterByStage, StageFilter, type StageFilterValue } from "../components/StageFilter";
import { DataTable, type Column } from "../components/DataTable";
import { DiagnosticReport, VerdictChip } from "../components/DiagnosticReport";
import { Drawer } from "../components/Drawer";
import { DownloadReportButton } from "../components/DownloadReportButton";
import { TenderBidSummary } from "../components/TenderBidSummary";
import { Callout, EmptyState, PageHeader, SkeletonBlock, Warnings } from "../components/Feedback";
import { decide, stageOf, STAGE_LABEL } from "../lib/decision";
import { formatIso, humanize } from "../lib/format";
import { EvidenceDetail, ReportKpis } from "./Eligibility";
import { GailDocumentRow, GailNotConfigured, GailPipelineButton, GailRunButton } from "./GailTenders";

type GailRow = MatchResult & GailExtras;

/** GAIL-only details shown under the shared evidence drawer: documents, corrigenda and extracted evidence. */
function GailExtrasCard({ row }: { row: GailRow }) {
  const tenderId = String(row.gail_tender_id ?? "");
  const documents = row.gail_documents ?? [];
  const corrigenda = (row.gail_corrigenda ?? []) as GailCorrigendum[];
  const evidence = Object.entries(row.gail_evidence ?? {}).filter(([, items]) => items.length > 0);
  const tenderDocs = documents.filter((doc) => doc.category === "tender");
  return (
    <Card title="GAIL documents, corrigenda & evidence" icon={FileSearch} hover={false}>
      <div className="space-y-5">
        {row.keyword_match && (
          <div>
            <p className="field-label">Keyword match</p>
            {row.keyword_match.matched === true ? (
              <div className="space-y-0.5 text-[13px]">
                <p>
                  <Chip tone="positive">{row.keyword_match.keyword}</Chip> <span className="meta">via {row.keyword_match.method} in {row.keyword_match.field}</span>
                </p>
                {row.keyword_match.text && <p className="meta break-words">{row.keyword_match.text}</p>}
              </div>
            ) : row.keyword_match.matched === false ? (
              <p className="meta break-words">No keyword matched the service type (keywords: {(row.keyword_match.keywords_checked ?? []).join(", ") || "none"}).</p>
            ) : (
              <p className="meta">Keyword gate skipped: no keywords configured.</p>
            )}
          </div>
        )}

        <div>
          <p className="field-label">Tender documents</p>
          {tenderDocs.length === 0 ? (
            <p className="meta">No tender documents listed.</p>
          ) : (
            <ul className="divide-y divide-hairline">
              {tenderDocs.map((doc, i) => (
                <GailDocumentRow key={`${doc.filename}-${i}`} tenderId={tenderId} doc={doc} />
              ))}
            </ul>
          )}
        </div>

        <div>
          <p className="field-label">Corrigenda</p>
          {corrigenda.length === 0 ? (
            <p className="meta">No corrigenda for this tender.</p>
          ) : (
            <ul className="divide-y divide-hairline">
              {corrigenda.map((entry, i) => (
                <li key={`${entry.seq}-${i}`} className="py-3 text-[13px]">
                  <p className="font-medium">
                    Corrigendum {entry.seq ?? i + 1} · {entry.date_iso ? formatIso(entry.date_iso) : entry.date_raw ?? "date unknown"}
                  </p>
                  {entry.subject && <p className="meta mt-0.5 break-words">{entry.subject}</p>}
                  <ul className="mt-1 divide-y divide-hairline">
                    {(entry.documents ?? []).map((doc, j) => (
                      <GailDocumentRow key={`${doc.filename}-${j}`} tenderId={tenderId} doc={doc} />
                    ))}
                  </ul>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div>
          <p className="field-label">Extracted evidence</p>
          {evidence.length === 0 ? (
            <p className="meta">No evidence snippets were extracted for this tender.</p>
          ) : (
            <div className="space-y-4">
              {evidence.map(([category, items]) => (
                <div key={category}>
                  <p className="mb-1.5 flex items-center gap-1.5 text-[13px] font-medium capitalize">
                    <Quote size={12} className="text-muted" />
                    {humanize(category)}
                    <Chip tone="neutral">{items.length}</Chip>
                  </p>
                  <ul className="space-y-2">
                    {items.map((item, i) => (
                      <li key={i} className="rounded-xl border border-hairline bg-white/70 px-3 py-2 text-[13px]">
                        <p className="whitespace-pre-line break-words">{String(item.evidence ?? "").replace(/\n\s*/g, " ").trim()}</p>
                        <p className="meta mt-1 break-words">
                          {item.document ?? "document"}
                          {item.page_number ? ` · page ${item.page_number}` : ""}
                        </p>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </Card>
  );
}

export default function GailEligibility() {
  useReloadGailWhenJobsFinish();
  const status = useGailStatus();
  const { data, isLoading, error } = useGailEligibility();
  const [openId, setOpenId] = useState<string | null>(null);
  const [showReport, setShowReport] = useState(false);
  const [verdictFilter, setVerdictFilter] = useState<"all" | "selected" | "rejected">("all");
  const [keywordFilter, setKeywordFilter] = useState<"all" | "matched" | "not_matched">("all");
  const [stageFilter, setStageFilter] = useState<StageFilterValue>("all");

  const configured = status.data?.configured !== false;
  const results = useMemo(() => (data?.exists ? (data.results.filter((row) => Object.keys(row).length > 0) as GailRow[]) : []), [data]);
  const counts = useMemo(() => {
    const rejected = results.filter((row) => decide(row).verdict === "rejected").length;
    return { all: results.length, rejected, selected: results.length - rejected };
  }, [results]);
  const keywordCounts = useMemo(
    () => ({ all: results.length, matched: results.filter((row) => row.keyword_match?.matched === true).length, not_matched: results.filter((row) => row.keyword_match?.matched === false).length }),
    [results],
  );
  const shown = useMemo(() => {
    const byVerdict = filterByStage(verdictFilter === "all" ? results : results.filter((row) => decide(row).verdict === verdictFilter), stageFilter);
    if (keywordFilter === "all") return byVerdict;
    return byVerdict.filter((row) => row.keyword_match?.matched === (keywordFilter === "matched"));
  }, [results, verdictFilter, keywordFilter, stageFilter]);
  const detail = results.find((row) => String(row.gail_tender_id ?? row.bid_id ?? "") === openId) ?? null;
  const keyOf = (row: GailRow) => String(row.gail_tender_id ?? row.bid_id ?? "");

  const columns: Column<GailRow>[] = [
    {
      key: "bid_id",
      header: "Tender",
      render: (row) => (
        <div className="assessment-tender">
          <p className="font-medium" title={row.bid_id ?? undefined}>{row.bid_id ?? "—"}</p>
          <p className="text-[12px] text-muted" title={row.item_description ?? undefined}>{row.item_description || "Description not recorded"}</p>
          {row.also_on_gem && <Chip tone="progress">Also on GeM</Chip>}
        </div>
      ),
      sortValue: (row) => row.bid_id ?? null,
    },
    {
      key: "stage",
      header: "Stage",
      width: 110,
      render: (row) => <StageChip stage={stageOf(row)} title={row.prequalification?.reason} />,
      sortValue: (row) => {
        const stage = stageOf(row);
        return stage ? STAGE_LABEL[stage] : null;
      },
    },
    { key: "verdict", header: "Decision", width: 82, render: (row) => <VerdictChip verdict={decide(row).verdict} />, sortValue: (row) => decide(row).verdict },
    {
      key: "recommendation",
      header: <span title="Recommendation">Recommend.</span>,
      width: 120,
      render: (row) => <RecommendationChip value={row.recommendation?.recommendation} compact />,
      sortValue: (row) => row.recommendation?.recommendation ?? null,
    },
    {
      key: "keyword_match",
      header: "Keyword",
      width: 90,
      render: (row) =>
        row.keyword_match?.matched === true ? (
          <Chip tone="positive" className="block truncate" title={`${row.keyword_match.keyword}: ${row.keyword_match.method ?? ""} in ${row.keyword_match.field ?? ""}`}>{row.keyword_match.keyword}</Chip>
        ) : row.keyword_match?.matched === false ? (
          <Chip tone="danger">No match</Chip>
        ) : (
          <span className="text-muted">—</span>
        ),
      sortValue: (row) => (row.keyword_match?.matched === true ? 1 : row.keyword_match?.matched === false ? 0 : -1),
    },
    { key: "pdf_text_status", header: "PDF text", width: 72, render: (row) => <span className="meta block truncate" title={row.pdf_text_status ? humanize(row.pdf_text_status) : undefined}>{row.pdf_text_status ? humanize(row.pdf_text_status) : "—"}</span> },
    { key: "report", header: "REPORT", width: 64, render: (row) => <DownloadReportButton row={row} portal="gail" report={data?.report ?? {}} /> },
  ];

  return (
    <>
      <PageHeader title="GAIL eligibility" subtitle="How well each GAIL tender fits your saved company profile, using the same matcher as GeM" />
      {!configured && <GailNotConfigured gailRoot={status.data?.gailRoot} />}
      {configured && error && <Callout tone="error">{error.message}</Callout>}
      {configured && isLoading && <SkeletonBlock className="h-[420px] rounded-card" />}
      {configured && data && (
        <div className="space-y-5">
          <Warnings warnings={data.warnings} />
          <Callout tone="info">
            GAIL tenders are scored by the same matcher and company profile as GeM tenders. This is a transparent screening aid, not a legal eligibility decision. Verify every
            condition in the official tender documents.
          </Callout>

          {!data.profileReady ? (
            <EmptyState icon={ShieldCheck} title="Save a complete Company Profile first." action={<Link to="/profile" className="pill-primary">Open Company Profile <ArrowUpRight size={14} /></Link>} />
          ) : !data.tendersExist ? (
            <EmptyState icon={FileSearch} title="No GAIL tender data found. Run the GAIL crawler first." action={<GailPipelineButton label="Run GAIL crawler, documents + matching" />} />
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <GailRunButton job="gail_matcher" label="Run GAIL matching" variant="primary" leading={ScanSearch} />
                {results.length > 0 && (
                  <button type="button" className="pill-secondary" onClick={() => setShowReport(true)}>
                    <ClipboardList size={14} /> Diagnostic report
                  </button>
                )}
                {data.exists && (
                  <a href="/api/gail/eligibility/download" className="pill-secondary" download="gail_eligibility_results.json">
                    <Download size={14} /> Download JSON
                  </a>
                )}
              </div>

              {results.length === 0 ? (
                <EmptyState icon={ScanSearch} title="No GAIL matching report yet" action={<GailRunButton job="gail_matcher" label="Run GAIL matching" variant="primary" leading={ScanSearch} />}>
                  Click ‘Run GAIL matching’ after the GAIL crawler has collected tenders and extracted their documents.
                </EmptyState>
              ) : (
                <>
                  <ReportKpis report={data.report} />
                  <Card title="Results" icon={ListChecks} hover={false} actions={<span className="meta">Click a row to inspect its evidence</span>}>
                    <div className="mb-4 flex flex-wrap gap-1.5" role="group" aria-label="Filter by decision">
                      {(["all", "selected", "rejected"] as const).map((key) => (
                        <button
                          key={key}
                          type="button"
                          aria-pressed={verdictFilter === key}
                          onClick={() => setVerdictFilter(key)}
                          className={`chip border capitalize transition ${verdictFilter === key ? "border-purple/40 bg-purple-pale text-purple-ink" : "border-hairline bg-white text-ink/75 hover:border-black/15"}`}
                        >
                          {key} ({counts[key]})
                        </button>
                      ))}
                    </div>
                    <StageFilter rows={results} value={stageFilter} onChange={setStageFilter} />
                    {results.some((row) => row.keyword_match) && (
                      <div className="mb-4 flex flex-wrap gap-1.5" role="group" aria-label="Filter by keyword match">
                        {(["all", "matched", "not_matched"] as const).map((key) => (
                          <button
                            key={key}
                            type="button"
                            aria-pressed={keywordFilter === key}
                            onClick={() => setKeywordFilter(key)}
                            className={`chip border transition ${keywordFilter === key ? "border-purple/40 bg-purple-pale text-purple-ink" : "border-hairline bg-white text-ink/75 hover:border-black/15"}`}
                          >
                            Keyword: {key === "not_matched" ? "not matched" : key} ({keywordCounts[key]})
                          </button>
                        ))}
                      </div>
                    )}
                    <DataTable columns={columns} rows={shown} rowKey={keyOf} onRowClick={(row) => setOpenId(keyOf(row))} activeKey={openId} pageSize={10} compact minWidth={920} />
                  </Card>
                </>
              )}
            </>
          )}
        </div>
      )}

      <Drawer open={showReport} onClose={() => setShowReport(false)} title="Diagnostic report" subtitle="Why each GAIL tender was selected or rejected">
        <DiagnosticReport rows={results} company={data?.report.company_name} generatedAt={data?.report.generated_at} portal="gail" />
      </Drawer>

      <Drawer open={detail !== null} onClose={() => setOpenId(null)} title={detail?.bid_id ?? ""} subtitle={detail?.item_description}>
        {detail && (
          <>
            <TenderBidSummary key={detail.gail_tender_id ?? detail.bid_id} row={detail} portal="gail" />
            <EvidenceDetail row={detail} />
            <GailExtrasCard row={detail} />
          </>
        )}
      </Drawer>
    </>
  );
}
