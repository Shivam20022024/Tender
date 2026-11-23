import type { MatchResult, PrequalStage } from "../src/api/client";
import type { TenderReportInput } from "../src/reports/tenderReportModel";

export const TEST_EXPORT_TIME = "2026-11-21T09:30:00.000Z";
export function sampleInput(stage: PrequalStage = "POTENTIAL"): TenderReportInput {
  const ran = stage === "POTENTIAL";
  const row: MatchResult = {
    bid_id: `GEM/TEST/${stage}`, item_description: "Annual support and maintenance of procurement applications", department: "Example public procurement department",
    start_date: "20-11-2026", end_date: "30-11-2026 05:00 PM", bid_url: "https://example.org/tender/TEST",
    status: stage.toLowerCase(), suitability_score: ran ? 62.5 : 0, match_level: ran ? "Strong text match" : "Rejected early",
    prequalification: { stage, stage2_ran: ran, reason: `${stage} recorded reason`, skipped_stages: ran ? [] : ["similarity_and_scoring"] },
    stage1: { stage1_status: stage, potential_score: 50, missing_information: ["Company certificate validity requires review."] },
    potential_requirements: [
      { category: "minimum_experience", clause: "At least three years of similar services are required.", status: stage === "CLOSED" ? "Needs verification" : "Potentially meets", reason: "Company reports four years; similar-service scope still requires verification." },
      { category: stage === "CLOSED" ? "gem_bid_deadline" : "certification_or_registration", clause: "A valid certificate must be supplied.", status: ran ? "Needs verification" : "Potentially does not meet", reason: `${stage} finding ending FINAL_FINDING_SENTINEL` },
    ],
    score_components: { token_overlap: ran ? 50 : undefined, sector_heuristics: ran ? 12 : undefined, tfidf_cosine_similarity: ran ? 0.27 : null, semantic_similarity: ran ? 0.44 : null, weights_used: { token_overlap: 0.25, sector_heuristics: 0.15, tfidf_cosine_similarity: 0.3, semantic_similarity: 0.3 } },
    matched_capabilities: ran ? ["application support", "maintenance"] : [], unmatched_profile_terms: ran ? ["warehouse"] : [],
    evidence_snippets: ["FIRST_EVIDENCE_SENTINEL The bidder must maintain appropriate support coverage."],
    review_flags: ["Verify requirements against official tender documents."], pdf_text_status: "text_extracted_pymupdf", pdf_filename: "example-bid.pdf",
    bid_parameters: { emd_amount: { label: "EMD amount", value: 0, source: "bid_document" }, emd_required: { label: "EMD required", value: false, source: "bid_document" }, bidder_min_avg_turnover: { label: "Minimum average annual turnover", value: 1234567, source: "corrigendum 1", original_value: 2000000 } },
    exemption_assessment: stage === "CLOSED" ? null : { company_status: { startup: { is: true, evidence: ["licenses_approvals: Startup registration mentioned"] }, mse: { is: true, evidence: ["licenses_approvals: Udyam registration mentioned"] } }, startup: { company_is: true, status: "Needs verification", experience: { type: "unknown", criterion_present: true, action: "Verify source wording", evidence: [{ sentence: "Startup relaxation is subject to the tender conditions.", source: "bid document" }] } }, mse: { company_is: true, status: "Needs verification" } },
    recommendation: ran ? { recommendation: "Proceed with Caution", strengths: ["Relevant service capability recorded"], risks: ["Certificate validity remains unverified"], recommended_actions: ["Review the official certificate requirements."] } : { recommendation: "Not Recommended", recommended_actions: ["Review the recorded reasons."] },
  };
  return { portal: "gem", row, assessment: { company_name: "Example Procurement Services LLP", generated_at: "2026-11-20T10:14:27+00:00", method: "Stored screening assessment; no reassessment." }, exportedAt: TEST_EXPORT_TIME };
}

export function olderGailInput(): TenderReportInput {
  const input = sampleInput();
  input.portal = "gail";
  input.row = { ...input.row, bid_id: "GEM/TEST/SHARED_REFERENCE", gail_tender_id: "46915", gail_reference_no: "GEM/TEST/SHARED_REFERENCE", source: "gail", suitability_score: 24.5,
    prequalification: undefined, stage1: undefined, gap_analysis: undefined, deep_analysis: undefined, status: undefined, recommendation: undefined,
    gail_documents: [{ label: "Tender document", category: "tender", filename: "gail-example.pdf", available: true, url: "https://example.org/gail/tender.pdf" }],
    gail_evidence: { eligibility: [{ document: "gail-example.txt", document_category: "tender", page_number: 7, evidence: "GAIL_PAGE_EVIDENCE The supplier must provide the recorded qualification documents." }] },
  };
  return input;
}

export function stressInput(): TenderReportInput {
  const input = sampleInput();
  input.row.bid_id = "GEM/TEST/PAGINATION_200";
  input.row.item_description = "Long title: " + "procurement application maintenance and field support ".repeat(9);
  input.row.department = "A very long buyer / department name " + "regional procurement coordination office ".repeat(7);
  input.row.potential_requirements = Array.from({ length: 200 }, (_, index) => ({
    category: `requirement_${index + 1}`,
    clause: `CONDITION_${String(index + 1).padStart(3, "0")} The tender contains a recorded qualification condition.`,
    status: index % 3 === 0 ? "Needs verification" : "Potentially meets",
    reason: index === 7 ? "LONG_REASON_START " + "A long recorded explanation must flow across pages without loss of content. ".repeat(105) + " LONG_REASON_END_SENTINEL" : `EXPLANATION_${String(index + 1).padStart(3, "0")} The recorded evidence requires verification against the official source. END_${index + 1}`,
  }));
  input.row.evidence_snippets = ["https://example.org/" + "uninterrupted_source_identifier".repeat(15)];
  return input;
}

export function unicodeInput(): TenderReportInput {
  const input = sampleInput();
  input.row.bid_id = "GEM/TEST/UNICODE";
  input.row.item_description = "क्षेत्रीय योग्यता और वित्तीय आवश्यकताएँ — procurement assessment";
  input.row.potential_requirements = [
    { category: "qualification", clause: "प्राधिकरण प्रमाणपत्र तथा अनुभव", status: "Needs verification", reason: "हिन्दी परीक्षण: क्ष त्र ज्ञ श्र कि की कृ — वित्तीय प्रमाणपत्र की जाँच आवश्यक है।" },
    { category: "financial_requirement", clause: "₹1,23,456.00 · √ × ÷ ☐ ✓ ➢", status: "Potentially meets", reason: "Source private-use character: \uF050. Do not guess its meaning. UNICODE_END_SENTINEL" },
  ];
  return input;
}
