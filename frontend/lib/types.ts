export type ResearchJobStatus =
  | "queued"
  | "running"
  | "completed"
  | "failed"
  | "cancelled";

export type AgentPhaseStatus = "pending" | "running" | "completed" | "failed";

export type AgentName = "researcher" | "writer" | "reviewer";

export interface HealthResponse {
  status: "ok";
  service: string;
  model: string;
  config_ready: boolean;
  active_jobs: number;
}

export interface ResearchCreateResponse {
  research_id: string;
  topic: string;
  status: ResearchJobStatus;
  created_at: string;
  max_revisions: number;
}

export interface ResearchSource {
  title: string;
  url: string;
  content: string;
  score: number;
}

export interface ReviewHistoryEntry {
  revision_number: number;
  score: number;
  decision: "APPROVED" | "NEEDS_REVISION";
  factual_consistency: string;
  citation_coverage: string;
  relevance: string;
  completeness: string;
  clarity: string;
  unsupported_claims: string;
  strengths: string[];
  weaknesses: string[];
  suggested_improvements: string[];
  revision_feedback: string;
  citation_coverage_percent: number;
}

export interface SourceValidationSummary {
  total_sources: number;
  valid_urls: string[];
  empty_url_indices: number[];
  malformed_urls: string[];
  duplicate_url_count: number;
  all_urls_valid: boolean;
}

export interface CitationValidationSummary {
  source_validation: SourceValidationSummary;
  cited_source_urls: string[];
  uncited_source_urls: string[];
  unmatched_report_urls: string[];
  has_references_section: boolean;
  citation_coverage: number;
  citation_coverage_percent: number;
  disclaimer: string;
}

export interface ResearchStatusResponse {
  research_id: string;
  topic: string;
  status: ResearchJobStatus;
  current_agent: AgentName | null;
  agent_states: Record<AgentName, AgentPhaseStatus>;
  source_count: number;
  revision_count: number;
  max_revisions: number;
  latest_score: number | null;
  latest_decision: string | null;
  final_status: string | null;
  error: string | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
  events_count: number;
}

export interface ResearchResultResponse {
  research_id: string;
  topic: string;
  status: ResearchJobStatus;
  sources: ResearchSource[];
  report: string;
  review: string;
  approved: boolean;
  final_status: "APPROVED" | "NEEDS_REVISION" | string;
  revision_count: number;
  max_revisions: number;
  latest_score: number | null;
  review_history: ReviewHistoryEntry[];
  source_validation: CitationValidationSummary | null;
  created_at: string;
  completed_at: string | null;
}

export interface ResearchEvent {
  id: number;
  research_id: string;
  event_type: string;
  timestamp: string;
  status: ResearchJobStatus;
  message: string;
  metadata: Record<string, unknown>;
}

export interface SessionHistoryItem {
  research_id: string;
  topic: string;
  created_at: string;
  status: ResearchJobStatus;
  final_status?: string | null;
  latest_score?: number | null;
}
