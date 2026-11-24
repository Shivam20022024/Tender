import type { EligibilityReport, GailExtras, MatchResult, Requirement } from "../api/client";
import { decide, scoreOf, stageOf, STAGE_LABEL } from "../lib/decision";

export type ReportPortal = "gem" | "gail";
export type ReportMetadata = Pick<EligibilityReport, "company_name" | "generated_at" | "method">;
export interface TenderReportInput {
  portal: ReportPortal;
  row: MatchResult & Partial<GailExtras>;
  assessment: ReportMetadata;
  exportedAt: string;
}
export interface ReportField { label: string; value: string; source?: string }
export interface ReportFinding {
  number: number;
  category: string;
  status: string;
  clause: string;
  reason: string;
  originalStatus?: string;
}
export interface ReportSection { title: string; fields?: ReportField[]; items?: string[] }
export interface ReportEvidence { title: string; text: string; reference?: string }
export interface ReportReference { label: string; detail?: string; url?: string }
export function findStoredAssessment(assessments: readonly TenderReportInput["row"][], portal: ReportPortal, tenderId?: string | null): TenderReportInput["row"] | undefined {
  if (!tenderId) return undefined;
  const matches = assessments.filter((row) => (!row.source || row.source === portal) && (portal === "gail" ? row.gail_tender_id : row.bid_id) === tenderId);
  return matches.length === 1 ? matches[0] : undefined;
}
export interface TenderReportModel {
  portal: "GeM" | "GAIL";
  identity: string;
  stableKey: string;
  internalId?: string;
  title: string;
  company: string;
  assessmentTime: string;
  exportTime: string;
  exportIso: string;
  classification: { summary: string; details: string[]; evidence: string[] };
  metadata: ReportField[];
  decision: "Selected" | "Rejected";
  storedStatus?: string;
  stage: string;
  stageReason?: string;
  score: { label: string; value: number | null; execution: string };
  criteriaMatched: number | null;
  verificationCount: number;
  passedCount: number;
  failedCount: number;
  positiveReasons: string[];
  negativeReasons: string[];
  findings: ReportFinding[];
  scoring: ReportField[];
  matching: ReportSection[];
  qualifications: ReportSection[];
  evidence: ReportEvidence[];
  references: ReportReference[];
  review: string[];
  recommendation: ReportSection[];
  method?: string;
}

const record = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const string = (value: unknown): string => typeof value === "string" ? value : "";
const strings = (value: unknown): string[] => Array.isArray(value) ? value.filter((x): x is string => typeof x === "string" && x.trim().length > 0) : [];
const finite = (value: unknown): number | null => typeof value === "number" && Number.isFinite(value) ? value : null;
const present = (value: unknown): boolean => value !== null && value !== undefined && value !== "" && !(Array.isArray(value) && value.length === 0) && !(record(value) && Object.keys(value).length === 0);
export const fieldLabel = (key: string): string => key.replace(/_/g, " ").replace(/\b(?:inr|emd|epbg|mse|mii|oem|gst|bcc|bec|atc)\b/gi, (x) => x.toUpperCase()).replace(/^./, (x) => x.toUpperCase());

const MONEY_KEYS = new Set(["bidder_min_avg_turnover", "oem_avg_turnover", "estimated_bid_value", "emd_amount", "relaxed_turnover_inr"]);
const PERCENT_KEYS = new Set(["epbg_percentage", "past_performance", "mse_preference_margin", "mse_preference_quantity_pct", "mii_preference_quantity_pct"]);
export function formatRecordedValue(value: unknown, key = ""): string {
  if (value === null || value === undefined || value === "") return "Not recorded";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return "Not recorded";
    const number = value.toLocaleString("en-IN", { maximumFractionDigits: 12 });
    if (MONEY_KEYS.has(key) || key.endsWith("_inr")) return `₹${number}`;
    if (PERCENT_KEYS.has(key)) return `${number}%`;
    return number;
  }
  if (typeof value === "string") return value;
  if (Array.isArray(value)) return value.map((x) => formatRecordedValue(x, key)).join("; ");
  if (record(value)) return Object.entries(value).map(([name, item]) => `${fieldLabel(name)}: ${formatRecordedValue(item, name)}`).join("\n");
  return "Not recorded";
}

