import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { useToast } from "../components/Toast";

// ------------------------------------------------------------ types

export type JobName = "crawler" | "pdf" | "matcher";
export type LogName = "crawler" | "pdf_scraper" | "scheduler" | "eligibility_matcher";
export interface RunInfo {
  pid: number;
  startedAt: string;
  source: "bridge" | "external";
}
export type Running = Partial<Record<JobName, RunInfo>>;
export interface JobCompletion { exitCode: number | null; signal: string | null; finishedAt: string; error?: string }
export interface StatusData {
  running: Running;
  completed?: Record<string, JobCompletion>;
  runtime?: { mode: "preview" | "live"; root: string; python: string; pythonFound: boolean };
}

export interface Tender {
  bid_id?: string | null;
  bid_url?: string | null;
  item_description?: string | null;
  quantity?: string | null;
  department?: string | null;
  start_date?: string | null;
  end_date?: string | null;
  matched_keywords?: string[] | null;
  [key: string]: unknown;
}

export interface KeywordSearch {
  keyword?: string;
  pages_visited?: number;
  unique_bid_ids_for_keyword?: number;
  stop_reason?: string;
}

export interface TenderMeta {
  scraped_at: string | null;
  keywords?: string[] | null;
  searches: KeywordSearch[] | null;
  stop_reasons: Record<string, string> | null;
}

export interface PdfRow {
  bid_id?: string;
  status?: string;
  filename?: string | null;
  [key: string]: unknown;
}

export interface ScoreComponents {
  token_overlap?: number;
  sector_heuristics?: number;
  tfidf_cosine_similarity?: number | null;
  semantic_similarity?: number | null;
  weights_used?: Record<string, number>;
}

/** How a requirement row counts: a knock-out, a must-meet, something the company could still provide, or a benefit. */
export type CriterionTier = "early_rejection" | "mandatory" | "potential" | "benefit";

export interface Requirement {
  category?: string;
  clause?: string;
  status?: string;
  reason?: string;
  /** Absent in reports produced before tiers existed. */
  criterion_tier?: CriterionTier;
}

export interface SectorHint {
  sector?: string;
  matched_terms?: string[];
}

export interface BidParameter {
  label?: string;
  value?: unknown;
  raw?: string;
  source?: string;
  original_value?: unknown;
}

export interface CorrigendumEntry {
  modified_on?: string | null;
  bid_extended_to?: string | null;
  bid_opening_date?: string | null;
  filename?: string | null;
  status?: string | null;
}

export interface CorrigendumSummary {
  available?: boolean;
  entries?: CorrigendumEntry[];
  latest_bid_end_datetime?: string | null;
}

export interface ExemptionEvidence {
  sentence?: string;
  source?: string;
  similarity?: number | null;
  polarity?: string;
  level?: string;
}

export interface ExemptionScope {
  type?: "complete" | "partial" | "none" | "unknown";
  denied?: boolean;
  relaxed_turnover_inr?: number | null;
  relaxed_experience_years?: number | null;
  source?: string | null;
  confidence?: number;
  note?: string | null;
  evidence?: ExemptionEvidence[];
  criterion_present?: boolean;
  action?: string;
  row_status?: string | null;
}

export interface ExemptionBeneficiary {
  company_is?: boolean;
  status?: string;
  turnover?: ExemptionScope;
  experience?: ExemptionScope;
}

export interface ExemptionAssessment {
  startup?: ExemptionBeneficiary;
  mse?: ExemptionBeneficiary;
  company_status?: Record<string, unknown>;
  applied?: { scope?: string; by?: string[]; type?: string; categories_changed?: string[] }[];
  conflicts?: unknown[];
  method?: string;
  criteria_basis?: string;
  error?: string;
}

export interface KeywordMatch {
  matched: boolean | null;
  keyword?: string | null;
  method?: string | null;
  field?: string | null;
  text?: string | null;
  similarity?: number | null;
  keywords_checked?: string[];
}

