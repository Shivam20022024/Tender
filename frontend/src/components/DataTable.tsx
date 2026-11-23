import { ArrowDown, ArrowUp, ArrowUpDown, Check, ChevronLeft, ChevronRight, Minus } from "lucide-react";
import { useEffect, useMemo, useState, type ReactNode } from "react";

export interface Column<T> {
  key: string;
  header: ReactNode;
  render: (row: T) => ReactNode;
  /** Present when the column is sortable. */
  sortValue?: (row: T) => string | number | null | undefined;
  className?: string;
  width?: number;
}

export type SortState = { key: string; dir: "asc" | "desc" } | null;

interface DataTableProps<T> {
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T) => string;
  pageSize?: number;
  sort?: SortState;
  onSortChange?: (sort: SortState) => void;
  onRowClick?: (row: T) => void;
  activeKey?: string | null;
  selection?: { selected: Set<string>; onChange: (next: Set<string>) => void };
  minWidth?: number;
  compact?: boolean;
}

export function Checkbox({ checked, partial = false, onChange, label }: { checked: boolean; partial?: boolean; onChange: (value: boolean) => void; label: string }) {
  return (
    <button
      type="button"
      role="checkbox"
      aria-checked={partial ? "mixed" : checked}
      aria-label={label}
      onClick={(event) => {
        event.stopPropagation();
        onChange(!checked);
      }}
      className={`inline-flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-[6px] border transition ${
        checked ? "border-lime bg-lime text-ink" : partial ? "border-ink bg-ink text-white" : "border-black/20 bg-white hover:border-black/40"
      }`}
    >
      {checked ? <Check size={12} strokeWidth={3} /> : partial ? <Minus size={12} strokeWidth={3} /> : null}
    </button>
  );
}

const isBlank = (value: unknown) => value === null || value === undefined || value === "";

function compare(a: unknown, b: unknown): number {
  if (typeof a === "number" && typeof b === "number") return a - b;
  return String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: "base" });
}

