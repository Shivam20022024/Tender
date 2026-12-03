/**
 * TenderCrawl bridge: a local-only Express server that mirrors dashboard.py.
 *
 * It reads and writes the same JSON files and launches the same Python
 * scripts as the Streamlit dashboard. It never edits Python code, never
 * installs anything, and only listens on 127.0.0.1.
 */
import express, { type NextFunction, type Request, type Response } from "express";
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { PyFloat, pyDumps, pyLoads } from "./pyjson.ts";
import { pythonProblem, pythonProcesses, resolvePython, runsScript, type JobExit } from "./runtime.ts";
import { createCompanyOnboarding } from "./companyOnboarding.ts";
import { assessmentFreshness } from "./companyProfileAdapter.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = process.env.TENDERCRAWL_ROOT
  ? path.resolve(process.env.TENDERCRAWL_ROOT)
  : path.resolve(__dirname, "../..");
const PYTHON = resolvePython(ROOT, process.env.TENDERCRAWL_PYTHON);
const MODE = process.env.TENDERCRAWL_MODE === "preview" ? "preview" : "live";
const JOB_RUNNER = path.resolve(__dirname, "../../runtime/run_job.py");
const completed: Record<string, JobExit> = {};
const TENDERS = path.join(ROOT, "tender_results.json");
const PDF_RESULTS = path.join(ROOT, "pdf_results.json");
const MATCH_RESULTS = path.join(ROOT, "eligibility_results.json");
const CONFIG = path.join(ROOT, "scheduler_config.json");
const COMPANY_PROFILE = path.join(ROOT, "company_profile.json");
const LOGS = path.join(ROOT, "dashboard_logs");
const PDF_DIR = path.join(ROOT, "downloaded_pdfs");
const DIST = path.resolve(__dirname, "../dist");
const HOST = process.env.HOST || (process.env.RENDER ? "0.0.0.0" : "127.0.0.1");
const PORT = Number(process.env.PORT || 8787);
const SERVE_STATIC = process.argv.includes("--static");

type FieldSpec = { key: string; label: string; type: string; options?: string[]; help?: string };
type Dict = Record<string, unknown>;

const SECTOR_FIELDS = JSON.parse(
  fs.readFileSync(path.resolve(__dirname, "../src/config/sectorFields.json"), "utf8"),
) as Record<string, FieldSpec[]>;
const SECTOR_OPTIONS = Object.keys(SECTOR_FIELDS);
const LEGAL_ENTITY_TYPES = [
  "", "Private limited", "Public limited", "LLP", "Partnership", "Proprietorship",
  "Trust / Society / NGO", "Government entity", "Other",
];
// dashboard.py's read_json default for scheduler_config.json.
const CONFIG_DEFAULTS: Dict = {
  enabled: false,
  time: "09:30",
  run_pdf_after_crawl: false,
  keywords: ["solar", "construction", "electrical"],
  max_pages: null,
  max_results: null,
};

const JOBS = {
  crawler: { script: "tender_scrapper.py", log: "crawler.log" },
  pdf: { script: "pdf_scrapper.py", log: "pdf_scraper.log" },
  matcher: { script: "eligibility_matcher.py", log: "eligibility_matcher.log" },
} as const;
type JobName = keyof typeof JOBS;

const LOG_FILES: Record<string, string> = {
  crawler: "crawler.log",
  pdf_scraper: "pdf_scraper.log",
  scheduler: "scheduler.log",
  eligibility_matcher: "eligibility_matcher.log",
};

class HttpError extends Error {
  constructor(public status: number, message: string, public errors?: string[]) {
    super(message);
  }
}

// ---------------------------------------------------------------- helpers

const isDict = (value: unknown): value is Dict =>
  typeof value === "object" && value !== null && !Array.isArray(value) && !(value instanceof PyFloat);

/** read_json(path, default): missing → default; unreadable/invalid → default plus a warning. */
function readJson(file: string, fallback: unknown, warnings: string[]): unknown {
  try {
    if (!fs.existsSync(file)) return fallback;
    return pyLoads(fs.readFileSync(file, "utf8"));
  } catch {
    warnings.push(`Could not read ${path.basename(file)}; using default data.`);
    return fallback;
  }
}

/** write_json_safely: write <file>.tmp, then rename it over the target. */
function writeJsonSafely(file: string, data: Dict): void {
  const temp = `${file}.tmp`;
  fs.writeFileSync(temp, pyDumps(data), "utf8");
  fs.renameSync(temp, file);
}

/** records(data), exactly as in dashboard.py. */
function records(data: unknown): Dict[] {
  if (Array.isArray(data)) return data.filter(isDict);
  if (isDict(data)) {
    for (const key of ["tenders", "results", "records", "data"]) {
      const value = data[key];
      if (Array.isArray(value)) return value.filter(isDict);
    }
    return [data];
  }
  return [];
}

