import {
  ArrowUpDown,
  BarChart3,
  CalendarClock,
  Clock3,
  Copy,
  FileText,
  Landmark,
  Layers,
  ListFilter,
  Play,
  Sparkles,
  Target,
  type LucideIcon,
} from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { Bar, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis, type TooltipProps } from "recharts";
import { useOverview, type OverviewData, type Tender } from "../api/client";
import { Card } from "../components/Card";
import { Chip, StateChip, matchTone } from "../components/Chip";
import { DataTable, type Column, type SortState } from "../components/DataTable";
import { DownloadReportButton, StoredAssessmentReportButton } from "../components/DownloadReportButton";
import { Callout, EmptyState, PageHeader, SkeletonBlock, Warnings } from "../components/Feedback";
import { Kpi } from "../components/Kpi";
import { Menu } from "../components/Menu";
import { StripedBar, ThinBar } from "../components/ProgressBar";
import { RunButton } from "../components/RunButton";
import { RunPipelineButton } from "../components/RunPipelineButton";
import { BidCell, DateCell, TenderActions, Truncated } from "../components/TenderCells";
import { useToast } from "../components/Toast";
import { useSearch } from "../context/SearchContext";
import { scoreOf, stageOf } from "../lib/decision";
import { DAY_MS, formatDateTime, formatDay, formatIso, matchesQuery, parseGemDate, tenderState, toNumber, type TenderState } from "../lib/format";

export default function Overview() {
  const { data, isLoading, error } = useOverview();

  return (
    <>
      <PageHeader
        title="Tender Overview"
        subtitle="Government bids, matches and documents — all in one place"
        actions={
          <>
            <RunPipelineButton label="Run crawler, PDFs + matching" leading={Play} />
          </>
        }
      />
      {error && <Callout tone="error">{error.message}</Callout>}
      {isLoading && <OverviewSkeleton />}
      {data && (
        <div className="space-y-5">
          <Warnings warnings={data.warnings} />
          <div className="grid gap-5 xl:grid-cols-12">
            <HeroCard className="xl:col-span-5" />
            <ActivityCard data={data} className="xl:col-span-7" />
          </div>
          <KpiRow data={data} />
          <LatestTenders data={data} />
          <div className="grid gap-5 lg:grid-cols-2">
            <PipelineCard data={data} />
            <AssistantCard data={data} />
          </div>
        </div>
      )}
    </>
  );
}

function OverviewSkeleton() {
  return (
    <div className="space-y-5">
      <div className="grid gap-5 xl:grid-cols-12">
        <SkeletonBlock className="h-[300px] rounded-card xl:col-span-5" />
        <SkeletonBlock className="h-[300px] rounded-card xl:col-span-7" />
      </div>
      <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
        {[0, 1, 2, 3].map((key) => (
          <SkeletonBlock key={key} className="h-[112px] rounded-card" />
        ))}
      </div>
      <SkeletonBlock className="h-[360px] rounded-card" />
    </div>
  );
}

// ------------------------------------------------------------------ hero

function HeroCard({ className = "" }: { className?: string }) {
  return (
    <section className={`hero-card card flex min-h-[300px] flex-col justify-between rounded-card border-white/40 p-6 ${className}`}>
      <div className="flex items-center gap-2">
        <span className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-ink text-white">
          <Landmark size={12} />
        </span>
        <span className="-ml-1 inline-flex h-6 w-6 items-center justify-center rounded-full border-2 border-[#fde98a] bg-ink text-white">
          <BarChart3 size={11} />
        </span>
        <span className="text-[12px] font-medium text-ink/80">GeM · Live data</span>
      </div>
      <div>
        <h2 className="font-serif text-[44px] font-normal leading-[1.02] tracking-[-0.02em] sm:text-[52px]">
          Explore your
          <br />
          <em className="font-normal">tenders</em>
        </h2>
        <p className="mt-3 text-[13px] text-ink/70">Dive into bids, documents and eligibility insights</p>
      </div>
    </section>
  );
}

// ------------------------------------------------------------------ activity chart

