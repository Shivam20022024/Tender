import type { ReactNode } from "react";
import type { PrequalStage, RecommendationLabel } from "../api/client";
import { STAGE_LABEL } from "../lib/decision";
import type { TenderState } from "../lib/format";
import { STATE_LABEL } from "../lib/format";

export type ChipTone = "positive" | "progress" | "warn" | "neutral" | "danger" | "ink";

const TONES: Record<ChipTone, string> = {
  positive: "bg-lime-pale text-lime-ink",
  progress: "bg-purple-pale text-purple-ink",
  warn: "bg-amber-pale text-amber-ink",
  neutral: "bg-thead text-muted",
  danger: "bg-danger-pale text-danger-ink",
  ink: "bg-ink text-white",
};

export function Chip({ tone = "neutral", children, className = "", title }: { tone?: ChipTone; children: ReactNode; className?: string; title?: string }) {
  return (
    <span className={`chip ${TONES[tone]} ${className}`} title={title}>
      {children}
    </span>
  );
}

const STATE_TONE: Record<TenderState, ChipTone> = { open: "positive", closing: "warn", closed: "neutral", unknown: "neutral" };

export function StateChip({ state }: { state: TenderState }) {
  return <Chip tone={STATE_TONE[state]}>{STATE_LABEL[state]}</Chip>;
}

const STAGE_TONE: Record<PrequalStage, ChipTone> = { POTENTIAL: "positive", NON_POTENTIAL: "warn", REJECTED_EARLY: "danger", CLOSED: "neutral" };

/** Prequalification stage label; renders nothing for reports without one. */
export function StageChip({ stage, title }: { stage: PrequalStage | null; title?: string }) {
  if (!stage) return null;
  return (
    <Chip tone={STAGE_TONE[stage]} title={title}>
      {STAGE_LABEL[stage]}
    </Chip>
  );
}

const RECOMMENDATION_TONE: Record<RecommendationLabel, ChipTone> = {
  "Strong Candidate": "positive",
  "Proceed with Caution": "progress",
  "Manual Review Required": "warn",
  "Not Recommended": "neutral",
};

/** Final recommendation label; renders nothing for reports without one. */
export function RecommendationChip({ value, compact = false }: { value?: RecommendationLabel; compact?: boolean }) {
  if (!value) return null;
  const short = { "Strong Candidate": "Strong candidate", "Proceed with Caution": "Caution", "Manual Review Required": "Manual review", "Not Recommended": "Not recommended" };
  return <Chip tone={RECOMMENDATION_TONE[value] ?? "neutral"} title={compact ? value : undefined}>{compact ? short[value] ?? value : value}</Chip>;
}

/** Colour for eligibility_matcher.py's match_level labels. */
export function matchTone(level: unknown): ChipTone {
  const value = String(level ?? "").toLowerCase();
  if (value.startsWith("strong")) return "positive";
  if (value.startsWith("possible")) return "progress";
  return "neutral";
}

export function requirementTone(status: unknown): ChipTone {
  const value = String(status ?? "").toLowerCase();
  if (value === "potentially meets") return "positive";
  if (value === "potentially does not meet") return "danger";
  if (value.includes("verification")) return "warn";
  return "neutral";
}
