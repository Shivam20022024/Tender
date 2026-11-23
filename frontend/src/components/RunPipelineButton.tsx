import { Loader2, type LucideIcon } from "lucide-react";
import { useRunPipeline, useStatus } from "../api/client";

/** One button for crawler, PDF scraper, then suitability matcher; busy while any runs. */
export function RunPipelineButton({ label, leading: Leading }: { label: string; leading?: LucideIcon }) {
  const status = useStatus();
  const run = useRunPipeline();
  const busy = Boolean(status.data?.running?.crawler || status.data?.running?.pdf || status.data?.running?.matcher) || run.isPending;

  return (
    <button type="button" className="pill-primary" disabled={busy} aria-busy={busy} onClick={() => run.mutate()}>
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
