import { Banknote, Briefcase, Building2, Check, ChevronDown, Layers3, ListPlus, Loader2, Save } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { ApiError, useProfile, useSaveProfile, type Profile } from "../api/client";
import { Card } from "../components/Card";
import { Callout, PageHeader, SkeletonBlock, Warnings } from "../components/Feedback";
import { useToast } from "../components/Toast";
import sectorFieldsJson from "../config/sectorFields.json";

interface FieldSpec {
  key: string;
  label: string;
  type: string;
  options?: string[];
  help?: string;
}

const SECTOR_FIELDS = sectorFieldsJson as Record<string, FieldSpec[]>;
const SECTOR_OPTIONS = Object.keys(SECTOR_FIELDS);
const LEGAL_ENTITY_TYPES = ["", "Private limited", "Public limited", "LLP", "Partnership", "Proprietorship", "Trust / Society / NGO", "Government entity", "Other"];
const YES_NO = ["Unknown", "Yes", "No"];

const FORM_KEYS = [
  "company_name", "registration_number", "legal_entity_type", "years_experience", "employee_count",
  "description", "head_office", "operating_regions", "website", "contact_email",
  "annual_turnover_inr", "turnover_financial_years", "net_worth_inr", "bank_solvency", "financial_capacity",
  "tax_registrations", "completed_projects", "certifications", "licenses_approvals", "technical_staff",
  "equipment_facilities", "known_limitations", "custom_fields_text",
] as const;
type FormKey = (typeof FORM_KEYS)[number];
type FormState = Record<FormKey, string>;
type SectorValues = Record<string, Record<string, unknown>>;

const isObject = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);
const asText = (value: unknown) => (typeof value === "string" ? value : value === null || value === undefined ? "" : String(value));

/** Initial widget values, following dashboard.py's defaults. */
function initialForm(profile: Profile): FormState {
  const form = {} as FormState;
  for (const key of FORM_KEYS) form[key] = asText(profile[key]);
  form.legal_entity_type = LEGAL_ENTITY_TYPES.includes(form.legal_entity_type) ? form.legal_entity_type : "";
  form.years_experience = String(Math.trunc(Number(profile.years_experience) || 0));
  form.employee_count = String(Math.trunc(Number(profile.employee_count) || 0));
  form.annual_turnover_inr = String(Number(profile.annual_turnover_inr) || 0);
  form.net_worth_inr = String(Number(profile.net_worth_inr) || 0);
  return form;
}

function widgetDefault(field: FieldSpec, value: unknown): unknown {
  if (field.type === "multiselect") return Array.isArray(value) ? value.filter((item) => field.options?.includes(item)) : [];
  if (field.type === "number") return String(Number(value) || 0);
  if (field.type === "yesno") return YES_NO.includes(value as string) ? value : "Unknown";
  return value ? asText(value) : "";
}

function initialSectorValues(profile: Profile): SectorValues {
  const details = isObject(profile.sector_details) ? profile.sector_details : {};
  const values: SectorValues = {};
  for (const sector of SECTOR_OPTIONS) {
    const saved = isObject(details[sector]) ? (details[sector] as Record<string, unknown>) : {};
    values[sector] = Object.fromEntries(SECTOR_FIELDS[sector].map((field) => [field.key, widgetDefault(field, saved[field.key])]));
  }
  return values;
}

// ------------------------------------------------------------------ form controls

function Field({ label, help, htmlFor, children }: { label: string; help?: string; htmlFor: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <label htmlFor={htmlFor} className="field-label">
        {label}
      </label>
      {children}
      {help && <p className="meta mt-1">{help}</p>}
    </div>
  );
}