/** datetime.now().isoformat(timespec="seconds") */
function isoLocalSeconds(date = new Date()): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${p(date.getMonth() + 1)}-${p(date.getDate())}T${p(date.getHours())}:${p(date.getMinutes())}:${p(date.getSeconds())}`;
}

/** Last `limit` characters of a log, like tail() in dashboard.py. */
function tail(file: string, limit = 12000): string {
  if (!fs.existsSync(file)) return "No log output yet.";
  const text = fs.readFileSync(file, "utf8");
  const window = text.length > limit * 2 ? text.slice(-limit * 2) : text;
  return Array.from(window).slice(-limit).join("");
}

const pyStr = (value: unknown): string => (typeof value === "string" ? value : value == null ? "" : String(value));

/** Python's int() for the config carry-over values. */
function pyInt(value: unknown, key: string): number {
  if (value instanceof PyFloat) return Math.trunc(value.value);
  if (typeof value === "number" && Number.isFinite(value)) return Math.trunc(value);
  if (typeof value === "boolean") return value ? 1 : 0;
  if (typeof value === "string" && /^\s*[+-]?\d+\s*$/.test(value)) return Number.parseInt(value, 10);
  throw new HttpError(400, `scheduler_config.json has a non-integer value for ${key}.`);
}

/** str.splitlines() */
const splitLines = (text: string): string[] =>
  text.split(/\r\n|[\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029]/);

const sanitizeBid = (bid: string): string => bid.replace(/[^A-Za-z0-9_-]/g, "_");

/** Map each bid to its saved PDF file name inside downloaded_pdfs/. */
function pdfFileMap(tenders: Dict[], pdfs: Dict[]): Record<string, string> {
  let files: string[] = [];
  try {
    files = fs.readdirSync(PDF_DIR).filter((name) => name.toLowerCase().endsWith(".pdf")).sort();
  } catch {
    return {};
  }
  const available = new Set(files);
  const map: Record<string, string> = {};
  for (const row of pdfs) {
    const bid = pyStr(row.bid_id).trim();
    const saved = pyStr(row.saved_path);
    if (bid && saved && pyStr(row.status).toLowerCase() === "downloaded" && available.has(path.basename(saved))) {
      map[bid] = path.basename(saved);
    }
  }
  for (const tender of tenders) {
    const bid = pyStr(tender.bid_id).trim();
    if (!bid || map[bid]) continue;
    const prefix = `${sanitizeBid(bid)}_`;
    const match = files.find((name) => name.startsWith(prefix));
    if (match) map[bid] = match;
  }
  return map;
}

function readConfig(warnings: string[]): Dict {
  const data = readJson(CONFIG, null, warnings);
  return { ...CONFIG_DEFAULTS, ...(isDict(data) ? data : {}) };
}

function readProfile(warnings: string[]): Dict {
  const data = readJson(COMPANY_PROFILE, {}, warnings);
  return isDict(data) ? data : {};
}

function profileReady(warnings: string[]): boolean {
  return fs.existsSync(COMPANY_PROFILE) && Boolean(readProfile(warnings).company_name);
}

// ---------------------------------------------------------------- jobs

type RunInfo = { pid: number; startedAt: string; source: "bridge" | "external" };
const started = new Map<JobName, RunInfo>();

function isAlive(pid: number): boolean {
  try {
    process.kill(pid, 0);
    return true;
  } catch (error) {
    return (error as NodeJS.ErrnoException).code === "EPERM";
  }
}

/** Python processes running a script, whoever launched them (dashboard, scheduler, this bridge). */
function externalRuns(): Map<JobName, number> {
  const found = new Map<JobName, number>();
  for (const { pid, command } of pythonProcesses()) {
    for (const [job, spec] of Object.entries(JOBS) as [JobName, (typeof JOBS)[JobName]][]) {
      if (runsScript(command, path.join(ROOT, spec.script)) && !found.has(job)) found.set(job, pid);
    }
  }
  return found;
}

function runningJobs(): Partial<Record<JobName, RunInfo>> {
  const result: Partial<Record<JobName, RunInfo>> = {};
  for (const [job, info] of started) {
    if (isAlive(info.pid)) result[job] = info;
    else started.delete(job);
  }
  for (const [job, pid] of externalRuns()) {
    if (!result[job]) result[job] = { pid, startedAt: "", source: "external" };
  }
  return result;
}

/** launch(script, logname) from dashboard.py, plus a guard against duplicate runs. */
function launch(job: JobName, onExit?: (code: number | null) => void): string {
  const { script, log } = JOBS[job];
  const scriptPath = path.join(ROOT, script);
  const problem = pythonProblem(PYTHON, "TENDERCRAWL_PYTHON");
  if (problem) throw new HttpError(503, problem);
  if (!fs.existsSync(scriptPath)) throw new HttpError(500, `${script} not found in ${ROOT}`);
  const current = runningJobs()[job];
  if (current) throw new HttpError(409, `${script} is already running (PID ${current.pid}).`);

  fs.mkdirSync(LOGS, { recursive: true });
  const logPath = path.join(LOGS, log);
  fs.appendFileSync(logPath, `\n\n===== Started ${isoLocalSeconds()} =====\n`, "utf8");
  const fd = fs.openSync(logPath, "a");
  try {
    const child = spawn(PYTHON, ["-B", "-u", scriptPath], { cwd: ROOT, env: { ...process.env, PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8", PYTHONDONTWRITEBYTECODE: "1" }, windowsHide: true, stdio: ["ignore", fd, fd], detached: true });
    child.on("error", (error) => { completed[job] = { exitCode: null, signal: null, finishedAt: new Date().toISOString(), error: error.message }; fs.appendFileSync(logPath, `Launch failed: ${error.message}\n`); });
    if (!child.pid) throw new HttpError(500, `Could not start ${script}.`);
    const pid = child.pid;
    delete completed[job];
    started.set(job, { pid, startedAt: new Date().toISOString(), source: "bridge" });
    const forget = () => {
      if (started.get(job)?.pid === pid) started.delete(job);
    };
    child.on("exit", (code, signal) => {
      completed[job] = { exitCode: code, signal, finishedAt: new Date().toISOString() };
      fs.appendFileSync(logPath, `\n===== ${script} finished: exit=${code}, signal=${signal ?? "none"} =====\n`);
      forget();
      onExit?.(code);
    });
    child.on("error", forget);
    child.unref();
  } finally {
    fs.closeSync(fd);
  }
  return `${script} started. See dashboard_logs/${log}.`;
}

// ---------------------------------------------------------------- profile

function widgetDefault(field: FieldSpec, value: unknown): unknown {
  switch (field.type) {
    case "multiselect":
      return Array.isArray(value) ? value.filter((item) => field.options?.includes(item as string)) : [];
    case "number": {
      const number = value instanceof PyFloat ? value.value : Number(value);
      return new PyFloat(value != null && value !== "" && Number.isFinite(number) ? number : 0);
    }
    case "yesno":
      return ["Unknown", "Yes", "No"].includes(value as string) ? value : "Unknown";
    default:
      return pyStr(value);
  }
}

/** Coerce a submitted sector widget value the way the Streamlit widget returns it. */
function sectorValue(field: FieldSpec, raw: unknown, existing: unknown, errors: string[]): unknown {
  if (raw === undefined) return widgetDefault(field, existing);
  switch (field.type) {
    case "multiselect": {
      const picked = Array.isArray(raw) ? raw.map(pyStr) : [];
      return picked.filter((item, index) => field.options?.includes(item) && picked.indexOf(item) === index);
    }
    case "number": {
      const number = Number(raw);
      if (!Number.isFinite(number) || number < 0) {
        errors.push(`${field.label} must be a number of 0 or more.`);
        return new PyFloat(0);
      }
      return new PyFloat(number);
    }
    case "yesno":
      return ["Unknown", "Yes", "No"].includes(raw as string) ? raw : "Unknown";
    default:
      return pyStr(raw);
  }
}

function numberField(body: Dict, key: string, label: string, max: number, integer: boolean, errors: string[]): number {
  const raw = body[key];
  const number = raw === undefined || raw === null || raw === "" ? 0 : Number(raw);
  if (!Number.isFinite(number) || number < 0 || number > max) {
    errors.push(
      max === Infinity ? `${label} must be 0 or more.` : `${label} must be between 0 and ${max.toLocaleString("en-IN")}.`,
    );
    return 0;
  }
  return integer ? Math.trunc(number) : number;
}

function buildProfile(body: Dict): Dict {
  const warnings: string[] = [];
  const existing = readProfile(warnings);
  const existingDetails = isDict(existing.sector_details) ? existing.sector_details : {};
  const text = (key: string) => pyStr(body[key]);
  const errors: string[] = [];

  const companyName = text("company_name");
  const description = text("description");
  const contactEmail = text("contact_email");
  const website = text("website");
  const customText = text("custom_fields_text");
  const submittedSectors = Array.isArray(body.business_sectors) ? body.business_sectors.map(pyStr) : [];
  const sectors = submittedSectors.filter(
    (sector, index) => SECTOR_OPTIONS.includes(sector) && submittedSectors.indexOf(sector) === index,
  );
  const legalEntity = text("legal_entity_type");

  // Same checks, same order and same wording as dashboard.py.
  if (!companyName.trim()) errors.push("Registered company name is required.");
  if (!description.trim()) errors.push("Company description is required.");
  if (sectors.length === 0) errors.push("Select at least one company sector.");
  const email = contactEmail.trim();
  if (email && (!email.includes("@") || !email.split("@").pop()!.includes("."))) {
    errors.push("Enter a valid business contact email, or leave it blank.");
  }
  const site = website.trim();
  if (site && !(site.startsWith("https://") || site.startsWith("http://"))) {
    errors.push("Website should begin with http:// or https://, or be left blank.");
  }
  const customFields: Dict[] = [];
  for (const rawLine of splitLines(customText)) {
    const line = rawLine.trim();
    if (!line) continue;
    if (!line.includes("|")) {
      errors.push(`Custom field needs 'Field name | Value' format: ${line}`);
      continue;
    }
    const cut = line.indexOf("|");
    const name = line.slice(0, cut);
    const value = line.slice(cut + 1);
    if (!name.trim()) {
      errors.push(`Custom field name is missing: ${line}`);
      continue;
    }
    customFields.push({ name: name.trim(), value: value.trim() });
  }
  if (!LEGAL_ENTITY_TYPES.includes(legalEntity)) errors.push("Choose a legal entity type from the list.");

  const years = numberField(body, "years_experience", "Years of relevant business experience", 150, true, errors);
  const employees = numberField(body, "employee_count", "Approximate employee count", 10_000_000, true, errors);
  const turnover = numberField(body, "annual_turnover_inr", "Annual turnover", Infinity, false, errors);
  const netWorth = numberField(body, "net_worth_inr", "Net worth", Infinity, false, errors);

  const submittedValues = isDict(body.sector_values) ? body.sector_values : {};
  const sectorValues: Dict = {};
  for (const sector of sectors) {
    const submitted = isDict(submittedValues[sector]) ? (submittedValues[sector] as Dict) : {};
    const saved = isDict(existingDetails[sector]) ? (existingDetails[sector] as Dict) : {};
    const values: Dict = {};
    for (const field of SECTOR_FIELDS[sector]) {
      values[field.key] = sectorValue(field, submitted[field.key], saved[field.key], errors);
    }
    sectorValues[sector] = values;
  }

  if (errors.length) throw new HttpError(422, "Profile validation failed.", errors);

  return {
    schema_version: 1,
    company_name: companyName.trim(),
    registration_number: text("registration_number").trim(),
    legal_entity_type: legalEntity,
    description: description.trim(),
    head_office: text("head_office").trim(),
    operating_regions: text("operating_regions").trim(),
    website: site,
    contact_email: email,
    years_experience: years > 0 ? years : null,
    employee_count: employees > 0 ? employees : null,
    business_sectors: sectors,
    annual_turnover_inr: turnover > 0 ? new PyFloat(turnover) : null,
    turnover_financial_years: text("turnover_financial_years").trim(),
    net_worth_inr: netWorth > 0 ? new PyFloat(netWorth) : null,
    bank_solvency: text("bank_solvency").trim(),
    financial_capacity: text("financial_capacity").trim(),
    tax_registrations: text("tax_registrations").trim(),
    completed_projects: text("completed_projects").trim(),
    certifications: text("certifications").trim(),
    licenses_approvals: text("licenses_approvals").trim(),
    technical_staff: text("technical_staff").trim(),
    equipment_facilities: text("equipment_facilities").trim(),
    known_limitations: text("known_limitations").trim(),
    sector_details: { ...existingDetails, ...sectorValues },
    custom_fields_text: customText,
    custom_fields: customFields,
    updated_at: isoLocalSeconds(),
  };
}

// ---------------------------------------------------------------- config

function buildConfig(body: Dict): Dict {
  const warnings: string[] = [];
  // dashboard.py carries these over from the config it read (file contents, or its defaults).
  const fileData = readJson(CONFIG, null, warnings);
  const current = isDict(fileData) ? fileData : CONFIG_DEFAULTS;
  const carry = (key: string, fallback: number) => pyInt(current[key] === undefined ? fallback : current[key], key);
  // Crawl and PDF limits: null (or empty) means no limit.
  const carryLimit = (key: string): number | null => (current[key] === undefined || current[key] === null ? null : pyInt(current[key], key));

  const errors: string[] = [];
  const time = pyStr(body.time);
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(time)) errors.push("Daily run time must be in HH:MM (24-hour) format.");
  // Limits come from the form when sent (empty = no limit); otherwise the saved value is kept.
  const limit = (key: string, label: string): number | null => {
    if (body[key] === undefined) return carryLimit(key);
    if (body[key] === null || body[key] === "") return null;
    const value = Number(body[key]);
    if (!Number.isInteger(value) || value < 1) errors.push(`${label} must be a whole number of at least 1, or empty for no limit.`);
    return value;
  };
  const maxPages = limit("max_pages", "Maximum listing pages per crawl");
  const maxResults = limit("max_results", "Maximum tenders per crawl");
  const maxToCheck = limit("max_tenders_to_check", "Maximum tenders to check for PDFs");
  if (errors.length) throw new HttpError(422, "Settings validation failed.", errors);

  // The dashboard edits keywords as one comma-separated string.
  const keywordText = Array.isArray(body.keywords) ? body.keywords.map(pyStr).join(", ") : pyStr(body.keywords);

  return {
    enabled: Boolean(body.enabled),
    time,
    run_pdf_after_crawl: Boolean(body.run_pdf_after_crawl),
    keywords: keywordText.split(",").map((keyword) => keyword.trim()).filter(Boolean),
    max_pages: maxPages,
    max_results: maxResults,
    max_tenders_to_check: maxToCheck,
    max_pdf_size_mb: carryLimit("max_pdf_size_mb"),
    request_delay_seconds: carry("request_delay_seconds", 1),
    page_delay_seconds: carry("page_delay_seconds", 2),
  };
}

// ---------------------------------------------------------------- app

const app = express();
app.disable("x-powered-by");
if (process.env.RENDER || process.env.TRUST_PROXY === "1") {
  app.set("trust proxy", 1);
}

const LOCAL_HOSTS = new Set(["127.0.0.1", "localhost"]);
const splitList = (value?: string) => (value ?? "").split(",").map((s) => s.trim()).filter(Boolean);
const CORS_ORIGINS = splitList(process.env.CORS_ORIGINS);

function originHostPattern(rule: string): string | null {
  if (rule === "*") return "*";
  if (!rule.includes("://")) return rule;
  try {
    return new URL(rule.replace("*.", "wildcard.")).hostname.replace("wildcard.", "*.");
  } catch {
    return null;
  }
}

const ALLOWED_HOSTS = new Set([
  ...LOCAL_HOSTS,
  ...splitList(process.env.ALLOWED_HOSTS),
  ...CORS_ORIGINS.map(originHostPattern).filter((host): host is string => Boolean(host)),
  ...(process.env.RENDER_EXTERNAL_HOSTNAME ? [process.env.RENDER_EXTERNAL_HOSTNAME] : []),
  ...(process.env.RENDER ? ["*.onrender.com"] : []),
]);

function matchHost(host: string, pattern: string): boolean {
  const h = host.toLowerCase();
  const p = pattern.toLowerCase();
  if (p === "*") return true;
  if (p.startsWith("*.")) return h === p.slice(2) || h.endsWith(p.slice(1));
  return h === p;
}

function isAllowedHost(hostname: string): boolean {
  for (const pattern of ALLOWED_HOSTS) {
    if (matchHost(hostname, pattern)) return true;
  }
  return false;
}

function isAllowedOrigin(origin: string): boolean {
  try {
    const parsed = new URL(origin);
    if (LOCAL_HOSTS.has(parsed.hostname)) return true;
    if (process.env.RENDER_EXTERNAL_HOSTNAME && parsed.hostname === process.env.RENDER_EXTERNAL_HOSTNAME) return true;
    for (const rule of CORS_ORIGINS) {
      if (rule === "*") return true;
      if (rule.includes("://")) {
        const ruleUrl = new URL(rule.replace("*.", "wildcard."));
        if (parsed.protocol === ruleUrl.protocol && matchHost(parsed.hostname, ruleUrl.hostname.replace("wildcard.", "*."))) {
          if (!ruleUrl.port || parsed.port === ruleUrl.port) return true;
        }
      } else if (matchHost(parsed.hostname, rule)) {
        return true;
      }
    }
  } catch {
    return false;
  }
  return false;
}

// Reject DNS-rebinding hosts and cross-site writes, while allowing configured Render/Vercel hosts and CORS origins.
app.use((req: Request, res: Response, next: NextFunction) => {
  if (!isAllowedHost(req.hostname)) {
    res.status(403).json({ error: "Forbidden host." });
    return;
  }
  const origin = req.get("origin");
  if (origin) {
    const allowed = isAllowedOrigin(origin);
    if (allowed) {
      res.setHeader("Access-Control-Allow-Origin", CORS_ORIGINS.includes("*") ? "*" : origin);
      res.setHeader("Vary", "Origin");
      res.setHeader("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS");
      res.setHeader("Access-Control-Allow-Headers", "Content-Type, Accept");
    }
    if (req.method === "OPTIONS") {
      res.status(allowed ? 204 : 403).end();
      return;
    }
    if (req.method !== "GET" && req.method !== "HEAD" && !allowed) {
      res.status(403).json({ error: "Forbidden origin." });
      return;
    }
  }
  next();
});
app.use("/api", express.json({ limit: "2mb" }));
app.use((req, _res, next) => {
  if (MODE === "preview" && req.method === "POST" && /^\/api\/(?:gail\/|bihar\/)?run(?:\/|-|$)/.test(req.path)) {
    next(new HttpError(503, "Saved-data preview: crawler jobs are unavailable here. Use Start-Live.cmd and http://127.0.0.1:8798 for live jobs."));
    return;
  }
  next();
});

const onboarding = createCompanyOnboarding({
  root: ROOT,
  busy: () => Object.keys(runningJobs()).length > 0 || Object.keys(runningGailJobs()).length > 0 || Object.keys(runningBiharJobs()).length > 0,
  read: () => readProfile([]), build: buildProfile,
  write: profile => writeJsonSafely(COMPANY_PROFILE, profile),
});
const onboardingError = (error: Error & { status?: number }, _req: Request, _res: Response, next: NextFunction) =>
  next(error instanceof HttpError ? error : new HttpError(error.status || 500, error.message));
app.use("/api/profile", onboarding.router, onboardingError);
app.use(assessmentFreshness(ROOT));

app.get("/api/status", (_req, res) => {
  res.json({ running: runningJobs(), completed: Object.fromEntries(Object.entries(completed).filter(([name]) => Object.hasOwn(JOBS, name))), runtime: { mode: MODE, root: ROOT, python: PYTHON, pythonFound: fs.existsSync(PYTHON) } });
});

app.get("/api/overview", (_req, res) => {
  const warnings: string[] = [];
  const tenderData = readJson(TENDERS, [], warnings);
  const tenders = records(tenderData);
  const pdfs = records(readJson(PDF_RESULTS, [], warnings));
  const matchData = readJson(MATCH_RESULTS, {}, warnings);
  const profile = readProfile(warnings);
  const meta = isDict(tenderData) ? tenderData : {};
  const match = isDict(matchData) ? matchData : {};
  res.json({
    tenders,
    tenderMeta: {
      scraped_at: meta.scraped_at ?? null,
      keywords: meta.keywords ?? null,
      searches: meta.searches ?? null,
      stop_reasons: meta.stop_reasons ?? null,
    },
    pdfs,
    pdfCount: pdfs.filter((row) => ["downloaded", "success", "ok"].includes(pyStr(row.status).toLowerCase())).length,
    pdfFiles: pdfFileMap(tenders, pdfs),
    config: readConfig(warnings),
    lastUpdate: fs.existsSync(TENDERS) ? fs.statSync(TENDERS).mtime.toISOString() : null,
    eligibility: {
      exists: fs.existsSync(MATCH_RESULTS),
      company_name: match.company_name ?? null,
      generated_at: match.generated_at ?? null,
      tenders_evaluated: match.tenders_evaluated ?? null,
      pdfs_with_extractable_text: match.pdfs_with_extractable_text ?? null,
      results: records(matchData),
    },
    profileSummary: {
      company_name: profile.company_name ?? null,
      contact_email: profile.contact_email ?? null,
      head_office: profile.head_office ?? null,
    },
    running: runningJobs(),
    warnings,
  });
});

app.get("/api/tenders", (_req, res) => {
  const warnings: string[] = [];
  const tenderData = readJson(TENDERS, [], warnings);
  const tenders = records(tenderData);
  const pdfs = records(readJson(PDF_RESULTS, [], warnings));
  const meta = isDict(tenderData) ? tenderData : {};
  res.json({
    exists: fs.existsSync(TENDERS),
    tenders,
    meta: { scraped_at: meta.scraped_at ?? null, searches: meta.searches ?? null, stop_reasons: meta.stop_reasons ?? null },
    pdfFiles: pdfFileMap(tenders, pdfs),
    warnings,
  });
});

app.get("/api/eligibility", (_req, res) => {
  const warnings: string[] = [];
  const report = readJson(MATCH_RESULTS, {}, warnings);
  res.json({
    exists: fs.existsSync(MATCH_RESULTS),
    profileReady: profileReady(warnings),
    tendersExist: fs.existsSync(TENDERS),
    report,
    results: records(report),
    warnings,
  });
});

app.get("/api/eligibility/download", (_req, res) => {
  if (!fs.existsSync(MATCH_RESULTS)) {
    res.status(404).json({ error: "No matching report yet." });
    return;
  }
  res.download(MATCH_RESULTS, "eligibility_results.json");
});

app.get("/api/profile", (_req, res) => {
  const warnings: string[] = [];
  res.json({ exists: fs.existsSync(COMPANY_PROFILE), profile: readProfile(warnings), path: COMPANY_PROFILE, version: onboarding.version(), warnings });
});

app.put("/api/profile", (req, res, next) => {
  onboarding.publish(isDict(req.body) ? req.body : {}).then(result => res.json(result)).catch(error => onboardingError(error, req, res, next));
});

app.get("/api/sector-fields", (_req, res) => {
  res.json(SECTOR_FIELDS);
});

app.get("/api/config", (_req, res) => {
  const warnings: string[] = [];
  res.json({ config: readConfig(warnings), path: CONFIG, warnings });
});

app.put("/api/config", (req, res) => {
  const config = buildConfig(isDict(req.body) ? req.body : {});
  try {
    writeJsonSafely(CONFIG, config);
  } catch (error) {
    throw new HttpError(500, `Could not save scheduler settings: ${(error as Error).message}`);
  }
  res.json({ saved: config, path: CONFIG });
});

app.post("/api/run/:job", (req, res) => {
  const job = req.params.job;
  if (!Object.hasOwn(JOBS, job)) throw new HttpError(400, "Unknown job.");
  if (job === "matcher") {
    const warnings: string[] = [];
    if (!profileReady(warnings)) throw new HttpError(400, "Save a complete Company Profile first.");
    if (!fs.existsSync(TENDERS)) throw new HttpError(400, "No tender_results.json found. Run the tender crawler first.");
  }
  const message = launch(job as JobName);
  res.json({ message, running: runningJobs() });
});

/** Crawler, then PDF scraper, then suitability matcher; each step starts only if the previous one exited 0. */
app.post("/api/run-pipeline", (_req, res) => {
  const running = runningJobs();
  for (const job of ["pdf", "matcher"] as const) {
    if (running[job]) throw new HttpError(409, `${JOBS[job].script} is already running (PID ${running[job]!.pid}).`);
  }
  if (!profileReady([])) throw new HttpError(400, "Save a complete Company Profile first.");
  const note = (job: JobName, text: string) => fs.appendFileSync(path.join(LOGS, JOBS[job].log), `${text}\n`, "utf8");
  const step = (job: JobName, next?: JobName) =>
    launch(job, (code) => {
      if (!next) return;
      if (code !== 0) {
        note(job, `${JOBS[next].script} skipped: ${JOBS[job].script} exited with code ${code}.`);
        return;
      }
      try {
        step(next, next === "pdf" ? "matcher" : undefined);
      } catch (error) {
        note(job, `${JOBS[next].script} could not start: ${(error as Error).message}`);
      }
    });
  const message = step("crawler", "pdf");
  res.json({ message: `${message} PDF scraper and suitability matching will follow.`, running: runningJobs() });
});

app.get("/api/logs/:name", (req, res) => {
  const name = req.params.name;
  if (!Object.hasOwn(LOG_FILES, name)) throw new HttpError(400, "Unknown log.");
  const file = path.join(LOGS, LOG_FILES[name]);
  res.json({ name, file: `dashboard_logs/${LOG_FILES[name]}`, exists: fs.existsSync(file), text: tail(file) });
});

app.get("/api/pdf/:filename", (req, res) => {
  const name = req.params.filename;
  if (name !== path.basename(name) || name.startsWith(".") || !/^[A-Za-z0-9._-]+\.pdf$/i.test(name)) {
    throw new HttpError(400, "Invalid PDF name.");
  }
  const file = path.join(PDF_DIR, name);
  let real = "";
  try {
    real = fs.realpathSync(file);
  } catch {
    throw new HttpError(404, "PDF not found.");
  }
  if (path.dirname(real) !== fs.realpathSync(PDF_DIR) || !fs.statSync(real).isFile()) {
    throw new HttpError(404, "PDF not found.");
  }
  res.setHeader("Content-Type", "application/pdf");
  res.setHeader("Content-Disposition", `inline; filename="${name}"`);
  res.setHeader("X-Content-Type-Options", "nosniff");
  res.sendFile(real);
});

app.get("/api/corrigendum/:filename", (req, res) => {
  const name = req.params.filename;
  if (name !== path.basename(name) || name.startsWith(".") || !/^[A-Za-z0-9._-]+\.pdf$/i.test(name)) {
    throw new HttpError(400, "Invalid PDF name.");
  }
  const dir = path.join(PDF_DIR, "corrigenda");
  const file = path.join(dir, name);
  let real = "";
  try {
    real = fs.realpathSync(file);
  } catch {
    throw new HttpError(404, "PDF not found.");
  }
  if (path.dirname(real) !== fs.realpathSync(dir) || !fs.statSync(real).isFile()) {
    throw new HttpError(404, "PDF not found.");
  }
  res.setHeader("Content-Type", "application/pdf");
  res.setHeader("Content-Disposition", `inline; filename="${name}"`);
  res.setHeader("X-Content-Type-Options", "nosniff");
  res.sendFile(real);
});

// ---------------- GAIL (additive) ----------------
// GAIL tenders live in a separate project folder (see gail_config.json). Its own scripts run there with its
// own Python; matching runs here through gail_matcher.py. Nothing below touches the GeM jobs, routes or files.

const GAIL_CONFIG = path.join(ROOT, "gail_config.json");
const GAIL_MATCH_RESULTS = path.join(ROOT, "gail_eligibility_results.json");

/** Resolve an external crawler folder: explicit env var, else existing path in config JSON, else bundled fallback. */
function resolveCrawlerRoot(envVar: string, configPath: string, configKey: string, ...fallbackSegments: string[]): string | null {
  const env = process.env[envVar];
  if (env) return path.resolve(env);
  let configured: string | null = null;
  try {
    const config = JSON.parse(fs.readFileSync(configPath, "utf8")) as unknown;
    const raw = isDict(config) ? config[configKey] : null;
    if (typeof raw === "string" && raw) {
      configured = path.resolve(raw);
      if (fs.existsSync(configured)) return configured;
    }
  } catch {
    /* missing or invalid config JSON: try bundled folder */
  }
  const bundled = path.join(ROOT, ...fallbackSegments);
  return fs.existsSync(bundled) ? bundled : configured;
}

const gailRoot = (): string | null =>
  resolveCrawlerRoot("TENDERCRAWL_GAIL_ROOT", GAIL_CONFIG, "gail_root", "Gail_crawler", "Gail_crawler2");

const GAIL_PY = (): string | null => {
  const root = gailRoot();
  return root ? resolvePython(root, process.env.TENDERCRAWL_GAIL_PYTHON) : null;
};

const GAIL_JOBS = {
  gail_listing: { script: "run_listing_crawler.py", log: "gail_listing.log", own: false },
  gail_details: { script: "run_detail_crawler.py", log: "gail_details.log", own: false },
  gail_documents: { script: "run_document_downloader.py", log: "gail_documents.log", own: false },
  gail_pdf_text: { script: "run_pdf_extraction.py", log: "gail_pdf_text.log", own: false },
  gail_info: { script: "run_tender_information_extractor.py", log: "gail_info.log", own: false },
  gail_matcher: { script: "gail_matcher.py", log: "gail_matcher.log", own: true },
} as const;
type GailJob = keyof typeof GAIL_JOBS;
const GAIL_ORDER: GailJob[] = ["gail_listing", "gail_details", "gail_documents", "gail_pdf_text", "gail_info", "gail_matcher"];
const GAIL_OUTPUTS = {
  listing: "gail_active_tenders.json",
  details: "gail_tender_details.json",
  download: "document_download_report.json",
  extraction: "pdf_extraction_report.json",
  info: "tender_intelligence_candidates.json",
} as const;

/** The GAIL folder, or a clear 503 so the dashboard can explain what to configure. */
function requireGail(): string {
  const root = gailRoot();
  if (!root) throw new HttpError(503, "GAIL is not configured. Set gail_root in gail_config.json (or TENDERCRAWL_GAIL_ROOT).");
  if (!fs.existsSync(root) || !fs.statSync(root).isDirectory()) throw new HttpError(503, `GAIL folder not found: ${root}`);
  return root;
}

const gailStarted = new Map<GailJob, RunInfo>();

/** Where a GAIL job's script lives and which Python and working folder it uses. */
function gailJobPaths(job: GailJob, root: string): { python: string; script: string; cwd: string } {
  const spec = GAIL_JOBS[job];
  return spec.own
    ? { python: PYTHON, script: path.join(ROOT, spec.script), cwd: ROOT }
    : { python: GAIL_PY() ?? path.join(root, ".venv", "bin", "python"), script: path.join(root, spec.script), cwd: root };
}

/** GAIL scripts running right now, whoever started them (like externalRuns(), but only GAIL script paths). */
function gailExternalRuns(): Map<GailJob, number> {
  const found = new Map<GailJob, number>();
  const root = gailRoot();
  if (!root) return found;
  for (const { pid, command } of pythonProcesses()) {
    for (const job of GAIL_ORDER) {
      const { script } = gailJobPaths(job, root);
      if (runsScript(command, script) && !found.has(job)) found.set(job, pid);
    }
  }
  return found;
}

function runningGailJobs(): Partial<Record<GailJob, RunInfo>> {
  const result: Partial<Record<GailJob, RunInfo>> = {};
  for (const [job, info] of gailStarted) {
    if (isAlive(info.pid)) result[job] = info;
    else gailStarted.delete(job);
  }
  for (const [job, pid] of gailExternalRuns()) {
    if (!result[job]) result[job] = { pid, startedAt: "", source: "external" };
  }
  return result;
}

/** Same as launch(), for a GAIL job: its own Python and working folder (GAIL scripts use relative output/ paths). */
function launchGail(job: GailJob, onExit?: (code: number | null) => void): string {
  const root = requireGail();
  const { script: name, log } = GAIL_JOBS[job];
  const { python, script, cwd } = gailJobPaths(job, root);
  const problem = pythonProblem(python, GAIL_JOBS[job].own ? "TENDERCRAWL_PYTHON" : "TENDERCRAWL_GAIL_PYTHON");
  if (problem) throw new HttpError(503, problem);
  if (!fs.existsSync(script)) throw new HttpError(500, `${name} not found in ${path.dirname(script)}`);
  const current = runningGailJobs()[job];
  if (current) throw new HttpError(409, `${name} is already running (PID ${current.pid}).`);

  fs.mkdirSync(LOGS, { recursive: true });
  const logPath = path.join(LOGS, log);
  fs.appendFileSync(logPath, `\n\n===== Started ${isoLocalSeconds()} =====\n`, "utf8");
  const fd = fs.openSync(logPath, "a");
  try {
    const args = !GAIL_JOBS[job].own && ["TENDERCRAWL_GAIL_MAX_PAGES", "TENDERCRAWL_GAIL_MAX_TENDERS", "TENDERCRAWL_GAIL_MAX_PDFS"].some((key) => process.env[key]) ? ["-B", "-u", JOB_RUNNER, script] : ["-B", "-u", script];
    const child = spawn(python, args, {
      cwd,
      env: { ...process.env, PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8", PYTHONDONTWRITEBYTECODE: "1", TENDERCRAWL_GAIL_ROOT: root },
      windowsHide: true,
      stdio: ["ignore", fd, fd],
      detached: true,
    });
    child.on("error", (error) => { completed[job] = { exitCode: null, signal: null, finishedAt: new Date().toISOString(), error: error.message }; fs.appendFileSync(logPath, `Launch failed: ${error.message}\n`); });
    if (!child.pid) throw new HttpError(500, `Could not start ${name}.`);
    const pid = child.pid;
    delete completed[job];
    gailStarted.set(job, { pid, startedAt: new Date().toISOString(), source: "bridge" });
    const forget = () => {
      if (gailStarted.get(job)?.pid === pid) gailStarted.delete(job);
    };
    child.on("exit", (code, signal) => {
      completed[job] = { exitCode: code, signal, finishedAt: new Date().toISOString() };
      fs.appendFileSync(logPath, `\n===== ${name} finished: exit=${code}, signal=${signal ?? "none"} =====\n`);
      forget();
      onExit?.(code);
    });
    child.on("error", forget);
    child.unref();
  } finally {
    fs.closeSync(fd);
  }
  return `${name} started. See dashboard_logs/${log}.`;
}

/** First timestamp-like field near the top of a (possibly large) JSON file, without parsing the whole file. */
function gailHeadTimestamp(file: string, key: "run_timestamp" | "extraction_timestamp" | "generated_at"): string | null {
  try {
    const fd = fs.openSync(file, "r");
    try {
      const buffer = Buffer.alloc(4096);
      const bytes = fs.readSync(fd, buffer, 0, buffer.length, 0);
      const match = buffer.toString("utf8", 0, bytes).match(new RegExp(`"${key}"\\s*:\\s*"([^"]+)"`));
      return match ? match[1] : null;
    } finally {
      fs.closeSync(fd);
    }
  } catch {
    return null;
  }
}

