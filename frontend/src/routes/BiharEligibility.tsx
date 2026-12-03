import { ArrowUpRight, ClipboardList, Download, FileSearch, ListChecks, ScanSearch, ShieldCheck } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { apiUrl, useBiharEligibility, useBiharStatus, useReloadBiharWhenJobsFinish, type BiharExtras, type MatchResult } from "../api/client";
import { Card } from "../components/Card";
import { Chip, RecommendationChip, StageChip } from "../components/Chip";
import { filterByStage, StageFilter, type StageFilterValue } from "../components/StageFilter";
import { daysLeftColumn } from "../components/DaysLeft";
import { DataTable, type Column } from "../components/DataTable";
import { VerdictChip } from "../components/DiagnosticReport";
import { Drawer } from "../components/Drawer";
import { Callout, EmptyState, PageHeader, SkeletonBlock, Warnings } from "../components/Feedback";
import { decide, stageOf, STAGE_LABEL } from "../lib/decision";
import { formatIso, humanize } from "../lib/format";
import { EvidenceDetail, ReportKpis } from "./Eligibility";
import { BiharNotConfigured, BiharPipelineButton, BiharRunButton } from "./BiharTenders";

type BiharRow = MatchResult & BiharExtras;

/** Bihar-only details shown under the shared evidence drawer: keywords, payments and the documents the portal lists. */
function BiharExtrasCard({ row }: { row: BiharRow }) {
  const keywords = row.bihar_matched_keywords ?? [];
  const attachments = row.bihar_attachments ?? [];
  const payments = row.bihar_payments ?? [];
  return (
    <Card title="Bihar portal details" icon={FileSearch} hover={false}>
      <div className="space-y-5">
        <div>
          <p className="field-label">Department</p>
          <p className="text-[13px]">{[row.bihar_department, row.bihar_organisation].filter(Boolean).join(" · ") || "—"}</p>
        </div>
        <div>
          <p className="field-label">Matched keywords (applied by the portal's own search)</p>
          {keywords.length === 0 ? <p className="meta">None recorded.</p> : <div className="flex flex-wrap gap-1.5">{keywords.map((keyword) => <Chip key={keyword} tone="positive">{keyword}</Chip>)}</div>}
        </div>
        <div>
          <p className="field-label">Payments on the portal</p>
          {payments.length === 0 ? (
            <p className="meta">No payment details listed.</p>
          ) : (
            <ul className="divide-y divide-hairline">
              {payments.map((payment, index) => (
                <li key={index} className="py-2 text-[13px]">
                  <span className="font-medium">{String(payment.payment_type ?? "Payment")}</span> · ₹{String(payment.amount ?? "—")}
                  <span className="meta"> · exemption {String(payment.exemption_allowed_disallowed ?? "—")}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <p className="field-label">Documents listed by the portal</p>
          {attachments.length === 0 ? <p className="meta">No documents listed.</p> : (
            <ul className="divide-y divide-hairline">
              {attachments.map((doc, index) => <li key={`${doc.filename}-${index}`} className="py-2 text-[13px] break-words">{doc.filename || doc.label}</li>)}
            </ul>
          )}
          <p className="meta mt-2">Not downloaded: matching used the tender data shown on the portal's View page.</p>
        </div>
      </div>
    </Card>
  );
}

export default function BiharEligibility() {
  useReloadBiharWhenJobsFinish();
  const status = useBiharStatus();
  const { data, isLoading, error } = useBiharEligibility();
  const [openId, setOpenId] = useState<string | null>(null);
  const [verdictFilter, setVerdictFilter] = useState<"all" | "selected" | "rejected">("all");
  const [stageFilter, setStageFilter] = useState<StageFilterValue>("all");

  const configured = status.data?.configured !== false;
  const results = useMemo(() => (data?.exists ? (data.results.filter((row) => Object.keys(row).length > 0) as BiharRow[]) : []), [data]);
  const counts = useMemo(() => {
    const rejected = results.filter((row) => decide(row).verdict === "rejected").length;
    return { all: results.length, rejected, selected: results.length - rejected };
  }, [results]);
  const shown = useMemo(
    () => filterByStage(verdictFilter === "all" ? results : results.filter((row) => decide(row).verdict === verdictFilter), stageFilter),
    [results, verdictFilter, stageFilter],
  );
  const keyOf = (row: BiharRow) => String(row.bihar_tender_id ?? row.bid_id ?? "");
  const detail = results.find((row) => keyOf(row) === openId) ?? null;

  const columns: Column<BiharRow>[] = [
    {
      key: "bid_id",
      header: "Tender",
      render: (row) => (
        <div className="assessment-tender">
          <p className="font-medium" title={row.bid_id ?? undefined}>{row.bid_id ?? "—"}</p>
          <p className="text-[12px] text-muted" title={row.item_description ?? undefined}>{row.item_description || "Description not recorded"}</p>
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
    { key: "closing", header: "Closing", width: 140, render: (row) => <span className="whitespace-nowrap text-[13px]">{formatIso(row.bihar_submission_deadline) ?? "—"}</span>, sortValue: (row) => (row.bihar_submission_deadline ? Date.parse(row.bihar_submission_deadline) : null) },
    { key: "pdf_text_status", header: "Tender text", width: 110, render: (row) => <span className="meta block truncate" title={row.pdf_text_status ? humanize(row.pdf_text_status) : undefined}>{row.pdf_text_status ? humanize(row.pdf_text_status) : "—"}</span>, sortValue: (row) => row.pdf_text_status ?? null },
  ];

  return (
    <>
      <PageHeader title="Bihar eligibility" subtitle="How well each Bihar tender fits your saved company profile, using the same matcher as GeM and GAIL" />
      {!configured && <BiharNotConfigured biharRoot={status.data?.biharRoot} />}
      {configured && error && <Callout tone="error">{error.message}</Callout>}
      {configured && isLoading && <SkeletonBlock className="h-[420px] rounded-card" />}
      {configured && data && (
        <div className="space-y-5">
          <Warnings warnings={data.warnings} />
          <Callout tone="info">
            Bihar tenders are scored by the same matcher and company profile as GeM and GAIL tenders, using the tender data on the portal's View page (payments, required documents, terms). Tender PDFs are
            not downloaded, so a condition that appears only inside a PDF shows as not verified. This is a screening aid, not a legal eligibility decision.
          </Callout>

          {!data.profileReady ? (
            <EmptyState icon={ShieldCheck} title="Save a complete Company Profile first." action={<Link to="/profile" className="pill-primary">Open Company Profile <ArrowUpRight size={14} /></Link>} />
          ) : !data.tendersExist ? (
            <EmptyState icon={FileSearch} title="No Bihar tender data found. Run the Bihar crawler first." action={<BiharPipelineButton label="Run Bihar crawler + matching" />} />
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <BiharRunButton job="bihar_matcher" label="Run Bihar matching" variant="primary" leading={ScanSearch} />
                {data.exists && (
                  <a href={apiUrl("/api/bihar/eligibility/download")} className="pill-secondary" download="bihar_eligibility_results.json">
                    <Download size={14} /> Download JSON
                  </a>
                )}
              </div>

              {results.length === 0 ? (
                <EmptyState icon={ScanSearch} title="No Bihar matching report yet" action={<BiharRunButton job="bihar_matcher" label="Run Bihar matching" variant="primary" leading={ScanSearch} />}>
                  Click ‘Run Bihar matching’ after the Bihar crawler has collected tenders.
                </EmptyState>
              ) : (
                <>
                  <ReportKpis report={data.report} />
                  <Card title="Results" icon={ListChecks} hover={false} actions={<span className="meta"><ClipboardList size={12} className="mr-1 inline" />Click a row to inspect its evidence</span>}>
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
                    <DataTable columns={[...columns, daysLeftColumn<BiharRow>()]} rows={shown} rowKey={keyOf} onRowClick={(row) => setOpenId(keyOf(row))} activeKey={openId} pageSize={10} compact minWidth={820} />
                  </Card>
                </>
              )}
            </>
          )}
        </div>
      )}

      <Drawer open={detail !== null} onClose={() => setOpenId(null)} title={detail?.bid_id ?? ""} subtitle={detail?.item_description}>
        {detail && (
          <>
            <EvidenceDetail row={detail} />
            <BiharExtrasCard row={detail} />
          </>
        )}
      </Drawer>
    </>
  );
}