/** Prequalification stage written by eligibility_matcher.py (absent in reports made before it existed). */
export type PrequalStage = "POTENTIAL" | "NON_POTENTIAL" | "REJECTED_EARLY" | "CLOSED";

export interface Prequalification {
  stage?: PrequalStage;
  reason?: string;
  failed?: { category?: string; clause?: string; reason?: string }[];
  needs_verification?: number;
  stage2_ran?: boolean;
  skipped_stages?: string[];
}

export interface Stage1Criterion {
  criterion: string;
  categories?: string[];
  count?: number;
  clause?: string;
}

export interface Stage1Summary {
  stage1_status?: PrequalStage;
  potential_score?: number;
  matched_criteria?: Stage1Criterion[];
  failed_criteria?: Stage1Criterion[];
  needs_verification?: Stage1Criterion[];
  missing_information?: string[];
}

export interface GapAnalysis {
  matched?: string[];
  failed?: string[];
  needs_verification?: string[];
  /** The same labels grouped by tier (open items; benefits list every benefit). Absent in older reports. */
  by_tier?: Partial<Record<CriterionTier, string[]>>;
}

/** Stage-2 view for POTENTIAL tenders, assembled from parsed bid parameters and requirement rows. */
export interface DeepAnalysis {
  scope_of_work?: Record<string, unknown>;
  technical_requirements?: string[];
  financial_obligations?: Record<string, unknown>;
  mandatory_documents?: string[];
  compliance_requirements?: Record<string, unknown>;
  contract_clauses?: Record<string, unknown>;
  special_conditions?: string[];
  hidden_mandatory_clauses?: string[];
  buyer_specific_requirements?: Record<string, unknown>;
  risk_factors?: string[];
}

export type RecommendationLabel = "Strong Candidate" | "Proceed with Caution" | "Manual Review Required" | "Not Recommended";

export interface Recommendation {
  recommendation?: RecommendationLabel;
  strengths?: string[];
  risks?: string[];
  missing_requirements?: string[];
  recommended_actions?: string[];
}

export interface MatchResult {
  status?: string;
  prequalification?: Prequalification;
  why_potential?: string[];
  why_non_potential?: string[];
  stage1?: Stage1Summary;
  gap_analysis?: GapAnalysis;
  deep_analysis?: DeepAnalysis | null;
  recommendation?: Recommendation;
  bid_id?: string;
  item_description?: string | null;
  department?: string | null;
  bid_url?: string | null;
  start_date?: string | null;
  end_date?: string | null;
  suitability_score?: number;
  match_level?: string;
  score_components?: ScoreComponents;
  matched_capabilities?: string[];
  matched_sector_hints?: SectorHint[];
  evidence_snippets?: string[];
  potential_requirements?: Requirement[];
  requirement_summary?: Record<string, number>;
  pdf_text_status?: string;
  pdf_filename?: string | null;
  pdf_pages?: number | null;
  similarity_notes?: string[];
  review_flags?: string[];
  bid_parameters?: Record<string, BidParameter>;
  corrigendum?: CorrigendumSummary;
  exemption_assessment?: ExemptionAssessment | null;
  keyword_match?: KeywordMatch;
  [key: string]: unknown;
}

export interface Config {
  enabled?: boolean;
  time?: string;
  run_pdf_after_crawl?: boolean;
  keywords?: string[];
  max_pages?: number | null;
  max_results?: number | null;
  [key: string]: unknown;
}

export interface OverviewData {
  tenders: Tender[];
  tenderMeta: TenderMeta;
  pdfs: PdfRow[];
  pdfCount: number;
  pdfFiles: Record<string, string>;
  config: Config;
  lastUpdate: string | null;
  eligibility: {
    exists: boolean;
    company_name: string | null;
    generated_at: string | null;
    tenders_evaluated: number | null;
    pdfs_with_extractable_text: number | null;
    results: MatchResult[];
  };
  profileSummary: { company_name: string | null; contact_email: string | null; head_office: string | null };
  running: Running;
  warnings: string[];
}