const GAIL_FILE_NAME = /^[A-Za-z0-9._()-]+\.pdf$/;
const GAIL_SITE = "https://gailtenders.in/";

app.get("/api/gail/status", (_req, res) => {
  const root = gailRoot();
  const configured = Boolean(root && fs.existsSync(root) && fs.statSync(root).isDirectory());
  if (!configured || !root) {
    res.json({
      configured: false, gailRoot: root, pythonFound: false, scriptsFound: {}, running: {}, outputs: {},
      matcherReport: { exists: fs.existsSync(GAIL_MATCH_RESULTS), generated_at: gailHeadTimestamp(GAIL_MATCH_RESULTS, "generated_at") },
    });
    return;
  }
  const scriptsFound: Record<string, boolean> = {};
  for (const job of GAIL_ORDER) scriptsFound[job] = fs.existsSync(gailJobPaths(job, root).script);
  const outputs: Record<string, { exists: boolean; run_timestamp: string | null }> = {};
  for (const [key, file] of Object.entries(GAIL_OUTPUTS)) {
    const full = path.join(root, "output", file);
    outputs[key] = {
      exists: fs.existsSync(full),
      run_timestamp: gailHeadTimestamp(full, key === "extraction" || key === "info" ? "extraction_timestamp" : "run_timestamp") ?? gailHeadTimestamp(full, "run_timestamp"),
    };
  }
  res.json({
    configured: true,
    gailRoot: root,
    pythonFound: Boolean(GAIL_PY() && fs.existsSync(GAIL_PY()!)),
    scriptsFound,
    running: runningGailJobs(),
    completed: Object.fromEntries(Object.entries(completed).filter(([name]) => Object.hasOwn(GAIL_JOBS, name))),
    outputs,
    matcherReport: { exists: fs.existsSync(GAIL_MATCH_RESULTS), generated_at: gailHeadTimestamp(GAIL_MATCH_RESULTS, "generated_at") },
  });
});

