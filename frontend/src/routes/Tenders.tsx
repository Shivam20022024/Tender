import { FileText, Search, Tag, X } from "lucide-react";
import { useMemo, useState } from "react";
import { useEligibility, useTenders, type Tender } from "../api/client";
import { Card } from "../components/Card";
import { Chip, StateChip } from "../components/Chip";
import { DataTable, type Column } from "../components/DataTable";
import { StoredAssessmentReportButton } from "../components/DownloadReportButton";
import { Callout, EmptyState, PageHeader, SkeletonBlock, Warnings } from "../components/Feedback";
import { BidCell, DateCell, TenderActions, Truncated } from "../components/TenderCells";
import { useSearch } from "../context/SearchContext";
import { formatIso, humanize, matchesQuery, parseGemDate, tenderState } from "../lib/format";

const dateSort = (value: unknown) => parseGemDate(value)?.getTime() ?? null;

export default function Tenders() {
  const { data, isLoading, error } = useTenders();
  const eligibility = useEligibility();
  const { query, setQuery } = useSearch();
  const [keywords, setKeywords] = useState<string[]>([]);

  const tenders = data?.tenders ?? [];
  const allKeywords = useMemo(() => {
    const seen = new Set<string>();
    for (const tender of tenders) for (const keyword of tender.matched_keywords ?? []) if (keyword) seen.add(keyword);
    return [...seen];
  }, [tenders]);

  const rows = useMemo(
    () =>
      tenders.filter(
        (tender) =>
          matchesQuery(tender, query) &&
          (keywords.length === 0 || (tender.matched_keywords ?? []).some((keyword) => keywords.includes(keyword))),
      ),
    [tenders, query, keywords],
  );

  const columns: Column<Tender>[] = [
    { key: "bid_id", header: "Bid ID", render: (tender) => <BidCell tender={tender} />, sortValue: (tender) => tender.bid_id ?? null },
    {
      key: "item_description",
      header: "Item description",
      render: (tender) => <Truncated value={tender.item_description} className="max-w-[200px]" />,
      sortValue: (tender) => tender.item_description ?? null,
    },
    { key: "department", header: "Department", render: (tender) => <Truncated value={tender.department} className="max-w-[160px]" />, sortValue: (tender) => tender.department || null },
    {
      key: "quantity",
      header: "Qty",
      render: (tender) => tender.quantity || "—",
      sortValue: (tender) => {
        const value = Number(String(tender.quantity ?? "").replace(/,/g, ""));
        return String(tender.quantity ?? "").trim() && Number.isFinite(value) ? value : null;
      },
    },
    { key: "start_date", header: "Start date", render: (tender) => <DateCell value={tender.start_date} />, sortValue: (tender) => dateSort(tender.start_date) },
    {
      key: "end_date",
      header: "End date",
      render: (tender) => (
        <div className="flex flex-col items-start gap-1 py-1">
          <DateCell value={tender.end_date} />
          <StateChip state={tenderState(tender.end_date)} />
        </div>
      ),
      sortValue: (tender) => dateSort(tender.end_date),
    },
    {
      key: "matched_keywords",
      header: "Matched keywords",
      render: (tender) => (
        <div className="flex flex-wrap gap-1">
          {(tender.matched_keywords ?? []).map((keyword) => (
            <Chip key={keyword} tone="progress">
              {keyword}
            </Chip>
          ))}
        </div>
      ),
    },
    { key: "link", header: "Bid link", render: (tender) => <TenderActions tender={tender} pdfFile={data?.pdfFiles[tender.bid_id ?? ""]} stacked /> },
    { key: "report", header: "REPORT", render: (tender) => <StoredAssessmentReportButton portal="gem" tenderId={tender.bid_id} assessments={eligibility.data?.exists ? eligibility.data.results : []} report={eligibility.data?.report ?? {}} /> },
  ];

  const toggleKeyword = (keyword: string) =>
    setKeywords((list) => (list.includes(keyword) ? list.filter((item) => item !== keyword) : [...list, keyword]));

  return (
    <>
      <PageHeader title="Tender listings" subtitle="Every bid saved in tender_results.json by the GeM crawler" />
      {error && <Callout tone="error">{error.message}</Callout>}
      {isLoading && <SkeletonBlock className="h-[420px] rounded-card" />}
      {data && (
        <div className="space-y-5">
          <Warnings warnings={data.warnings} />
          {(data.meta.scraped_at || data.meta.searches?.length) && (
            <div className="card flex flex-wrap items-center gap-x-5 gap-y-2 px-5 py-3.5" aria-label="Crawl details">
              {data.meta.scraped_at && (
                <span className="meta">
                  Scraped <span className="font-medium text-ink">{formatIso(data.meta.scraped_at)}</span>
                </span>
              )}
              {(data.meta.searches ?? []).map((search) => (
                <span key={search.keyword} className="meta flex flex-wrap items-center gap-1.5">
                  <Chip tone="progress">{search.keyword}</Chip>
                  {search.pages_visited ?? 0} page{search.pages_visited === 1 ? "" : "s"} · {search.unique_bid_ids_for_keyword ?? 0} bids · stopped:{" "}
                  <span className="text-ink/80">{humanize(search.stop_reason || data.meta.stop_reasons?.[search.keyword ?? ""] || "unknown")}</span>
                </span>
              ))}
              {/* Keywords that failed before any page was visited only appear in stop_reasons. */}
              {Object.entries(data.meta.stop_reasons ?? {})
                .filter(([keyword]) => !(data.meta.searches ?? []).some((search) => search.keyword === keyword))
                .map(([keyword, reason]) => (
                  <span key={keyword} className="meta flex items-center gap-1.5">
                    <Chip tone="warn">{keyword}</Chip>
                    {humanize(reason)}
                  </span>
                ))}
            </div>
          )}

          <Card title="All tenders" icon={FileText} hover={false}>
            {tenders.length === 0 ? (
              <EmptyState icon={FileText} title="No tender records yet">
                No tender records yet. Run tender_scrapper.py first.
              </EmptyState>
            ) : (
              <>
                <div className="mb-4 flex flex-wrap items-center gap-3">
                  <label className="relative w-full sm:w-80">
                    <span className="sr-only">Search bids</span>
                    <Search size={14} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" />
                    <input
                      type="search"
                      value={query}
                      onChange={(event) => setQuery(event.target.value)}
                      placeholder="Bid ID, description, department…"
                      className="field-input h-10 rounded-full py-0 pl-9"
                    />
                  </label>
                  {allKeywords.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Tag size={13} className="text-muted" />
                      {allKeywords.map((keyword) => {
                        const on = keywords.includes(keyword);
                        return (
                          <button
                            key={keyword}
                            type="button"
                            aria-pressed={on}
                            onClick={() => toggleKeyword(keyword)}
                            className={`chip border transition ${on ? "border-purple/40 bg-purple-pale text-purple-ink" : "border-hairline bg-white text-ink/75 hover:border-black/15"}`}
                          >
                            {keyword}
                            {on && <X size={11} />}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
                {rows.length === 0 ? (
                  <EmptyState icon={Search} title="No tenders match these filters" />
                ) : (
                  <DataTable columns={columns} rows={rows} rowKey={(tender) => tender.bid_id ?? ""} pageSize={10} minWidth={980} />
                )}
                <p className="meta mt-3">{rows.length} record(s) shown from tender_results.json.</p>
              </>
            )}
          </Card>
        </div>
      )}
    </>
  );
}
