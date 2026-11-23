const clampPct = (value: number, max: number) => (max > 0 ? Math.max(0, Math.min(100, (value / max) * 100)) : 0);

/** Thin rounded purple bar. */
export function ThinBar({ value, max = 100, className = "", label }: { value: number; max?: number; className?: string; label?: string }) {
  const pct = clampPct(value, max);
  return (
    <div
      className={`h-1.5 w-full overflow-hidden rounded-full bg-black/[0.06] ${className}`}
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(pct)}
    >
      <div className="h-full rounded-full bg-purple transition-[width] duration-500" style={{ width: `${pct}%` }} />
    </div>
  );
}

/** Vertical-tick striped bar from the reference's Goal Progress card. */
export function StripedBar({ value, max = 100, label }: { value: number; max?: number; label?: string }) {
  const pct = clampPct(value, max);
  return (
    <div
      className="relative h-7 w-full"
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(pct)}
    >
      <div className="striped-track absolute inset-0" />
      <div className="striped-fill absolute inset-y-0 left-0 transition-[width] duration-700" style={{ width: `${pct}%` }} />
    </div>
  );
}
