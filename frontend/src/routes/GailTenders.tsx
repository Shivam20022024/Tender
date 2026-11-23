import { ArrowUpRight, ChevronDown, FileText, ListChecks, Loader2, Play, Search, SquareTerminal } from "lucide-react";
import { useMemo, useState } from "react";
import {
  GAIL_STEPS,
  gailDocumentUrl,
  useGailEligibility,
  useGailLog,
  useGailStatus,
  useGailTenders,
  useReloadGailWhenJobsFinish,
  useRunGailJob,
  useRunGailPipeline,
  type GailCorrigendum,
  type GailDocument,
  type GailExtras,
  type GailJobName,
  type GailTender,
} from "../api/client";
import { Card } from "../components/Card";
import { Chip } from "../components/Chip";
import { DataTable, type Column } from "../components/DataTable";
import { Drawer } from "../components/Drawer";
import { StoredAssessmentReportButton } from "../components/DownloadReportButton";
import { Callout, EmptyState, PageHeader, SkeletonBlock, Warnings } from "../components/Feedback";
import { Menu } from "../components/Menu";
import { ThinBar } from "../components/ProgressBar";
import { Truncated } from "../components/TenderCells";
import { useSearch } from "../context/SearchContext";
import { DAY_MS, formatDateTime, formatIso, matchesQuery } from "../lib/format";

/** "Monday, November 9, 2026 2:00:00 PM IST" -> Date (local clock; GAIL times are shown as written). */
export function parseGailDate(value: unknown): Date | null {
  if (typeof value !== "string") return null;
  const cleaned = value.replace(/^[A-Za-z]+,\s*/, "").replace(/\s+IST\s*$/, "").trim();
  const date = new Date(cleaned);
  return Number.isNaN(date.getTime()) ? null : date;
}

export const gailDateText = (value: unknown) => {
  const date = parseGailDate(value);
  return date ? formatDateTime(date) : typeof value === "string" && value ? value : "—";
};

/** Banner used by both GAIL pages when gail_config.json is missing or wrong. */
export function GailNotConfigured({ gailRoot }: { gailRoot?: string | null }) {
  return (
    <Callout tone="warn">
      GAIL is not configured. Set <span className="font-medium">gail_root</span> in <span className="font-medium">gail_config.json</span> (in the TenderCrawl folder) to the folder of the GAIL crawler
      {gailRoot ? <> (currently “{gailRoot}”, which was not found)</> : null}, then reload this page.
    </Callout>
  );
}

