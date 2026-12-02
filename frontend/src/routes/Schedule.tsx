import { CalendarClock, Info, Loader2, Save, X } from "lucide-react";
import { useEffect, useState, type FormEvent, type KeyboardEvent } from "react";
import { ApiError, useConfig, useSaveConfig, type Config } from "../api/client";
import { Card } from "../components/Card";
import { Callout, PageHeader, SkeletonBlock, Warnings } from "../components/Feedback";

interface SettingsForm {
  enabled: boolean;
  time: string;
  run_pdf_after_crawl: boolean;
  keywords: string[];
  max_pages: string;
  max_results: string;
  max_tenders_to_check: string;
}

/** A saved limit as form text; null or missing means no limit (empty field). */
const limitText = (value: unknown) => (value === null || value === undefined || value === "" || !Number.isFinite(Number(value)) ? "" : String(Math.trunc(Number(value))));
const limitValue = (text: string) => (text.trim() === "" ? null : Number(text));

function initialSettings(config: Config): SettingsForm {
  const time = typeof config.time === "string" && /^([01]\d|2[0-3]):[0-5]\d$/.test(config.time) ? config.time : "09:30";
  return {
    enabled: Boolean(config.enabled),
    time,
    run_pdf_after_crawl: Boolean(config.run_pdf_after_crawl),
    keywords: Array.isArray(config.keywords) ? config.keywords.map(String) : ["solar", "construction", "electrical"],
    max_pages: limitText(config.max_pages),
    max_results: limitText(config.max_results),
    max_tenders_to_check: limitText(config.max_tenders_to_check),
  };
}

function KeywordInput({ value, onChange }: { value: string[]; onChange: (next: string[]) => void }) {
  const [draft, setDraft] = useState("");
  const commit = (text: string) => {
    const added = text.split(",").map((keyword) => keyword.trim()).filter(Boolean);
    if (added.length) onChange([...value, ...added.filter((keyword) => !value.includes(keyword))]);
    setDraft("");
  };
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter" || event.key === ",") {
      event.preventDefault();
      commit(draft);
    } else if (event.key === "Backspace" && !draft && value.length) {
      onChange(value.slice(0, -1));
    }
  };
  return (
    <div className="flex min-h-[44px] w-full flex-wrap items-center gap-1.5 rounded-field border border-transparent bg-field px-2.5 py-2 transition focus-within:border-purple/40 focus-within:bg-white focus-within:ring-4 focus-within:ring-purple/15">
      {value.map((keyword) => (
        <span key={keyword} className="chip border border-purple/30 bg-purple-pale text-purple-ink">
          {keyword}
          <button type="button" onClick={() => onChange(value.filter((item) => item !== keyword))} aria-label={`Remove ${keyword}`} className="opacity-70 hover:opacity-100">
            <X size={11} />
          </button>
        </span>
      ))}
      <input
        id="keywords"
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
        onKeyDown={onKeyDown}
        onBlur={() => commit(draft)}
        placeholder={value.length ? "Add keyword…" : "Type a keyword and press Enter"}
        className="min-w-[140px] flex-1 bg-transparent px-1 text-[14px] outline-none placeholder:text-muted/60"
      />
    </div>
  );
}