app.get("/api/gail/tenders", (_req, res) => {
  const root = requireGail();
  const warnings: string[] = [];
  const detailsFile = path.join(root, "output", GAIL_OUTPUTS.details);
  const detailsData = readJson(detailsFile, {}, warnings);
  const downloads = readJson(path.join(root, "output", GAIL_OUTPUTS.download), {}, warnings);
  // (tender id, source url) -> local file, from the downloader's report (fresh and "Already downloaded" alike).
  const local = new Map<string, string>();
  if (isDict(downloads)) {
    for (const key of ["successful", "skipped"]) {
      const items = downloads[key];
      if (!Array.isArray(items)) continue;
      for (const item of items.filter(isDict)) {
        if (item.tender_id && item.url && item.file_path) local.set(`${pyStr(item.tender_id)}|${pyStr(item.url)}`, pyStr(item.file_path));
      }
    }
  }
  const gemIds = new Set(records(readJson(TENDERS, [], warnings)).map((tender) => pyStr(tender.bid_id).trim()));
  const documentsFor = (tenderId: string, docs: unknown, category: "tender" | "corrigenda") =>
    (Array.isArray(docs) ? docs.filter(isDict) : []).map((doc) => {
      const file = local.get(`${tenderId}|${GAIL_SITE}${pyStr(doc.href).replace(/^\/+/, "")}`);
      const filename = file ? path.basename(file) : null;
      const available = Boolean(file && filename && GAIL_FILE_NAME.test(filename) && fs.existsSync(path.join(root, file)));
      return { label: doc.label ?? null, category, filename, available };
    });

  const tenders = (isDict(detailsData) && Array.isArray(detailsData.tenders) ? detailsData.tenders.filter(isDict) : []).map((tender) => {
    const tenderId = pyStr(tender.tender_id);
    const details = isDict(tender.details) ? tender.details : {};
    const listing = isDict(tender.listing) ? tender.listing : {};
    const corrigenda = Array.isArray(tender.corrigenda) ? tender.corrigenda.filter(isDict) : [];
    const reference = pyStr(details["Tender Reference No"]).trim();
    return {
      tender_id: tenderId,
      reference_no: reference || null,
      subject: details["Tender Subject"] ?? listing.subject ?? null,
      tender_type: details["Tender Type"] ?? null,
      tender_category: details["Tender Category"] ?? null,
      product_category: details["Product Category"] ?? null,
      location: details["Tender Receiving Location"] ?? null,
      publication_date: details["Tender Publication Date"] ?? null,
      closing_date: details["Tender Closing Date"] ?? null,
      opening_date: details["Tender Opening Date"] ?? null,
      pre_bid_date: details["Pre-Bid Meeting Date / Pre-Tender Meeting Date"] ?? null,
      corrigendum_count: corrigenda.length,
      documents: [
        ...documentsFor(tenderId, tender.documents, "tender"),
        ...corrigenda.flatMap((entry) => documentsFor(tenderId, entry.documents, "corrigenda")),
      ],
      also_on_gem: Boolean(reference) && gemIds.has(reference),
    };
  });
  res.json({
    exists: fs.existsSync(detailsFile),
    run_timestamp: isDict(detailsData) ? detailsData.run_timestamp ?? null : null,
    tenders,
    warnings,
  });
});