interface ActivityPoint {
  label: string;
  count: number;
  delta: number | null;
}

function ActivityTooltip({ active, payload }: TooltipProps<number, string>) {
  if (!active || !payload?.length) return null;
  const point = payload[0].payload as ActivityPoint;
  return (
    <div className="flex items-center gap-2 rounded-full border border-hairline bg-white px-3 py-1.5 text-[12px] shadow-pill">
      <span className="font-serif text-[14px] font-semibold">
        {point.count} bid{point.count === 1 ? "" : "s"}
      </span>
      {point.delta !== null && (
        <span className="chip bg-lime-pale px-2 py-0 text-lime-ink">
          {point.delta >= 0 ? "+" : ""}
          {point.delta}
        </span>
      )}
      <span className="text-muted">{point.label}</span>
    </div>
  );
}

function ActivityCard({ data, className = "" }: { data: OverviewData; className?: string }) {
  const { tenders, tenderMeta } = data;
  const points = useMemo<ActivityPoint[]>(() => {
    const counts = new Map<number, number>();
    for (const tender of tenders) {
      const start = parseGemDate(tender.start_date);
      if (!start) continue;
      const day = new Date(start.getFullYear(), start.getMonth(), start.getDate()).getTime();
      counts.set(day, (counts.get(day) ?? 0) + 1);
    }
    let previous: number | null = null;
    return [...counts.entries()]
      .sort(([a], [b]) => a - b)
      .map(([day, count]) => {
        const point = { label: formatDay(new Date(day)), count, delta: previous === null ? null : count - previous };
        previous = count;
        return point;
      });
  }, [tenders]);

  const closingThisWeek = useMemo(() => {
    const now = Date.now();
    return tenders.filter((tender) => {
      const end = parseGemDate(tender.end_date);
      return end && end.getTime() >= now && end.getTime() - now <= 7 * DAY_MS;
    }).length;
  }, [tenders]);

  const keywords = tenderMeta.keywords?.filter(Boolean) ?? [];

  return (
    <Card title="Tender Activity" icon={BarChart3} className={className} actions={<span className="meta">Bids by start date</span>}>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <span className="serif-title text-[34px] leading-none">{tenders.length}</span>
        <Chip tone="positive">{closingThisWeek} closing in 7 days</Chip>
        {keywords.length > 0 && <span className="meta">for {keywords.join(", ")}</span>}
      </div>
      {points.length < 2 ? (
        <EmptyState icon={BarChart3} title="Not enough dates to chart yet">
          Activity appears once tenders span at least two start dates.
        </EmptyState>
      ) : (
        <div className="h-[210px] w-full">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={points} margin={{ top: 8, right: 8, bottom: 0, left: -18 }}>
              <defs>
                <linearGradient id="activity-bar" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#BD47F2" stopOpacity={0.55} />
                  <stop offset="100%" stopColor="#BD47F2" stopOpacity={0.08} />
                </linearGradient>
              </defs>
              <CartesianGrid vertical={false} stroke="rgba(12,12,18,0.06)" strokeDasharray="3 4" />
              <XAxis dataKey="label" tickLine={false} axisLine={false} tick={{ fill: "#6B6B76", fontSize: 11 }} dy={6} />
              <YAxis allowDecimals={false} tickLine={false} axisLine={false} tick={{ fill: "#6B6B76", fontSize: 11 }} />
              <Tooltip content={ActivityTooltip} cursor={{ stroke: "rgba(189,71,242,0.25)", strokeWidth: 1 }} />
              <Bar dataKey="count" fill="url(#activity-bar)" barSize={10} radius={[4, 4, 0, 0]} isAnimationActive={false} />
              <Line
                type="monotone"
                dataKey="count"
                stroke="#BD47F2"
                strokeWidth={2}
                dot={{ r: 3, fill: "#fff", stroke: "#BD47F2", strokeWidth: 2 }}
                activeDot={{ r: 5, fill: "#BD47F2", stroke: "#fff", strokeWidth: 2 }}
              />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      )}
    </Card>
  );
}

// ------------------------------------------------------------------ KPIs