/** Starts the whole GAIL chain; busy while any GAIL step runs, and shows which one. */
export function GailPipelineButton({ label, leading: Leading }: { label: string; leading?: typeof Play }) {
  const status = useGailStatus();
  const run = useRunGailPipeline();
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

/** Starts a single GAIL step. */
export function GailRunButton({ job, label, variant = "secondary", leading: Leading }: { job: GailJobName; label: string; variant?: "primary" | "secondary"; leading?: typeof Play }) {
  const status = useGailStatus();
  const run = useRunGailJob();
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

/** Which GAIL step is running, with a thin progress bar over the six steps. */
function GailProgress() {
  const status = useGailStatus();
  const running = status.data?.running ?? {};
  const index = GAIL_STEPS.findIndex((step) => running[step.job]);
  if (index < 0) return null;
  return (
    <div className="card flex flex-wrap items-center gap-x-5 gap-y-2 px-5 py-3.5" aria-live="polite">
      <Chip tone="progress">
        Step {index + 1} of {GAIL_STEPS.length}
      </Chip>
      <span className="text-[13px] font-medium">{GAIL_STEPS[index].label}…</span>
      <ThinBar value={index + 1} max={GAIL_STEPS.length} className="min-w-[120px] flex-1" label="GAIL pipeline progress" />
    </div>
  );
}

function GailLogs() {
  const status = useGailStatus();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState<GailJobName>("gail_listing");
  const live = Boolean(status.data?.running?.[name]);
  const log = useGailLog(name, live && open);
  return (
    <Card
      title="GAIL logs"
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
        <p className="meta">Output of each GAIL step, from dashboard_logs/gail_*.log.</p>
      ) : (
        <>
          <div className="mb-3 flex flex-wrap gap-1.5" role="group" aria-label="GAIL log">
            {GAIL_STEPS.map((step) => (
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

/** One document with an "Open PDF" link, or a chip when GAIL's PDF is not on disk. */
export function GailDocumentRow({ tenderId, doc }: { tenderId: string; doc: GailDocument }) {
  return (
    <li className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1.5 py-2 text-[13px]">
      <div className="min-w-0">
        <p className="break-words font-medium">{doc.label || doc.filename || "Document"}</p>
        <p className="meta">{doc.category === "corrigenda" ? "Corrigendum" : "Tender document"}</p>
      </div>
      {doc.available && doc.filename ? (
        <a href={gailDocumentUrl(tenderId, doc.category, doc.filename)} target="_blank" rel="noopener noreferrer" className="pill-secondary pill-sm">
          Open PDF <ArrowUpRight size={12} />
        </a>
      ) : (
        <Chip tone="neutral" title="The PDF is not saved in the GAIL output folder.">
          PDF not on disk
        </Chip>
      )}
    </li>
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

function GailTenderDetail({ tender, corrigenda }: { tender: GailTender; corrigenda: GailCorrigendum[] }) {
  const tenderDocs = tender.documents.filter((doc) => doc.category === "tender");
  const corrigendumDocs = tender.documents.filter((doc) => doc.category === "corrigenda");
  return (
    <>
      <Card title="Tender details" icon={FileText} hover={false}>
        <div className="divide-y divide-hairline">
          <Field label="Reference no" value={tender.reference_no ?? `GAIL-${tender.tender_id}`} />
          <Field label="GAIL tender id" value={tender.tender_id} />
          <Field label="Subject" value={tender.subject} />
          <Field label="Tender type" value={tender.tender_type} />
          <Field label="Category" value={tender.tender_category} />
          <Field label="Product category" value={tender.product_category} />
          <Field label="Receiving location" value={tender.location} />
          <Field label="Published" value={gailDateText(tender.publication_date)} />
          <Field label="Closing" value={gailDateText(tender.closing_date)} />
          <Field label="Opening" value={gailDateText(tender.opening_date)} />
          <Field label="Pre-bid meeting" value={gailDateText(tender.pre_bid_date)} />
        </div>
        {tender.also_on_gem && (
          <div className="mt-3">
            <Chip tone="progress">Also on GeM</Chip>
          </div>
        )}
      </Card>

      <Card title="Documents" icon={ListChecks} hover={false}>
        {tenderDocs.length === 0 ? <p className="meta">No tender documents listed.</p> : <ul className="divide-y divide-hairline">{tenderDocs.map((doc, i) => <GailDocumentRow key={`${doc.filename}-${i}`} tenderId={tender.tender_id} doc={doc} />)}</ul>}
      </Card>

      <Card title={`Corrigenda (${tender.corrigendum_count})`} icon={ListChecks} hover={false}>
        {tender.corrigendum_count === 0 ? (
          <p className="meta">No corrigenda for this tender.</p>
        ) : corrigenda.length > 0 ? (
          <ul className="divide-y divide-hairline">
            {corrigenda.map((entry, i) => (
              <li key={`${entry.seq}-${i}`} className="py-3 text-[13px]">
                <p className="font-medium">
                  Corrigendum {entry.seq ?? i + 1} · {entry.date_iso ? formatIso(entry.date_iso) : entry.date_raw ?? "date unknown"}
                </p>
                {entry.subject && <p className="meta mt-0.5 break-words">{entry.subject}</p>}
                <ul className="mt-1 divide-y divide-hairline">
                  {(entry.documents ?? []).map((doc, j) => (
                    <GailDocumentRow key={`${doc.filename}-${j}`} tenderId={tender.tender_id} doc={doc} />
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        ) : (
          <>
            <p className="meta mb-2">Run GAIL matching to see each corrigendum's subject and date.</p>
            <ul className="divide-y divide-hairline">{corrigendumDocs.map((doc, i) => <GailDocumentRow key={`${doc.filename}-${i}`} tenderId={tender.tender_id} doc={doc} />)}</ul>
          </>
        )}
      </Card>
    </>
  );
}

const closing = (tender: GailTender) => parseGailDate(tender.closing_date);

export default function GailTenders() {
  useReloadGailWhenJobsFinish();
  const status = useGailStatus();
  const { data, isLoading, error } = useGailTenders();
  const eligibility = useGailEligibility();
  const runJob = useRunGailJob();
  const { query, setQuery } = useSearch();
  const [onlyCorrigenda, setOnlyCorrigenda] = useState(false);
  const [openId, setOpenId] = useState<string | null>(null);

  const configured = status.data?.configured !== false;
  const tenders = data?.tenders ?? [];
  const rows = useMemo(
    () => tenders.filter((tender) => matchesQuery(tender as unknown as Record<string, unknown>, query) && (!onlyCorrigenda || tender.corrigendum_count > 0)),
    [tenders, query, onlyCorrigenda],
  );
  const detail = tenders.find((tender) => tender.tender_id === openId) ?? null;
  const detailCorrigenda = useMemo(() => {
    const match = (eligibility.data?.results ?? []).find((row) => (row as GailExtras).gail_tender_id === openId);
    return ((match as GailExtras | undefined)?.gail_corrigenda ?? []) as GailCorrigendum[];
  }, [eligibility.data, openId]);

  const columns: Column<GailTender>[] = [
    {
      key: "reference_no",
      header: "Reference no",
      render: (tender) => (
        <div className="flex flex-col items-start gap-1 py-1">
          <span className="whitespace-nowrap font-medium">{tender.reference_no ?? `GAIL-${tender.tender_id}`}</span>
          {tender.also_on_gem && <Chip tone="progress">Also on GeM</Chip>}
        </div>
      ),
      sortValue: (tender) => tender.reference_no ?? tender.tender_id,
    },
    { key: "subject", header: "Subject", render: (tender) => <Truncated value={tender.subject} className="max-w-[260px]" />, sortValue: (tender) => tender.subject ?? null },
    {
      key: "type",
      header: "Type / Category",
      render: (tender) => (
        <div className="text-[13px]">
          <p>{tender.tender_type || "—"}</p>
          <p className="meta">{tender.tender_category || ""}</p>
        </div>
      ),
      sortValue: (tender) => tender.tender_type ?? null,
    },
    { key: "location", header: "Location", render: (tender) => tender.location || "—", sortValue: (tender) => tender.location ?? null },
    {
      key: "publication_date",
      header: "Published",
      render: (tender) => <span className="whitespace-nowrap text-[13px]">{gailDateText(tender.publication_date)}</span>,
      sortValue: (tender) => parseGailDate(tender.publication_date)?.getTime() ?? null,
    },
    {
      key: "closing_date",
      header: "Closing",
      render: (tender) => {
        const end = closing(tender);
        const urgent = end ? end.getTime() - Date.now() <= 3 * DAY_MS : false;
        return (
          <div className="flex flex-col items-start gap-1 py-1">
            <span className={`whitespace-nowrap text-[13px] ${urgent ? "font-medium text-danger-ink" : ""}`}>{gailDateText(tender.closing_date)}</span>
            {end && end.getTime() < Date.now() ? <Chip tone="danger">Closed</Chip> : urgent ? <Chip tone="warn">Closing soon</Chip> : null}
          </div>
        );
      },
      sortValue: (tender) => closing(tender)?.getTime() ?? null,
    },
    {
      key: "corrigendum_count",
      header: "Corrigenda",
      render: (tender) => <Chip tone={tender.corrigendum_count > 0 ? "warn" : "neutral"}>{tender.corrigendum_count}</Chip>,
      sortValue: (tender) => tender.corrigendum_count,
    },
    { key: "documents", header: "Documents", render: (tender) => <span className="tabular-nums">{tender.documents.length}</span>, sortValue: (tender) => tender.documents.length },
    { key: "report", header: "REPORT", render: (tender) => <StoredAssessmentReportButton portal="gail" tenderId={tender.tender_id} assessments={eligibility.data?.exists ? eligibility.data.results : []} report={eligibility.data?.report ?? {}} /> },
  ];

  return (
    <>
      <PageHeader
        title="GAIL tenders"
        subtitle="Active tenders from gailtenders.in, collected by the separate GAIL crawler"
        actions={
          <>
            <GailPipelineButton label="Run GAIL crawler, documents + matching" leading={Play} />
            <Menu
              label="Run a step"
              icon={Play}
              options={GAIL_STEPS.map((step) => ({ value: step.job, label: step.label }))}
              value=""
              defaultValue=""
              onChange={(job) => job && runJob.mutate(job as GailJobName)}
            />
          </>
        }
      />
      {!configured && <GailNotConfigured gailRoot={status.data?.gailRoot} />}
      {configured && error && <Callout tone="error">{error.message}</Callout>}
      {configured && isLoading && <SkeletonBlock className="h-[420px] rounded-card" />}
      <div className="space-y-5">
        <GailProgress />
        {configured && data && (
          <>
            <Warnings warnings={data.warnings} />
            <Card title="All GAIL tenders" icon={FileText} hover={false} actions={data.run_timestamp ? <span className="meta">Crawled {formatIso(data.run_timestamp)}</span> : undefined}>
              {tenders.length === 0 ? (
                <EmptyState icon={FileText} title="No GAIL tender records yet" action={<GailPipelineButton label="Run GAIL crawler, documents + matching" leading={Play} />}>
                  Run the GAIL crawler to collect the active tenders.
                </EmptyState>
              ) : (
                <>
                  <div className="mb-4 flex flex-wrap items-center gap-3">
                    <label className="relative w-full sm:w-80">
                      <span className="sr-only">Search GAIL tenders</span>
                      <Search size={14} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" />
                      <input
                        type="search"
                        value={query}
                        onChange={(event) => setQuery(event.target.value)}
                        placeholder="Reference, subject, location…"
                        className="field-input h-10 rounded-full py-0 pl-9"
                      />
                    </label>
                    <button
                      type="button"
                      aria-pressed={onlyCorrigenda}
                      onClick={() => setOnlyCorrigenda((state) => !state)}
                      className={`chip border transition ${onlyCorrigenda ? "border-purple/40 bg-purple-pale text-purple-ink" : "border-hairline bg-white text-ink/75 hover:border-black/15"}`}
                    >
                      Has corrigendum
                    </button>
                  </div>
                  {rows.length === 0 ? (
                    <EmptyState icon={Search} title="No tenders match these filters" />
                  ) : (
                    <DataTable columns={columns} rows={rows} rowKey={(tender) => tender.tender_id} onRowClick={(tender) => setOpenId(tender.tender_id)} activeKey={openId} pageSize={10} minWidth={980} />
                  )}
                  <p className="meta mt-3">{rows.length} record(s) shown from the GAIL crawler output.</p>
                </>
              )}
            </Card>
          </>
        )}
        {configured && <GailLogs />}
      </div>

      <Drawer open={detail !== null} onClose={() => setOpenId(null)} title={detail?.reference_no ?? (detail ? `GAIL-${detail.tender_id}` : "")} subtitle={detail?.subject}>
        {detail && <GailTenderDetail tender={detail} corrigenda={detailCorrigenda} />}
      </Drawer>
    </>
  );
}