app.get("/api/gail/eligibility", (_req, res) => {
  const root = requireGail();
  const warnings: string[] = [];
  const report = readJson(GAIL_MATCH_RESULTS, {}, warnings);
  res.json({
    exists: fs.existsSync(GAIL_MATCH_RESULTS),
    profileReady: profileReady(warnings),
    tendersExist: fs.existsSync(path.join(root, "output", GAIL_OUTPUTS.details)),
    report,
    results: records(report),
    warnings,
  });
});

app.get("/api/gail/eligibility/download", (_req, res) => {
  requireGail();
  if (!fs.existsSync(GAIL_MATCH_RESULTS)) {
    res.status(404).json({ error: "No GAIL matching report yet." });
    return;
  }
  res.download(GAIL_MATCH_RESULTS, "gail_eligibility_results.json");
});

app.post("/api/gail/run/:job", (req, res) => {
  const job = req.params.job;
  if (!Object.hasOwn(GAIL_JOBS, job)) throw new HttpError(400, "Unknown GAIL job.");
  const root = requireGail();
  if (job === "gail_matcher") {
    if (!profileReady([])) throw new HttpError(400, "Save a complete Company Profile first.");
    if (!fs.existsSync(path.join(root, "output", GAIL_OUTPUTS.details))) {
      throw new HttpError(400, "No GAIL tender details found. Run the GAIL crawler steps first.");
    }
  }
  const message = launchGail(job as GailJob);
  res.json({ message, running: runningGailJobs() });
});