function KpiRow({ data }: { data: OverviewData }) {
  const { config } = data;
  const lastUpdate = data.lastUpdate ? formatDateTime(new Date(data.lastUpdate)) : "No results yet";
  return (
    <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
      <Kpi label="Bids in results" value={data.tenders.length} icon={Layers} extra="from tender_results.json" />
      <Kpi label="PDF downloads" value={data.pdfCount} icon={FileText} extra={`${data.pdfs.length} tender${data.pdfs.length === 1 ? "" : "s"} checked`} />
      <Kpi
        label="Scheduler"
        icon={CalendarClock}
        value={<Chip tone={config.enabled ? "positive" : "neutral"} className="px-3 py-1 font-sans text-[14px]">{config.enabled ? "Enabled" : "Disabled"}</Chip>}
        extra={`Daily run at ${config.time || "09:30"}`}
      />
      <Kpi label="Last results update" icon={Clock3} value={<span className="text-[20px]">{lastUpdate}</span>} extra="tender_results.json modified" />
    </div>
  );
}

// ------------------------------------------------------------------ latest tenders

type SortChoice = "none" | "close-asc" | "close-desc" | "qty-desc" | "qty-asc";
type StatusFilter = "all" | TenderState;

const SORTS: Record<SortChoice, SortState> = {
  none: null,
  "close-asc": { key: "closes", dir: "asc" },
  "close-desc": { key: "closes", dir: "desc" },
  "qty-desc": { key: "qty", dir: "desc" },
  "qty-asc": { key: "qty", dir: "asc" },
};

const quantity = (tender: Tender) => {
  const value = Number(String(tender.quantity ?? "").replace(/,/g, ""));
  return Number.isFinite(value) && String(tender.quantity ?? "").trim() !== "" ? value : null;
};