export function safeHttpUrl(value: unknown): string | undefined {
  if (typeof value !== "string") return undefined;
  try {
    const url = new URL(value);
    return ["http:", "https:"].includes(url.protocol) && !url.username && !url.password ? url.href : undefined;
  } catch { return undefined; }
}

/** Only offset-bearing timestamps may be converted; naive historical dates stay naive. */
export function reportTimestamp(value: unknown): string {
  if (typeof value !== "string" || !value.trim()) return "Not recorded";
  if (!/(?:Z|[+-]\d{2}:?\d{2})$/i.test(value)) return `${value} (time zone not recorded)`;
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? `${value} (unparsed)` : parsed.toISOString().replace("T", " ").replace(/\.\d{3}Z$/, " UTC");
}

function classification(row: MatchResult): TenderReportModel["classification"] {
  const assessment = record(row.exemption_assessment) ? row.exemption_assessment : {};
  const company = record(assessment.company_status) ? assessment.company_status : {};
  const found: string[] = [], details: string[] = [], evidence: string[] = [];
  let anyRecorded = false;
  const bases: string[] = [];
  const recordedMode = (assessment as Record<string, unknown>).onboarding_mode;
  const mode = typeof recordedMode === "string" ? recordedMode : "";
  for (const [key, label] of [["startup", "Startup"], ["mse", "MSE"]] as const) {
    const status = record(company[key]) ? company[key] : {};
    const beneficiary = record(assessment[key]) ? assessment[key] : {};
    const flag = typeof status.is === "boolean" ? status.is : typeof beneficiary.company_is === "boolean" ? beneficiary.company_is : undefined;
    if (flag !== undefined) anyRecorded = true;
    const basis = typeof status.basis === "string" ? status.basis : "";
    if (flag === true) { found.push(label); if (basis) bases.push(basis); }
    details.push(`${label}: ${flag === true ? (basis ? `yes — ${basis}` : "identified by matcher") : flag === false ? "not identified by matcher; not proof of non-recognition" : "not recorded"}.`);
    evidence.push(...strings(status.evidence).map((text) => `${label}: ${text}`), ...strings(status.notes).map((text) => `${label}: ${text}`));
    if (typeof status.is === "boolean" && typeof beneficiary.company_is === "boolean" && status.is !== beneficiary.company_is) {
      details.push(`${label}: stored recognition indicators disagree; manual review required.`);
    }
  }
  return {
    summary: !anyRecorded ? "Not available in this assessment" : found.length ? `${found.join(" and ")} — ${bases.length ? [...new Set(bases)].join(", ") : "matcher-recorded"}` : `No recognition identified${mode ? ` (onboarding mode: ${mode})` : " by matcher"}`,
    details: anyRecorded ? [...details, ...(mode || bases.length
      ? [`Onboarding mode: ${mode || "not recorded"}.${bases.some((b) => b !== "document-verified") ? " Where the basis is self-declared or the onboarding mode, upload the DPIIT / Udyam proof with the bid." : ""}`]
      : ["Recognition is not document-verified. Onboarding mode (including Experienced) and Micro/Small/Medium category are not recorded."])] : [],
    evidence,
  };
}

const PARAM_GROUPS: [string, string[]][] = [
  ["Recorded financial conditions", ["bidder_min_avg_turnover", "turnover_eligibility_criteria", "oem_avg_turnover", "estimated_bid_value", "emd_required", "emd_amount", "emd_exemption_clause", "epbg_percentage", "epbg_duration_months"]],
  ["Recorded qualification and document conditions", ["years_past_experience", "past_experience_similar_required", "past_performance", "documents_required", "office_in_consignee_state_required", "geographic_presence_states", "consignee_locations", "mse_purchase_preference", "mii_compliance", "mii_purchase_preference"]],
  ["Recorded contract conditions", ["contract_period", "type_of_bid", "evaluation_method", "bid_offer_validity", "inspection_required", "price_breakup_required", "bid_to_ra_enabled", "ra_qualification_rule", "arbitration_clause", "mediation_clause", "bid_splitting"]],
];