/** Six GAIL steps in order; each starts only if the previous one exited 0. Independent of the GeM pipeline. */
app.post("/api/gail/run-pipeline", (_req, res) => {
  requireGail();
  const running = runningGailJobs();
  for (const job of GAIL_ORDER) {
    if (running[job]) throw new HttpError(409, `${GAIL_JOBS[job].script} is already running (PID ${running[job]!.pid}).`);
  }
  if (!profileReady([])) throw new HttpError(400, "Save a complete Company Profile first.");
  const note = (job: GailJob, text: string) => fs.appendFileSync(path.join(LOGS, GAIL_JOBS[job].log), `${text}\n`, "utf8");
  const step = (index: number): string =>
    launchGail(GAIL_ORDER[index], (code) => {
      const next = GAIL_ORDER[index + 1];
      if (!next) return;
      const current = GAIL_ORDER[index];
      if (code !== 0) {
        note(current, `${GAIL_JOBS[next].script} skipped: ${GAIL_JOBS[current].script} exited with code ${code}.`);
        return;
      }
      try {
        step(index + 1);
      } catch (error) {
        note(current, `${GAIL_JOBS[next].script} could not start: ${(error as Error).message}`);
      }
    });
  const message = step(0);
  res.json({ message: `${message} The remaining GAIL steps will follow.`, running: runningGailJobs() });
});

