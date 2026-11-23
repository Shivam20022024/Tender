import { RefreshCw, SquareTerminal } from "lucide-react";
import { useEffect, useRef } from "react";
import { useLog, useStatus, type JobName, type LogName } from "../api/client";
import { Chip } from "./Chip";

/** Dark log viewer; follows the tail and refreshes every 10 s while its job runs. */
export function LogPanel({ name, title, job }: { name: LogName; title: string; job?: JobName }) {
  const status = useStatus();
  const live = Boolean(job && status.data?.running?.[job]);
  const log = useLog(name, live);
  const ref = useRef<HTMLPreElement>(null);

  useEffect(() => {
    const element = ref.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [log.data?.text]);

  return (
    <section className="card min-w-0 overflow-hidden p-0">
      <header className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="icon-square">
            <SquareTerminal size={14} strokeWidth={1.75} />
          </span>
          <div className="min-w-0">
            <h2 className="serif-title truncate text-[17px]">{title}</h2>
            <p className="meta truncate">{log.data?.file ?? `dashboard_logs/${name}.log`}</p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          {live && <Chip tone="progress">Running · live</Chip>}
          <button type="button" className="pill-secondary pill-sm" onClick={() => log.refetch()} aria-label={`Reload ${title}`}>
            <RefreshCw size={12} className={log.isFetching ? "animate-spin" : ""} />
            Reload
          </button>
        </div>
      </header>
      <pre
        ref={ref}
        className="h-[340px] overflow-auto whitespace-pre-wrap break-words bg-ink px-5 py-4 font-mono text-[12px] leading-[1.65] text-[#e7e7ef]"
      >
        {log.isLoading ? "Loading…" : log.isError ? `Could not load log: ${log.error.message}` : log.data?.text}
      </pre>
    </section>
  );
}