function ToggleChips({ options, value, onChange, label }: { options: string[]; value: string[]; onChange: (next: string[]) => void; label: string }) {
  return (
    <div className="flex flex-wrap gap-2" role="group" aria-label={label}>
      {options.map((option) => {
        const on = value.includes(option);
        return (
          <button
            key={option}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(on ? value.filter((item) => item !== option) : [...value, option])}
            className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-[13px] font-medium transition ${
              on ? "border-purple/40 bg-purple-pale text-purple-ink" : "border-black/[0.08] bg-white text-ink/75 hover:border-purple/30 hover:text-ink"
            }`}
          >
            {on && <Check size={13} strokeWidth={2.5} />}
            {option}
          </button>
        );
      })}
    </div>
  );
}

function SectorField({ sector, field, value, onChange }: { sector: string; field: FieldSpec; value: unknown; onChange: (value: unknown) => void }) {
  const id = `sector_${sector}_${field.key}`.replace(/[^A-Za-z0-9_-]/g, "_");
  if (field.type === "multiselect") {
    return (
      <div className="min-w-0 md:col-span-2">
        <p className="field-label">{field.label}</p>
        <ToggleChips options={field.options ?? []} value={(value as string[]) ?? []} onChange={onChange} label={field.label} />
        {field.help && <p className="meta mt-1">{field.help}</p>}
      </div>
    );
  }
  if (field.type === "yesno") {
    return (
      <div className="min-w-0">
        <p className="field-label">{field.label}</p>
        <div className="inline-flex rounded-full bg-field p-1" role="radiogroup" aria-label={field.label}>
          {YES_NO.map((option) => (
            <button
              key={option}
              type="button"
              role="radio"
              aria-checked={value === option}
              onClick={() => onChange(option)}
              className={`rounded-full px-3.5 py-1 text-[13px] font-medium transition ${value === option ? "bg-white text-ink shadow-pill" : "text-muted hover:text-ink"}`}
            >
              {option}
            </button>
          ))}
        </div>
        {field.help && <p className="meta mt-1">{field.help}</p>}
      </div>
    );
  }
  const common = { id, value: asText(value), onChange: (event: { target: { value: string } }) => onChange(event.target.value), className: "field-input" };
  return (
    <div className={field.type === "textarea" ? "min-w-0 md:col-span-2" : "min-w-0"}>
      <Field label={field.label} help={field.help} htmlFor={id}>
        {field.type === "number" ? (
          <input type="number" min={0} step="any" {...common} />
        ) : field.type === "text" ? (
          <input type="text" {...common} />
        ) : (
          <textarea {...common} style={{ height: 100 }} />
        )}
      </Field>
    </div>
  );
}

// ------------------------------------------------------------------ page

export default function ProfilePage() {
  const { data, isLoading, error } = useProfile();
  const save = useSaveProfile();
  const toast = useToast();
  const [form, setForm] = useState<FormState | null>(null);
  const [sectors, setSectors] = useState<string[]>([]);
  const [sectorValues, setSectorValues] = useState<SectorValues>({});
  const [errors, setErrors] = useState<string[]>([]);
  const [saved, setSaved] = useState<Profile | null>(null);
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});
  const errorRef = useRef<HTMLDivElement>(null);

  // Load the saved profile into the form once.
  useEffect(() => {
    if (!data || form) return;
    const profile = data.profile;
    setForm(initialForm(profile));
    const savedSectors = Array.isArray(profile.business_sectors) ? (profile.business_sectors as unknown[]).map(asText) : [];
    setSectors(savedSectors.filter((sector, index) => SECTOR_OPTIONS.includes(sector) && savedSectors.indexOf(sector) === index));
    setSectorValues(initialSectorValues(profile));
  }, [data, form]);

  useEffect(() => {
    if (errors.length) errorRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [errors]);

  if (error) return <Callout tone="error">{error.message}</Callout>;
  if (isLoading || !form || !data) {
    return (
      <>
        <PageHeader title="Company Profile" />
        <div className="space-y-5">
          <SkeletonBlock className="h-[140px] rounded-card" />
          <SkeletonBlock className="h-[420px] rounded-card" />
        </div>
      </>
    );
  }

  const set = (key: FormKey) => (event: { target: { value: string } }) => setForm({ ...form, [key]: event.target.value });
  const input = (key: FormKey, type = "text", extra: Record<string, unknown> = {}) => (
    <input id={key} type={type} value={form[key]} onChange={set(key)} className="field-input" {...extra} />
  );
  const area = (key: FormKey, height: number, extra: Record<string, unknown> = {}) => (
    <textarea id={key} value={form[key]} onChange={set(key)} className="field-input" style={{ height }} {...extra} />
  );

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    const body = {
      ...form,
      business_sectors: sectors,
      sector_values: Object.fromEntries(sectors.map((sector) => [sector, sectorValues[sector]])),
    };
    save.mutate(body, {
      onSuccess: (result) => {
        setErrors([]);
        setSaved(result.saved);
        toast.push({ tone: "success", title: "Company profile saved to company_profile.json." });
      },
      onError: (failure) => {
        setSaved(null);
        setErrors(failure instanceof ApiError && failure.errors.length ? failure.errors : [failure.message]);
      },
    });
  };

  return (
    <>
      <PageHeader
        title="Company Profile"
        subtitle="Select every sector your company operates in. The form automatically displays shared fields and the qualifications relevant to each selected sector."
      />
      <Warnings warnings={data.warnings} />

      <Card title="Company type / business sectors" icon={Layers3} hover={false} className="mb-5">
        <p className="meta -mt-2 mb-4">Select one or multiple sectors. The fields below update when your selection changes.</p>
        <ToggleChips options={SECTOR_OPTIONS} value={sectors} onChange={setSectors} label="Company type / business sectors" />
      </Card>

      <form onSubmit={onSubmit} className="space-y-5" noValidate>
        <Card title="1. Shared company information" icon={Building2} hover={false}>
          <div className="grid gap-x-6 gap-y-4 md:grid-cols-2">
            <div className="space-y-4">
              <Field label="Registered company name" htmlFor="company_name">{input("company_name")}</Field>
              <Field label="Company / business registration number" htmlFor="registration_number">{input("registration_number")}</Field>
              <Field label="Legal entity type" htmlFor="legal_entity_type">
                <select id="legal_entity_type" value={form.legal_entity_type} onChange={set("legal_entity_type")} className="field-input">
                  {LEGAL_ENTITY_TYPES.map((option) => (
                    <option key={option} value={option}>
                      {option || "—"}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Years of relevant business experience" htmlFor="years_experience">
                {input("years_experience", "number", { min: 0, max: 150, step: 1 })}
              </Field>
              <Field label="Approximate employee count" htmlFor="employee_count">
                {input("employee_count", "number", { min: 0, max: 10_000_000, step: 1 })}
              </Field>
            </div>
            <div className="space-y-4">
              <Field label="Company description and core capabilities" htmlFor="description">{area("description", 100)}</Field>
              <Field label="Head office location" htmlFor="head_office">{input("head_office")}</Field>
              <Field label="States / regions / countries served" htmlFor="operating_regions">{area("operating_regions", 80)}</Field>
              <Field label="Company website" htmlFor="website">{input("website", "url")}</Field>
              <Field label="Business contact email (optional)" htmlFor="contact_email">{input("contact_email", "email")}</Field>
            </div>
          </div>
        </Card>

        <Card title="2. Financial and tender capacity" icon={Banknote} hover={false}>
          <div className="grid gap-x-6 gap-y-4 md:grid-cols-2">
            <div className="space-y-4">
              <Field label="Annual turnover (INR; enter 0 if unknown)" htmlFor="annual_turnover_inr">
                {input("annual_turnover_inr", "number", { min: 0, step: "any" })}
              </Field>
              <Field label="Turnover financial year(s)" htmlFor="turnover_financial_years" help="Example: FY 2023-24, FY 2024-25.">
                {input("turnover_financial_years")}
              </Field>
              <Field label="Net worth (INR; enter 0 if unknown)" htmlFor="net_worth_inr">
                {input("net_worth_inr", "number", { min: 0, step: "any" })}
              </Field>
            </div>
            <div className="space-y-4">
              <Field label="Bank solvency / credit limits (if applicable)" htmlFor="bank_solvency">{input("bank_solvency")}</Field>
              <Field label="Bid capacity / working capital / financial resources" htmlFor="financial_capacity">{area("financial_capacity", 80)}</Field>
              <Field label="Tax and statutory registrations (GSTIN, PAN, etc.)" htmlFor="tax_registrations">{area("tax_registrations", 80)}</Field>
            </div>
          </div>
        </Card>

        <Card title="3. Shared experience, credentials and resources" icon={Briefcase} hover={false}>
          <div className="space-y-4">
            <Field
              label="Relevant completed projects / contracts"
              htmlFor="completed_projects"
              help="For each project, include client, scope, contract value, dates, completion status and evidence where available."
            >
              {area("completed_projects", 120)}
            </Field>
            <Field label="Company certifications and quality standards" htmlFor="certifications">{area("certifications", 90)}</Field>
            <Field label="Licences, registrations, empanelments and approvals" htmlFor="licenses_approvals">{area("licenses_approvals", 90)}</Field>
            <Field label="Technical staff, professional qualifications and key personnel" htmlFor="technical_staff">{area("technical_staff", 90)}</Field>
            <Field label="Equipment, facilities, tools and infrastructure available" htmlFor="equipment_facilities">{area("equipment_facilities", 90)}</Field>
            <Field label="Known limitations / exclusions (optional)" htmlFor="known_limitations">{area("known_limitations", 70)}</Field>
          </div>
        </Card>

        <Card title="4. Sector-specific information" icon={Layers3} hover={false}>
          {sectors.length === 0 ? (
            <Callout tone="info">Select at least one business sector above to display its specific fields.</Callout>
          ) : (
            <div className="space-y-3">
              {sectors.map((sector) => {
                const open = !collapsed[sector];
                return (
                  <div key={sector} className="rounded-2xl border border-hairline bg-canvas/60">
                    <button
                      type="button"
                      aria-expanded={open}
                      onClick={() => setCollapsed({ ...collapsed, [sector]: open })}
                      className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left"
                    >
                      <span className="serif-title text-[16px]">{sector} details</span>
                      <ChevronDown size={16} className={`text-muted transition-transform ${open ? "rotate-180" : ""}`} />
                    </button>
                    {open && (
                      <div className="grid gap-x-6 gap-y-4 border-t border-hairline px-4 pb-4 pt-4 md:grid-cols-2">
                        {SECTOR_FIELDS[sector].map((field) => (
                          <SectorField
                            key={field.key}
                            sector={sector}
                            field={field}
                            value={sectorValues[sector]?.[field.key]}
                            onChange={(value) =>
                              setSectorValues((all) => ({ ...all, [sector]: { ...all[sector], [field.key]: value } }))
                            }
                          />
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </Card>

        <Card title="5. Custom company-specific fields" icon={ListPlus} hover={false}>
          <p className="meta -mt-2 mb-4">
            Add any qualification not covered above. Use one entry per line in the format: Field name | Value. Leave a value blank if it is unknown.
          </p>
          <Field label="Custom fields" htmlFor="custom_fields_text">
            {area("custom_fields_text", 120, {
              placeholder: "Government empanelment | State PWD\nSpecialized equipment | Equipment model / capacity\nOther qualification | Details",
            })}
          </Field>
        </Card>

        {errors.length > 0 && (
          <div ref={errorRef} className="space-y-2">
            {errors.map((message) => (
              <Callout key={message} tone="error">
                {message}
              </Callout>
            ))}
          </div>
        )}

        {saved && (
          <Card hover={false}>
            <Callout tone="success">Company profile saved to company_profile.json.</Callout>
            <p className="meta mt-3">Unknown numeric values are stored as null, not treated as proof of eligibility.</p>
            <details className="mt-3">
              <summary className="cursor-pointer text-[13px] font-medium">Saved JSON</summary>
              <pre className="mt-2 max-h-[360px] overflow-auto rounded-2xl bg-ink p-4 font-mono text-[12px] leading-relaxed text-[#e7e7ef]">
                {JSON.stringify(saved, null, 2)}
              </pre>
            </details>
          </Card>
        )}

        <div className="sticky z-20 flex justify-end" style={{ bottom: "calc(1rem + env(safe-area-inset-bottom, 0px))" }}>
          <button type="submit" className="pill-primary h-11 px-5 shadow-lift" disabled={save.isPending}>
            {save.isPending ? <Loader2 size={15} className="animate-spin" /> : <Save size={15} />}
            Save company profile
          </button>
        </div>
      </form>

      {data.exists && (
        <div className="mt-6 space-y-1">
          <p className="meta break-all">Profile storage: {data.path}</p>
          <p className="meta">Saved profile is local to this project folder. Protect company and financial information appropriately.</p>
        </div>
      )}
    </>
  );
}