app.get("/api/gail/logs/:name", (req, res) => {
  requireGail();
  const name = req.params.name;
  if (!Object.hasOwn(GAIL_JOBS, name)) throw new HttpError(400, "Unknown log.");
  const file = path.join(LOGS, GAIL_JOBS[name as GailJob].log);
  res.json({ name, file: `dashboard_logs/${GAIL_JOBS[name as GailJob].log}`, exists: fs.existsSync(file), text: tail(file) });
});

app.get("/api/gail/document/:tenderId/:category/:filename", (req, res) => {
  const root = requireGail();
  const { tenderId, category, filename } = req.params;
  if (!/^\d+$/.test(tenderId)) throw new HttpError(400, "Invalid tender id.");
  if (category !== "tender" && category !== "corrigenda") throw new HttpError(400, "Invalid document category.");
  if (filename !== path.basename(filename) || filename.startsWith(".") || !GAIL_FILE_NAME.test(filename)) {
    throw new HttpError(400, "Invalid PDF name.");
  }
  const dir = path.join(root, "output", "documents", tenderId, category);
  let real = "";
  try {
    real = fs.realpathSync(path.join(dir, filename));
    if (path.dirname(real) !== fs.realpathSync(dir) || !fs.statSync(real).isFile()) throw new Error("outside folder");
  } catch {
    throw new HttpError(404, "PDF not found.");
  }
  res.setHeader("Content-Type", "application/pdf");
  res.setHeader("Content-Disposition", `inline; filename="${filename}"`);
  res.setHeader("X-Content-Type-Options", "nosniff");
  res.sendFile(real);
});
// ---------------- end GAIL ----------------

// ---------------- BIHAR (additive) ----------------
// Bihar tenders live in a separate project folder (see bihar_config.json). Its two runner scripts run there with its
// own Python; matching runs here through bihar_matcher.py. Nothing below touches the GeM or GAIL jobs, routes or files.

const BIHAR_CONFIG = path.join(ROOT, "bihar_config.json");
const BIHAR_MATCH_RESULTS = path.join(ROOT, "bihar_eligibility_results.json");

const biharRoot = (): string | null =>
  resolveCrawlerRoot("TENDERCRAWL_BIHAR_ROOT", BIHAR_CONFIG, "bihar_root", "BiharTenderCrawler");

const BIHAR_PY = (): string | null => {
  const root = biharRoot();
  return root ? resolvePython(root, process.env.TENDERCRAWL_BIHAR_PYTHON) : null;
};

const BIHAR_JOBS = {
  bihar_listing: { script: "run_listing_crawler.py", log: "bihar_listing.log", own: false },
  bihar_details: { script: "run_view_extractor.py", log: "bihar_details.log", own: false },
  bihar_matcher: { script: "bihar_matcher.py", log: "bihar_matcher.log", own: true },
} as const;
type BiharJob = keyof typeof BIHAR_JOBS;
const BIHAR_ORDER: BiharJob[] = ["bihar_listing", "bihar_details", "bihar_matcher"];
const BIHAR_OUTPUTS = {
  listing: "bihar_tender_listings.json",
  details: "bihar_tender_view_results.json",
} as const;

/** The Bihar folder, or a clear 503 so the dashboard can explain what to configure. */
function requireBihar(): string {
  const root = biharRoot();
  if (!root) throw new HttpError(503, "Bihar is not configured. Set bihar_root in bihar_config.json (or TENDERCRAWL_BIHAR_ROOT).");
  if (!fs.existsSync(root) || !fs.statSync(root).isDirectory()) throw new HttpError(503, `Bihar folder not found: ${root}`);
  return root;
}

const biharStarted = new Map<BiharJob, RunInfo>();

/** Where a Bihar job's script lives and which Python and working folder it uses. */
function biharJobPaths(job: BiharJob, root: string): { python: string; script: string; cwd: string } {
  const spec = BIHAR_JOBS[job];
  return spec.own
    ? { python: PYTHON, script: path.join(ROOT, spec.script), cwd: ROOT }
    : { python: BIHAR_PY() ?? path.join(root, ".venv", "bin", "python"), script: path.join(root, spec.script), cwd: root };
}

/** Bihar scripts running right now, whoever started them. */
function biharExternalRuns(): Map<BiharJob, number> {
  const found = new Map<BiharJob, number>();
  const root = biharRoot();
  if (!root) return found;
  for (const { pid, command } of pythonProcesses()) {
    for (const job of BIHAR_ORDER) {
      const { script } = biharJobPaths(job, root);
      if (runsScript(command, script) && !found.has(job)) found.set(job, pid);
    }
  }
  return found;
}

function runningBiharJobs(): Partial<Record<BiharJob, RunInfo>> {
  const result: Partial<Record<BiharJob, RunInfo>> = {};
  for (const [job, info] of biharStarted) {
    if (isAlive(info.pid)) result[job] = info;
    else biharStarted.delete(job);
  }
  for (const [job, pid] of biharExternalRuns()) {
    if (!result[job]) result[job] = { pid, startedAt: "", source: "external" };
  }
  return result;
}

