import { Loader2, type LucideIcon } from "lucide-react";
import { useRunJob, useStatus, type JobName } from "../api/client";

interface RunButtonProps {
  job: JobName;
  label: string;
  variant?: "primary" | "secondary";
  size?: "md" | "sm";
  leading?: LucideIcon;
  trailing?: LucideIcon;
  className?: string;
}

/** Starts a whitelisted backend job; shows a spinner and "Running…" while it runs. */
export function RunButton({ job, label, variant = "primary", size = "md", leading: Leading, trailing: Trailing, className = "" }: RunButtonProps) {
  const status = useStatus();
  const run = useRunJob();
  const busy = Boolean(status.data?.running?.[job]) || run.isPending;
  const iconSize = size === "sm" ? 13 : 14;

  return (
    <button
      type="button"
      className={`${variant === "primary" ? "pill-primary" : "pill-secondary"} ${size === "sm" ? "pill-sm" : ""} ${className}`}
      disabled={busy}
      aria-busy={busy}
      onClick={() => run.mutate(job)}
    >
      {busy ? (
        <>
          <Loader2 size={iconSize} className="animate-spin" />
          Running…
        </>
      ) : (
        <>
          {Leading && <Leading size={iconSize} />}
          {label}
          {Trailing && <Trailing size={iconSize} />}
        </>
      )}
    </button>
  );
}
