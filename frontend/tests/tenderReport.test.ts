import assert from "node:assert/strict";
import { test } from "node:test";
import { buildTenderReportModel, findStoredAssessment, formatRecordedValue, reportTimestamp, safeHttpUrl, safeReportFilename } from "../src/reports/tenderReportModel";
import { reportTextRuns } from "../src/reports/fonts";
import { buildDocumentDefinition, wrapLongTokens } from "../src/reports/tenderReportPdf";
import { olderGailInput, sampleInput, stressInput, unicodeInput } from "./reportFixtures";

for (const stage of ["POTENTIAL", "NON_POTENTIAL", "REJECTED_EARLY", "CLOSED"] as const) test(`faithful ${stage} snapshot and score semantics`, () => {
  const source = sampleInput(stage), before = structuredClone(source);
  const model = buildTenderReportModel(source);
  assert.equal(model.identity, source.row.bid_id);
  assert.equal(model.portal, "GeM");
  assert.equal(model.score.value, stage === "POTENTIAL" ? 62.5 : null);
  assert.equal(model.decision, stage === "POTENTIAL" ? "Selected" : "Rejected");
  assert.equal(model.findings[1].reason, source.row.potential_requirements![1].reason);
  assert.equal(model.verificationCount, stage === "POTENTIAL" || stage === "CLOSED" ? 1 : 0);
  assert.equal(model.criteriaMatched, 50);
  assert.deepEqual(source, before);
});

test("legacy GAIL identity is explicit even with a GeM-style reference", () => {
  const model = buildTenderReportModel(olderGailInput());
  assert.equal(model.portal, "GAIL"); assert.equal(model.stableKey, "gail:46915");
  assert.equal(model.identity, "GEM/TEST/SHARED_REFERENCE");
  assert.equal(model.score.label, "Stored suitability score"); assert.equal(model.score.value, 24.5);
  assert.match(model.stage, /Not recorded/); assert.equal(model.recommendation.length, 0);
  assert.ok(model.evidence.some((item) => item.reference?.includes("page 7")));
});

test("discovery lists offer exports only for unique, portal-specific stored assessments", () => {
  const gem = sampleInput().row, gail = olderGailInput().row;
  assert.equal(findStoredAssessment([gem], "gem", gem.bid_id), gem);
  assert.equal(findStoredAssessment([gail], "gail", "46915"), gail);
  assert.equal(findStoredAssessment([gail], "gem", gail.bid_id), undefined);
  assert.equal(findStoredAssessment([gem], "gem", "UNASSESSED"), undefined);
  assert.equal(findStoredAssessment([gem, structuredClone(gem)], "gem", gem.bid_id), undefined);
});

test("real calculated zero is retained; missing scores are never coerced to zero", () => {
  const input = sampleInput(); input.row.suitability_score = 0;
  assert.equal(buildTenderReportModel(input).score.value, 0);
  input.row.suitability_score = undefined;
  assert.equal(buildTenderReportModel(input).score.value, null);
});

test("classifications are recorded flags, never onboarding modes or verified certificates", () => {
  const model = buildTenderReportModel(sampleInput());
  assert.match(model.classification.summary, /Startup and MSE/);
  assert.ok(model.classification.details.some((text) => text.includes("not document-verified")));
  assert.equal(buildTenderReportModel(sampleInput("CLOSED")).classification.summary, "Not available in this assessment");
  const input = sampleInput(); input.row.exemption_assessment = { company_status: { startup: { is: false }, mse: { is: false } } };
  const missing = buildTenderReportModel(input);
  assert.match(missing.classification.summary, /No recognition identified/);
  assert.ok(missing.classification.details.some((text) => text.includes("not proof of non-recognition")));
});

test("a recorded status basis and onboarding mode are printed instead of 'not recorded'", () => {
  const input = sampleInput();
  input.row.exemption_assessment = { company_status: { startup: { is: true, basis: "onboarding mode" }, mse: { is: false } }, onboarding_mode: "Startup" } as typeof input.row.exemption_assessment;
  const model = buildTenderReportModel(input);
  assert.match(model.classification.summary, /Startup — onboarding mode/);
  assert.ok(model.classification.details.some((text) => text === "Startup: yes — onboarding mode."));
  assert.ok(model.classification.details.some((text) => text.startsWith("Onboarding mode: Startup.") && text.includes("upload the DPIIT / Udyam proof")));
  assert.ok(!model.classification.details.some((text) => text.includes("are not recorded")));
  const verified = sampleInput();
  verified.row.exemption_assessment = { company_status: { startup: { is: false }, mse: { is: true, basis: "document-verified" } }, onboarding_mode: "MSME" } as typeof verified.row.exemption_assessment;
  assert.ok(!buildTenderReportModel(verified).classification.details.some((text) => text.includes("upload the DPIIT")));
  const experienced = sampleInput();
  experienced.row.exemption_assessment = { company_status: { startup: { is: false }, mse: { is: false } }, onboarding_mode: "Experienced Company" } as typeof experienced.row.exemption_assessment;
  assert.match(buildTenderReportModel(experienced).classification.summary, /onboarding mode: Experienced Company/);
});