function qualificationSections(row: MatchResult): ReportSection[] {
  const sections: ReportSection[] = [];
  const exemption = row.exemption_assessment;
  if (exemption && !exemption.error) {
    for (const [key, label] of [["startup", "Startup relaxation findings"], ["mse", "MSE relaxation findings"]] as const) {
      const beneficiary = exemption[key];
      if (!beneficiary) continue;
      const fields: ReportField[] = [];
      if (present(beneficiary.status)) fields.push({ label: "Recorded check status", value: string(beneficiary.status) });
      for (const scope of ["turnover", "experience"] as const) {
        const data = beneficiary[scope];
        if (!data) continue;
        const values = Object.fromEntries(["type", "denied", "criterion_present", "relaxed_turnover_inr", "relaxed_experience_years", "row_status", "action", "note"].filter((name) => present((data as Record<string, unknown>)[name])).map((name) => [name, (data as Record<string, unknown>)[name]]));
        fields.push({ label: fieldLabel(scope), value: formatRecordedValue(values), source: data.source || undefined });
      }
      if (fields.length) sections.push({ title: label, fields });
    }
    if (exemption.applied?.length) sections.push({ title: "Recorded supersessions", items: exemption.applied.map((item) => formatRecordedValue(item)) });
    if (exemption.conflicts?.length) sections.push({ title: "Recorded relaxation conflicts", items: exemption.conflicts.map((item) => formatRecordedValue(item)) });
  }
  const parameters = row.bid_parameters ?? {};
  for (const [title, keys] of PARAM_GROUPS) {
    const fields = keys.flatMap((key): ReportField[] => {
      const parameter = parameters[key];
      if (!parameter || !present(parameter.value)) return [];
      const value = formatRecordedValue(parameter.value, key);
      const original = present(parameter.original_value) ? `\nOriginally recorded: ${formatRecordedValue(parameter.original_value, key)}` : "";
      return [{ label: parameter.label || fieldLabel(key), value: value + original, source: parameter.source }];
    });
    if (fields.length) sections.push({ title, fields });
  }
  if (row.deep_analysis) {
    const deep = row.deep_analysis;
    for (const [key, title] of [["scope_of_work", "Recorded scope of work"], ["technical_requirements", "Recorded technical requirements"], ["financial_obligations", "Recorded financial obligations"], ["special_conditions", "Recorded special conditions"], ["hidden_mandatory_clauses", "Other recorded mandatory clauses"], ["buyer_specific_requirements", "Recorded buyer requirements"]] as const) {
      const value = deep[key];
      if (present(value)) sections.push({ title, items: Array.isArray(value) ? value.map((item) => formatRecordedValue(item)) : record(value) ? Object.entries(value).map(([name, item]) => `${fieldLabel(name)}: ${formatRecordedValue(item, name)}`) : [] });
    }
  }
  return sections;
}

function collectEvidence(row: TenderReportInput["row"]): ReportEvidence[] {
  const output: ReportEvidence[] = strings(row.evidence_snippets).map((text, i) => ({ title: `Tender snippet ${i + 1}`, text }));
  for (const [beneficiary, title] of [["startup", "Startup"], ["mse", "MSE"]] as const) {
    for (const scope of ["turnover", "experience"] as const) {
      for (const item of row.exemption_assessment?.[beneficiary]?.[scope]?.evidence ?? []) {
        if (item.sentence) output.push({ title: `${title} / ${scope} evidence`, text: item.sentence, reference: item.source });
      }
    }
  }
  for (const [category, items] of Object.entries(row.gail_evidence ?? {})) {
    for (const item of items) {
      if (item.evidence) output.push({ title: `GAIL ${fieldLabel(category)}`, text: item.evidence, reference: [item.document, item.document_category, item.page_number !== null && item.page_number !== undefined ? `page ${item.page_number}` : undefined].filter(Boolean).join(" · ") });
    }
  }
  return output;
}