function LatestTenders({ data, className = "" }: { data: OverviewData; className?: string }) {
  const { query } = useSearch();
  const toast = useToast();
  const [sortChoice, setSortChoice] = useState<SortChoice>("none");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [selected, setSelected] = useState<Set<string>>(new Set());

  const rows = useMemo(
    () =>
      data.tenders.filter(
        (tender) => matchesQuery(tender, query) && (statusFilter === "all" || tenderState(tender.end_date) === statusFilter),
      ),
    [data.tenders, query, statusFilter],
  );
  const sort = SORTS[sortChoice];

  const columns: Column<Tender>[] = [
    {
      key: "bid",
      header: "Bid",
      render: (tender) => <BidCell tender={tender} sub={tender.department || tender.matched_keywords?.[0]} />,
    },
    { key: "description", header: "Description", render: (tender) => <Truncated value={tender.item_description} className="max-w-[300px]" /> },
    { key: "qty", header: "Qty", render: (tender) => tender.quantity || "—", sortValue: quantity },
    {
      key: "closes",
      header: "Closes",
      render: (tender) => <DateCell value={tender.end_date} />,
      sortValue: (tender) => parseGemDate(tender.end_date)?.getTime() ?? null,
    },
    { key: "status", header: "Status", render: (tender) => <StateChip state={tenderState(tender.end_date)} /> },
    { key: "actions", header: "Actions", render: (tender) => <TenderActions tender={tender} pdfFile={data.pdfFiles[tender.bid_id ?? ""]} /> },
    { key: "report", header: "REPORT", render: (tender) => <StoredAssessmentReportButton portal="gem" tenderId={tender.bid_id} assessments={data.eligibility.exists ? data.eligibility.results : []} report={{ company_name: data.eligibility.company_name ?? undefined, generated_at: data.eligibility.generated_at ?? undefined }} /> },
  ];

  const copySelected = async () => {
    const ids = rows.map((tender) => tender.bid_id ?? "").filter((id) => selected.has(id));
    try {
      await navigator.clipboard.writeText(ids.join("\n"));
      toast.push({ tone: "success", title: `Copied ${ids.length} bid ID${ids.length === 1 ? "" : "s"}.` });
    } catch {
      toast.push({ tone: "error", title: "Clipboard is not available in this browser." });
    }
  };

  return (
    <Card
      title="Latest matching tenders"
      icon={Layers}
      className={className}
      actions={
        <>
          <Menu
            label="Sort"
            icon={ArrowUpDown}
            value={sortChoice}
            defaultValue="none"
            onChange={setSortChoice}
            options={[
              { value: "none", label: "Crawl order" },
              { value: "close-asc", label: "Closing soonest" },
              { value: "close-desc", label: "Closing latest" },
              { value: "qty-desc", label: "Quantity: high to low" },
              { value: "qty-asc", label: "Quantity: low to high" },
            ]}
          />
          <Menu
            label="Filter"
            icon={ListFilter}
            value={statusFilter}
            defaultValue="all"
            onChange={setStatusFilter}
            options={[
              { value: "all", label: "All statuses" },
              { value: "open", label: "Open" },
              { value: "closing", label: "Closing soon" },
              { value: "closed", label: "Closed" },
            ]}
          />
        </>
      }
    >
      {data.tenders.length === 0 ? (
        <EmptyState icon={Layers} title="No tender data found">
          No tender data found. Run the crawler or check that tender_results.json exists.
        </EmptyState>
      ) : rows.length === 0 ? (
        <EmptyState icon={ListFilter} title="No tenders match">
          {query ? `Nothing matches “${query}”.` : "No tenders have this status."}
        </EmptyState>
      ) : (
        <>
          {selected.size > 0 && (
            <div className="mb-3 flex flex-wrap items-center gap-2 rounded-xl bg-purple-pale/70 px-3 py-2 text-[13px]">
              <span className="font-medium text-purple-ink">{selected.size} selected</span>
              <button type="button" className="pill-secondary pill-sm" onClick={copySelected}>
                <Copy size={12} /> Copy bid IDs
              </button>
              <button type="button" className="pill-secondary pill-sm" onClick={() => setSelected(new Set())}>
                Clear
              </button>
            </div>
          )}
          <DataTable
            columns={columns}
            rows={rows}
            rowKey={(tender) => tender.bid_id ?? ""}
            sort={sort}
            onSortChange={(next) =>
              setSortChoice(
                !next ? "none" : next.key === "closes" ? (next.dir === "asc" ? "close-asc" : "close-desc") : next.dir === "asc" ? "qty-asc" : "qty-desc",
              )
            }
            pageSize={8}
            selection={{ selected, onChange: setSelected }}
            minWidth={760}
          />
        </>
      )}
    </Card>
  );
}

// ------------------------------------------------------------------ pipeline progress

function SubMetric({ value, label, detail, bar, max }: { value: string; label: string; detail: string; bar: number; max: number }) {
  return (
    <div className="min-w-0">
      <p className="flex items-baseline gap-1.5">
        <span className="serif-title text-[22px] text-purple">{value}</span>
        <span className="meta truncate">{label}</span>
      </p>
      <ThinBar value={bar} max={max} className="mt-2" label={label} />
      <p className="meta mt-1.5 truncate">{detail}</p>
    </div>
  );
}