test("model is independent from later background mutations and excludes aggregate contents", () => {
  const input = sampleInput(); const model = buildTenderReportModel(input);
  input.row.potential_requirements![0].reason = "OTHER_TENDER_LEAK";
  input.row.exemption_assessment!.company_status = { startup: { is: false } };
  input.assessment.company_name = "OTHER_COMPANY_LEAK";
  const doc = JSON.stringify(buildDocumentDefinition(model));
  assert.ok(!doc.includes("OTHER_TENDER_LEAK")); assert.ok(!doc.includes("OTHER_COMPANY_LEAK"));
  assert.equal(model.classification.summary, "Startup and MSE — matcher-recorded");
});

test("structured formatting preserves zeroes, false, arrays, nested values and INR", () => {
  assert.equal(formatRecordedValue(0), "0"); assert.equal(formatRecordedValue(false), "No");
  assert.equal(formatRecordedValue(0, "emd_amount"), "₹0");
  assert.match(formatRecordedValue({ granted: false, amount_inr: 0, values: [0, false] }), /Granted: No/);
  assert.ok(!formatRecordedValue({ nested: { value: 3 } }).includes("[object Object]"));
  const fields = buildTenderReportModel(sampleInput()).qualifications.flatMap((section) => section.fields ?? []);
  assert.ok(fields.some((field) => field.label === "EMD required" && field.value === "No"));
});

test("missing optional data and unknown statuses stay explicit", () => {
  const input = sampleInput(); input.row = { bid_id: "GEM/TEST/EMPTY", potential_requirements: [{ status: "Unclear source status" }] }; input.assessment = {};
  const model = buildTenderReportModel(input);
  assert.equal(model.score.value, null); assert.equal(model.company, "Not recorded");
  assert.equal(model.findings[0].status, "Unclear source status"); assert.equal(model.verificationCount, 1);
  assert.equal(model.evidence.length, 0); assert.equal(model.recommendation.length, 0);
  assert.doesNotThrow(() => buildDocumentDefinition(model));
});

test("superseded status and original parameter values survive presentation", () => {
  const input = sampleInput(); Object.assign(input.row.potential_requirements![0], { original_status: "Potentially does not meet" });
  const model = buildTenderReportModel(input);
  assert.equal(model.findings[0].originalStatus, "Potentially does not meet");
  assert.ok(JSON.stringify(model.qualifications).includes("Originally recorded"));
});

test("safe identities, filenames and timestamps", () => {
  const input = sampleInput(); input.row.bid_id = '../../CON:?<>|\\/ tender';
  const name = safeReportFilename(buildTenderReportModel(input));
  assert.match(name, /^TenderCrawl_GeM_[A-Za-z0-9._-]+\.pdf$/); assert.ok(!name.includes(".."));
  assert.match(reportTimestamp("2026-11-20T09:30:00"), /time zone not recorded/);
  assert.match(reportTimestamp("2026-11-20T09:30:00+05:30"), /04:00:00 UTC/);
  input.row.bid_id = undefined; assert.throws(() => buildTenderReportModel(input), /identifier/);
});

test("links never execute HTML, javascript, file URLs or authenticated URLs", () => {
  for (const url of ["javascript:alert(1)", "file:///secret", "https://user:pass@example.org/", "<script>bad</script>"]) assert.equal(safeHttpUrl(url), undefined);
  assert.equal(safeHttpUrl("https://example.org/doc"), "https://example.org/doc");
});

test("Unicode shaping runs preserve Devanagari clusters and explicitly mark private glyphs", () => {
  const text = "क्षेत्रीय योग्यता और वित्तीय आवश्यकताएँ है। ₹ √ × ÷ ☐ ✓ ➢";
  const unknown = new Set<string>(); const runs = reportTextRuns(text, unknown);
  assert.equal(runs.map((run) => run.text).join(""), text); assert.equal(unknown.size, 0);
  assert.ok(runs.some((run) => run.font === "ReportDevanagari" && run.text.includes("क्षेत्रीय")));
  assert.equal(reportTextRuns("\uF050", unknown)[0].text, "[source U+F050]"); assert.ok(unknown.has("U+F050"));
});

test("stress table retains all findings, long endings and breakable rows", () => {
  const input = stressInput(), before = structuredClone(input), model = buildTenderReportModel(input), doc = buildDocumentDefinition(model);
  const serialized = JSON.stringify(doc);
  for (const token of ["R001", "R200", "LONG_REASON_END_SENTINEL", "EXPLANATION_200"]) assert.ok(serialized.includes(token));
  assert.match(serialized, /"dontBreakRows":false/); assert.match(serialized, /"headerRows":1/);
  assert.equal(model.findings.length, 200); assert.deepEqual(input, before);
  const long = "identifier".repeat(100); assert.equal(wrapLongTokens(long).replace(/\u200b/g, ""), long);
});

test("Unicode document includes explicit notation and distinct score measures", () => {
  const doc = JSON.stringify(buildDocumentDefinition(buildTenderReportModel(unicodeInput())));
  assert.ok(doc.includes("Source-character notation")); assert.ok(doc.includes("U+F050"));
  assert.ok(doc.includes("Stage-1 criteria matched")); assert.ok(doc.includes("Suitability score"));
});