function collectReferences(row: TenderReportInput["row"]): ReportReference[] {
  const refs: ReportReference[] = [];
  if (row.bid_url) refs.push({ label: "Portal reference", detail: safeHttpUrl(row.bid_url) ?? "Stored URL is not a permitted HTTP(S) link", url: safeHttpUrl(row.bid_url) });
  if (row.pdf_filename) refs.push({ label: "Tender document", detail: row.pdf_filename.split(/[\\/]/).pop() });
  for (const item of row.corrigendum?.entries ?? []) refs.push({ label: "Recorded corrigendum", detail: [item.filename, item.modified_on, item.bid_extended_to ? `Extended to: ${item.bid_extended_to}` : undefined, item.status].filter(Boolean).join(" · ") || "Reference details not recorded" });
  for (const doc of row.gail_documents ?? []) refs.push({ label: doc.label || "GAIL document", detail: [doc.filename, doc.category, `Availability recorded: ${doc.available ? "yes" : "no"}`].filter(Boolean).join(" · "), url: safeHttpUrl(doc.url) });
  for (const item of row.gail_corrigenda ?? []) refs.push({ label: `GAIL corrigendum ${item.seq ?? ""}`.trim(), detail: [item.subject, item.date_raw || item.date_iso].filter(Boolean).join(" · ") });
  return refs;
}