function PipelineCard({ data }: { data: OverviewData }) {
  const total = data.tenders.length;
  const { eligibility } = data;
  const results = eligibility.exists ? eligibility.results.filter((row) => row.bid_id) : [];
  const evaluated = toNumber(eligibility.tenders_evaluated) ?? results.length;
  // Tenders skipped by prequalification carry a placeholder 0.0; they are left out of the average.
  const scores = results.map((row) => scoreOf(row)).filter((score): score is number => score !== null);
  const average = scores.length ? scores.reduce((sum, score) => sum + score, 0) / scores.length : null;
  const staged = results.some((row) => stageOf(row));
  const potential = results.filter((row) => stageOf(row) === "POTENTIAL").length;
  const pdfPct = total ? Math.round((data.pdfCount / total) * 100) : 0;
  const evalPct = total ? Math.round((Math.min(evaluated, total) / total) * 100) : 0;

  return (
    <Card title="Pipeline Progress" icon={Target}>
      {total === 0 ? (
        <EmptyState icon={Target} title="Nothing to measure yet">
          Run the tender crawler to start the pipeline.
        </EmptyState>
      ) : (
        <>
          <div className="mb-3 flex flex-wrap items-baseline gap-2">
            <span className="serif-title text-[36px] leading-none text-purple">{pdfPct}%</span>
            <span className="meta">
              of tenders have a downloaded PDF ({data.pdfCount} of {total})
            </span>
          </div>
          <StripedBar value={data.pdfCount} max={total} label="Tenders with a downloaded PDF" />
          <div className="mt-5 grid grid-cols-2 gap-5">
            <SubMetric
              value={eligibility.exists ? `${evalPct}%` : "—"}
              label="Evaluated by matcher"
              detail={eligibility.exists ? `${evaluated} evaluated · ${total} tenders${staged ? ` · ${potential} potential` : ""}` : "No matching report yet"}
              bar={eligibility.exists ? Math.min(evaluated, total) : 0}
              max={total}
            />
            <SubMetric
              value={average === null ? "—" : average.toFixed(1)}
              label="Avg suitability"
              detail={average === null ? "No scores yet" : `out of 100 · ${scores.length} scored`}
              bar={average ?? 0}
              max={100}
            />
          </div>
        </>
      )}
    </Card>
  );
}

// ------------------------------------------------------------------ matching assistant

function Bubble({ children, icon: Icon }: { children: ReactNode; icon?: LucideIcon }) {
  return (
    <div className="glass-bubble flex items-start gap-2 rounded-2xl rounded-tl-md px-3.5 py-2.5 text-[13px] leading-snug text-ink/85">
      {Icon && <Icon size={14} className="mt-0.5 shrink-0 text-purple" />}
      <div className="min-w-0">{children}</div>
    </div>
  );
}

function AssistantCard({ data }: { data: OverviewData }) {
  const { eligibility } = data;
  const results = eligibility.exists ? eligibility.results.filter((row) => row.bid_id) : [];
  const top = results.reduce<(typeof results)[number] | null>(
    (best, row) => (best === null || (scoreOf(row) ?? -1) > (scoreOf(best) ?? -1) ? row : best),
    null,
  );
  const flags = top?.review_flags?.length ?? 0;

  return (
    <section className="assistant-card card card-hover min-w-0 border-white/60 p-5 sm:p-6">
      <header className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h2 className="serif-title flex items-center gap-2.5 text-[18px]">
          <span className="icon-square border-white/80 bg-white/70">
            <Sparkles size={14} strokeWidth={1.75} />
          </span>
          Matching Assistant
        </h2>
        <RunButton job="matcher" label="Run suitability matching" variant="secondary" size="sm" />
      </header>
      <div className="glass-bubble mb-3 rounded-full px-4 py-2.5 text-[13px] text-muted">What tenders fit my company?</div>
      <div className="space-y-2">
        {top ? (
          <>
            <Bubble icon={Sparkles}>
              Top match is <span className="font-medium text-ink">{top.bid_id}</span>
              {top.item_description ? <> — {top.item_description}</> : null}.
            </Bubble>
            <Bubble>
              It scores <span className="font-semibold text-ink">{scoreOf(top)?.toFixed(1) ?? "—"}</span>{" "}
              <Chip tone={matchTone(top.match_level)} className="align-middle">{top.match_level || "unrated"}</Chip> with {flags} review flag
              {flags === 1 ? "" : "s"} to verify.
            </Bubble>
            <DownloadReportButton row={top} portal="gem" report={{ company_name: eligibility.company_name ?? undefined, generated_at: eligibility.generated_at ?? undefined }} />
            <p className="meta px-1 pt-1">
              {results.length} tender{results.length === 1 ? "" : "s"} in the report
              {eligibility.generated_at ? ` · generated ${formatIso(eligibility.generated_at)}` : ""}
            </p>
          </>
        ) : (
          <Bubble>No matching report yet. Click ‘Run suitability matching’ after crawling tenders and downloading available PDFs.</Bubble>
        )}
      </div>
    </section>
  );
}
