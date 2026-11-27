import { ArrowUpRight, ChevronDown, FileText, ListChecks, Loader2, Play, Search, SquareTerminal } from "lucide-react";
import { useMemo, useState } from "react";
import {
  BIHAR_STEPS,
  useBiharLog,
  useBiharStatus,
  useBiharTenders,
  useReloadBiharWhenJobsFinish,
  useRunBiharJob,
  useRunBiharPipeline,
  type BiharJobName,
  type BiharTender,
} from "../api/client";
import { Card } from "../components/Card";
import { Chip } from "../components/Chip";
import { DataTable, type Column } from "../components/DataTable";
import { Drawer } from "../components/Drawer";
import { Callout, EmptyState, PageHeader, SkeletonBlock, Warnings } from "../components/Feedback";
import { Menu } from "../components/Menu";
import { ThinBar } from "../components/ProgressBar";
import { Truncated } from "../components/TenderCells";
import { useSearch } from "../context/SearchContext";
import { DAY_MS, formatIso, matchesQuery } from "../lib/format";

/** Banner used by both Bihar pages when bihar_config.json is missing or wrong. */
export function BiharNotConfigured({ biharRoot }: { biharRoot?: string | null }) {
  return (
    <Callout tone="warn">
      Bihar is not configured. Set <span className="font-medium">bihar_root</span> in <span className="font-medium">bihar_config.json</span> (in the TenderCrawl folder) to the folder of the Bihar crawler
      {biharRoot ? <> (currently “{biharRoot}”, which was not found)</> : null}, then reload this page.
    </Callout>
  );
}

/** Starts the whole Bihar chain; busy while any Bihar step runs. */
export function BiharPipelineButton({ label, leading: Leading }: { label: string; leading?: typeof Play }) {
  const status = useBiharStatus();
  const run = useRunBiharPipeline();
  const busy = Object.keys(status.data?.running ?? {}).length > 0 || run.isPending;
  return (
    <button type="button" className="pill-primary" disabled={busy || status.data?.configured === false} aria-busy={busy} onClick={() => run.mutate()}>
      {busy ? (
        <>
          <Loader2 size={14} className="animate-spin" />
          Running…
        </>
      ) : (
        <>
          {Leading && <Leading size={14} />}
          {label}
        </>
      )}
    </button>
  );
}

/** Starts a single Bihar step. */
export function BiharRunButton({ job, label, variant = "secondary", leading: Leading }: { job: BiharJobName; label: string; variant?: "primary" | "secondary"; leading?: typeof Play }) {
  const status = useBiharStatus();
  const run = useRunBiharJob();
  const busy = Boolean(status.data?.running?.[job]) || run.isPending;
  return (
    <button type="button" className={variant === "primary" ? "pill-primary" : "pill-secondary"} disabled={busy || status.data?.configured === false} aria-busy={busy} onClick={() => run.mutate(job)}>
      {busy ? (
        <>
          <Loader2 size={14} className="animate-spin" />
          Running…
        </>
      ) : (
        <>
          {Leading && <Leading size={14} />}
          {label}
        </>
      )}
    </button>
  );
}

/** Which Bihar step is running, with a thin progress bar over the three steps. */
function BiharProgress() {
  const status = useBiharStatus();
  const running = status.data?.running ?? {};
  const index = BIHAR_STEPS.findIndex((step) => running[step.job]);
  if (index < 0) return null;
  return (
    <div className="card flex flex-wrap items-center gap-x-5 gap-y-2 px-5 py-3.5" aria-live="polite">
      <Chip tone="progress">
        Step {index + 1} of {BIHAR_STEPS.length}
      </Chip>
      <span className="text-[13px] font-medium">{BIHAR_STEPS[index].label}…</span>
      <ThinBar value={index + 1} max={BIHAR_STEPS.length} className="min-w-[120px] flex-1" label="Bihar pipeline progress" />
    </div>
  );
}