export interface TendersData {
  exists: boolean;
  tenders: Tender[];
  meta: TenderMeta;
  pdfFiles: Record<string, string>;
  warnings: string[];
}

export interface EligibilityReport {
  company_name?: string;
  generated_at?: string;
  method?: string;
  profile_terms_compared?: number;
  tenders_evaluated?: number;
  pdfs_with_extractable_text?: number;
  prequalification_counts?: Partial<Record<PrequalStage, number>>;
  recommendation_counts?: Partial<Record<RecommendationLabel, number>>;
  prefilter_skip_stage2?: boolean;
  [key: string]: unknown;
}

export interface EligibilityData {
  exists: boolean;
  profileReady: boolean;
  tendersExist: boolean;
  report: EligibilityReport;
  results: MatchResult[];
  warnings: string[];
}

export type Profile = Record<string, unknown>;
export interface ProfileData {
  version?: string;
  exists: boolean;
  profile: Profile;
  path: string;
  warnings: string[];
}
export interface ConfigData {
  config: Config;
  path: string;
  warnings: string[];
}
export interface LogData {
  name: string;
  file: string;
  exists: boolean;
  text: string;
}

// ------------------------------------------------------------ transport

const API_BASE = (import.meta.env.VITE_API_URL ?? "").replace(/\/+$/, "");

export const apiUrl = (path: string) =>
  API_BASE && path.startsWith("/") ? `${API_BASE}${path}` : path;

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public errors: string[] = [],
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(apiUrl(path), {
      ...init,
      headers: {
        Accept: "application/json",
        ...(init?.body ? { "Content-Type": "application/json" } : {}),
        ...init?.headers,
      },
    });
  } catch {
    throw new ApiError(
      API_BASE
        ? `Could not reach the TenderCrawl backend at ${API_BASE}.`
        : "Could not reach the TenderCrawl bridge on 127.0.0.1:8787.",
      0,
    );
  }
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  if (!response.ok) {
    const data = (body ?? {}) as { error?: string; errors?: string[] };
    throw new ApiError(data.error || `Request failed (HTTP ${response.status}).`, response.status, data.errors ?? []);
  }
  return body as T;
}

// ------------------------------------------------------------ hooks

export const anyRunning = (running?: Running) => !!running && Object.keys(running).length > 0;

/** Job status; polls every 10 s only while something is running. */
export function useStatus() {
  return useQuery({
    queryKey: ["status"],
    queryFn: () => request<StatusData>("/api/status"),
    refetchInterval: (query) => (anyRunning(query.state.data?.running) ? 3_000 : false),
  });
}

export const useOverview = () =>
  useQuery({ queryKey: ["overview"], queryFn: () => request<OverviewData>("/api/overview") });

export const useTenders = () =>
  useQuery({ queryKey: ["tenders"], queryFn: () => request<TendersData>("/api/tenders") });

export const useEligibility = () =>
  useQuery({ queryKey: ["eligibility"], queryFn: () => request<EligibilityData>("/api/eligibility") });

export const useProfile = () =>
  useQuery({ queryKey: ["profile"], queryFn: () => request<ProfileData>("/api/profile") });

export const useConfig = () =>
  useQuery({ queryKey: ["config"], queryFn: () => request<ConfigData>("/api/config") });

export const useLog = (name: LogName, live: boolean) =>
  useQuery({
    queryKey: ["log", name],
    queryFn: () => request<LogData>(`/api/logs/${name}`),
    refetchInterval: live ? 10_000 : false,
  });

export function useRunJob() {
  const queryClient = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationFn: (job: JobName) => request<{ message: string; running: Running }>(`/api/run/${job}`, { method: "POST" }),
    onSuccess: (data) => {
      queryClient.setQueryData(["status"], (previous: StatusData | undefined) => ({ ...previous, running: data.running }));
      toast.push({ tone: "success", title: data.message });
    },
    onError: (error) => toast.push({ tone: "error", title: error.message }),
  });
}