export function DataTable<T>({
  columns,
  rows,
  rowKey,
  pageSize,
  sort: controlledSort,
  onSortChange,
  onRowClick,
  activeKey,
  selection,
  minWidth = 640,
  compact = false,
}: DataTableProps<T>) {
  const [internalSort, setInternalSort] = useState<SortState>(null);
  const sort = controlledSort !== undefined ? controlledSort : internalSort;
  const setSort = onSortChange ?? setInternalSort;
  const [page, setPage] = useState(0);

  const sorted = useMemo(() => {
    const column = sort && columns.find((item) => item.key === sort.key);
    if (!sort || !column?.sortValue) return rows;
    const getValue = column.sortValue;
    return [...rows].sort((left, right) => {
      const a = getValue(left);
      const b = getValue(right);
      // Missing values always sort last.
      if (isBlank(a) || isBlank(b)) return isBlank(a) === isBlank(b) ? 0 : isBlank(a) ? 1 : -1;
      return sort.dir === "asc" ? compare(a, b) : compare(b, a);
    });
  }, [rows, sort, columns]);

  const pageCount = pageSize ? Math.max(1, Math.ceil(sorted.length / pageSize)) : 1;
  const sortKey = sort ? `${sort.key}:${sort.dir}` : "";
  useEffect(() => setPage(0), [rows.length, sortKey]);
  const current = Math.min(page, pageCount - 1);
  const visible = pageSize ? sorted.slice(current * pageSize, (current + 1) * pageSize) : sorted;

  const allKeys = sorted.map(rowKey);
  const selectedCount = selection ? allKeys.filter((key) => selection.selected.has(key)).length : 0;

  const toggleSort = (key: string) => {
    if (!sort || sort.key !== key) setSort({ key, dir: "asc" });
    else if (sort.dir === "asc") setSort({ key, dir: "desc" });
    else setSort(null);
  };

  return (
    <div className="min-w-0">
      <div className="-mx-1 overflow-x-auto px-1 pb-1">
        <table className={`w-full border-separate border-spacing-0 text-left ${compact ? "assessment-table" : ""}`} style={{ minWidth, tableLayout: compact ? "fixed" : undefined }}>
          {compact && <colgroup>{selection && <col style={{ width: 36 }} />}{columns.map((column) => <col key={column.key} style={{ width: column.width }} />)}</colgroup>}
          <thead>
            <tr>
              {selection && (
                <th className="h-10 w-10 rounded-l-xl bg-thead pl-3">
                  <Checkbox
                    label="Select all rows"
                    checked={selectedCount > 0 && selectedCount === allKeys.length}
                    partial={selectedCount > 0 && selectedCount < allKeys.length}
                    onChange={(value) => selection.onChange(value ? new Set(allKeys) : new Set())}
                  />
                </th>
              )}
              {columns.map((column, index) => {
                const active = sort?.key === column.key;
                const Icon = active ? (sort!.dir === "asc" ? ArrowUp : ArrowDown) : ArrowUpDown;
                const rounded = `${!selection && index === 0 ? "rounded-l-xl" : ""} ${index === columns.length - 1 ? "rounded-r-xl" : ""}`;
                return (
                  <th
                    key={column.key}
                    scope="col"
                    aria-sort={active ? (sort!.dir === "asc" ? "ascending" : "descending") : undefined}
                    className={`h-10 whitespace-nowrap bg-thead px-2.5 text-[12px] font-medium text-muted ${rounded} ${column.className ?? ""}`}
                  >
                    {column.sortValue ? (
                      <button type="button" onClick={() => toggleSort(column.key)} className={`inline-flex items-center gap-1 hover:text-ink ${active ? "text-ink" : ""}`}>
                        {column.header}
                        <Icon size={12} className={active ? "" : "opacity-40"} />
                      </button>
                    ) : (
                      column.header
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {visible.map((row) => {
              const key = rowKey(row);
              const active = activeKey === key;
              return (
                <tr
                  key={key}
                  onClick={onRowClick ? () => onRowClick(row) : undefined}
                  onKeyDown={
                    onRowClick
                      ? (event) => {
                          if (event.key === "Enter" || event.key === " ") {
                            event.preventDefault();
                            onRowClick(row);
                          }
                        }
                      : undefined
                  }
                  tabIndex={onRowClick ? 0 : undefined}
                  className={`group transition-colors ${onRowClick ? "cursor-pointer focus-visible:outline-none" : ""}`}
                >
                  {selection && (
                    <td className={`h-14 border-b border-hairline pl-3 ${active ? "bg-purple-pale/60" : "group-hover:bg-canvas group-focus-visible:bg-canvas"}`}>
                      <Checkbox
                        label={`Select ${key}`}
                        checked={selection.selected.has(key)}
                        onChange={(value) => {
                          const next = new Set(selection.selected);
                          if (value) next.add(key);
                          else next.delete(key);
                          selection.onChange(next);
                        }}
                      />
                    </td>
                  )}
                  {columns.map((column) => (
                    <td
                      key={column.key}
                      className={`h-14 border-b border-hairline px-2.5 py-2 align-middle text-[13px] ${
                        active ? "bg-purple-pale/60" : "group-hover:bg-canvas group-focus-visible:bg-canvas"
                      } ${column.className ?? ""}`}
                    >
                      {column.render(row)}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {pageSize && sorted.length > pageSize && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
          <span className="meta">
            Showing {current * pageSize + 1}–{Math.min(sorted.length, (current + 1) * pageSize)} of {sorted.length}
          </span>
          <div className="flex items-center gap-1.5">
            <button type="button" className="pill-secondary pill-sm" disabled={current === 0} onClick={() => setPage(current - 1)} aria-label="Previous page">
              <ChevronLeft size={13} /> Prev
            </button>
            <span className="meta px-1">
              {current + 1} / {pageCount}
            </span>
            <button type="button" className="pill-secondary pill-sm" disabled={current >= pageCount - 1} onClick={() => setPage(current + 1)} aria-label="Next page">
              Next <ChevronRight size={13} />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
