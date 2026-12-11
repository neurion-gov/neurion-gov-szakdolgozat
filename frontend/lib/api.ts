export const apiBaseUrl =
  process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/$/, "") ?? "http://127.0.0.1:8000";

export type DocumentChoice = {
  id: string;
  original_filename: string;
  versions: Array<{ id: string; version: number; extraction_status: string }>;
};

export type DocumentRole = "proposal" | "attachment" | "decision" | "contract" | "background";

export type CasePackageSummary = {
  id: string;
  name: string;
  revision: number;
  created_at: string;
  updated_at: string;
};

export type CasePackageDeletion = { id: string; deleted: true };

export type CaseSearchMember = {
  member_id: string;
  document_id: string | null;
  document_version_id: string;
  original_filename: string | null;
  version: number | null;
  role: DocumentRole;
  origin: "manual_local_user";
  extraction_status: string | null;
  status: "SEARCHED" | "UNAVAILABLE";
  error_code: string | null;
  message: string | null;
  searched_segment_count: number;
  matched_segment_count: number;
};

export type CaseSearchHit = {
  document_id: string;
  document_version_id: string;
  segment_id: string;
  sequence: number;
  page_number: number | null;
  section: string | null;
  character_start: number;
  character_end: number;
  source_text: string;
  matches: Array<{
    term: string;
    source_id: string;
    source_start: number;
    source_end: number;
    document_start: number;
    document_end: number;
    source_excerpt: string;
  }>;
  context_segments: DocumentContent["segments"];
  rank: number;
  score: number;
  member_id: string;
  original_filename: string;
  version: number;
  role: DocumentRole;
  role_origin: "manual_local_user";
};

export type QuestionSearchPlan = {
  version: "case_question_lexical_plan_v1" | "case_question_lexical_plan_v2";
  original_question: string;
  question_sha256: string;
  tokens: Array<{
    text: string;
    normalized: string;
    start: number;
    end: number;
    action: "KEEP" | "FUNCTION_WORD" | "DUPLICATE";
  }>;
  generated_query: string;
  query_override: string | null;
  effective_query: string | null;
  status: "READY" | "NEEDS_CLARIFICATION";
  messages: string[];
  search_mode: "all_terms" | "any_term";
  limit: number;
  plan_sha256: string;
};

export type CaseSearchResult = {
  id: string;
  case_package_id: string;
  package_name: string;
  package_revision: number;
  created_at: string;
  query: string;
  terms: string[];
  search_mode: "all_terms" | "any_term";
  retrieval_version: string;
  package_retrieval_version: "case_package_lexical_v1";
  ranking_rule: string;
  scope_sha256: string;
  members: CaseSearchMember[];
  scope_status: "EMPTY_PACKAGE" | "COMPLETE_SCOPE" | "PARTIAL_SCOPE" | "NO_SEARCHABLE_SOURCES";
  outcome: "EMPTY_PACKAGE" | "NO_SEARCHABLE_SOURCES" | "MATCHES" | "NO_MATCH_IN_QUERY";
  searched_version_count: number;
  searched_segment_count: number;
  total_hits: number;
  limit: number;
  has_more: boolean;
  hits: CaseSearchHit[];
  semantic_support_verified: false;
  approval_verified: false;
  question_plan?: QuestionSearchPlan;
};

export type CaseSearchSummary = Pick<
  CaseSearchResult,
  | "id"
  | "package_name"
  | "package_revision"
  | "created_at"
  | "query"
  | "search_mode"
  | "outcome"
  | "scope_status"
  | "total_hits"
>;

export type CaseSearchSource = {
  search_id: string;
  case_package_id: string;
  document_id: string;
  document_version_id: string;
  original_filename: string;
  version: number;
  role: DocumentRole;
  primary: DocumentContent["segments"][number];
  context_segments: DocumentContent["segments"];
};

export type CasePackageMember = {
  id: string;
  document_id: string;
  document_version_id: string;
  original_filename: string;
  version: number;
  extraction_status: string;
  role: DocumentRole;
  origin: "manual_local_user";
  added_at: string;
};

export type CasePackage = CasePackageSummary & {
  members: CasePackageMember[];
  relations: Array<{
    id: string;
    decision_member_id: string;
    proposal_member_id: string;
    note: string;
    origin: "manual_local_user";
    relation_type: "decision_concerns_proposal";
    approval_verified: false;
    created_at: string;
  }>;
  audit_history: Array<{
    id: string;
    event_type: string;
    created_at: string;
    context: Record<string, unknown>;
  }>;
  search_scope: "selected_document_version_only";
  approval_verified: false;
};

export type EvidenceSource = {
  source_id: string;
  segment_id: string;
  exact_text: string;
  page_number: number | null;
  source_start: number;
  source_end: number;
  document_start: number;
  document_end: number;
};

export type MockEvidenceResult = {
  mode: "mock";
  outcome: string;
  analysis: AnalysisRun;
  package: {
    status: string;
    search: {
      document_id: string;
      document_version_id: string;
      query: string;
      search_mode: "all_terms" | "any_term";
      retrieval_version: string;
      total_hits: number;
      has_more: boolean;
    };
    selected_hits: Array<{
      rank: number;
      score: number;
      primary_source_id: string;
      context_source_ids: string[];
    }>;
    omitted_hits: Array<{ rank: number; reason: string }>;
    sources: EvidenceSource[];
  } | null;
  human_review_required: true;
  semantic_support_verified: false;
  calculation_eligible: false;
};