export function useRunPipeline() {
  const queryClient = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationFn: () => request<{ message: string; running: Running }>("/api/run-pipeline", { method: "POST" }),
    onSuccess: (data) => {
      queryClient.setQueryData(["status"], (previous: StatusData | undefined) => ({ ...previous, running: data.running }));
      toast.push({ tone: "success", title: data.message });
    },
    onError: (error) => toast.push({ tone: "error", title: error.message }),
  });
}

export function useSaveProfile() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      request<{ saved: Profile; path: string; version: string }>("/api/profile", { method: "PUT", body: JSON.stringify(body) }),
    onSuccess: () => {
      for (const key of ["profile", "overview", "eligibility", "gail", "bihar"]) queryClient.invalidateQueries({ queryKey: [key] });
    },
  });
}

export function useSaveConfig() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      request<{ saved: Config; path: string }>("/api/config", { method: "PUT", body: JSON.stringify(body) }),
    onSuccess: () => {
      for (const key of ["config", "overview"]) queryClient.invalidateQueries({ queryKey: [key] });
    },
  });
}

export const pdfUrl = (filename: string) => apiUrl(`/api/pdf/${encodeURIComponent(filename)}`);

// ------------------------------------------------------------ GAIL (additive)

export type GailJobName = "gail_listing" | "gail_details" | "gail_documents" | "gail_pdf_text" | "gail_info" | "gail_matcher";
export type GailRunning = Partial<Record<GailJobName, RunInfo>>;

/** Pipeline order and plain-language names of the GAIL steps. */
export const GAIL_STEPS: { job: GailJobName; label: string }[] = [
  { job: "gail_listing", label: "Crawl GAIL listing" },
  { job: "gail_details", label: "Fetch tender details" },
  { job: "gail_documents", label: "Download documents" },
  { job: "gail_pdf_text", label: "Extract PDF text" },
  { job: "gail_info", label: "Extract tender information" },
  { job: "gail_matcher", label: "Match with company profile" },
];

export interface GailStatus {
  completed?: Record<string, JobCompletion>;
  configured: boolean;
  gailRoot: string | null;
  pythonFound: boolean;
  scriptsFound: Record<string, boolean>;
  running: GailRunning;
  outputs: Record<string, { exists: boolean; run_timestamp: string | null }>;
  matcherReport: { exists: boolean; generated_at: string | null };
}

export interface GailDocument {
  label?: string | null;
  category: "tender" | "corrigenda";
  filename?: string | null;
  available: boolean;
  url?: string;
}

export interface GailTender {
  tender_id: string;
  reference_no: string | null;
  subject: string | null;
  tender_type: string | null;
  tender_category: string | null;
  product_category: string | null;
  location: string | null;
  publication_date: string | null;
  closing_date: string | null;
  opening_date: string | null;
  pre_bid_date: string | null;
  corrigendum_count: number;
  documents: GailDocument[];
  also_on_gem: boolean;
}

export interface GailTendersData {
  exists: boolean;
  run_timestamp: string | null;
  tenders: GailTender[];
  warnings: string[];
}

export interface GailCorrigendum {
  seq?: number | null;
  date_raw?: string | null;
  date_iso?: string | null;
  subject?: string | null;
  documents?: GailDocument[];
}

export interface GailEvidenceItem {
  page_number?: number;
  evidence?: string;
  document?: string | null;
  document_category?: string | null;
  [key: string]: unknown;
}

/** GAIL-only keys that gail_matcher.py adds to each result. */
export interface GailExtras {
  source?: string;
  gail_tender_id?: string;
  gail_reference_no?: string | null;
  gail_documents?: GailDocument[];
  gail_corrigenda?: GailCorrigendum[];
  gail_evidence?: Record<string, GailEvidenceItem[]>;
  also_on_gem?: boolean;
}

