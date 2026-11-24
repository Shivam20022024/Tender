import { CheckCircle2, Download, HelpCircle, XCircle } from "lucide-react";
import type { CriterionTier, MatchResult, Requirement } from "../api/client";
import { decide, reportText, stageOf, STAGE_LABEL, STAGES, type Criterion, type Decision } from "../lib/decision";
import { humanize } from "../lib/format";
import { Chip, RecommendationChip, StageChip } from "./Chip";
import { DownloadReportButton } from "./DownloadReportButton";
import type { ReportPortal } from "../reports/tenderReportModel";

export function VerdictChip({ verdict }: { verdict: Decision["verdict"] }) {
  return <Chip tone={verdict === "rejected" ? "danger" : "positive"}>{verdict === "rejected" ? "Rejected" : "Selected"}</Chip>;
}

function CriteriaList({ title, icon: Icon, tone, items }: { title: string; icon: typeof XCircle; tone: string; items: Criterion[] }) {
  if (items.length === 0) return null;
  return (
    <div className="mt-3">
      <p className={`mb-1.5 flex items-center gap-1.5 text-[12px] font-medium ${tone}`}>
        <Icon size={13} /> {title}
      </p>
      <ul className="space-y-1.5">
        {items.map((item, index) => (
          <li key={index} className="rounded-xl bg-thead/60 px-3 py-2 text-[13px] leading-relaxed">
            <span className="font-medium capitalize">{item.name}</span>
            {item.clause && <span className="block text-ink/80">“{item.clause}”</span>}
            {item.detail && <span className="meta block">{item.detail}</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}

function ReasonList({ title, items, tone }: { title: string; items?: string[]; tone: string }) {
  if (!items?.length) return null;
  return (
    <p className="mt-2 text-[13px] leading-relaxed">
      <span className={`font-medium ${tone}`}>{title}: </span>
      {items.join(" · ")}
    </p>
  );
}

function GapList({ mark, tone, items }: { mark: string; tone: string; items?: string[] }) {
  if (!items?.length) return null;
  return (
    <ul className="mt-1.5 space-y-0.5 text-[13px] leading-relaxed">
      {items.map((item) => (
        <li key={item}>
          <span className={`mr-1.5 font-semibold ${tone}`} aria-hidden="true">
            {mark}
          </span>
          {item}
        </li>
      ))}
    </ul>
  );
}

// ---------------------------------------------------------------- criterion tiers (reports without criterion_tier skip all of this)

export const TIER_ORDER: CriterionTier[] = ["early_rejection", "mandatory", "potential", "benefit"];
export const TIER_TITLE: Record<CriterionTier, string> = {
  early_rejection: "Early rejection",
  mandatory: "Mandatory to pass",
  potential: "Potential — provide or verify",
  benefit: "Benefits",
};
const TIER_MARK: Record<CriterionTier, { mark: string; tone: string }> = {
  early_rejection: { mark: "✗", tone: "text-danger-ink" },
  mandatory: { mark: "•", tone: "text-ink" },
  potential: { mark: "⚠", tone: "text-amber-ink" },
  benefit: { mark: "✓", tone: "text-lime-ink" },
};

export function hasTiers(requirements: Requirement[]): boolean {
  return requirements.some((item) => item.criterion_tier);
}

/** Requirement rows split by tier, in the order early rejection, mandatory, potential, benefits. A row without a tier counts as potential. */
export function groupByTier(requirements: Requirement[]): { tier: CriterionTier; title: string; items: Requirement[] }[] {
  return TIER_ORDER.map((tier) => ({
    tier,
    title: TIER_TITLE[tier],
    items: requirements.filter((item) => (item.criterion_tier ?? "potential") === tier),
  })).filter((group) => group.items.length > 0);
}

/** Mandatory rows that are not yet met; null when the report has no tiers. */
function mandatoryOpen(row: MatchResult): number | null {
  const requirements = Array.isArray(row.potential_requirements) ? row.potential_requirements : [];
  if (!hasTiers(requirements)) return null;
  return requirements.filter((item) => item.criterion_tier === "mandatory" && item.status !== "Potentially met" && item.status !== "Potentially meets").length;
}

function TierLabels({ byTier }: { byTier: NonNullable<NonNullable<MatchResult["gap_analysis"]>["by_tier"]> }) {
  return (
    <>
      {TIER_ORDER.filter((tier) => byTier[tier]?.length).map((tier) => (
        <div key={tier} className="mt-2.5">
          <p className="text-[12px] font-medium">
            {TIER_TITLE[tier]} <span className="meta">({byTier[tier]?.length})</span>
          </p>
          <GapList mark={TIER_MARK[tier].mark} tone={TIER_MARK[tier].tone} items={byTier[tier]} />
        </div>
      ))}
    </>
  );
}

/** Prequalification stage, gap analysis (✓ matched, ✗ failed, ⚠ needs verification) and the final recommendation. */
function PrequalificationBlock({ row }: { row: MatchResult }) {
  const stage = stageOf(row);
  if (!stage) return null;
  const info = row.prequalification ?? {};
  const gap = row.gap_analysis;
  const rec = row.recommendation;
  const potentialScore = row.stage1?.potential_score;
  const open = mandatoryOpen(row);
  return (
    <div className="mb-3 rounded-xl border border-hairline px-3 py-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <StageChip stage={stage} />
        {open !== null && <Chip tone={open > 0 ? "warn" : "positive"} title="Mandatory criteria that are not yet met">Mandatory: {open} open</Chip>}
        <RecommendationChip value={rec?.recommendation} />
        {info.reason && <span className="meta">{info.reason}</span>}
        {typeof potentialScore === "number" && <span className="meta ml-auto">Criteria matched: {potentialScore.toFixed(0)}%</span>}
      </div>
      {gap ? (
        <>
          <GapList mark="✓" tone="text-lime-ink" items={gap.matched} />
          {gap.by_tier ? (
            <TierLabels byTier={gap.by_tier} />
          ) : (
            <>
              <GapList mark="✗" tone="text-danger-ink" items={gap.failed} />
              <GapList mark="⚠" tone="text-amber-ink" items={gap.needs_verification} />
            </>
          )}
        </>
      ) : (
        <>
          <ReasonList title="Why potential" items={row.why_potential} tone="text-lime-ink" />
          <ReasonList title="Why not potential" items={row.why_non_potential} tone="text-danger-ink" />
        </>
      )}
      <ReasonList title="Risks" items={rec?.risks} tone="text-amber-ink" />
      <ReasonList title="Missing" items={rec?.missing_requirements} tone="text-danger-ink" />
      <ReasonList title="Recommended actions" items={rec?.recommended_actions} tone="text-purple-ink" />
      {info.stage2_ran === false && info.skipped_stages?.length ? (
        <p className="meta mt-2">Skipped to save work: {info.skipped_stages.map((step) => humanize(step)).join(", ")}.</p>
      ) : null}
    </div>
  );
}

/** Why one tender was selected or rejected, criterion by criterion. */
export function DecisionBlock({ row }: { row: MatchResult }) {
  const decision = decide(row);
  return (
    <div>
      <PrequalificationBlock row={row} />
      <div className="flex flex-wrap items-center gap-2">
        <VerdictChip verdict={decision.verdict} />
        <span className="meta">
          {decision.verdict === "rejected"
            ? `${decision.failed.length} required criterion(s) failed.`
            : "No required criterion failed."}
        </span>
      </div>
      <CriteriaList title="Failed — reason for rejection" icon={XCircle} tone="text-danger-ink" items={decision.failed} />
      <CriteriaList title="Met — reason for selection" icon={CheckCircle2} tone="text-lime-ink" items={decision.passed} />
      <CriteriaList title="Could not be verified automatically" icon={HelpCircle} tone="text-amber-ink" items={decision.unverified} />
      <CriteriaList title="Supporting evidence" icon={CheckCircle2} tone="text-muted" items={decision.supporting} />
    </div>
  );
}

export function DiagnosticReport({ rows, company, generatedAt, portal }: { rows: MatchResult[]; company?: string; generatedAt?: string; portal: ReportPortal }) {
  const decided = rows.map((row) => ({ row, decision: decide(row) }));
  const rejected = decided.filter((item) => item.decision.verdict === "rejected");
  const selected = decided.filter((item) => item.decision.verdict === "selected");

  const download = () => {
    const url = URL.createObjectURL(new Blob([reportText(rows, company, generatedAt)], { type: "text/plain;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "eligibility_diagnostic_report.txt";
    link.click();
    URL.revokeObjectURL(url);
  };

  const group = (title: string, items: typeof decided, open: boolean) => (
    <section className="mt-5">
      <h3 className="serif-title mb-2 text-[17px]">
        {title} <span className="meta">({items.length})</span>
      </h3>
      {items.length === 0 ? (
        <p className="meta">None.</p>
      ) : (
        <div className="space-y-2">
          {items.map(({ row }) => (
            <details key={String(row.bid_id)} open={open} className="rounded-2xl border border-hairline bg-white px-4 py-3">
              <summary className="cursor-pointer text-[13px] font-medium">
                {row.bid_id ?? "—"} <StageChip stage={stageOf(row)} /> <span className="meta font-normal">{row.item_description}</span>
              </summary>
              <div className="mt-3"><DownloadReportButton row={row} portal={portal} report={{ company_name: company, generated_at: generatedAt }} /></div>
              <DecisionBlock row={row} />
            </details>
          ))}
        </div>
      )}
    </section>
  );

  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <Chip tone="danger">Rejected: {rejected.length}</Chip>
        <Chip tone="positive">Selected: {selected.length}</Chip>
        {rows.some((row) => stageOf(row)) &&
          STAGES.map((stage) => (
            <span key={stage} className="meta">
              {STAGE_LABEL[stage]}: {rows.filter((row) => stageOf(row) === stage).length}
            </span>
          ))}
        <button type="button" className="pill-secondary pill-sm ml-auto" onClick={download}>
          <Download size={12} /> Download report (.txt)
        </button>
      </div>
      <p className="meta mt-3">A tender is rejected when the company fails any required criterion; otherwise it is selected. Only turnover and experience can currently be checked automatically against the profile — other clauses are listed as needing manual verification.</p>
      {group("Rejected tenders", rejected, true)}
      {group("Selected tenders", selected, false)}
    </>
  );
}
