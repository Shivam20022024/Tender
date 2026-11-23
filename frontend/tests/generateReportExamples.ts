import { readFile, mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import type { GailExtras, MatchResult } from "../src/api/client";
import { REPORT_FONT_DICTIONARY } from "../src/reports/fonts";
import { buildTenderReportModel, type TenderReportInput } from "../src/reports/tenderReportModel";
import { createTenderReportBlob } from "../src/reports/tenderReportPdf";
import { olderGailInput, sampleInput, stressInput, TEST_EXPORT_TIME, unicodeInput } from "./reportFixtures";

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const output = path.resolve(process.env.REPORT_VERIFICATION_DIR || path.join(frontend, "../../verification/pdfs"));
await mkdir(output, { recursive: true });
const assets = path.join(frontend, "src/reports/assets");
const sources = JSON.parse(await readFile(path.join(assets, "sources.json"), "utf8")) as { file: string }[];
const vfs = Object.fromEntries(await Promise.all(sources.filter((item) => item.file.endsWith(".ttf")).map(async (item) => [item.file, (await readFile(path.join(assets, item.file))).toString("base64")])));
const cases: { name: string; input: TenderReportInput; markers?: string[] }[] = [
  { name: "synthetic-potential", input: sampleInput() },
  { name: "synthetic-non-potential", input: sampleInput("NON_POTENTIAL") },
  { name: "synthetic-early-rejected", input: sampleInput("REJECTED_EARLY") },
  { name: "synthetic-closed", input: sampleInput("CLOSED") },
  { name: "synthetic-older-gail", input: olderGailInput(), markers: ["GAIL_PAGE_EVIDENCE", "page 7"] },
  { name: "stress-200-findings", input: stressInput(), markers: ["LONG_REASON_START", "LONG_REASON_END_SENTINEL", "EXPLANATION_200", "END_200"] },
  { name: "unicode-deva-symbols", input: unicodeInput(), markers: ["UNICODE_END_SENTINEL", "U+F050", "Source-character notation"] },
];
const empty = sampleInput(); empty.row = { bid_id: "GEM/TEST/OPTIONAL_FIELDS", potential_requirements: [] }; empty.assessment = {};
cases.push({ name: "missing-optional-fields", input: empty, markers: ["Company classification: Not available in this assessment", "No requirement findings were recorded"] });
const zero = sampleInput(); zero.row.suitability_score = 0; zero.row.bid_id = "GEM/TEST/CALCULATED_ZERO";
cases.push({ name: "calculated-zero", input: zero, markers: ["0.0 / 100", "Stage 2 scoring executed"] });
const oversized = sampleInput(); oversized.row.bid_id = "GEM/TEST/OVERSIZED_FIRST_ROW";
oversized.row.potential_requirements![0].reason = "OVERSIZED_FIRST_START " + "This recorded explanation must continue over several pages while preserving the finding and repeated table headings. ".repeat(110) + " OVERSIZED_FIRST_END";
cases.push({ name: "oversized-first-row", input: oversized, markers: ["OVERSIZED_FIRST_START", "OVERSIZED_FIRST_END"] });
const largeEvidence = olderGailInput(); largeEvidence.row.gail_tender_id = "99999";
largeEvidence.row.gail_evidence = { eligibility: Array.from({ length: 40 }, (_, i) => ({ document: `evidence-${i}.txt`, page_number: i + 1, evidence: `GAIL_EVIDENCE_${String(i).padStart(3, "0")} ` + "Recorded source evidence remains available for manual review. ".repeat(9) + ` END_EVIDENCE_${i}` })) };
cases.push({ name: "large-gail-evidence", input: largeEvidence, markers: ["GAIL_EVIDENCE_000", "GAIL_EVIDENCE_039", "END_EVIDENCE_39"] });

// Optional read-only real-data verification. These inputs never enter source fixtures or the feature patch.
if (process.env.TENDER_REPORT_ORIGINAL) {
  const root = process.env.TENDER_REPORT_ORIGINAL;
  const gem = JSON.parse(await readFile(path.join(root, "eligibility_results.json"), "utf8"));
  const gail = JSON.parse(await readFile(path.join(root, "gail_eligibility_results.json"), "utf8"));
  const metadata = (report: { company_name?: string; generated_at?: string; method?: string }) => ({ company_name: report.company_name, generated_at: report.generated_at, method: report.method });
  for (const stage of ["POTENTIAL", "NON_POTENTIAL", "REJECTED_EARLY", "CLOSED"]) {
    const row = (gem.results as MatchResult[]).find((item) => item.prequalification?.stage === stage);
    if (!row) throw new Error(`Real-data fixture unavailable for ${stage}`);
    cases.push({ name: `saved-gem-${stage.toLowerCase().replace(/_/g, "-")}`, input: { portal: "gem", row, assessment: metadata(gem), exportedAt: TEST_EXPORT_TIME } });
  }
  const largest = (gem.results as MatchResult[]).reduce((a, b) => (b.potential_requirements?.length ?? 0) > (a.potential_requirements?.length ?? 0) ? b : a);
  cases.push({ name: "saved-gem-largest-findings", input: { portal: "gem", row: largest, assessment: metadata(gem), exportedAt: TEST_EXPORT_TIME } });
  cases.push({ name: "saved-gail-older-schema", input: { portal: "gail", row: gail.results[0] as MatchResult & GailExtras, assessment: metadata(gail), exportedAt: TEST_EXPORT_TIME } });
}

const results = [];
for (const { name, input, markers = [] } of cases) {
  const before = JSON.stringify(input);
  const model = buildTenderReportModel({ ...input, exportedAt: new Date().toISOString() });
  const started = performance.now();
  const blob = await createTenderReportBlob(model, { fonts: REPORT_FONT_DICTIONARY, vfs });
  if (JSON.stringify(input) !== before) throw new Error(`Input mutated: ${name}`);
  const file = `${name}.pdf`;
  await writeFile(path.join(output, file), new Uint8Array(await blob.arrayBuffer()));
  results.push({ file, identity: model.identity, stableKey: model.stableKey, findings: model.findings.length, skipped: input.row.prequalification?.stage2_ran === false, classificationMissing: model.classification.summary === "Not available in this assessment", markers, bytes: blob.size, milliseconds: Math.round(performance.now() - started), inputUnchanged: true });
  console.log(`${file}: ${model.findings.length} findings, ${blob.size} bytes`);
}
await writeFile(path.join(output, "expectations.json"), JSON.stringify(results, null, 2));
const uiGem = [sampleInput(), sampleInput("NON_POTENTIAL"), sampleInput("REJECTED_EARLY"), sampleInput("CLOSED")];
for (let i = 4; i < 12; i++) { const input = sampleInput(); input.row.bid_id = `GEM/TEST/EXTRA_${i}`; uiGem.push(input); }
uiGem[4] = unicodeInput();
const secondGail = olderGailInput(); secondGail.row.gail_tender_id = "46916"; secondGail.row.bid_id = "GAIL/TEST/SECOND"; secondGail.row.keyword_match = { matched: false, keywords_checked: ["support"] };
const firstGail = olderGailInput(); firstGail.row.keyword_match = { matched: true, keyword: "support", keywords_checked: ["support"] };
await writeFile(path.join(output, "ui-fixtures.json"), JSON.stringify({ gem: uiGem, gail: [firstGail, secondGail] }));