/** Same as launchGail(), for a Bihar job. The runner scripts enforce the gaps between requests and between runs. */
function launchBihar(job: BiharJob, onExit?: (code: number | null) => void): string {
  const root = requireBihar();
  const { script: name, log } = BIHAR_JOBS[job];
  const { python, script, cwd } = biharJobPaths(job, root);
  const problem = pythonProblem(python, BIHAR_JOBS[job].own ? "TENDERCRAWL_PYTHON" : "TENDERCRAWL_BIHAR_PYTHON");
  if (problem) throw new HttpError(503, problem);
  if (!fs.existsSync(script)) throw new HttpError(500, `${name} not found in ${path.dirname(script)}`);
  const current = runningBiharJobs()[job];
  if (current) throw new HttpError(409, `${name} is already running (PID ${current.pid}).`);

  fs.mkdirSync(LOGS, { recursive: true });
  const logPath = path.join(LOGS, log);
  fs.appendFileSync(logPath, `\n\n===== Started ${isoLocalSeconds()} =====\n`, "utf8");
  const fd = fs.openSync(logPath, "a");
  try {
    const child = spawn(python, ["-B", "-u", script], {
      cwd,
      env: { ...process.env, PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8", PYTHONDONTWRITEBYTECODE: "1", TENDERCRAWL_ROOT: ROOT, TENDERCRAWL_BIHAR_ROOT: root },
      windowsHide: true,
      stdio: ["ignore", fd, fd],
      detached: true,
    });
    child.on("error", (error) => { completed[job] = { exitCode: null, signal: null, finishedAt: new Date().toISOString(), error: error.message }; fs.appendFileSync(logPath, `Launch failed: ${error.message}\n`); });
    if (!child.pid) throw new HttpError(500, `Could not start ${name}.`);
    const pid = child.pid;
    delete completed[job];
    biharStarted.set(job, { pid, startedAt: new Date().toISOString(), source: "bridge" });
    const forget = () => {
      if (biharStarted.get(job)?.pid === pid) biharStarted.delete(job);
    };
    child.on("exit", (code, signal) => {
      completed[job] = { exitCode: code, signal, finishedAt: new Date().toISOString() };
      fs.appendFileSync(logPath, `\n===== ${name} finished: exit=${code}, signal=${signal ?? "none"} =====\n`);
      forget();
      onExit?.(code);
    });
    child.on("error", forget);
    child.unref();
  } finally {
    fs.closeSync(fd);
  }
  return `${name} started. See dashboard_logs/${log}.`;
}

/** First timestamp-like field near the top of a (possibly very large) JSON file, without parsing the whole file. */
function biharHeadTimestamp(file: string, key: "checked_at" | "generated_at"): string | null {
  try {
    const fd = fs.openSync(file, "r");
    try {
      const buffer = Buffer.alloc(4096);
      const bytes = fs.readSync(fd, buffer, 0, buffer.length, 0);
      const match = buffer.toString("utf8", 0, bytes).match(new RegExp(`"${key}"\\s*:\\s*"([^"]+)"`));
      return match ? match[1] : null;
    } finally {
      fs.closeSync(fd);
    }
  } catch {
    return null;
  }
}

app.get("/api/bihar/status", (_req, res) => {
  const root = biharRoot();
  const configured = Boolean(root && fs.existsSync(root) && fs.statSync(root).isDirectory());
  if (!configured || !root) {
    res.json({
      configured: false, biharRoot: root, pythonFound: false, scriptsFound: {}, running: {}, outputs: {},
      matcherReport: { exists: fs.existsSync(BIHAR_MATCH_RESULTS), generated_at: biharHeadTimestamp(BIHAR_MATCH_RESULTS, "generated_at") },
    });
    return;
  }
  const scriptsFound: Record<string, boolean> = {};
  for (const job of BIHAR_ORDER) scriptsFound[job] = fs.existsSync(biharJobPaths(job, root).script);
  const outputs: Record<string, { exists: boolean; run_timestamp: string | null }> = {};
  for (const [key, file] of Object.entries(BIHAR_OUTPUTS)) {
    const full = path.join(root, file);
    outputs[key] = { exists: fs.existsSync(full), run_timestamp: biharHeadTimestamp(full, "checked_at") };
  }
  res.json({
    configured: true,
    biharRoot: root,
    pythonFound: Boolean(BIHAR_PY() && fs.existsSync(BIHAR_PY()!)),
    scriptsFound,
    running: runningBiharJobs(),
    completed: Object.fromEntries(Object.entries(completed).filter(([name]) => Object.hasOwn(BIHAR_JOBS, name))),
    outputs,
    matcherReport: { exists: fs.existsSync(BIHAR_MATCH_RESULTS), generated_at: biharHeadTimestamp(BIHAR_MATCH_RESULTS, "generated_at") },
  });
});

app.get("/api/bihar/tenders", (_req, res) => {
  const root = requireBihar();
  const warnings: string[] = [];
  const detailsFile = path.join(root, BIHAR_OUTPUTS.details);
  const detailsData = readJson(detailsFile, {}, warnings);
  const tenders = (isDict(detailsData) && Array.isArray(detailsData.tenders) ? detailsData.tenders.filter(isDict) : []).map((tender) => {
    const view = isDict(tender.view_details) ? tender.view_details : {};
    const organisation = isDict(view.organisation) ? view.organisation : {};
    const financial = isDict(view.financial_details) ? view.financial_details : {};
    const payments = Array.isArray(financial.payments) ? financial.payments.filter(isDict) : [];
    const emd = payments.find((payment) => /\bemd\b|earnest/i.test(pyStr(payment.payment_type)));
    const fields = isDict(tender.template_fields) ? tender.template_fields : {};
    const attachments = Object.entries(fields)
      .filter(([name, value]) => name.startsWith("Attachments") && isDict(value))
      .map(([, value]) => pyStr((value as Dict)["File Name"]).trim())
      .filter(Boolean);
    return {
      tender_id: pyStr(tender.tender_id),
      bid_id: pyStr(tender.bid_id),
      reference_no: pyStr(tender.reference_no) || null,
      subject: tender.subject ?? null,
      department: organisation.department_name ?? null,
      organisation: organisation.organisation_name ?? null,
      published_at: tender.published_at ?? null,
      submission_deadline: tender.submission_deadline ?? null,
      bid_open_at: tender.bid_open_at ?? null,
      estimated_value_inr: tender.estimated_value_inr instanceof PyFloat ? tender.estimated_value_inr.value : typeof tender.estimated_value_inr === "number" ? tender.estimated_value_inr : null,
      emd_amount: emd ? pyStr(emd.amount) || null : null,
      matched_keywords: Array.isArray(tender.matched_keywords) ? tender.matched_keywords.map(pyStr) : [],
      attachments,
      detail_url: tender.detail_url ?? null,
    };
  });
  res.json({
    exists: fs.existsSync(detailsFile),
    run_timestamp: isDict(detailsData) ? detailsData.checked_at ?? null : null,
    keywords: isDict(detailsData) && Array.isArray(detailsData.keywords) ? detailsData.keywords.map(pyStr) : [],
    tenders,
    warnings,
  });
});

app.get("/api/bihar/eligibility", (_req, res) => {
  const root = requireBihar();
  const warnings: string[] = [];
  const report = readJson(BIHAR_MATCH_RESULTS, {}, warnings);
  res.json({
    exists: fs.existsSync(BIHAR_MATCH_RESULTS),
    profileReady: profileReady(warnings),
    tendersExist: fs.existsSync(path.join(root, BIHAR_OUTPUTS.details)),
    report,
    results: records(report),
    warnings,
  });
});

app.get("/api/bihar/eligibility/download", (_req, res) => {
  requireBihar();
  if (!fs.existsSync(BIHAR_MATCH_RESULTS)) {
    res.status(404).json({ error: "No Bihar matching report yet." });
    return;
  }
  res.download(BIHAR_MATCH_RESULTS, "bihar_eligibility_results.json");
});

app.post("/api/bihar/run/:job", (req, res) => {
  const job = req.params.job;
  if (!Object.hasOwn(BIHAR_JOBS, job)) throw new HttpError(400, "Unknown Bihar job.");
  const root = requireBihar();
  if (job === "bihar_matcher") {
    if (!profileReady([])) throw new HttpError(400, "Save a complete Company Profile first.");
    if (!fs.existsSync(path.join(root, BIHAR_OUTPUTS.details))) {
      throw new HttpError(400, "No Bihar tender data found. Run the Bihar crawler steps first.");
    }
  }
  const message = launchBihar(job as BiharJob);
  res.json({ message, running: runningBiharJobs() });
});

/** Three Bihar steps in order; each starts only if the previous one exited 0. Independent of the GeM and GAIL pipelines. */
app.post("/api/bihar/run-pipeline", (_req, res) => {
  requireBihar();
  const running = runningBiharJobs();
  for (const job of BIHAR_ORDER) {
    if (running[job]) throw new HttpError(409, `${BIHAR_JOBS[job].script} is already running (PID ${running[job]!.pid}).`);
  }
  if (!profileReady([])) throw new HttpError(400, "Save a complete Company Profile first.");
  const note = (job: BiharJob, text: string) => fs.appendFileSync(path.join(LOGS, BIHAR_JOBS[job].log), `${text}\n`, "utf8");
  const step = (index: number): string =>
    launchBihar(BIHAR_ORDER[index], (code) => {
      const next = BIHAR_ORDER[index + 1];
      if (!next) return;
      const current = BIHAR_ORDER[index];
      if (code !== 0) {
        note(current, `${BIHAR_JOBS[next].script} skipped: ${BIHAR_JOBS[current].script} exited with code ${code}.`);
        return;
      }
      try {
        step(index + 1);
      } catch (error) {
        note(current, `${BIHAR_JOBS[next].script} could not start: ${(error as Error).message}`);
      }
    });
  const message = step(0);
  res.json({ message: `${message} The remaining Bihar steps will follow.`, running: runningBiharJobs() });
});

app.get("/api/bihar/logs/:name", (req, res) => {
  requireBihar();
  const name = req.params.name;
  if (!Object.hasOwn(BIHAR_JOBS, name)) throw new HttpError(400, "Unknown log.");
  const file = path.join(LOGS, BIHAR_JOBS[name as BiharJob].log);
  res.json({ name, file: `dashboard_logs/${BIHAR_JOBS[name as BiharJob].log}`, exists: fs.existsSync(file), text: tail(file) });
});
// ---------------- end BIHAR ----------------

app.use("/api", (_req, res) => {
  res.status(404).json({ error: "Not found." });
});

if (SERVE_STATIC) {
  app.use(express.static(DIST, { index: "index.html" }));
  app.get("*", (_req, res) => {
    res.sendFile(path.join(DIST, "index.html"));
  });
}

app.use((error: unknown, _req: Request, res: Response, _next: NextFunction) => {
  if (error instanceof HttpError) {
    res.status(error.status).json({ error: error.message, errors: error.errors });
    return;
  }
  if (error instanceof SyntaxError) {
    res.status(400).json({ error: "Invalid JSON body." });
    return;
  }
  res.status(500).json({ error: (error as Error)?.message || "Unexpected error." });
});

app.listen(PORT, HOST, () => {
  console.log(`TenderCrawl bridge on http://${HOST}:${PORT}  (project root: ${ROOT})`);
  if (SERVE_STATIC) console.log(`Serving built app from ${DIST}`);
});