function BiharLogs() {
  const status = useBiharStatus();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState<BiharJobName>("bihar_listing");
  const live = Boolean(status.data?.running?.[name]);
  const log = useBiharLog(name, live && open);
  return (
    <Card
      title="Bihar logs"
      icon={SquareTerminal}
      hover={false}
      actions={
        <button type="button" className="pill-secondary pill-sm" aria-expanded={open} onClick={() => setOpen((state) => !state)}>
          {open ? "Hide" : "Show"}
          <ChevronDown size={13} className={open ? "rotate-180" : ""} />
        </button>
      }
    >
      {!open ? (
        <p className="meta">Output of each Bihar step, from dashboard_logs/bihar_*.log.</p>
      ) : (
        <>
          <div className="mb-3 flex flex-wrap gap-1.5" role="group" aria-label="Bihar log">
            {BIHAR_STEPS.map((step) => (
              <button
                key={step.job}
                type="button"
                aria-pressed={name === step.job}
                onClick={() => setName(step.job)}
                className={`chip border transition ${name === step.job ? "border-purple/40 bg-purple-pale text-purple-ink" : "border-hairline bg-white text-ink/75 hover:border-black/15"}`}
              >
                {step.label}
                {status.data?.running?.[step.job] && <span className="h-1.5 w-1.5 rounded-full bg-purple" aria-label="running" />}
              </button>
            ))}
          </div>
          <p className="meta mb-2">{log.data?.file ?? `dashboard_logs/${name}.log`}</p>
          <pre className="h-[300px] overflow-auto whitespace-pre-wrap break-words rounded-2xl bg-ink px-5 py-4 font-mono text-[12px] leading-[1.65] text-[#e7e7ef]">
            {log.isLoading ? "Loading…" : log.isError ? `Could not load log: ${log.error.message}` : log.data?.text}
          </pre>
        </>
      )}
    </Card>
  );
}

function Field({ label, value }: { label: string; value: unknown }) {
  const text = typeof value === "string" ? value : value == null ? "" : String(value);
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 py-2 text-[13px]">
      <span className="meta">{label}</span>
      <span className="min-w-0 max-w-full break-words text-right">{text || "—"}</span>
    </div>
  );
}

const rupees = (value: number | string | null | undefined) => {
  const number = typeof value === "string" ? Number(value.replace(/,/g, "")) : value;
  return typeof number === "number" && Number.isFinite(number) ? `₹${number.toLocaleString("en-IN")}` : "—";
};

function BiharTenderDetail({ tender }: { tender: BiharTender }) {
  return (
    <>
      <Card
        title="Tender details"
        icon={FileText}
        hover={false}
        actions={tender.detail_url ? (
          <a href={tender.detail_url} target="_blank" rel="noopener noreferrer" className="pill-secondary pill-sm">
            Open bid <ArrowUpRight size={12} />
          </a>
        ) : undefined}
      >
        <div className="divide-y divide-hairline">
          <Field label="Tender id" value={tender.bid_id} />
          <Field label="Reference no" value={tender.reference_no} />
          <Field label="Subject" value={tender.subject} />
          <Field label="Department" value={tender.department} />
          <Field label="Organisation" value={tender.organisation} />
          <Field label="Published" value={formatIso(tender.published_at)} />
          <Field label="Bid submission deadline" value={formatIso(tender.submission_deadline)} />
          <Field label="Bid opening" value={formatIso(tender.bid_open_at)} />
          <Field label="Estimated value" value={rupees(tender.estimated_value_inr)} />
          <Field label="EMD" value={rupees(tender.emd_amount)} />
        </div>
        {tender.matched_keywords.length > 0 && (
          <div className="mt-3 flex flex-wrap gap-1.5">
            {tender.matched_keywords.map((keyword) => (
              <Chip key={keyword} tone="positive">{keyword}</Chip>
            ))}
          </div>
        )}
      </Card>
      <Card title="Documents listed by the portal" icon={ListChecks} hover={false}>
        {tender.attachments.length === 0 ? (
          <p className="meta">No documents listed.</p>
        ) : (
          <ul className="divide-y divide-hairline">
            {tender.attachments.map((name, index) => (
              <li key={`${name}-${index}`} className="py-2 text-[13px] break-words">{name}</li>
            ))}
          </ul>
        )}
        <p className="meta mt-2">The crawler records these names only; the documents are not downloaded.</p>
      </Card>
    </>
  );
}

const closing = (tender: BiharTender) => (tender.submission_deadline ? new Date(tender.submission_deadline) : null);

