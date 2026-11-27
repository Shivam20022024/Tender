import { useEffect, useRef } from "react";
import { useBiharStatus, useGailStatus, useStatus, type JobCompletion } from "../api/client";
import { useToast } from "./Toast";

/** Launcher mode and real process completion are separate from assessment outcomes. */
export function RuntimeStatus() {
  const gem = useStatus();
  const gail = useGailStatus();
  const bihar = useBiharStatus();
  const toast = useToast();
  const seen = useRef<Record<string, Set<string> | null>>({ gem: null, gail: null, bihar: null });
  useEffect(() => {
    for (const [portal, completed] of [["gem", gem.data?.completed], ["gail", gail.data?.completed], ["bihar", bihar.data?.completed]] as const) {
      if (!completed) continue;
      const exits: [string, JobCompletion][] = Object.entries(completed);
      const keys = exits.map(([job, info]) => `${job}:${info.finishedAt}`);
      if (!seen.current[portal]) { seen.current[portal] = new Set(keys); continue; }
      exits.forEach(([job, info], index) => {
      if (seen.current[portal]!.has(keys[index])) return;
      seen.current[portal]!.add(keys[index]);
      const ok = info.exitCode === 0 && !info.error;
      toast.push({ tone: ok ? "success" : "error", title: `${job.replace(/_/g, " ")} ${ok ? "finished" : "failed"}`, body: ok ? "Process exited with code 0. Refreshing saved results." : `${info.error ?? `Exit code ${info.exitCode ?? "unavailable"}${info.signal ? ` (${info.signal})` : ""}`}. Open the job log for the failure reason.` });
    });
    }
  }, [gem.data?.completed, gail.data?.completed, bihar.data?.completed, toast]);
  if (gem.data?.runtime?.mode !== "preview") return null;
  return <p className="mb-4 rounded-xl border border-amber-ink/15 bg-amber-pale px-3 py-2 text-[13px] text-amber-ink" role="note">Saved-data preview. Live crawler jobs are available through <strong>Start-Live.cmd</strong> at <a className="underline" href="http://127.0.0.1:8798">127.0.0.1:8798</a>.</p>;
}
