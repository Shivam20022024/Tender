import type { MatchResult, PrequalStage } from "../api/client";
import { humanize, toNumber } from "./format";

export type Verdict = "selected" | "rejected";

export const STAGES: PrequalStage[] = ["POTENTIAL", "NON_POTENTIAL", "REJECTED_EARLY", "CLOSED"];
export const STAGE_LABEL: Record<PrequalStage, string> = {
  POTENTIAL: "Potential",
  NON_POTENTIAL: "Not potential",
  REJECTED_EARLY: "Rejected early",
  CLOSED: "Closed",
};

/** Prequalification stage of a row, or null for reports made before prequalification existed. */
export function stageOf(row: MatchResult): PrequalStage | null {
  const stage = row.prequalification?.stage;
  return stage && STAGES.includes(stage) ? stage : null;
}

/** Suitability score, or null when similarity/scoring was skipped (the stored 0.0 is only a placeholder). */
export function scoreOf(row: MatchResult): number | null {
  if (row.prequalification?.stage2_ran === false) return null;
  return toNumber(row.suitability_score);
}

export interface Criterion {
  name: string;
  detail: string;
  clause?: string;
}

export interface Decision {
  verdict: Verdict;
  /** Required criteria the company fails: any one of these rejects the tender. */
  failed: Criterion[];
  /** Required criteria the company meets. */
  passed: Criterion[];
  /** Clauses found in the tender that the matcher could not check against the profile. */
  unverified: Criterion[];
  /** Supporting evidence from the suitability score; it never changes the verdict. */
  supporting: Criterion[];
}

const FAIL = "potentially does not meet";
const PASS = "potentially meets";

/** Rule: a tender is rejected as soon as one extracted requirement is "Potentially does not meet"; otherwise it is selected. */
export function decide(row: MatchResult): Decision {
  const failed: Criterion[] = [];
  const passed: Criterion[] = [];
  const unverified: Criterion[] = [];
  for (const item of Array.isArray(row.potential_requirements) ? row.potential_requirements : []) {
    const status = String(item.status ?? "").toLowerCase();
    const criterion = { name: humanize(item.category ?? "requirement"), detail: item.reason ?? "", clause: item.clause };
    if (status === FAIL) failed.push(criterion);
    else if (status === PASS) passed.push(criterion);
    else unverified.push(criterion);
  }

  const supporting: Criterion[] = [];
  for (const hint of row.matched_sector_hints ?? []) {
    supporting.push({ name: `Sector: ${hint.sector ?? "unknown"}`, detail: `Tender text mentions ${(hint.matched_terms ?? []).join(", ")}.` });
  }
  if (row.pdf_text_status && row.pdf_text_status !== "ok") {
    supporting.push({ name: "Tender PDF text", detail: `Status: ${humanize(String(row.pdf_text_status))}; requirements may be incomplete.` });
  }

  return { verdict: failed.length > 0 ? "rejected" : "selected", failed, passed, unverified, supporting };
}

export function reportText(rows: MatchResult[], company: string | undefined, generatedAt: string | undefined): string {
  const decided = rows.map((row) => ({ row, decision: decide(row) }));
  const rejected = decided.filter((item) => item.decision.verdict === "rejected");
  const selected = decided.filter((item) => item.decision.verdict === "selected");
  const lines: string[] = [
    "TENDER ELIGIBILITY DIAGNOSTIC REPORT",
    `Company: ${company ?? "—"}`,
    `Matching report generated: ${generatedAt ?? "unknown"}`,
    `Tenders: ${rows.length} | Selected: ${selected.length} | Rejected: ${rejected.length}`,
    ...(rows.some((row) => stageOf(row))
      ? [`Prequalification: ${STAGES.map((stage) => `${STAGE_LABEL[stage]}: ${rows.filter((row) => stageOf(row) === stage).length}`).join(" | ")}`]
      : []),
    "Rule: a tender is rejected when the company fails any required criterion; otherwise it is selected.",
    "Screening aid only, not a legal eligibility decision. Verify against the official bid document.",
  ];
  const block = (title: string, items: typeof decided) => {
    lines.push("", `=== ${title} (${items.length}) ===`);
    for (const { row, decision } of items) {
      lines.push("", `${row.bid_id ?? "—"} — ${row.item_description ?? ""}`);
      const stage = stageOf(row);
      if (stage) {
        lines.push(`  Stage: ${STAGE_LABEL[stage]}${row.prequalification?.reason ? ` — ${row.prequalification.reason}` : ""}`);
        if (row.recommendation?.recommendation) lines.push(`  Recommendation: ${row.recommendation.recommendation}`);
        if (row.why_potential?.length) lines.push(`  Why potential: ${row.why_potential.join("; ")}`);
        if (row.why_non_potential?.length) lines.push(`  Why not potential: ${row.why_non_potential.join("; ")}`);
        const gap = row.gap_analysis;
        if (gap) {
          for (const item of gap.matched ?? []) lines.push(`    ✓ ${item}`);
          for (const item of gap.failed ?? []) lines.push(`    ✗ ${item}`);
          for (const item of gap.needs_verification ?? []) lines.push(`    ⚠ ${item}`);
        }
        if (row.recommendation?.recommended_actions?.length) lines.push(`  Actions: ${row.recommendation.recommended_actions.join("; ")}`);
      }
      const section = (label: string, list: Criterion[]) => {
        if (!list.length) return;
        lines.push(`  ${label}:`);
        for (const c of list) lines.push(`    - ${c.name}${c.clause ? ` [${c.clause}]` : ""}${c.detail ? ` — ${c.detail}` : ""}`);
      };
      section("Failed criteria (reason for rejection)", decision.failed);
      section("Criteria met (reason for selection)", decision.passed);
      section("Not verifiable automatically", decision.unverified);
      section("Supporting evidence", decision.supporting);
      if (!decision.failed.length && !decision.passed.length) lines.push("  No required criterion failed.");
    }
  };
  block("REJECTED", rejected);
  block("SELECTED", selected);
  return lines.join("\n") + "\n";
}