/** Job status; polls every 3 s only while a GAIL job is running. */
export function useGailStatus() {
  return useQuery({
    queryKey: ["gail", "status"],
    queryFn: () => request<GailStatus>("/api/gail/status"),
    refetchInterval: (query) => (Object.keys(query.state.data?.running ?? {}).length > 0 ? 3_000 : false),
  });
}

export const useGailTenders = () =>
  useQuery({ queryKey: ["gail", "tenders"], queryFn: () => request<GailTendersData>("/api/gail/tenders") });

export const useGailEligibility = () =>
  useQuery({ queryKey: ["gail", "eligibility"], queryFn: () => request<EligibilityData>("/api/gail/eligibility") });

export const useGailLog = (name: GailJobName, live: boolean) =>
  useQuery({
    queryKey: ["gail", "log", name],
    queryFn: () => request<LogData>(`/api/gail/logs/${name}`),
    refetchInterval: live ? 10_000 : false,
  });

export function useRunGailJob() {
  const queryClient = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationFn: (job: GailJobName) => request<{ message: string; running: GailRunning }>(`/api/gail/run/${job}`, { method: "POST" }),
    onSuccess: (data) => {
      queryClient.setQueryData(["gail", "status"], (previous: GailStatus | undefined) => ({ ...previous, running: data.running }));
      queryClient.invalidateQueries({ queryKey: ["gail", "status"] });
      toast.push({ tone: "success", title: data.message });
    },
    onError: (error) => toast.push({ tone: "error", title: error.message }),
  });
}

export function useRunGailPipeline() {
  const queryClient = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationFn: () => request<{ message: string; running: GailRunning }>("/api/gail/run-pipeline", { method: "POST" }),
    onSuccess: (data) => {
      queryClient.setQueryData(["gail", "status"], (previous: GailStatus | undefined) => ({ ...previous, running: data.running }));
      queryClient.invalidateQueries({ queryKey: ["gail", "status"] });
      toast.push({ tone: "success", title: data.message });
    },
    onError: (error) => toast.push({ tone: "error", title: error.message }),
  });
}

/** The names used in the GAIL integration brief. */
export const runGailJob = useRunGailJob;
export const runGailPipeline = useRunGailPipeline;

/** When a GAIL job finishes, reload only the gail* data queries (never GeM's). */
export function useReloadGailWhenJobsFinish() {
  const status = useGailStatus();
  const queryClient = useQueryClient();
  const previous = useRef<Set<string>>(new Set());
  useEffect(() => {
    if (!status.data) return;
    const now = new Set(Object.keys(status.data.running));
    const finished = [...previous.current].some((job) => !now.has(job));
    previous.current = now;
    if (finished) queryClient.invalidateQueries({ predicate: (query) => query.queryKey[0] === "gail" && query.queryKey[1] !== "status" });
  }, [status.data, queryClient]);
}

export const gailDocumentUrl = (tenderId: string, category: string, filename: string) =>
  apiUrl(`/api/gail/document/${encodeURIComponent(tenderId)}/${category}/${encodeURIComponent(filename)}`);

// ------------------------------------------------------------ Bihar (additive)

export type BiharJobName = "bihar_listing" | "bihar_details" | "bihar_matcher";
export type BiharRunning = Partial<Record<BiharJobName, RunInfo>>;

/** Pipeline order and plain-language names of the Bihar steps. */
export const BIHAR_STEPS: { job: BiharJobName; label: string }[] = [
  { job: "bihar_listing", label: "Crawl Bihar listing (keywords)" },
  { job: "bihar_details", label: "Extract tender details" },
  { job: "bihar_matcher", label: "Match with company profile" },
];

export interface BiharStatus {
  completed?: Record<string, JobCompletion>;
  configured: boolean;
  biharRoot: string | null;
  pythonFound: boolean;
  scriptsFound: Record<string, boolean>;
  running: BiharRunning;
  outputs: Record<string, { exists: boolean; run_timestamp: string | null }>;
  matcherReport: { exists: boolean; generated_at: string | null };
}