/** Builds an independent, allowlisted snapshot. No I/O, inference, current-profile lookup, or input mutation. */
export function buildTenderReportModel(input: TenderReportInput): TenderReportModel {
  if (!["gem", "gail"].includes(input.portal)) throw new Error("The assessment portal is missing or invalid.");
  const { row } = input;
  const bid = string(row.bid_id).trim();
  const internal = string(row.gail_tender_id).trim();
  const id = input.portal === "gail" ? internal || bid : bid;
  if (!id) throw new Error("This assessment has no tender identifier. Reload the results before retrying.");
  if (!input.exportedAt || Number.isNaN(new Date(input.exportedAt).getTime()) || !/(?:Z|[+-]\d{2}:?\d{2})$/i.test(input.exportedAt)) throw new Error("A valid export timestamp with a time zone is required.");
  const requirementRows = Array.isArray(row.potential_requirements) ? row.potential_requirements.filter(record) as Requirement[] : [];
  const decision = decide({ ...row, potential_requirements: requirementRows });
  const skipped = row.prequalification?.stage2_ran === false;
  const executionKnown = typeof row.prequalification?.stage2_ran === "boolean";
  const calculated = row.prequalification?.stage2_ran === true;
  const stage = stageOf(row);
  const score = scoreOf(row);
  const companyClass = classification(row);
  const evidence = collectEvidence(row);
  if (companyClass.evidence.length) evidence.push(...companyClass.evidence.map((text) => ({ title: "Matcher-recorded recognition evidence", text })));
  const scoring: ReportField[] = [];
  if (!skipped) {
    for (const key of ["token_overlap", "sector_heuristics", "tfidf_cosine_similarity", "semantic_similarity"] as const) {
      const value = finite(row.score_components?.[key]);
      if (value !== null) scoring.push({ label: fieldLabel(key), value: String(value) });
    }
    for (const [key, value] of Object.entries(row.score_components?.weights_used ?? {})) {
      if (finite(value) !== null) scoring.push({ label: `${fieldLabel(key)} — stored weight`, value: String(value) });
    }
  }
  const matching: ReportSection[] = [];
  const matchedTerms = strings(row.matched_capabilities), unmatchedTerms = strings(row.unmatched_profile_terms);
  for (const [title, items] of [["Matched capabilities / terms", matchedTerms.length ? [matchedTerms.join(", ")] : []], ["Unmatched profile terms (not failed tender conditions)", unmatchedTerms.length ? [unmatchedTerms.join(", ")] : []], ["Similarity notes", strings(row.similarity_notes)], ["Recorded matched criteria", strings(row.gap_analysis?.matched)], ["Recorded failed criteria", strings(row.gap_analysis?.failed)], ["Criteria needing verification", strings(row.gap_analysis?.needs_verification)]] as const) {
    if (items.length) matching.push({ title, items: [...items] });
  }
  if (row.matched_sector_hints?.length) matching.push({ title: "Recorded sector hints", items: row.matched_sector_hints.map((hint) => `${hint.sector || "Unspecified sector"}: ${(hint.matched_terms ?? []).join(", ")}`) });
  if (row.keyword_match) matching.push({ title: "Recorded GAIL keyword check", fields: Object.entries(row.keyword_match).filter(([, value]) => present(value)).map(([key, value]) => ({ label: fieldLabel(key), value: formatRecordedValue(value) })) });
  const recommendation: ReportSection[] = [];
  if (row.recommendation) {
    const rec = row.recommendation;
    if (rec.recommendation) recommendation.push({ title: "Recorded recommendation", items: [rec.recommendation] });
    for (const [key, title] of [["strengths", "Recorded strengths"], ["risks", "Recorded risks"], ["missing_requirements", "Recorded missing requirements"], ["recommended_actions", "Recorded actions"]] as const) {
      const items = strings(rec[key]);
      if (items.length) recommendation.push({ title, items });
    }
  }
  const metadata: ReportField[] = [];
  for (const [label, value] of [["Department / buyer", row.department], ["Tender start (as recorded)", row.start_date], ["Tender end (as recorded)", row.end_date]] as const) if (value) metadata.push({ label, value });
  if (row.pdf_text_status) metadata.push({ label: "PDF text extraction (recorded)", value: row.pdf_text_status });
  const review = [...strings(row.review_flags), ...strings(row.stage1?.missing_information)];
  if (row.exemption_assessment?.error) review.push(`Recorded exemption-check error: ${row.exemption_assessment.error}`);
  if (row.prequalification?.skipped_stages?.length) review.push(`Recorded skipped steps: ${row.prequalification.skipped_stages.join(", ")}.`);
  return {
    portal: input.portal === "gem" ? "GeM" : "GAIL", identity: bid || row.gail_reference_no || `GAIL-${internal}`,
    stableKey: `${input.portal}:${id}`, internalId: input.portal === "gail" && internal ? internal : undefined,
    title: string(row.item_description) || "Tender description not recorded", company: input.assessment.company_name || "Not recorded",
    assessmentTime: reportTimestamp(input.assessment.generated_at), exportTime: reportTimestamp(input.exportedAt), exportIso: input.exportedAt,
    classification: companyClass, metadata, decision: decision.verdict === "selected" ? "Selected" : "Rejected", storedStatus: string(row.status) || undefined,
    stage: stage ? `${stage} — ${STAGE_LABEL[stage]}` : "Not recorded (older or incomplete assessment)", stageReason: row.prequalification?.reason,
    score: { label: executionKnown ? "Suitability score" : "Stored suitability score", value: skipped ? null : score,
      execution: skipped ? "Not evaluated — Stage 2 scoring was skipped" : calculated ? "Stage 2 scoring executed" : "Score-execution metadata not recorded" },
    criteriaMatched: finite(row.stage1?.potential_score), verificationCount: decision.unverified.length, passedCount: decision.passed.length, failedCount: decision.failed.length,
    positiveReasons: strings(row.why_potential), negativeReasons: strings(row.why_non_potential),
    findings: requirementRows.map((item, i) => ({ number: i + 1, category: item.category || "Unspecified requirement", status: item.status || "Not recorded", clause: item.clause || "", reason: item.reason || "", originalStatus: string((item as Requirement & { original_status?: unknown }).original_status) || undefined })),
    scoring, matching, qualifications: qualificationSections(row), evidence, references: collectReferences(row), review, recommendation,
    method: string(input.assessment.method) || undefined,
  };
}

export function safeReportFilename(model: TenderReportModel): string {
  const key = model.stableKey.slice(model.stableKey.indexOf(":") + 1).replace(/[^A-Za-z0-9._-]+/g, "_").replace(/^[._-]+|[._-]+$/g, "").slice(0, 100) || "tender";
  const stamp = new Date(model.exportIso).toISOString().replace(/[-:]/g, "").replace(/\.\d{3}Z$/, "Z");
  return `TenderCrawl_${model.portal}_${key}_${stamp}.pdf`;
}
