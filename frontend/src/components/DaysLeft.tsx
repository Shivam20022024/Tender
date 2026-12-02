import type { MatchResult } from "../api/client";
import { DAY_MS, formatDateTime, parseGemDate } from "../lib/format";
import { Chip } from "./Chip";
import type { Column } from "./DataTable";

/** The tender's bid end: the corrigendum-extended end if there is one, else the bid-document end, else the listing end date. */
export function bidEndOf(row: MatchResult): Date | null {
  const candidates = [row.corrigendum?.latest_bid_end_datetime, row.bid_parameters?.bid_end_datetime?.value, row.end_date];
  for (const candidate of candidates) {
    if (typeof candidate !== "string" || !candidate.trim()) continue;
    const date = parseGemDate(candidate) ?? new Date(candidate);
    if (!Number.isNaN(date.getTime())) return date;
  }
  return null;
}

function daysLeft(end: Date, now: number): { text: string; tone: "neutral" | "warn" | "positive" } {
  const left = end.getTime() - now;
  if (left < 0) return { text: "Closed", tone: "neutral" };
  const days = Math.floor(left / DAY_MS);
  const hours = Math.floor((left % DAY_MS) / 3_600_000);
  if (days >= 1) return { text: `${days} day${days === 1 ? "" : "s"} left`, tone: days <= 3 ? "warn" : "positive" };
  return { text: hours >= 1 ? `${hours} hour${hours === 1 ? "" : "s"} left` : "Under 1 hour left", tone: "warn" };
}

/** Table column: how long is left until the tender's bid ends. Nothing is hidden; tenders with no readable end date show "Needs manual review". */
export function daysLeftColumn<T extends MatchResult>(): Column<T> {
  return {
    key: "days_left",
    header: "Days left",
    render: (row) => {
      const end = bidEndOf(row);
      if (!end) return <Chip tone="warn">Needs manual review</Chip>;
      const { text, tone } = daysLeft(end, Date.now());
      return (
        <div className="flex flex-col items-start gap-0.5">
          <Chip tone={tone}>{text}</Chip>
          <span className="meta">Ends {formatDateTime(end)}</span>
        </div>
      );
    },
    sortValue: (row) => bidEndOf(row)?.getTime() ?? null,
  };
}
