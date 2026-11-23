import type { MatchResult, PrequalStage } from "../api/client";
import { stageOf, STAGE_LABEL, STAGES } from "../lib/decision";

export type StageFilterValue = "all" | PrequalStage;

export function filterByStage<T extends MatchResult>(rows: T[], value: StageFilterValue): T[] {
  return value === "all" ? rows : rows.filter((row) => stageOf(row) === value);
}

/** Prequalification filter chips; hidden for reports that have no stage data. */
export function StageFilter({ rows, value, onChange }: { rows: MatchResult[]; value: StageFilterValue; onChange: (value: StageFilterValue) => void }) {
  if (!rows.some((row) => stageOf(row))) return null;
  const options: StageFilterValue[] = ["all", ...STAGES];
  return (
    <div className="mb-4 flex flex-wrap gap-1.5" role="group" aria-label="Filter by prequalification stage">
      {options.map((key) => (
        <button
          key={key}
          type="button"
          aria-pressed={value === key}
          onClick={() => onChange(key)}
          className={`chip border transition ${value === key ? "border-purple/40 bg-purple-pale text-purple-ink" : "border-hairline bg-white text-ink/75 hover:border-black/15"}`}
        >
          {key === "all" ? "All stages" : STAGE_LABEL[key]} ({key === "all" ? rows.length : rows.filter((row) => stageOf(row) === key).length})
        </button>
      ))}
    </div>
  );
}
