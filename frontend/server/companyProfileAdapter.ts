import fs from "node:fs";
import path from "node:path";
import type { RequestHandler } from "express";

type Dict = Record<string, any>;

/** Map the free-text entity type found in documents onto the fixed list the saved profile accepts. */
export function canonicalEntityType(raw: unknown): string {
  const text = String(raw ?? "").toLowerCase().replace(/[^a-z0-9/& ]+/g, " ").replace(/\s+/g, " ").trim();
  if (!text) return "";
  const allowed = ["Private limited", "Public limited", "LLP", "Partnership", "Proprietorship", "Trust / Society / NGO", "Government entity", "Other"];
  const exact = allowed.find(item => item.toLowerCase() === text);
  if (exact) return exact;
  if (/\bllp\b|limited liability partnership/.test(text)) return "LLP";
  if (/private (limited|ltd)|pvt/.test(text)) return "Private limited";
  if (/public (limited|ltd)|\bltd\b|\blimited\b/.test(text)) return "Public limited";
  if (/partnership|\bfirm\b/.test(text)) return "Partnership";
  if (/proprietor|sole/.test(text)) return "Proprietorship";
  if (/trust|society|ngo|non profit|section 8/.test(text)) return "Trust / Society / NGO";
  if (/government|govt|psu|public sector/.test(text)) return "Government entity";
  return "Other";
}

/** Publish the existing normalized projection without changing extraction rules. */
export function adaptCompanyProfile(legacy: Dict, build: (body: Dict) => Dict, body: Dict): Dict {
  const legalEntity = canonicalEntityType(legacy.legal_entity_type);
  const saved = build({ ...body, ...legacy, legal_entity_type: legalEntity, business_sectors: body.business_sectors });
  for (const key of ["employee_count", "years_experience"])
    if (legacy[key] === 0) saved[key] = 0;
  // An unestablished history is not an affirmative declaration of no completed work.
  if (!legacy.completed_projects)
    saved.completed_projects = "Completion history not established; requires verification.";
  const recognition: string[] = [];
  if (legacy.is_startup === true) recognition.push("DPIIT recognized startup");
  if (legacy.is_mse === true) recognition.push("Micro or Small enterprise (MSME / Udyam)");
  saved.licenses_approvals = [saved.licenses_approvals, ...recognition].filter(Boolean).join("\n");
  // FY records stay in company_profile_v1. No arbitrary annual/average turnover is selected.
  return saved;
}

/** Keep old files intact, but do not offer their rows/PDFs for a newly saved profile. */
export function assessmentFreshness(root: string): RequestHandler {
  return (req, res, next) => {
    if (req.method !== "GET") return next();
    const gail = req.path.startsWith("/api/gail/");
    const bihar = req.path.startsWith("/api/bihar/");
    const relevant = ["/api/overview", "/api/eligibility", "/api/eligibility/download",
      "/api/gail/eligibility", "/api/gail/eligibility/download", "/api/gail/status",
      "/api/bihar/eligibility", "/api/bihar/eligibility/download", "/api/bihar/status"].includes(req.path);
    if (!relevant) return next();
    const file = path.join(root, bihar ? "bihar_eligibility_results.json" : gail ? "gail_eligibility_results.json" : "eligibility_results.json");
    if (!fs.existsSync(file)) return next();
    let stale = true;
    try {
      const profileFile = path.join(root, "company_profile.json");
      const profile = JSON.parse(fs.readFileSync(profileFile, "utf8"));
      const report = JSON.parse(fs.readFileSync(file, "utf8"));
      stale = report.company_name !== profile.company_name ||
        !(Date.parse(report.generated_at) >= fs.statSync(profileFile).mtimeMs);
    } catch { /* Missing or unreadable identity/date cannot establish freshness. */ }
    if (!stale) return next();
    const warning = `Saved ${bihar ? "Bihar" : gail ? "GAIL" : "GeM"} assessments are preserved but need refreshing for the current company profile. Run the existing matching action before viewing results or downloading reports.`;
    if (req.path.endsWith("/download")) { res.status(409).json({ error: warning }); return; }
    const json = res.json.bind(res);
    res.json = ((data: Dict) => {
      const clean: Dict = { ...data, warnings: [...(data.warnings || []), warning], assessmentsStale: true };
      if (req.path === "/api/overview") clean.eligibility = { exists: false, results: [] };
      else if (req.path === "/api/gail/status" || req.path === "/api/bihar/status") clean.matcherReport = { ...data.matcherReport, exists: false, stale: true };
      else Object.assign(clean, { exists: false, report: {}, results: [] });
      return json(clean);
    }) as typeof res.json;
    next();
  };
}
