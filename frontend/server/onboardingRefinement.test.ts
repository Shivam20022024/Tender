import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { acceptedSectors, parseMaxEmd, pathsAfterRemoval, sectorSuggestions } from "../src/lib/onboarding.ts";
import { createCompanyOnboarding } from "./companyOnboarding.ts";

test("EMD retains blank vs zero and normalizes exact INR without rounding", () => {
  for (const [raw, expected] of [[null, null], ["", null], [" ", null], [0, 0], ["0", 0], [500000, 500000], ["5,00,000", 500000], ["5 lakh", 500000], ["0.5 crore", 5000000], ["₹ 5,00,000", 500000], ["0.00001 lakh", 1]] as const)
    assert.equal(parseMaxEmd(raw), expected);
  for (const raw of [-1, Infinity, NaN, true, "-1", "1 billion", "1e5", "5,000,00", "0.5", "9007199254740992", "₹", {}])
    assert.throws(() => parseMaxEmd(raw));
});

test("sectors require explicit grounded activities, support multiple suggestions and accepted choices", () => {
  const profile = { business: { description: "IT services and civil construction", capabilities: ["Electrical contracting"] }, provenance: {
    "business.description": { basis: "document_supported", evidence: [{ quote: "Activities: IT services and civil construction" }] },
    "business.capabilities": { basis: "document_supported", evidence: [{ quote: "Electrical contracting" }] },
  } };
  assert.deepEqual(sectorSuggestions(profile), ["IT services", "Electrical contracting", "Civil construction"]);
  assert.deepEqual(acceptedSectors(["IT services", "IT services", "fake", "__proto__"]), ["IT services"]);
  profile.provenance["business.description"].basis = "self_declared";
  profile.provenance["business.capabilities"].evidence[0].quote = "We do not provide electrical contracting";
  assert.deepEqual(sectorSuggestions(profile), []);
  assert.deepEqual(sectorSuggestions({ business: { description: "systems and solutions" } }), []);
});

test("review actions follow the same surviving array record", () => {
  assert.deepEqual(pathsAfterRemoval(["identity.pan", "financials.0", "financials.1.owner", "financials.2", "credentials.1"], "financials", 0),
    ["identity.pan", "financials.0.owner", "financials.1", "credentials.1"]);
});

test("legacy republication preserves structured preferences and rejects contradicting company edits", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "onboarding-legacy-"));
  const existing = { company_name: "Example LLP", description: "IT services", company_profile_v1: { mode: "Startup", preferences: { max_emd_inr: 0 }, company: { credentials: [{ name: "ISO 9001" }] } } };
  fs.writeFileSync(path.join(root, "company_profile.json"), JSON.stringify(existing));
  let written: any;
  const service = createCompanyOnboarding({ root, busy: () => false, read: () => existing, build: body => body, write: profile => { written = profile; } });
  try {
    await service.publish({ company_name: "Example LLP", description: "IT services" });
    assert.deepEqual(written.company_profile_v1, existing.company_profile_v1);
    await assert.rejects(service.publish({ company_name: "Example LLP", description: "Changed silently" }), /inconsistent/);
    await assert.rejects(service.publish({ company_name: "Different company", description: "IT services" }), /inconsistent/);
  } finally { fs.rmSync(root, { recursive: true, force: true }); }
});