export interface BiharTender {
  tender_id: string;
  bid_id: string;
  reference_no: string | null;
  subject: string | null;
  department: string | null;
  organisation: string | null;
  published_at: string | null;
  submission_deadline: string | null;
  bid_open_at: string | null;
  estimated_value_inr: number | null;
  emd_amount: string | null;
  matched_keywords: string[];
  attachments: string[];
  detail_url: string | null;
}

export interface BiharTendersData {
  exists: boolean;
  run_timestamp: string | null;
  keywords: string[];
  tenders: BiharTender[];
  warnings: string[];
}

/** Bihar-only keys that bihar_matcher.py adds to each result. */
export interface BiharExtras {
  source?: string;
  bihar_tender_id?: string;
  bihar_reference_no?: string | null;
  bihar_department?: string | null;
  bihar_organisation?: string | null;
  bihar_matched_keywords?: string[];
  bihar_attachments?: { label: string; filename: string }[];
  bihar_payments?: Record<string, unknown>[];
  bihar_published_at?: string | null;
  bihar_submission_deadline?: string | null;
}

/** Job status; polls every 3 s only while a Bihar job is running. */
export function useBiharStatus() {
  return useQuery({
    queryKey: ["bihar", "status"],
    queryFn: () => request<BiharStatus>("/api/bihar/status"),
    refetchInterval: (query) => (Object.keys(query.state.data?.running ?? {}).length > 0 ? 3_000 : false),
  });
}

export const useBiharTenders = () =>
  useQuery({ queryKey: ["bihar", "tenders"], queryFn: () => request<BiharTendersData>("/api/bihar/tenders") });

export const useBiharEligibility = () =>
  useQuery({ queryKey: ["bihar", "eligibility"], queryFn: () => request<EligibilityData>("/api/bihar/eligibility") });

export const useBiharLog = (name: BiharJobName, live: boolean) =>
  useQuery({
    queryKey: ["bihar", "log", name],
    queryFn: () => request<LogData>(`/api/bihar/logs/${name}`),
    refetchInterval: live ? 10_000 : false,
  });

export function useRunBiharJob() {
  const queryClient = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationFn: (job: BiharJobName) => request<{ message: string; running: BiharRunning }>(`/api/bihar/run/${job}`, { method: "POST" }),
    onSuccess: (data) => {
      queryClient.setQueryData(["bihar", "status"], (previous: BiharStatus | undefined) => ({ ...previous, running: data.running }));
      queryClient.invalidateQueries({ queryKey: ["bihar", "status"] });
      toast.push({ tone: "success", title: data.message });
    },
    onError: (error) => toast.push({ tone: "error", title: error.message }),
  });
}

export function useRunBiharPipeline() {
  const queryClient = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationFn: () => request<{ message: string; running: BiharRunning }>("/api/bihar/run-pipeline", { method: "POST" }),
    onSuccess: (data) => {
      queryClient.setQueryData(["bihar", "status"], (previous: BiharStatus | undefined) => ({ ...previous, running: data.running }));
      queryClient.invalidateQueries({ queryKey: ["bihar", "status"] });
      toast.push({ tone: "success", title: data.message });
    },
    onError: (error) => toast.push({ tone: "error", title: error.message }),
  });
}

/** When a Bihar job finishes, reload only the bihar* data queries (never GeM's or GAIL's). */
export function useReloadBiharWhenJobsFinish() {
  const status = useBiharStatus();
  const queryClient = useQueryClient();
  const previous = useRef<Set<string>>(new Set());
  useEffect(() => {
    if (!status.data) return;
    const now = new Set(Object.keys(status.data.running));
    const finished = [...previous.current].some((job) => !now.has(job));
    previous.current = now;
    if (finished) queryClient.invalidateQueries({ predicate: (query) => query.queryKey[0] === "bihar" && query.queryKey[1] !== "status" });
  }, [status.data, queryClient]);
}
