import { AlertTriangle, ArrowUpRight, ClipboardList, Download, FileSearch, Info, ListChecks, Quote, ScanSearch, ShieldCheck } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { apiUrl, useEligibility, type DeepAnalysis, type ExemptionBeneficiary, type ExemptionScope, type MatchResult, type PrequalStage, type Requirement } from "../api/client";
import { Card } from "../components/Card";
import { Chip, RecommendationChip, requirementTone, StageChip } from "../components/Chip";
import { filterByStage, StageFilter, type StageFilterValue } from "../components/StageFilter";
import { daysLeftColumn } from "../components/DaysLeft";
import { DataTable, type Column } from "../components/DataTable";
import { DecisionBlock, DiagnosticReport, groupByTier, hasTiers, VerdictChip } from "../components/DiagnosticReport";
import { Drawer } from "../components/Drawer";
import { DownloadReportButton } from "../components/DownloadReportButton";
import { Callout, EmptyState, PageHeader, SkeletonBlock, Warnings } from "../components/Feedback";
import { RunButton } from "../components/RunButton";
import { decide, stageOf, STAGE_LABEL, STAGES } from "../lib/decision";
import { formatIso, humanize, toNumber } from "../lib/format";

export default function Eligibility() {
  const { data, isLoading, error } = useEligibility();
  const [openBid, setOpenBid] = useState<string | null>(null);
  const [showReport, setShowReport] = useState(false);
  const [verdictFilter, setVerdictFilter] = useState<"all" | "selected" | "rejected">("all");
  const [stageFilter, setStageFilter] = useState<StageFilterValue>("all");

  // records() turns an empty report ({}) into [{}]; skip rows with no fields.
  const results = useMemo(() => (data?.exists ? data.results.filter((row) => Object.keys(row).length > 0) : []), [data]);
  const counts = useMemo(() => {
    const rejected = results.filter((row) => decide(row).verdict === "rejected").length;
    return { all: results.length, rejected, selected: results.length - rejected };
  }, [results]);
  const shown = useMemo(
    () => filterByStage(verdictFilter === "all" ? results : results.filter((row) => decide(row).verdict === verdictFilter), stageFilter),
    [results, verdictFilter, stageFilter],
  );
  const detail = results.find((row) => String(row.bid_id ?? "") === openBid) ?? null;

  const columns: Column<MatchResult>[] = [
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
    {
      key: "verdict",
      header: "Decision",
      width: 82,
      render: (row) => <VerdictChip verdict={decide(row).verdict} />,
      sortValue: (row) => decide(row).verdict,
    },
    {
      key: "recommendation",
      header: <span title="Recommendation">Recommend.</span>,
      width: 120,
      render: (row) => <RecommendationChip value={row.recommendation?.recommendation} compact />,
      sortValue: (row) => row.recommendation?.recommendation ?? null,
    },
    { key: "pdf_text_status", header: "PDF text", width: 72, render: (row) => <span className="meta block truncate" title={row.pdf_text_status ? humanize(row.pdf_text_status) : undefined}>{row.pdf_text_status ? humanize(row.pdf_text_status) : "—"}</span> },
    { key: "report", header: "REPORT", width: 64, render: (row) => <DownloadReportButton row={row} portal="gem" report={data?.report ?? {}} /> },
  ];

  return (
    <>
      <PageHeader title="Company–tender suitability" subtitle="How well each collected tender fits your saved company profile" />
      {error && <Callout tone="error">{error.message}</Callout>}
      {isLoading && <SkeletonBlock className="h-[420px] rounded-card" />}
      {data && (
        <div className="space-y-5">
          <Warnings warnings={data.warnings} />
          <Callout tone="info">
            Compare your saved company profile with collected tender descriptions and downloaded PDFs. This is a transparent screening aid, not a legal eligibility
            decision. Verify every condition in the official bid document.
          </Callout>

          {!data.profileReady ? (
            <EmptyState icon={ShieldCheck} title="Save a complete Company Profile first." action={<Link to="/profile" className="pill-primary">Open Company Profile <ArrowUpRight size={14} /></Link>} />
          ) : !data.tendersExist ? (
            <EmptyState icon={FileSearch} title="No tender_results.json found. Run the tender crawler first." action={<RunButton job="crawler" label="Run tender crawler" />} />
          ) : (
            <>
              <p className="meta">The matcher uses locally saved tender records and PDFs; it does not change the crawler, PDF scraper, or scheduler settings.</p>
              <div className="flex flex-wrap items-center gap-2">
                <RunButton job="matcher" label="Run suitability matching" leading={ScanSearch} />
                {results.length > 0 && (
                  <button type="button" className="pill-secondary" onClick={() => setShowReport(true)}>
                    <ClipboardList size={14} /> Diagnostic report
                  </button>
                )}
                {data.exists && (
                  <a href={apiUrl("/api/eligibility/download")} className="pill-secondary" download="eligibility_results.json">
                    <Download size={14} /> Download matching report (JSON)
                  </a>
                )}
              </div>

              {results.length === 0 ? (
                <EmptyState icon={ScanSearch} title="No matching report yet">
                  No matching report yet. Click ‘Run suitability matching’ after crawling tenders and downloading available PDFs.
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
                    <DataTable
                      columns={[...columns, daysLeftColumn<MatchResult>()]}
                      rows={shown}
                      rowKey={(row) => String(row.bid_id ?? "")}
                      onRowClick={(row) => setOpenBid(String(row.bid_id ?? ""))}
                      activeKey={openBid}
                      pageSize={10}
                      compact minWidth={840}
                    />
                  </Card>
                </>
              )}
            </>
          )}
        </div>
      )}

      <Drawer open={showReport} onClose={() => setShowReport(false)} title="Diagnostic report" subtitle="Why each tender was selected or rejected">
        <DiagnosticReport rows={results} company={data?.report.company_name} generatedAt={data?.report.generated_at} portal="gem" />
      </Drawer>

      <Drawer
        open={detail !== null}
        onClose={() => setOpenBid(null)}
        title={detail?.bid_id ?? ""}
        subtitle={detail?.item_description}
      >
        {detail && <EvidenceDetail row={detail} />}
      </Drawer>
    </>
  );
}