function Switch({ checked, onChange, label, id }: { checked: boolean; onChange: (value: boolean) => void; label: string; id: string }) {
  return (
    <label htmlFor={id} className="flex cursor-pointer items-center justify-between gap-4">
      <span className="text-[14px] font-medium">{label}</span>
      <button
        id={id}
        type="button"
        role="switch"
        aria-checked={checked}
        onClick={() => onChange(!checked)}
        className={`relative h-6 w-11 shrink-0 rounded-full transition ${checked ? "bg-purple" : "bg-black/15"}`}
      >
        <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow-pill transition-[left] ${checked ? "left-[22px]" : "left-0.5"}`} />
      </button>
    </label>
  );
}

export default function Schedule() {
  const { data, isLoading, error } = useConfig();
  const save = useSaveConfig();
  const [form, setForm] = useState<SettingsForm | null>(null);
  const [saved, setSaved] = useState<Config | null>(null);
  const [errors, setErrors] = useState<string[]>([]);

  useEffect(() => {
    if (data && !form) setForm(initialSettings(data.config));
  }, [data, form]);

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!form) return;
    save.mutate(
      { ...form, max_pages: limitValue(form.max_pages), max_results: limitValue(form.max_results), max_tenders_to_check: limitValue(form.max_tenders_to_check) },
      {
        onSuccess: (result) => {
          setErrors([]);
          setSaved(result.saved);
        },
        onError: (failure) => {
          setSaved(null);
          setErrors(failure instanceof ApiError && failure.errors.length ? failure.errors : [failure.message]);
        },
      },
    );
  };

  return (
    <>
      <PageHeader title="Schedule & keyword settings" subtitle="When the crawler runs and what it searches GeM for" />
      {error && <Callout tone="error">{error.message}</Callout>}
      {data && <Warnings warnings={data.warnings} />}
      <div className="grid gap-5 xl:grid-cols-12">
        <div className="xl:col-span-8">
          {isLoading || !form ? (
            <SkeletonBlock className="h-[420px] rounded-card" />
          ) : (
            <Card title="Settings" icon={CalendarClock} hover={false}>
              <form onSubmit={onSubmit} className="space-y-5" noValidate>
                <div className="rounded-2xl bg-canvas/70 px-4 py-3.5">
                  <Switch id="enabled" label="Enable daily automatic crawl" checked={form.enabled} onChange={(enabled) => setForm({ ...form, enabled })} />
                </div>
                <div className="grid gap-5 md:grid-cols-2">
                  <div>
                    <label htmlFor="run_time" className="field-label">
                      Daily run time (Mac local time)
                    </label>
                    <input id="run_time" type="time" value={form.time} onChange={(event) => setForm({ ...form, time: event.target.value })} className="field-input" />
                  </div>
                  <div>
                    <label htmlFor="max_pages" className="field-label">
                      Maximum listing pages per crawl
                    </label>
                    <input
                      id="max_pages"
                      type="number"
                      min={1}
                      step={1}
                      placeholder="No limit"
                      value={form.max_pages}
                      onChange={(event) => setForm({ ...form, max_pages: event.target.value })}
                      className="field-input"
                    />
                    <p className="meta mt-1">Leave empty for no limit (every page is crawled).</p>
                  </div>
                  <div>
                    <label htmlFor="max_results" className="field-label">
                      Maximum tenders per crawl
                    </label>
                    <input
                      id="max_results"
                      type="number"
                      min={1}
                      step={1}
                      placeholder="No limit"
                      value={form.max_results}
                      onChange={(event) => setForm({ ...form, max_results: event.target.value })}
                      className="field-input"
                    />
                    <p className="meta mt-1">Leave empty for no limit (every matching tender is collected).</p>
                  </div>
                  <div>
                    <label htmlFor="max_tenders_to_check" className="field-label">
                      Maximum tenders to check for PDFs
                    </label>
                    <input
                      id="max_tenders_to_check"
                      type="number"
                      min={1}
                      step={1}
                      placeholder="No limit"
                      value={form.max_tenders_to_check}
                      onChange={(event) => setForm({ ...form, max_tenders_to_check: event.target.value })}
                      className="field-input"
                    />
                    <p className="meta mt-1">Leave empty to check every saved tender.</p>
                  </div>
                </div>
                <label className="flex cursor-pointer items-center gap-3">
                  <input
                    type="checkbox"
                    checked={form.run_pdf_after_crawl}
                    onChange={(event) => setForm({ ...form, run_pdf_after_crawl: event.target.checked })}
                    className="h-[18px] w-[18px] rounded-[6px] accent-[#BD47F2]"
                  />
                  <span className="text-[14px] font-medium">Run PDF scraper after each scheduled crawl</span>
                </label>
                <div>
                  <label htmlFor="keywords" className="field-label">
                    Keywords
                  </label>
                  <KeywordInput value={form.keywords} onChange={(keywords) => setForm({ ...form, keywords })} />
                  <p className="meta mt-1">Press Enter or comma to add a keyword. Saved as the keywords list in scheduler_config.json.</p>
                </div>

                {errors.map((message) => (
                  <Callout key={message} tone="error">
                    {message}
                  </Callout>
                ))}

                <div className="flex justify-end">
                  <button type="submit" className="pill-primary h-11 px-5" disabled={save.isPending}>
                    {save.isPending ? <Loader2 size={15} className="animate-spin" /> : <Save size={15} />}
                    Save settings
                  </button>
                </div>
              </form>
            </Card>
          )}
          {saved ? (
            <Card hover={false} className="mt-5">
              <div className="space-y-2">
                <Callout tone="success">Saved to scheduler_config.json. The scheduler reads the time setting automatically.</Callout>
                <Callout tone="success">Both scrapers now read the shared keywords from scheduler_config.json. The next run will use these settings.</Callout>
              </div>
              <pre className="mt-3 overflow-auto rounded-2xl bg-ink p-4 font-mono text-[12px] leading-relaxed text-[#e7e7ef]">{JSON.stringify(saved, null, 2)}</pre>
            </Card>
          ) : (
            data && <p className="meta mt-3 break-all">Config file: {data.path}</p>
          )}
        </div>
        <div className="xl:col-span-4">
          <Card title="How scheduling works" icon={Info} hover={false}>
            <p className="text-[13px] leading-relaxed text-ink/80">
              Save settings here. Automatic execution requires scheduler.py to be running in the background.
            </p>
          </Card>
        </div>
      </div>
    </>
  );
}
