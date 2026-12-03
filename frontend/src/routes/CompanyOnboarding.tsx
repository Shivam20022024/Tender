import { useEffect, useState } from "react";
import { ApiError, apiUrl, useProfile, useSaveProfile } from "../api/client";
import { Card } from "../components/Card";
import { Callout, PageHeader, Warnings } from "../components/Feedback";
import sectorFields from "../config/sectorFields.json";
import { acceptedSectors, formatInr, parseMaxEmd, pathsAfterRemoval, sectorSuggestions } from "../lib/onboarding";
type Data = Record<string, any>;
const modes = ["Startup", "MSME", "Experienced Company"];
const sections = [
    ["company", "Company information and registration", "Company profile, incorporation certificate, bidder particulars, GST/PAN PDFs or other company information. Provides identity, addresses, offerings and capabilities."],
    ["recognition", "Startup/MSME recognition", "DPIIT, Udyam or supporting recognition documents. Provides independent registrations, Micro/Small/Medium category, dates and recognized scope."],
    ["financials", "Financial documents", "CA turnover certificates, audited statements, P&L, balance sheets or relevant bank documents. Provides financial-year turnover and explicit financial information."],
    ["experience", "Experience and past work", "Orders, contracts, completion/performance records, acceptance evidence or portfolios. Provides project scope, clients, values, dates and execution status."],
    ["credentials", "Additional Supporting Documents (Optional)", "Upload licences, certificates, authorizations or any other relevant company documents, if available."],
];
const rec = () => ({ status: "unknown", number: "", category: null, registration_date: null, classification_date: null, valid_until: null, scope: "", evidence: [] });
const empty = (): Data => ({ identity: { legal_name: "", entity_type: "", registration_number: "", incorporation_date: null, registered_address: "", head_office: "", pan: "", gstin: "" }, business: { description: "", products_services: [], capabilities: [], operating_regions: [], roles: [] }, recognition: { startup: rec(), msme: rec() }, financials: [], experience: { stated_business_years: null, domain_experience: "", projects: [] }, credentials: [], resources: { employee_count: null, technical_staff: "", equipment_facilities: "", epf_esi_references: "" }, evidence: [] });
const financial = (owner: string) => ({ kind: "turnover", amount_raw: "", currency: null, scale: null, financial_year: null, as_of: null, owner, evidence: [] });
const project = (owner: string) => ({ title: "", reference: "", scope: "", client: "", client_category: "", owner, contract_value_raw: null, executed_value_raw: null, currency: null, scale: null, order_date: null, start_date: null, completion_date: null, status: "unknown", quantity: null, unit: null, evidence: [] });
const credential = (holder: string) => ({ name: "", type: "", number: "", issuer: "", holder, issue_date: null, expiry_date: null, scope: "", status: "unknown", evidence: [] });
const specs = sectorFields as Record<string, {
    key: string;
    label: string;
    type: string;
    options?: string[];
}[]>;
const names: Record<string, string> = { legal_name: "Company name *", description: "Description / core offerings *", amount_raw: "Amount as stated", owner: "Company owning this record", holder: "Credential holder", financial_year: "Financial year (e.g. 2024-25)", scale: "Scale (e.g. lakh; blank = units)", stated_business_years: "Explicit business experience in years", employee_count: "Total employees (not EPF-covered count)", domain_experience: "Domain experience / existing notes", epf_esi_references: "EPF / ESI references" };
const choices: Record<string, string[]> = { entity_type: ["Private limited", "Public limited", "LLP", "Partnership", "Proprietorship", "Trust / Society / NGO", "Government entity", "Other"], category: ["Micro", "Small", "Medium"], kind: ["turnover", "net_worth", "working_capital", "financial_capacity", "solvency", "credit_facility"] };
async function api(url: string, body?: unknown) {
    const response = await fetch(apiUrl(url), body instanceof FormData ? { method: "POST", body } : body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : undefined);
    const data = await response.json();
    if (!response.ok)
        throw new Error(data.error || "Request failed.");
    return data;
}
function legacy(profile: Data) {
    const value = empty();
    Object.assign(value.identity, { legal_name: profile.company_name || "", entity_type: profile.legal_entity_type || "", registration_number: profile.registration_number || "", head_office: profile.head_office || "" });
    Object.assign(value.business, { description: profile.description || "", operating_regions: profile.operating_regions ? [profile.operating_regions] : [] });
    Object.assign(value.resources, { employee_count: profile.employee_count ?? null, technical_staff: profile.technical_staff || "", equipment_facilities: profile.equipment_facilities || "" });
    Object.assign(value.experience, { stated_business_years: profile.years_experience ?? null, domain_experience: profile.completed_projects || "" });
    for (const [key, kind] of [["annual_turnover_inr", "turnover"], ["net_worth_inr", "net_worth"]])
        if (profile[key] != null)
            value.financials.push({ ...financial(profile.company_name), kind, amount_raw: String(profile[key]), currency: "INR", financial_year: profile.turnover_financial_years || null });
    for (const key of ["certifications", "licenses_approvals"])
        if (profile[key])
            value.credentials.push({ ...credential(profile.company_name), name: profile[key], type: "Existing manual information" });
    return value;
}
export default function CompanyOnboarding() {
    const { data, error } = useProfile();
    const save = useSaveProfile();
    const [company, setCompany] = useState<Data | null>(null), [mode, setMode] = useState("Startup"), [sectors, setSectors] = useState<string[]>([]), [extras, setExtras] = useState<Data>({});
    const [files, setFiles] = useState<{
        file: File;
        section: string;
    }[]>([]), [job, setJob] = useState<string | null>(() => new URLSearchParams(window.location.search).get("extraction")), [sourceJob, setSourceJob] = useState<string | null>(null), [subject, setSubject] = useState(0), [result, setResult] = useState<Data | null>(null);
    const [busy, setBusy] = useState(false), [stage, setStage] = useState(""), [issues, setIssues] = useState<Data[]>([]), [skipped, setSkipped] = useState<string[]>([]), [manual, setManual] = useState<string[]>([]), [reviewed, setReviewed] = useState(false);
    const [message, setMessage] = useState(""), [failure, setFailure] = useState(""), [version, setVersion] = useState<string | undefined>();
    const [emd, setEmd] = useState(""), [hints, setHints] = useState<string[]>([]), [appliedSubject, setAppliedSubject] = useState(0);
    const [reviewProfile, setReviewProfile] = useState<Data | null>(null), [showCredentials, setShowCredentials] = useState(false);
    const [uploadErrors, setUploadErrors] = useState<Record<string, string>>({});
    useEffect(() => { if (!data || company)
        return; const p = data.profile as Data; const x = p.company_profile_v1; setCompany(x?.review_input || legacy(p)); setMode(x?.mode || "Startup"); setSectors(acceptedSectors(p.business_sectors)); setExtras(p); setVersion(data.version); setSourceJob(x?.job_id || null); setSubject(x?.subject_index || 0); setAppliedSubject(x?.subject_index || 0); setSkipped(x?.skipped || []); setManual(x?.manual_paths || []); setIssues(x?.company?.issues || []); setReviewProfile(x?.company || null); setEmd(x?.preferences?.max_emd_inr == null ? "" : String(x.preferences.max_emd_inr)); }, [data, company]);
    useEffect(() => { if (!job)
        return; let live = true; const timer = setInterval(() => { void api(`/api/profile/extractions/${job}`).then(value => { if (!live)
        return; setStage(value.stage); if (value.state === "completed") {
        setResult({ ...value.result, job_id: job });
        setSubject(0);
        setBusy(false);
        setJob(null);
    } if (value.state === "failed") {
        setFailure(value.error);
        setBusy(false);
        setJob(null);
    } }).catch(error => { if (live) {
        setFailure(error.message);
        setBusy(false);
        setJob(null);
    } }); }, 1000); return () => { live = false; clearInterval(timer); }; }, [job]);
    if (error)
        return <Callout tone="error">{error.message}</Callout>;
    if (!company || !data)
        return <p>Loading company profile…</p>;
    const change = (path: string, value: any) => { setReviewed(false); setReviewProfile(null); setCompany(current => { const copy = structuredClone(current!); const keys = path.split("."); let target = copy; for (const key of keys.slice(0, -1))
        target = target[key]; target[keys[keys.length - 1]] = value; return copy; }); };
    const get = (path: string): any => path.split(".").reduce<any>((value, key) => value?.[key], company);
    const field = (path: string, label?: string, options?: string[]) => {
        const key = path.split(".").pop()!, value = get(path), list = Array.isArray(value);
        const title = label || names[key] || key.replace(/_/g, " ");
        const numeric = ["employee_count", "stated_business_years"].includes(key), opts = options || choices[key];
        const long = list || /description|address|scope|capabilities|domain_experience|technical_staff|equipment_facilities/.test(key);
        const proof = reviewProfile?.provenance?.[path];
        const populated = value != null && value !== "" && (!Array.isArray(value) || value.length > 0);
        const state = !populated ? "Not provided" : proof?.basis === "document_supported" ? "Document-supported" : proof?.basis === "self_declared" ? "User-provided / confirmed" : proof ? "Needs review" : "";
        return <label className="block min-w-0" key={path}><span className="field-label">{title}</span>
            {opts ? <select aria-label={title} className="field-input" value={value ?? ""} onChange={e => change(path, e.target.value || (key === "entity_type" ? "" : null))}>
                {["entity_type", "category"].includes(key) && <option value="">Not provided</option>}{opts.map(o => <option key={o}>{o}</option>)}
            </select> : long ? <textarea aria-label={title} className="field-input min-h-[72px]" value={list ? value.join("\n") : value ?? ""} onChange={e => change(path, list ? e.target.value.split("\n").filter(Boolean) : e.target.value)}/> : <input aria-label={title} className="field-input" type={numeric ? "number" : "text"} value={value ?? ""} onChange={e => change(path, numeric ? e.target.value === "" ? null : Number(e.target.value) : e.target.value)}/>}
            {state && <span className="meta mt-1 block">{state}</span>}
        </label>;
    };
    let emdValue: number | null = null, emdError = "";
    try { emdValue = parseMaxEmd(emd); } catch (error) { emdError = (error as Error).message; }
    if (!emdError && emdValue === null) emdError = "Maximum Acceptable EMD is required. Enter an amount (0 means no EMD is acceptable).";
    const payload = () => ({ ...extras, base_version: version, reviewed, business_sectors: sectors, sector_values: extras.sector_details || {}, onboarding: { mode, company, preferences: { ...extras.company_profile_v1?.preferences, max_emd_inr: emdValue }, job_id: sourceJob, subject_index: appliedSubject, skipped, manual_paths: manual } });
    const reset = () => { if (company.identity.legal_name && !window.confirm("Start a new draft? Unsaved draft changes will be replaced. The saved company stays active until Save.")) return; setCompany(empty()); setSectors([]); setExtras({}); setSourceJob(null); setSubject(0); setAppliedSubject(0); setSkipped([]); setManual([]); setIssues([]); setReviewed(false); setResult(null); setEmd(""); setHints([]); setReviewProfile(null); setShowCredentials(false); setMessage("New draft ready. The saved company stays active until Save."); };
    const extract = async () => { setFailure(""); setMessage(""); setResult(null); setBusy(true); setStage("Uploading PDFs"); try {
        const form = new FormData();
        files.forEach(item => form.append("files", item.file));
        form.append("sections", JSON.stringify(files.map(item => item.section)));
        const value = await api("/api/profile/extractions", form);
        setJob(value.id);
    }
    catch (error) {
        setFailure((error as Error).message);
        setBusy(false);
    } };
    const check = async () => { setFailure(""); setBusy(true); try {
        if (emdError) throw new Error(emdError);
        const value = await api("/api/profile/review", payload());
        setIssues(value.profile.issues);
        setReviewProfile(value.profile);
        setMessage("Draft checked. Correct or skip uncertain values, then save when ready.");
    }
    catch (error) {
        setFailure((error as Error).message);
    }
    finally {
        setBusy(false);
    } };
    const addFiles = (section: string, selected: File[]) => {
        const errors: string[] = [], valid: typeof files = [];
        for (const file of selected) {
            if (!/\.pdf$/i.test(file.name) || !file.size || file.size > 25 * 1024 * 1024) errors.push(`${file.name}: choose a nonempty PDF up to 25 MiB.`);
            else valid.push({ file, section });
        }
        if (files.length + valid.length > 10) errors.push("Remove files to stay within the 10-file submission limit.");
        setFiles(current => [...current, ...valid]); setUploadErrors(current => ({ ...current, [section]: errors.join(" ") }));
    };
    const applyDraft = () => {
        if (company.identity.legal_name && !window.confirm("Replace the current draft with this extracted company? Unsaved field edits will be replaced. Your sectors and EMD preference are retained; the saved company stays active until Save.")) return;
        const selected = result!.companies[subject];
        if (company.identity.legal_name !== selected.draft.identity.legal_name) setExtras({});
        setCompany(selected.draft); if (!extras.company_profile_v1?.mode && selected.suggested_mode) setMode(selected.suggested_mode); setIssues(selected.preview.issues); setReviewProfile(selected.preview); setSourceJob(result!.job_id); setAppliedSubject(subject);
        setHints(sectorSuggestions(selected.preview)); setSkipped([]); setManual([]); setReviewed(false);
        setMessage("Draft applied. Review values and sector suggestions before saving." + (!extras.company_profile_v1?.mode && selected.suggested_mode ? ` Suggested mode: ${selected.suggested_mode} (${selected.mode_basis}); change it if needed.` : ""));
    };
    const saveDraft = () => {
        setFailure(""); setMessage(""); if (emdError) { setFailure(emdError); return; }
        const replacing = Boolean(data.profile.company_name && data.profile.company_name !== company.identity.legal_name);
        if (replacing && !window.confirm(`Replace the active company ${data.profile.company_name} with ${company.identity.legal_name}? Saved assessments will be invalidated.`)) return;
        save.mutate({ ...payload(), replace_existing: replacing }, {
            onSuccess: value => { const x = (value.saved as Data).company_profile_v1; setVersion(value.version); setIssues(x.company.issues); setReviewProfile(x.company); setReviewed(false); setMessage("Company profile saved. Existing GeM and GAIL assessments are preserved; run matching again for updated results and PDFs." + ((x.auto_self_declared || []).length ? ` Kept as self-declared because you reviewed them (the source labels them assumed or illustrative; upload proof with the bid): ${(x.auto_self_declared as string[]).join(", ")}.` : "")); },
            onError: error => setFailure(error instanceof ApiError && error.errors.length ? error.errors.join(" ") : error.message),
        });
    };
    const records = (path: string, title: string, keys: string[], create: () => Data, statuses?: string[]) => {
        const rows = get(path);
        return <details className="mt-4"><summary className="cursor-pointer font-medium">{title} ({rows.length})</summary>{rows.map((row: Data, i: number) => <details key={i} open className="mt-3 rounded-2xl border border-hairline p-3"><summary>{row.title || row.name || `${title} ${i + 1}`}</summary><div className="mt-3 grid gap-3 md:grid-cols-3">{keys.map(key => field(`${path}.${i}.${key}`, undefined, key === "status" ? statuses : undefined))}</div><button type="button" className="mt-3 text-sm underline" onClick={() => {
            change(path, rows.filter((_: Data, j: number) => i !== j)); setSkipped(pathsAfterRemoval(skipped, path, i)); setManual(pathsAfterRemoval(manual, path, i)); setIssues([]);
        }}>Remove record</button></details>)}<button type="button" className="pill-secondary mt-3" onClick={() => change(path, [...rows, create()])}>Add {title.toLowerCase()} record</button></details>;
    };
    const evidence = [...company.evidence, ...company.financials.flatMap((r: Data) => r.evidence || []), ...company.experience.projects.flatMap((r: Data) => r.evidence || []), ...company.credentials.flatMap((r: Data) => r.evidence || []), ...company.recognition.startup.evidence, ...company.recognition.msme.evidence];
    return <><PageHeader title="Company Profile" subtitle="Upload what you have or enter information manually. Review once, then save."/><Warnings warnings={data.warnings}/><div className="space-y-5">
    <Card title={company.identity.legal_name || "Company draft"} hover={false}>
      <p className="font-medium">Onboarding Type: {mode}</p><p className="meta">User-selected onboarding path; recognition is recorded independently.</p>
      <div className="mt-2 flex flex-wrap gap-x-6 gap-y-1 text-sm">{["startup", "msme"].map(kind => {
        const profile = reviewProfile || company, rec = profile.recognition[kind], proof = reviewProfile?.provenance?.["recognition." + kind];
        const status = rec.status === "unknown" ? "Not established" : rec.status === "no" ? "Reported as not recognized" : rec.valid_until && rec.valid_until < new Date().toISOString().slice(0, 10) ? "Expired; needs review" : proof?.basis === "document_supported" ? "Document-supported (not externally verified)" : "Reported; needs review";
        return <p key={kind}>{kind === "startup" ? "DPIIT Startup" : "Udyam/MSME"}: {status}{rec.status === "yes" && rec.category ? " ? " + rec.category : ""}</p>;
      })}</div>
    </Card>
    <Card title="Get started" hover={false}><div className="flex flex-wrap gap-2" role="group" aria-label="Onboarding mode">{modes.map(m => <button type="button" aria-pressed={mode === m} className={mode === m ? "pill-primary" : "pill-secondary"} key={m} onClick={() => { setMode(m); setReviewed(false); }}>{m}</button>)}</div><p className="meta mt-3">{mode === "Experienced Company" ? "Financial history and past work are especially useful. Recognition documents are welcome too." : "Add DPIIT/Udyam evidence if available. Startup and MSME registrations are independent; you may hold both."} Mode is a preference, not proof of recognition.</p><button type="button" className="pill-secondary mt-3" disabled={busy} onClick={reset}>Start a new company / enter manually</button>{(mode !== "Experienced Company" || emd.trim() !== "") && <div className="mt-4 max-w-md"><label className="field-label" htmlFor="max-emd">Maximum Acceptable EMD</label><input id="max-emd" className="field-input" inputMode="decimal" value={emd} placeholder="? 5,00,000 or 5 lakh" aria-describedby="max-emd-help" aria-invalid={Boolean(emdError)} onChange={e => { setEmd(e.target.value); setReviewed(false); }}/><p id="max-emd-help" className="meta mt-1">Maximum Earnest Money Deposit you are willing to pay for a tender.</p><p className="meta mt-1">Required INR limit; a tender whose EMD is above it is rejected. 0 means zero EMD. Retained when modes change.</p>{emdError ? <p role="alert" className="text-sm text-red-700">{emdError}</p> : emdValue !== null && <p className="meta mt-1">{formatInr(emdValue)}</p>}</div>}</Card>
    <Card title="Upload relevant PDFs" hover={false}>
      <p className="meta mb-4">Any section can provide any relevant information. Upload each PDF once; no section is mandatory. Limits: 10 PDFs, 25 MiB each, 50 MiB unique total, 100 pages and 12 OCR pages.</p>
      <div className="grid gap-3 md:grid-cols-2">{sections.map(([id, title, help]) => {
        const selected = files.map((item, index) => ({ ...item, index })).filter(item => item.section === id);
        return <section key={id} aria-labelledby={"upload-title-" + id} className="rounded-2xl border border-hairline p-4">
          <p className="field-label" id={"upload-title-" + id}>{title}</p><p className="meta mb-3" id={"upload-help-" + id}>{help}</p>
          <input id={"upload-" + id} className="peer sr-only" type="file" accept="application/pdf,.pdf" multiple disabled={busy} aria-labelledby={"upload-title-" + id} aria-describedby={"upload-help-" + id} onChange={e => { addFiles(id, Array.from(e.target.files || [])); e.target.value = ""; }}/>
          <label htmlFor={"upload-" + id} className="pill-secondary cursor-pointer peer-focus-visible:ring-2 peer-focus-visible:ring-purple">Choose PDFs</label>
          {selected.length > 0 && <><p className="meta mt-3">Selected files ({selected.length})</p><ul aria-label={title + " selected files"} className="mt-1 space-y-1">{selected.map(item => <li key={item.index} className="flex items-start justify-between gap-3 text-sm"><span className="break-all">{item.file.name}</span><button type="button" className="underline" disabled={busy} aria-label={"Remove " + item.file.name + " from " + title} onClick={() => { setFiles(files.filter((_, index) => index !== item.index)); setUploadErrors(current => ({ ...current, [id]: "" })); }}>Remove</button></li>)}</ul></>}
          {uploadErrors[id] && <p role="alert" className="mt-2 text-sm text-red-700">{uploadErrors[id]}</p>}
        </section>;
      })}</div>
      <button type="button" className="pill-primary mt-4" disabled={busy || !files.length || files.length > 10} onClick={() => void extract()}>{busy ? stage || "Processing?" : "Extract company information"}</button>
      {files.length > 10 && <p role="alert">Remove files to stay within the 10-file limit.</p>}
    </Card>
    {result && <Card title="Confirm the extracted company" hover={false}><p className="meta mb-3">Select the intended subject. Apply updates this draft only; the saved company remains unchanged.</p><select aria-label="Extracted company subject" className="field-input mb-3" value={subject} onChange={e => setSubject(Number(e.target.value))}>{result.companies.map((item: Data, i: number) => <option key={i} value={i}>{item.draft.identity.legal_name || `Unidentified subject ${i + 1}`}</option>)}</select><button type="button" className="pill-primary" disabled={!result.companies.length} onClick={applyDraft}>Use this extracted draft</button><Warnings warnings={result.warnings || []}/><p className="meta mt-3">{result.timing.unique_documents} unique documents · {result.timing.duplicates} duplicate uploads skipped · {result.timing.ocr_pages} OCR pages · {result.timing.total_seconds.toFixed(1)}s total</p></Card>}
    <Card title="Review company information" hover={false}><div className="grid gap-4 md:grid-cols-2">{field("identity.legal_name")}{field("identity.entity_type")}{field("business.description")}{field("business.products_services", "Products and services (one per line)")}{field("business.capabilities", "Capabilities (one per line)")}{field("business.operating_regions", "Explicit service coverage (one per line)")}</div><p className="field-label mt-4">Confirm at least one business sector *</p><div className="flex flex-wrap gap-2">{Object.keys(specs).map(sector => <button type="button" key={sector} aria-pressed={sectors.includes(sector)} className={sectors.includes(sector) ? "pill-primary" : "pill-secondary"} onClick={() => { setSectors(sectors.includes(sector) ? sectors.filter(s => s !== sector) : [...sectors, sector]); setReviewed(false); }}>{sector}</button>)}</div>{hints.some(s => !sectors.includes(s)) && <div className="mt-3"><p className="meta">Suggestions from document-supported activities. Select to confirm; you can remove any sector.</p><div className="mt-2 flex flex-wrap gap-2">{hints.filter(s => !sectors.includes(s)).map(s => <button type="button" key={s} className="pill-secondary" onClick={() => { setSectors([...sectors, s]); setReviewed(false); }}>Add suggested sector {s}</button>)}</div></div>}<details className="mt-4"><summary className="cursor-pointer">Identity and registration details</summary><div className="mt-3 grid gap-3 md:grid-cols-2">{["registration_number", "incorporation_date", "registered_address", "head_office", "pan", "gstin"].map(key => field(`identity.${key}`))}</div></details><details className="mt-4"><summary>Business roles by activity</summary>{company.business.roles.map((_: Data, i: number) => <div className="mt-2 grid gap-3 md:grid-cols-2" key={i}>{field(`business.roles.${i}.role`)}{field(`business.roles.${i}.scope`)}</div>)}<button type="button" className="pill-secondary mt-2" onClick={() => change("business.roles", [...company.business.roles, { role: "", scope: "" }])}>Add role and scope</button></details></Card>
    <Card title="Recognition and qualifications" hover={false}><details><summary className="cursor-pointer font-medium">Independent Startup and MSME registrations</summary><div className="mt-3 grid gap-4 md:grid-cols-2">{["startup", "msme"].map(kind => <div className="space-y-3 rounded-2xl border border-hairline p-3" key={kind}><p className="font-medium">{kind === "startup" ? "DPIIT Startup" : "MSME / Udyam"}</p>{field(`recognition.${kind}.status`, "Reported status", ["unknown", "yes", "no"])}{field(`recognition.${kind}.number`, "Recognition reference")}{kind === "msme" && field("recognition.msme.category", "Enterprise category")}{field(`recognition.${kind}.scope`, "Recognized activity scope")}{field(`recognition.${kind}.registration_date`)}{field(`recognition.${kind}.classification_date`)}{field(`recognition.${kind}.valid_until`)}</div>)}</div></details>
      {records("financials", "Financial history", ["kind", "amount_raw", "currency", "scale", "financial_year", "as_of", "owner"], () => financial(company.identity.legal_name))}<p className="meta mt-2">Keep annual periods and bidder/OEM ownership separate. Net worth is not available deposit funding.</p>
      <div className="mt-4 grid gap-3 md:grid-cols-2">{field("experience.stated_business_years")}{field("experience.domain_experience")}</div>
      {records("experience.projects", "Projects", ["title", "reference", "scope", "client", "client_category", "owner", "contract_value_raw", "executed_value_raw", "currency", "scale", "order_date", "start_date", "completion_date", "status", "quantity", "unit"], () => project(company.identity.legal_name), ["unknown", "ordered", "ongoing", "completed", "cancelled"])}
      {company.credentials.length > 0 || showCredentials ? records("credentials", "Additional Credentials & Authorizations", ["name", "type", "number", "issuer", "holder", "issue_date", "expiry_date", "scope", "status"], () => credential(company.identity.legal_name), ["unknown", "held", "not_held", "expired", "revoked"]) : <button type="button" className="mt-4 text-sm underline" onClick={() => setShowCredentials(true)}>Add optional credentials or authorizations</button>}
      <details className="mt-4"><summary className="cursor-pointer">Workforce and operational resources</summary><div className="mt-3 grid gap-3 md:grid-cols-2">{Object.keys(company.resources).map(key => field(`resources.${key}`))}</div></details>
    </Card>
    <Card title="Review notes and source evidence" hover={false}><p className="meta">Document support is not external verification. Manual corrections remain self-declared. Unresolved optional information can remain unknown.</p>{issues.map((issue, i) => <div className="mt-3 rounded-xl border border-hairline p-3" key={i}><p className="text-sm font-medium">{(issue.input_path || issue.path)}</p><p className="text-sm">{issue.message}</p><p className="meta break-words">Candidate: {typeof issue.candidate === "object" ? "See the corresponding record above" : String(issue.candidate ?? "Not provided")}</p><div className="mt-2 flex flex-wrap gap-3"><button type="button" className="text-sm underline" onClick={() => { setManual([...manual, (issue.input_path || issue.path)]); setSkipped(skipped.filter(p => p !== (issue.input_path || issue.path))); setReviewed(false); }}>Confirm as self-declared</button><button type="button" className="text-sm underline" onClick={() => { setSkipped([...skipped, (issue.input_path || issue.path)]); setReviewed(false); }}>Skip / keep unknown</button></div>{skipped.includes((issue.input_path || issue.path)) && <p className="meta">Skipped</p>}</div>)}<details className="mt-3"><summary className="cursor-pointer">Source quotations</summary>{evidence.map((e: Data, i: number) => <blockquote className="mt-2 border-l-2 border-purple/30 pl-3 text-sm" key={i}><p>{e.quote}</p><p className="meta">Document {e.document_id.slice(0, 10)} · page {e.page}{e.path ? ` · ${e.path}` : ""}</p></blockquote>)}</details><button type="button" className="pill-secondary mt-3" disabled={busy || save.isPending} onClick={() => void check()}>Check draft changes</button></Card>
    <details className="rounded-2xl border border-hairline bg-white p-5"><summary className="cursor-pointer font-medium">Additional manual information and existing sector fields</summary><div className="mt-3 grid gap-3 md:grid-cols-2">{["website", "contact_email", "bank_solvency", "known_limitations", "custom_fields_text"].map(key => <label key={key}><span className="field-label">{key.replace(/_/g, " ")}{key === "custom_fields_text" ? " (Field name | Value, one per line)" : ""}</span><textarea className="field-input" value={extras[key] || ""} onChange={e => { setExtras({ ...extras, [key]: e.target.value }); setReviewed(false); }}/></label>)}</div>{sectors.map(sector => <details className="mt-4" key={sector}><summary>{sector}</summary><div className="mt-3 grid gap-3 md:grid-cols-2">{specs[sector].map(spec => { const value = extras.sector_details?.[sector]?.[spec.key]; const update = (next: any) => { setExtras({ ...extras, sector_details: { ...extras.sector_details, [sector]: { ...extras.sector_details?.[sector], [spec.key]: next } } }); setReviewed(false); }; return <label key={spec.key}><span className="field-label">{spec.label}</span>{spec.type === "multiselect" ? <select multiple className="field-input" value={Array.isArray(value) ? value : []} onChange={e => update(Array.from(e.target.selectedOptions).map(o => o.value))}>{spec.options?.map(o => <option key={o}>{o}</option>)}</select> : spec.type === "yesno" ? <select className="field-input" value={value || "Unknown"} onChange={e => update(e.target.value)}>{["Unknown", "Yes", "No"].map(o => <option key={o}>{o}</option>)}</select> : <input className="field-input" type={spec.type === "number" ? "number" : "text"} value={value ?? ""} onChange={e => update(e.target.value)}/>}</label>; })}</div></details>)}</details>
    {failure && <Callout tone="error">{failure}</Callout>}{message && <Callout tone="success">{message}</Callout>}
    <div className="rounded-2xl border border-hairline bg-white p-5"><label className="flex items-start gap-2 text-sm"><input type="checkbox" checked={reviewed} onChange={e => setReviewed(e.target.checked)}/>I reviewed the intended company, values and sectors. Unresolved information may remain unknown.</label><button type="button" className="pill-primary mt-4" disabled={!reviewed || busy || save.isPending || Boolean(emdError)} onClick={saveDraft}>{save.isPending ? "Saving?" : "Save company profile"}</button></div>
  </div></>;
}