export function ReportKpis({
  report,
}: {
  report: { tenders_evaluated?: number; pdfs_with_extractable_text?: number; generated_at?: string; method?: string; prequalification_counts?: Partial<Record<PrequalStage, number>> };
}) {
  const [showMethod, setShowMethod] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!showMethod) return;
    const onDown = (event: MouseEvent) => {
      if (!ref.current?.contains(event.target as Node)) setShowMethod(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [showMethod]);

  const items = [
    { label: "Tenders evaluated", value: toNumber(report.tenders_evaluated) ?? "—" },
    { label: "PDFs with extractable text", value: toNumber(report.pdfs_with_extractable_text) ?? "—" },
    ...(report.prequalification_counts
      ? STAGES.map((stage) => ({ label: STAGE_LABEL[stage], value: toNumber(report.prequalification_counts?.[stage]) ?? 0, small: false }))
      : []),
    { label: "Report last generated", value: formatIso(report.generated_at) ?? "timestamp unavailable", small: true },
  ];
  return (
    <div className="card flex flex-wrap items-stretch gap-x-8 gap-y-4 px-5 py-4">
      {items.map((item) => (
        <div key={item.label} className="min-w-0">
          <p className="meta">{item.label}</p>
          <p className={`serif-title ${item.small ? "text-[18px]" : "text-[26px]"} leading-tight`}>{item.value}</p>
        </div>
      ))}
      {report.method && (
        <div ref={ref} className="relative ml-auto self-center">
          <button type="button" className="pill-secondary pill-sm" aria-expanded={showMethod} onClick={() => setShowMethod((state) => !state)}>
            <Info size={12} /> Method
          </button>
          {showMethod && (
            <div className="absolute right-0 z-20 mt-2 w-[min(360px,80vw)] animate-rise rounded-2xl border border-hairline bg-white p-4 text-[13px] leading-relaxed shadow-lift">
              {report.method}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

const DEEP_SECTIONS: { key: keyof DeepAnalysis; label: string }[] = [
  { key: "scope_of_work", label: "Scope of work" },
  { key: "technical_requirements", label: "Technical requirements" },
  { key: "financial_obligations", label: "Financial obligations" },
  { key: "mandatory_documents", label: "Mandatory documents" },
  { key: "compliance_requirements", label: "Compliance requirements" },
  { key: "contract_clauses", label: "Contract clauses" },
  { key: "special_conditions", label: "Special conditions" },
  { key: "hidden_mandatory_clauses", label: "Hidden mandatory clauses" },
  { key: "buyer_specific_requirements", label: "Buyer-specific requirements" },
  { key: "risk_factors", label: "Risk factors" },
];

function deepValue(value: unknown): string {
  if (Array.isArray(value)) return value.map((item) => deepValue(item)).join(", ");
  if (typeof value === "number") return value.toLocaleString("en-IN");
  if (typeof value === "boolean") return value ? "Yes" : "No";
  return String(value ?? "");
}

/** Stage-2 deep analysis (POTENTIAL tenders only); nothing is shown for other stages or older reports. */
function DeepAnalysisCard({ row }: { row: MatchResult }) {
  const deep = row.deep_analysis;
  if (!deep) return null;
  const sections = DEEP_SECTIONS.map(({ key, label }) => {
    const value = deep[key];
    const items = Array.isArray(value)
      ? value.map((item) => deepValue(item))
      : value && typeof value === "object"
        ? Object.entries(value).map(([name, item]) => `${humanize(name)}: ${deepValue(item)}`)
        : [];
    return { key, label, items: items.filter(Boolean) };
  }).filter((section) => section.items.length > 0);
  if (sections.length === 0) return null;
  return (
    <Card title="Deep analysis" icon={ListChecks} hover={false}>
      <dl className="space-y-3 text-[13px] leading-relaxed">
        {sections.map((section) => (
          <div key={section.key}>
            <dt className="meta mb-0.5">{section.label}</dt>
            <dd>
              <ul className="space-y-0.5">
                {section.items.map((item, index) => (
                  <li key={index} className="break-words">
                    {item}
                  </li>
                ))}
              </ul>
            </dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}

function RequirementsTable({ items }: { items: Requirement[] }) {
  return (
    <div className="-mx-1 overflow-x-auto px-1">
      <table className="w-full min-w-[560px] border-separate border-spacing-0 text-left text-[13px]">
        <thead>
          <tr>
            {["Category", "Clause", "Status", "Reason"].map((heading, index, all) => (
              <th key={heading} className={`h-9 bg-thead px-3 text-[12px] font-medium text-muted ${index === 0 ? "rounded-l-xl" : ""} ${index === all.length - 1 ? "rounded-r-xl" : ""}`}>
                {heading}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {items.map((item, index) => (
            <tr key={`${item.category}-${index}`}>
              <td className="border-b border-hairline px-3 py-2.5 align-top text-muted">{humanize(item.category ?? "")}</td>
              <td className="border-b border-hairline px-3 py-2.5 align-top">{item.clause}</td>
              <td className="border-b border-hairline px-3 py-2.5 align-top">
                <Chip tone={requirementTone(item.status)}>{item.status}</Chip>
              </td>
              <td className="meta border-b border-hairline px-3 py-2.5 align-top">{item.reason}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function EvidenceDetail({ row }: { row: MatchResult }) {
  const requirements = Array.isArray(row.potential_requirements) ? row.potential_requirements : [];
  const snippets = row.evidence_snippets ?? [];
  const flags = row.review_flags ?? [];

  return (
    <>
      <Card
        title="Decision"
        icon={ClipboardList}
        hover={false}
        actions={
          row.bid_url ? (
            <a href={row.bid_url} target="_blank" rel="noopener noreferrer" className="pill-secondary pill-sm">
              Open bid <ArrowUpRight size={12} />
            </a>
          ) : undefined
        }
      >
        <DecisionBlock row={row} />
      </Card>

      <BidParametersCard row={row} />

      <DeepAnalysisCard row={row} />

      <Card title="Matching explanation" icon={ScanSearch} hover={false}>
        <div className="mb-4 flex flex-wrap items-center gap-3">
          {row.bid_url && (
            <a href={row.bid_url} target="_blank" rel="noopener noreferrer" className="pill-secondary pill-sm ml-auto">
              Open bid <ArrowUpRight size={12} />
            </a>
          )}
        </div>
        {!!row.matched_capabilities?.length && (
          <div className="mt-5">
            <p className="field-label">Matched capabilities</p>
            <div className="flex flex-wrap gap-1.5">
              {row.matched_capabilities.map((term) => (
                <Chip key={term} tone="progress">
                  {term}
                </Chip>
              ))}
            </div>
          </div>
        )}
        {!!row.matched_sector_hints?.length && (
          <div className="mt-4">
            <p className="field-label">Matched sector hints</p>
            <div className="space-y-1.5">
              {row.matched_sector_hints.map((hint) => (
                <div key={hint.sector} className="flex flex-wrap items-center gap-1.5">
                  <Chip tone="ink">{hint.sector}</Chip>
                  {(hint.matched_terms ?? []).map((term) => (
                    <Chip key={term} tone="positive">
                      {term}
                    </Chip>
                  ))}
                </div>
              ))}
            </div>
          </div>
        )}
        {!!row.similarity_notes?.length && (
          <ul className="meta mt-4 list-disc space-y-0.5 pl-4">
            {row.similarity_notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        )}
      </Card>

      <Card title="Potential requirements" icon={ListChecks} hover={false}>
        <p className="meta -mt-2 mb-3">Verify against the official tender.</p>
        {row.requirement_summary && Object.keys(row.requirement_summary).length > 0 && (
          <div className="mb-3 flex flex-wrap gap-1.5">
            {Object.entries(row.requirement_summary).map(([status, count]) => (
              <Chip key={status} tone={requirementTone(status)}>
                {status}: {count}
              </Chip>
            ))}
          </div>
        )}
        {requirements.length === 0 ? (
          <Callout tone="info">No potential requirement clauses were extracted from the available text. This does not mean the tender has no mandatory conditions.</Callout>
        ) : hasTiers(requirements) ? (
          groupByTier(requirements).map((group) => (
            <div key={group.tier} className="mt-4 first:mt-0">
              <p className="mb-1.5 text-[13px] font-medium">
                {group.title} <span className="meta">({group.items.length})</span>
              </p>
              <RequirementsTable items={group.items} />
            </div>
          ))
        ) : (
          <RequirementsTable items={requirements} />
        )}
      </Card>

      <Card title="Evidence snippets" icon={Quote} hover={false}>
        {snippets.length === 0 ? (
          <Callout tone="info">No keyword-based evidence snippets were found.</Callout>
        ) : (
          <ul className="space-y-2">
            {snippets.map((snippet, index) => (
              <li key={index} className="rounded-r-xl border-l-2 border-purple bg-purple-pale/40 px-3.5 py-2 text-[13px] leading-relaxed">
                {snippet}
              </li>
            ))}
          </ul>
        )}
      </Card>

      {flags.length > 0 && (
        <Card title="Review flags" icon={AlertTriangle} hover={false}>
          <div className="space-y-2">
            {flags.map((flag, index) => (
              <Callout key={index} tone="warn">
                {flag}
              </Callout>
            ))}
          </div>
        </Card>
      )}
    </>
  );
}

// ---------------------------------------------------------------- bid parameters & corrigenda

const PARAMETER_GROUPS: { title: string; keys: string[] }[] = [
  { title: "Dates", keys: ["bid_end_datetime", "bid_opening_datetime", "bid_offer_validity", "pre_bid_datetime", "pre_bid_venue", "contract_period", "bid_document_date"] },
  { title: "Buyer", keys: ["bid_number", "ministry_state", "department_name", "organisation_name", "office_name", "item_category", "primary_product_category", "similar_category", "total_quantity", "estimated_bid_value", "type_of_bid", "evaluation_method"] },
  { title: "Eligibility criteria", keys: ["bidder_min_avg_turnover", "oem_avg_turnover", "turnover_eligibility_criteria", "years_past_experience", "past_experience_similar_required", "past_performance", "technical_clarification_time", "inspection_required", "price_breakup_required", "bid_to_ra_enabled", "ra_qualification_rule"] },
  { title: "MSE/Startup relaxation", keys: ["mse_relaxation", "mse_relaxation_experience", "mse_relaxation_turnover", "startup_relaxation", "startup_relaxation_experience", "startup_relaxation_turnover"] },
  { title: "EMD & ePBG", keys: ["emd_required", "emd_amount", "emd_advisory_bank", "emd_exemption_clause", "epbg_percentage", "epbg_duration_months", "epbg_advisory_bank"] },
  { title: "Preferences & compliance", keys: ["mse_purchase_preference", "mse_preference_margin", "mse_preference_quantity_pct", "mii_compliance", "mii_purchase_preference", "mii_preference_quantity_pct", "arbitration_clause", "mediation_clause", "bid_splitting"] },
  { title: "Documents required", keys: ["documents_required"] },
  { title: "Locations", keys: ["office_in_consignee_state_required", "geographic_presence_states", "consignee_locations"] },
];

const INR_KEYS = new Set(["bidder_min_avg_turnover", "oem_avg_turnover", "estimated_bid_value", "emd_amount"]);
const PERCENT_KEYS = new Set(["past_performance", "epbg_percentage", "mse_preference_margin", "mse_preference_quantity_pct", "mii_preference_quantity_pct"]);

/** Rupees in lakh / crore, e.g. 1500000 -> "₹15 lakh". */
function formatInr(value: number): string {
  const trim = (n: number) => String(Number(n.toFixed(2)));
  if (value >= 10_000_000) return `₹${trim(value / 10_000_000)} crore`;
  if (value >= 100_000) return `₹${trim(value / 100_000)} lakh`;
  return `₹${value.toLocaleString("en-IN")}`;
}

function relaxationText(value: Record<string, unknown>): string {
  const bits: string[] = [];
  if (typeof value.relaxed_experience_years === "number") bits.push(`experience ${value.relaxed_experience_years} yr`);
  if (typeof value.relaxed_turnover_inr === "number") bits.push(`turnover ${formatInr(value.relaxed_turnover_inr)}`);
  return bits.join(" · ");
}

function ParameterValue({ name, value }: { name: string; value: unknown }) {
  if (value === null || value === undefined || value === "") return <span className="meta">—</span>;
  if (Array.isArray(value)) {
    if (!value.length) return <span className="meta">None</span>;
    return (
      <span className="flex flex-wrap justify-end gap-1.5">
        {value.map((item, index) => (
          <Chip key={`${String(item)}-${index}`} tone="neutral">
            {String(item)}
          </Chip>
        ))}
      </span>
    );
  }
  if (typeof value === "boolean") return <Chip tone={value ? "warn" : "neutral"}>{value ? "Yes" : "No"}</Chip>;
  if (typeof value === "object") {
    const relax = value as Record<string, unknown>;
    if ("granted" in relax) {
      const detail = relaxationText(relax);
      return (
        <span className="flex flex-wrap items-center justify-end gap-1.5">
          <Chip tone={relax.granted ? "positive" : "neutral"}>{relax.granted ? (relax.type === "partial" ? "Partial" : "Complete") : "Not granted"}</Chip>
          {detail && <span className="meta">{detail}</span>}
        </span>
      );
    }
    return <span>{JSON.stringify(value)}</span>;
  }
  if (typeof value === "string" && /^(yes|no)$/i.test(value)) return <Chip tone={/^yes$/i.test(value) ? "positive" : "neutral"}>{value}</Chip>;
  if (typeof value === "number") {
    if (INR_KEYS.has(name)) return <span className="tabular-nums">{formatInr(value)}</span>;
    if (PERCENT_KEYS.has(name)) return <span className="tabular-nums">{value}%</span>;
    if (name === "epbg_duration_months") return <span className="tabular-nums">{value} months</span>;
    if (name === "years_past_experience") return <span className="tabular-nums">{value} years</span>;
    return <span className="tabular-nums">{value.toLocaleString("en-IN")}</span>;
  }
  if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}T/.test(value)) return <span className="tabular-nums">{formatIso(value)}</span>;
  return <span>{String(value)}</span>;
}

function ExemptionTypeChip({ scope }: { scope: ExemptionScope }) {
  if (scope.criterion_present === false) return <Chip tone="neutral">No criterion</Chip>;
  const values = [
    scope.relaxed_turnover_inr != null ? formatInr(scope.relaxed_turnover_inr) : null,
    scope.relaxed_experience_years != null ? `${scope.relaxed_experience_years} yr` : null,
  ].filter(Boolean);
  if (scope.type === "complete") return <Chip tone="positive">Complete</Chip>;
  if (scope.type === "partial") return <Chip tone="progress">Partial{values.length ? ` (${values.join(", ")})` : ""}</Chip>;
  if (scope.type === "unknown") return <Chip tone="warn">Unclear</Chip>;
  return <Chip tone="neutral">None{scope.denied ? " (tender says No)" : ""}</Chip>;
}

function ExemptionSection({ title, who, data }: { title: string; who: string; data?: ExemptionBeneficiary }) {
  if (!data) return null;
  return (
    <div>
      <p className="field-label flex flex-wrap items-center gap-2">
        {title}
        <Chip tone={data.company_is ? "positive" : "neutral"}>{data.company_is ? `Company is a ${who}` : `Company is not a ${who}`}</Chip>
      </p>
      <div className="divide-y divide-hairline">
        {(["turnover", "experience"] as const).map((key) => {
          const scope = data[key];
          if (!scope) return null;
          const evidence = scope.evidence ?? [];
          return (
            <div key={key} className="py-2 text-[13px]">
              <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
                <span className="meta capitalize">{key}</span>
                <ExemptionTypeChip scope={scope} />
              </div>
              {scope.action && <p className="meta mt-0.5 break-words">Action: {scope.action}</p>}
              {evidence.length > 0 && (
                <details className="mt-1">
                  <summary className="meta cursor-pointer">Evidence ({evidence.length})</summary>
                  <ul className="mt-1 space-y-1.5">
                    {evidence.map((item, i) => (
                      <li key={i} className="rounded-xl border border-hairline bg-white/70 px-3 py-2">
                        <p className="break-words">{item.sentence}</p>
                        <p className="meta mt-0.5 break-words">
                          {item.source}
                          {item.level ? ` · ${item.level}` : ""}
                          {item.polarity ? ` · ${item.polarity}` : ""}
                        </p>
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

/** Separate Startup and MSE exemption checks; nothing is shown for reports without exemption_assessment. */
function ExemptionChecks({ row }: { row: MatchResult }) {
  const assessment = row.exemption_assessment;
  if (!assessment || assessment.error) return null;
  return (
    <div className="mb-5 space-y-5">
      <ExemptionSection title="Startup exemption check" who="Startup" data={assessment.startup} />
      <ExemptionSection title="MSE (MSME) exemption check" who="MSE" data={assessment.mse} />
    </div>
  );
}

function BidParametersCard({ row }: { row: MatchResult }) {
  const params = row.bid_parameters;
  const entries = row.corrigendum?.entries ?? [];
  const known = new Set(PARAMETER_GROUPS.flatMap((group) => group.keys));
  const other = params ? Object.keys(params).filter((key) => !known.has(key)) : [];
  const groups = params ? [...PARAMETER_GROUPS, { title: "Other", keys: other }] : [];

  return (
    <Card title="Bid parameters & corrigenda" icon={FileSearch} hover={false}>
      <ExemptionChecks row={row} />
      {!params ? (
        <Callout>Re-run matching to see bid parameters.</Callout>
      ) : (
        <div className="space-y-5">
          {Object.keys(params).length === 0 && <Callout>No bid parameters could be read (the bid PDF text was unavailable).</Callout>}
          {groups.map((group) => {
            const present = group.keys.filter((key) => params[key] !== undefined);
            if (!present.length) return null;
            return (
              <div key={group.title}>
                <p className="field-label">{group.title}</p>
                <div className="divide-y divide-hairline">
                  {present.map((key) => {
                    const item = params[key] ?? {};
                    const overridden = typeof item.source === "string" && item.source.startsWith("corrigendum");
                    return (
                      <div key={key} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 py-2 text-[13px]">
                        <span className="meta">{item.label ?? humanize(key)}</span>
                        <span className="flex min-w-0 max-w-full flex-wrap items-center justify-end gap-1.5 text-right break-words">
                          {overridden && item.original_value !== undefined && (
                            <s className="meta">
                              <ParameterValue name={key} value={item.original_value} />
                            </s>
                          )}
                          <ParameterValue name={key} value={item.value} />
                          {overridden && (
                            <Chip tone="warn" title={item.source}>
                              Corrigendum
                            </Chip>
                          )}
                        </span>
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}

          <div>
            <p className="field-label">Corrigenda</p>
            {entries.length === 0 ? (
              <p className="meta">No corrigenda recorded for this tender.</p>
            ) : (
              <ul className="divide-y divide-hairline">
                {entries.map((entry, index) => (
                  <li key={`${entry.modified_on ?? "entry"}-${index}`} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1.5 py-2 text-[13px]">
                    <div className="min-w-0">
                      <p className="font-medium">{formatIso(entry.modified_on) ?? "Date unknown"}</p>
                      {(entry.bid_extended_to || entry.bid_opening_date) && (
                        <p className="meta">
                          {entry.bid_extended_to && <>Bid extended to {formatIso(entry.bid_extended_to)}</>}
                          {entry.bid_extended_to && entry.bid_opening_date && " · "}
                          {entry.bid_opening_date && <>Opening {formatIso(entry.bid_opening_date)}</>}
                        </p>
                      )}
                    </div>
                    {entry.filename ? (
                      <a href={apiUrl(`/api/corrigendum/${encodeURIComponent(entry.filename)}`)} target="_blank" rel="noopener noreferrer" className="pill-secondary pill-sm">
                        Open PDF <ArrowUpRight size={12} />
                      </a>
                    ) : (
                      <Chip tone="neutral">{humanize(entry.status ?? "no PDF")}</Chip>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </Card>
  );
}
