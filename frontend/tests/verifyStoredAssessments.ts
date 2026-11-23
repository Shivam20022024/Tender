import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { buildTenderReportModel, findStoredAssessment, type TenderReportInput } from "../src/reports/tenderReportModel";
import { decide, scoreOf, stageOf } from "../src/lib/decision";

const root = process.env.TENDER_REPORT_ORIGINAL;
const output = process.env.REPORT_ITERATION_DIR;
if (!root || !output) throw new Error("Set TENDER_REPORT_ORIGINAL and REPORT_ITERATION_DIR.");
fs.mkdirSync(output, { recursive: true });
const summaries = [], cases: Record<string, unknown>[] = [];
for (const portal of ["gem", "gail"] as const) {
  const report = JSON.parse(fs.readFileSync(path.join(root, portal === "gem" ? "eligibility_results.json" : "gail_eligibility_results.json"), "utf8"));
  const rows: TenderReportInput["row"][] = report.results;
  const keys = new Set<string>(), groups = new Map<string, TenderReportInput["row"]>();
  const counts: Record<string, number> = {};
  for (const row of rows) {
    const id = String(portal === "gem" ? row.bid_id : row.gail_tender_id || row.bid_id);
    assert.ok(id && id !== "undefined", "Missing identity");
    const input = { portal, row, assessment: { company_name: report.company_name, generated_at: report.generated_at, method: report.method }, exportedAt: new Date().toISOString() };
    const model = buildTenderReportModel(input);
    assert.equal(model.stableKey, `${portal}:${id}`);
    assert.ok(!keys.has(model.stableKey), `Duplicate: ${model.stableKey}`); keys.add(model.stableKey);
    assert.equal(findStoredAssessment(rows, portal, id), row);
    assert.equal(model.findings.length, row.potential_requirements?.length ?? 0);
    model.findings.forEach((finding, i) => {
      assert.equal(finding.clause, row.potential_requirements![i].clause || "");
      assert.equal(finding.reason, row.potential_requirements![i].reason || "");
      assert.equal(finding.status, row.potential_requirements![i].status || "Not recorded");
    });
    assert.equal(model.score.value, scoreOf(row));
    assert.equal(model.decision.toLowerCase(), decide(row).verdict);
    const stage = stageOf(row) ?? "older-schema", verdict = decide(row).verdict;
    counts[stage] = (counts[stage] ?? 0) + 1; counts[verdict] = (counts[verdict] ?? 0) + 1;
    const group = `${stage}:${verdict}`;
    if (!groups.has(group)) groups.set(group, row);
  }
  assert.equal(findStoredAssessment(rows, portal, "__NOT_AN_ASSESSED_TENDER__"), undefined);
  for (const [group, row] of groups) {
    cases.push({ portal, group, id: String(portal === "gem" ? row.bid_id : row.gail_tender_id || row.bid_id), visibleId: row.bid_id, stage: stageOf(row), verdict: decide(row).verdict, score: scoreOf(row), findingCount: row.potential_requirements?.length ?? 0 });
  }
  summaries.push({ portal, rows: rows.length, stable_unique_identities: keys.size, models_and_findings: "PASS", assessment_lookup_and_unassessed_exclusion: "PASS", classifications: counts });
}
fs.writeFileSync(path.join(output, "all-row-coverage.json"), JSON.stringify({ summaries, representativeCases: cases }, null, 2));
console.log(JSON.stringify({ summaries, representativeCases: cases }, null, 2));