export default function BiharTenders() {
  useReloadBiharWhenJobsFinish();
  const status = useBiharStatus();
  const { data, isLoading, error } = useBiharTenders();
  const runJob = useRunBiharJob();
  const { query, setQuery } = useSearch();
  const [openId, setOpenId] = useState<string | null>(null);

  const configured = status.data?.configured !== false;
  const tenders = data?.tenders ?? [];
  const rows = useMemo(() => tenders.filter((tender) => matchesQuery(tender as unknown as Record<string, unknown>, query)), [tenders, query]);
  const detail = tenders.find((tender) => tender.tender_id === openId) ?? null;

  const columns: Column<BiharTender>[] = [
    {
      key: "bid_id",
      header: "Tender",
      render: (tender) => (
        <div className="flex flex-col items-start gap-0.5 py-1">
          <span className="whitespace-nowrap font-medium">{tender.bid_id}</span>
          <span className="meta">{tender.reference_no ?? ""}</span>
        </div>
      ),
      sortValue: (tender) => tender.bid_id,
    },
    { key: "subject", header: "Subject", render: (tender) => <Truncated value={tender.subject} className="max-w-[280px]" />, sortValue: (tender) => tender.subject ?? null },
    { key: "department", header: "Department", render: (tender) => <Truncated value={tender.department} className="max-w-[180px]" />, sortValue: (tender) => tender.department ?? null },
    {
      key: "keywords",
      header: "Keywords",
      render: (tender) => (
        <div className="flex flex-wrap gap-1">{tender.matched_keywords.map((keyword) => <Chip key={keyword} tone="positive">{keyword}</Chip>)}</div>
      ),
    },
    {
      key: "published_at",
      header: "Published",
      render: (tender) => <span className="whitespace-nowrap text-[13px]">{formatIso(tender.published_at) ?? "—"}</span>,
      sortValue: (tender) => (tender.published_at ? Date.parse(tender.published_at) : null),
    },
    {
      key: "submission_deadline",
      header: "Closing",
      render: (tender) => {
        const end = closing(tender);
        const urgent = end ? end.getTime() - Date.now() <= 3 * DAY_MS : false;
        return (
          <div className="flex flex-col items-start gap-1 py-1">
            <span className={`whitespace-nowrap text-[13px] ${urgent ? "font-medium text-danger-ink" : ""}`}>{formatIso(tender.submission_deadline) ?? "—"}</span>
            {end && end.getTime() < Date.now() ? <Chip tone="danger">Closed</Chip> : urgent ? <Chip tone="warn">Closing soon</Chip> : null}
          </div>
        );
      },
      sortValue: (tender) => closing(tender)?.getTime() ?? null,
    },
    { key: "estimated_value_inr", header: "Estimated value", render: (tender) => <span className="whitespace-nowrap tabular-nums">{rupees(tender.estimated_value_inr)}</span>, sortValue: (tender) => tender.estimated_value_inr },
    { key: "emd_amount", header: "EMD", render: (tender) => <span className="whitespace-nowrap tabular-nums">{rupees(tender.emd_amount)}</span>, sortValue: (tender) => Number(tender.emd_amount) || null },
  ];

  return (
    <>
      <PageHeader
        title="Bihar tenders"
        subtitle="Tenders from the Bihar eProcurement portal, collected for the keywords on the Schedule & keywords page"
        actions={
          <>
            <BiharPipelineButton label="Run Bihar crawler + matching" leading={Play} />
            <Menu
              label="Run a step"
              icon={Play}
              options={BIHAR_STEPS.map((step) => ({ value: step.job, label: step.label }))}
              value=""
              defaultValue=""
              onChange={(job) => job && runJob.mutate(job as BiharJobName)}
            />
          </>
        }
      />
      {!configured && <BiharNotConfigured biharRoot={status.data?.biharRoot} />}
      {configured && error && <Callout tone="error">{error.message}</Callout>}
      {configured && isLoading && <SkeletonBlock className="h-[420px] rounded-card" />}
      <div className="space-y-5">
        <BiharProgress />
        {configured && data && (
          <>
            <Warnings warnings={data.warnings} />
            <Card title="All Bihar tenders" icon={FileText} hover={false} actions={data.run_timestamp ? <span className="meta">Crawled {formatIso(data.run_timestamp)}</span> : undefined}>
              {tenders.length === 0 ? (
                <EmptyState icon={FileText} title="No Bihar tender records yet" action={<BiharPipelineButton label="Run Bihar crawler + matching" leading={Play} />}>
                  Run the Bihar crawler to collect tenders for your keywords. Requests are spaced out on purpose, so a run takes several minutes.
                </EmptyState>
              ) : (
                <>
                  <div className="mb-4 flex flex-wrap items-center gap-3">
                    <label className="relative w-full sm:w-80">
                      <span className="sr-only">Search Bihar tenders</span>
                      <Search size={14} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" />
                      <input
                        type="search"
                        value={query}
                        onChange={(event) => setQuery(event.target.value)}
                        placeholder="Tender id, subject, department…"
                        className="field-input h-10 rounded-full py-0 pl-9"
                      />
                    </label>
                    {data.keywords.length > 0 && <span className="meta">Keywords: {data.keywords.join(", ")}</span>}
                  </div>
                  {rows.length === 0 ? (
                    <EmptyState icon={Search} title="No tenders match these filters" />
                  ) : (
                    <DataTable columns={columns} rows={rows} rowKey={(tender) => tender.tender_id} onRowClick={(tender) => setOpenId(tender.tender_id)} activeKey={openId} pageSize={10} minWidth={1020} />
                  )}
                  <p className="meta mt-3">{rows.length} record(s) shown from the Bihar crawler output.</p>
                </>
              )}
            </Card>
          </>
        )}
        {configured && <BiharLogs />}
      </div>

      <Drawer open={detail !== null} onClose={() => setOpenId(null)} title={detail?.bid_id ?? ""} subtitle={detail?.subject}>
        {detail && <BiharTenderDetail tender={detail} />}
      </Drawer>
    </>
  );
}
