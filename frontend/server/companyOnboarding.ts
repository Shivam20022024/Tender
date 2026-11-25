import express, { type Request } from "express";
import multer from "multer";
import fs from "node:fs";
import path from "node:path";
import { createHash, randomUUID } from "node:crypto";
import { spawn } from "node:child_process";
import { parseMaxEmd } from "../src/lib/onboarding.ts";
import { adaptCompanyProfile } from "./companyProfileAdapter.ts";
type Dict = Record<string, any>;
type Job = {
    id: string;
    state: string;
    stage: string;
    error?: string;
};
const object = (value: unknown): value is Dict => !!value && typeof value === "object" && !Array.isArray(value);
const fail = (status: number, message: string) => Object.assign(new Error(message), { status });
const sections = ["company", "recognition", "financials", "experience", "credentials"];
const modes = ["Startup", "MSME", "Experienced Company"];
export function createCompanyOnboarding(options: {
    root: string;
    busy: () => boolean;
    read: () => Dict;
    build: (body: Dict) => Dict;
    write: (profile: Dict) => void;
}) {
    const { root } = options;
    const jobs = path.join(root, "runtime", "company-onboarding");
    const profilePath = path.join(root, "company_profile.json");
    const python = process.env.COMPANY_PYTHON || process.env.TENDERCRAWL_PYTHON || path.join(root, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
    const worker = path.join(root, "company_profile_extract.py");
    let active: string | null = null;
    let publishing = false;
    const router = express.Router();
    const version = () => createHash("sha256").update(fs.existsSync(profilePath) ? fs.readFileSync(profilePath) : "").digest("hex");
    const jobDir = (id: unknown) => {
        if (typeof id !== "string" || !/^[0-9a-f-]{36}$/.test(id))
            throw fail(400, "Invalid extraction reference.");
        const result = path.join(jobs, id);
        if (fs.existsSync(result) && fs.realpathSync(result) !== result)
            throw fail(400, "Unsafe extraction reference.");
        return result;
    };
    const write = (file: string, value: unknown) => { fs.writeFileSync(file + ".tmp", JSON.stringify(value, null, 2), "utf8"); fs.renameSync(file + ".tmp", file); };
    const setJob = (job: Job) => write(path.join(jobDir(job.id), "job.json"), job);
    const run = (args: string[], input?: unknown): Promise<Dict> => new Promise((resolve, reject) => {
        const child = spawn(python, ["-B", worker, ...args], { cwd: root, windowsHide: true, env: { ...process.env, PYTHONUTF8: "1", PYTHONDONTWRITEBYTECODE: "1" }, stdio: ["pipe", "pipe", "pipe"] });
        let output = "", error = "";
        const timeout = setTimeout(() => { child.kill(); reject(fail(504, "Processing timed out. The saved profile was preserved. Submit fewer scanned pages or use manual entry.")); }, 300000);
        child.stdout.on("data", data => { output += data; if (output.length > 4000000)
            child.kill(); });
        child.stderr.on("data", data => { if (error.length < 32000)
            error += data; });
        child.once("error", () => { clearTimeout(timeout); reject(fail(503, "Windows Python is unavailable. Check COMPANY_PYTHON; manual values have not been saved.")); });
        child.once("close", code => {
            clearTimeout(timeout);
            if (code !== 0) {
                let message = "Extraction/validation failed. The saved profile was preserved.";
                try {
                    message = JSON.parse(error.trim()).error || message;
                }
                catch { /* private worker errors are not forwarded */ }
                reject(fail(422, message));
                return;
            }
            try {
                resolve(JSON.parse(output));
            }
            catch {
                reject(fail(500, "Invalid worker response. No profile was changed."));
            }
        });
        child.stdin.end(input === undefined ? "" : JSON.stringify(input));
    });
    const upload = multer({
        storage: multer.diskStorage({ destination: (req, _file, cb) => cb(null, path.join(jobDir((req as Request & {
                job: Job;
            }).job.id), "uploads")), filename: (_req, _file, cb) => cb(null, randomUUID() + ".pdf") }),
        limits: { files: 10, fileSize: 25 * 1024 * 1024, fields: 1, fieldSize: 4096, parts: 11 },
        fileFilter: (_req, file, cb) => cb(/\.pdf$/i.test(file.originalname) ? null : fail(400, "Only PDF uploads are accepted.") as any, /\.pdf$/i.test(file.originalname)),
    }).array("files", 10);
    router.post("/extractions", (req, res, next) => {
        if (active || publishing)
            return next(fail(409, "Wait for the current extraction/save to finish."));
        const job: Job = { id: randomUUID(), state: "processing", stage: "Receiving PDFs" };
        fs.mkdirSync(path.join(jobDir(job.id), "uploads"), { recursive: true });
        (req as Request & {
            job: Job;
        }).job = job;
        active = job.id;
        setJob(job);
        upload(req, res, error => {
            if (error) {
                job.state = "failed";
                job.error = "Upload rejected. Use 1–10 PDFs, at most 25 MiB each.";
                setJob(job);
                active = null;
                next(fail(400, job.error));
                return;
            }
            try {
                const files = req.files as Express.Multer.File[];
                const tags = JSON.parse(req.body.sections || "[]");
                if (!files?.length || !Array.isArray(tags) || tags.length !== files.length || tags.some(tag => !sections.includes(tag)))
                    throw fail(400, "Select PDFs in the five document sections.");
                write(path.join(jobDir(job.id), "request.json"), { files: files.map((file, i) => ({ stored_name: file.filename, filename: path.basename(file.originalname), section: tags[i] })) });
                job.stage = "Reading PDFs and scanned pages";
                setJob(job);
                res.status(202).json(job);
                void run(["--extract", jobDir(job.id)]).then(() => { job.state = "completed"; job.stage = "Ready to review"; }).catch(error => { job.state = "failed"; job.error = error.message; }).finally(() => { setJob(job); active = null; });
            }
            catch (error) {
                job.state = "failed";
                job.error = "Invalid upload submission.";
                setJob(job);
                active = null;
                next(error);
            }
        });
    });
    router.get("/extractions/:id", (req, res, next) => {
        try {
            const dir = jobDir(req.params.id);
            if (!fs.existsSync(path.join(dir, "job.json")))
                throw fail(404, "Extraction not found.");
            const job = JSON.parse(fs.readFileSync(path.join(dir, "job.json"), "utf8"));
            if (job.state === "processing" && active !== job.id) {
                job.state = "failed";
                job.error = "Processing was interrupted. The saved profile was preserved.";
            }
            const progress = path.join(dir, "progress.json");
            if (job.state === "processing" && fs.existsSync(progress))
                job.stage = JSON.parse(fs.readFileSync(progress, "utf8")).stage;
            res.json({ ...job, ...(job.state === "completed" ? { result: JSON.parse(fs.readFileSync(path.join(dir, "result.json"), "utf8")) } : {}) });
        }
        catch (error) {
            next(error);
        }
    });
    async function prepare(body: Dict) {
        if (!object(body.onboarding) || !object(body.onboarding.company))
            throw fail(422, "Provide the shared company profile.");
        const value = body.onboarding;
        if (!modes.includes(value.mode))
            throw fail(422, "Select Startup, MSME or Experienced Company.");
        let dir: string | null = null;
        if (value.job_id) {
            dir = jobDir(value.job_id);
            const job = JSON.parse(fs.readFileSync(path.join(dir, "job.json"), "utf8"));
            if (job.state !== "completed")
                throw fail(409, "Extraction is not ready for review.");
        }
        const result = await run(dir ? ["--prepare", dir] : ["--prepare"], { company: value.company, subject_index: value.subject_index, skipped: value.skipped, manual_paths: value.manual_paths, reviewed: body.reviewed === true });
        try {
            if (value.preferences !== undefined) {
                if (!object(value.preferences)) throw new Error("Provide company preferences as an object.");
                result.preferences = { ...value.preferences };
                if (Object.prototype.hasOwnProperty.call(value.preferences, "max_emd_inr"))
                    result.preferences.max_emd_inr = parseMaxEmd(value.preferences.max_emd_inr);
            }
        } catch (error) { throw fail(422, (error as Error).message); }
        return result;
    }
    router.post("/review", (req, res, next) => { prepare(req.body).then(result => res.json(result)).catch(next); });
    async function publish(body: Dict) {
        if (publishing || active || options.busy())
            throw fail(409, "Wait for running jobs to finish before saving the company profile.");
        const expected = body.base_version;
        if (expected !== undefined && expected !== version())
            throw fail(409, "The active profile changed. Reload before saving.");
        publishing = true;
        try {
            const existing = options.read();
            let saved: Dict;
            if (object(body.onboarding)) {
                if (body.reviewed !== true)
                    throw fail(422, "Confirm that you reviewed this company profile before saving.");
                const prepared = await prepare(body);
                const choices = body.business_sectors;
                if (existing.company_name && existing.company_name !== prepared.legacy.company_name && body.replace_existing !== true)
                    throw fail(409, "Confirm replacing the active company before saving this new company.");
                saved = adaptCompanyProfile(prepared.legacy, options.build, { ...body, business_sectors: choices });
                const previous = existing.company_name === saved.company_name && object(existing.company_profile_v1) ? existing.company_profile_v1 : {};
                const maxEmd = Object.prototype.hasOwnProperty.call(prepared.preferences || {}, "max_emd_inr") ? prepared.preferences.max_emd_inr : previous.preferences?.max_emd_inr ?? null;
                if (parseMaxEmd(maxEmd) === null)
                    throw fail(422, "Maximum Acceptable EMD is required. Enter an amount (0 means no EMD is acceptable).");
                saved.company_profile_v1 = { ...previous, version: 1, mode: body.onboarding.mode, company: prepared.profile,
                    preferences: { ...(previous.preferences || {}), ...(prepared.preferences || {}), max_emd_inr: parseMaxEmd(Object.prototype.hasOwnProperty.call(prepared.preferences || {}, "max_emd_inr") ? prepared.preferences.max_emd_inr : previous.preferences?.max_emd_inr ?? null) },
                    sources: prepared.sources, auto_self_declared: prepared.auto_self_declared || [],
                    review_input: body.onboarding.company, job_id: body.onboarding.job_id || null, subject_index: body.onboarding.subject_index ?? null,
                    skipped: body.onboarding.skipped || [], manual_paths: body.onboarding.manual_paths || [], saved_at: new Date().toISOString() };
                for (const flag of ["is_startup", "is_mse"])
                    if (prepared.legacy[flag] === true) saved[flag] = true;
            }
            else {
                saved = options.build(body);
                if (existing.company_profile_v1) {
                    const shared = ["company_name", "registration_number", "legal_entity_type", "description", "head_office", "operating_regions", "employee_count", "years_experience", "annual_turnover_inr", "turnover_financial_years", "net_worth_inr", "financial_capacity", "tax_registrations", "completed_projects", "certifications", "licenses_approvals", "technical_staff", "equipment_facilities"];
                    if (shared.some(key => String(existing[key] ?? "") !== String(saved[key] ?? "")))
                        throw fail(409, "Use the reviewed onboarding form to update structured company fields; a legacy update would make the profile inconsistent.");
                    saved.company_profile_v1 = existing.company_profile_v1;
                    for (const flag of ["is_startup", "is_mse"])
                        if (existing[flag] === true) saved[flag] = true;
                }
            }
            if (expected !== undefined && expected !== version())
                throw fail(409, "The active profile changed during review. Reload before saving.");
            if (options.busy())
                throw fail(409, "A job started during review. Wait for it to finish before saving.");
            const files = [profilePath];
            const backups = files.map(file => fs.existsSync(file) ? fs.readFileSync(file) : null);
            try {
                options.write(saved);
            }
            catch {
                for (let i = 0; i < files.length; i++) {
                    if (backups[i] !== null) {
                        fs.writeFileSync(files[i] + ".rollback", backups[i]!);
                        fs.renameSync(files[i] + ".rollback", files[i]);
                    }
                    else if (fs.existsSync(files[i]))
                        fs.unlinkSync(files[i]);
                }
                throw fail(500, "Publication failed. The previous profile was restored; assessments were preserved.");
            }
            return { saved, path: profilePath, version: version() };
        }
        finally {
            publishing = false;
        }
    }
    return { router, publish, version };
}