export type EvidenceSessionResult = Omit<MockEvidenceResult, "mode" | "analysis"> & {
  mode: "mock" | "ollama";
  analysis: AnalysisRun | null;
  request_id: string;
  question: string;
  search_query: string;
  search_mode?: "all_terms" | "any_term";
  document_id: string;
  document_version_id: string;
  error?: string;
};

export type DocumentSummary = {
  id: string;
  original_filename: string;
  document_type: string;
  mime_type: string;
  file_size: number;
  sha256: string;
  storage_key: string;
  uploaded_at: string;
  processing_status: string;
  extraction_status: string;
  page_count: number | null;
  character_count: number;
  version: number;
  source_type: string;
  latest_version: {
    id: string;
    version: number;
    extraction_status: string;
    page_count: number | null;
    character_count: number;
    parser_name: string | null;
    parser_version: string | null;
    extraction_duration_ms: number | null;
    error_message: string | null;
    created_at: string;
  } | null;
};

export type DocumentContent = {
  document_id: string;
  document_version_id: string;
  extraction_status: string;
  page_count: number | null;
  character_count: number;
  segments: Array<{
    id: string;
    sequence: number;
    page_number: number | null;
    section: string | null;
    segment_type: string;
    text: string;
    character_start: number;
    character_end: number;
  }>;
};

export type FactCitation = {
  id: string;
  segment_id: string;
  document_id: string;
  document_version_id: string;
  page_number: number | null;
  section: string | null;
  source_start: number;
  source_end: number;
  source_excerpt: string;
};

export type ExtractedFact = {
  id: string;
  analysis_run_id: string;
  category: string;
  statement: string;
  normalized_value: string | null;
  value_type: string | null;
  confidence: number;
  status: string;
  created_at: string;
  citations: FactCitation[];
};

export type GapFindingCitation = FactCitation;

export type GapFinding = {
  id: string;
  analysis_run_id: string;
  category: string;
  title: string;
  description: string;
  severity: string;
  evidence_type: string;
  related_fact_ids: string[];
  absence_basis: {
    checked_categories: string[];
    checked_segments_count: number;
    reason: string;
  } | null;
  confidence: number;
  status: string;
  created_at: string;
  citations: GapFindingCitation[];
};

export type ConsistencyFindingCitation = FactCitation & {
  citation_role: "claim_a" | "claim_b";
};

export type ConsistencyFinding = {
  id: string;
  analysis_run_id: string;
  category: string;
  summary: string;
  claim_a: string;
  claim_b: string;
  explanation: string;
  confidence: number;
  severity: string;
  status: string;
  created_at: string;
  citations: ConsistencyFindingCitation[];
};

export type FinancialItemCitation = FactCitation;

export type FinancialItem = {
  id: string;
  analysis_run_id: string;
  statement: string;
  financial_subject: string | null;
  amount: string | null;
  currency: string;
  vat_basis: string;
  amount_type: string;
  period: string;
  fiscal_year: number | null;
  funding_source: string | null;
  confidence: number;
  status: string;
  created_at: string;
  citations: FinancialItemCitation[];
};

export type FinancialFindingCitation = FactCitation;

export type FinancialFinding = {
  id: string;
  analysis_run_id: string;
  category: string;
  title: string;
  description: string;
  severity: string;
  evidence_type: string;
  related_financial_item_ids: string[];
  absence_basis: {
    checked_categories: string[];
    checked_segments_count: number;
    reason: string;
  } | null;
  confidence: number;
  status: string;
  created_at: string;
  citations: FinancialFindingCitation[];
};

export type FinancialReviewQuestionCitation = FactCitation;

export type FinancialReviewQuestion = {
  id: string;
  analysis_run_id: string;
  question: string;
  rationale: string;
  priority: string;
  related_financial_item_ids: string[];
  confidence: number;
  status: string;
  created_at: string;
  citations: FinancialReviewQuestionCitation[];
};

export type HumanReview = {
  id: string;
  analysis_run_id: string;
  target_type: string;
  target_id: string;
  review_status: "UNREVIEWED" | "APPROVED" | "REJECTED" | "EDITED" | string;
  reviewer_id: string | null;
  note: string | null;
  edited_payload: Record<string, unknown> | null;
  created_at: string;
};

export type AnalysisRun = {
  id: string;
  document_id: string;
  document_version_id: string;
  analysis_type: string;
  status: string;
  provider: string;
  model: string;
  workflow_version: string;
  prompt_version: string;
  output_schema_version: string;
  settings_snapshot: Record<string, unknown> | null;
  started_at: string;
  completed_at: string | null;
  error_code: string | null;
  error_message: string | null;
  duration_ms: number | null;
  fact_count: number;
  gap_count: number;
  consistency_count: number;
  financial_item_count: number;
  financial_finding_count: number;
  financial_question_count: number;
  valid_citation_count: number;
  invalid_citation_count: number;
  ai_calls: Array<{
    id: string;
    provider: string;
    model: string;
    prompt_version: string;
    batch_sequence: number;
    started_at: string;
    completed_at: string | null;
    latency_ms: number | null;
    input_tokens: number | null;
    output_tokens: number | null;
    total_tokens: number | null;
    estimated_cost: number | null;
    status: string;
    error_code: string | null;
  }>;
  facts: ExtractedFact[];
  gap_findings: GapFinding[];
  consistency_findings: ConsistencyFinding[];
  financial_items: FinancialItem[];
  financial_findings: FinancialFinding[];
  financial_review_questions: FinancialReviewQuestion[];
  human_reviews: HumanReview[];
};
