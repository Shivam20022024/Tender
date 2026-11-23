export const DAY_MS = 86_400_000;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const pad = (n: number) => String(n).padStart(2, "0");

/** GeM card dates, e.g. "28-10-2026 5:00 PM" (DD-MM-YYYY h:mm AM). */
export function parseGemDate(value: unknown): Date | null {
  if (typeof value !== "string") return null;
  const match = value.trim().match(/^(\d{1,2})-(\d{1,2})-(\d{4})(?:\s+(\d{1,2}):(\d{2})\s*([AP]M))?$/i);
  if (!match) return null;
  let hour = match[4] ? Number(match[4]) % 12 : 0;
  if (match[6]?.toUpperCase() === "PM") hour += 12;
  const date = new Date(Number(match[3]), Number(match[2]) - 1, Number(match[1]), hour, match[5] ? Number(match[5]) : 0);
  return Number.isNaN(date.getTime()) ? null : date;
}

export const formatDay = (date: Date) => `${pad(date.getDate())} ${MONTHS[date.getMonth()]}`;

/** Same shape as dashboard.py's strftime("%d %b %Y, %I:%M %p"). */
export function formatDateTime(date: Date): string {
  const hour = date.getHours() % 12 || 12;
  return `${pad(date.getDate())} ${MONTHS[date.getMonth()]} ${date.getFullYear()}, ${pad(hour)}:${pad(date.getMinutes())} ${date.getHours() < 12 ? "AM" : "PM"}`;
}

/** ISO timestamp from a report file, shown in local time; unparsable values are shown as-is. */
export function formatIso(value: unknown): string | null {
  if (typeof value !== "string" || !value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : formatDateTime(date);
}

export type TenderState = "open" | "closing" | "closed" | "unknown";

/** Open, Closing soon (≤ 3 days left) or Closed, from a tender's end_date. */
export function tenderState(endDate: unknown, now = Date.now()): TenderState {
  const end = parseGemDate(endDate);
  if (!end) return "unknown";
  const left = end.getTime() - now;
  if (left < 0) return "closed";
  return left <= 3 * DAY_MS ? "closing" : "open";
}

export const STATE_LABEL: Record<TenderState, string> = {
  open: "Open",
  closing: "Closing soon",
  closed: "Closed",
  unknown: "No end date",
};

export function text(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (Array.isArray(value)) return value.map(text).join(", ");
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

/** Case-insensitive match across every field of a record (like the dashboard's bid search). */
export function matchesQuery(row: Record<string, unknown>, query: string): boolean {
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  return Object.values(row).some((value) => text(value).toLowerCase().includes(needle));
}

export const humanize = (code: string) => code.replace(/_/g, " ");

export function initials(name: string): string {
  const words = name.replace(/[^A-Za-z0-9 ]/g, " ").split(/\s+/).filter(Boolean);
  return (words.slice(0, 2).map((word) => word[0]).join("") || "?").toUpperCase();
}

export const toNumber = (value: unknown): number | null =>
  typeof value === "number" && Number.isFinite(value) ? value : null;
