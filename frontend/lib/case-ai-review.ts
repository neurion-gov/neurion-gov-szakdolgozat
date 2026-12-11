import type { CaseEvidenceResult, CaseEvidenceSource } from "./case-evidence";
import type { CaseSearchMember } from "./api";

export type ReviewBinding = {
  case_package_id: string;
  session_id: string;
  result_sha256: string;
  package_sha256: string | null;
  scope_sha256: string | null;
  members: CaseSearchMember[];
};
type Ref = { source_id: string };
export type AIReviewProposal = {
  review_input_sha256: string;
  claim_reviews: Array<{
    fact_id: string;
    support_judgment: "SUPPORTED" | "PARTIAL" | "CONTRADICTED" | "NOT_ESTABLISHED" | "UNCERTAIN";
    explanation: string;
    uncertainty: string | null;
    source_citations: Ref[];
    concerns: Array<{
      category:
        | "PROPOSAL_AS_ADOPTED"
        | "AMOUNT_ROLE_CHANGED"
        | "DATE_ROLE_CHANGED"
        | "DUPLICATION"
        | "OTHER";
      explanation: string;
      uncertainty: string | null;
      related_fact_ids: string[];
      source_citations: Ref[];
    }>;
  }>;
  question_parts: Array<{
    part_id: string;
    question_start: number;
    question_end: number;
    coverage_judgment: "ADDRESSED" | "PARTIAL" | "UNANSWERED" | "UNCERTAIN";
    explanation: string;
    uncertainty: string | null;
    related_fact_ids: string[];
    source_citations: Ref[];
  }>;
};
export type CaseAIReviewRecord = {
  format_version: "case_evidence_ai_review_v1";
  review_id: string;
  binding: ReviewBinding;
  recorded_at: string;
  completed_at?: string | null;
  duration_ms?: number | null;
  outcome: string;
  error: string | null;
  review_input_sha256: string | null;
  analyzer_request_sha256: string | null;
  request_metadata: {
    prompt_version?: string;
    request_sha256?: string;
    raw_response_sha256?: string;
    model?: string;
    think?: boolean | null;
    transport_origin?: "SUBSTITUTED_HTTP" | "OPENAI_API";
    profile_sha256?: string;
    response_id?: string;
    returned_model?: string;
    finish_reason?: string;
    context_cost_estimate?: {
      estimated_input_tokens: number;
      reserved_output_tokens: number;
      context_tokens: number;
      estimated_cost_usd: string;
      reservation_usd: string;
      provider_runtime_verified: false;
    };
    usage?: {
      input_tokens?: number | null;
      output_tokens?: number | null;
      prompt_tokens?: number | null;
      completion_tokens?: number | null;
      total_tokens?: number | null;
    };
  };
  calls: {
    search: number;
    provider: number;
    generation: number;
    retry: number;
    fallback: number;
    http_fixture?: number;
  };
  proposal: AIReviewProposal | null;
  sources: Record<string, CaseEvidenceSource>;
  mode: "mock" | "ollama" | "openai";
  proposal_origin: "MOCK_PLACEHOLDER" | "SUBSTITUTED_SYNTHETIC_FIXTURE" | "MODEL_OUTPUT";
  status: "DRAFT";
  human_review_required: true;
  human_review: null;
  semantic_support_verified: false;
  calculation_eligible: false;
};
export type CaseAIReviewContext = {
  original: CaseEvidenceResult;
  binding: ReviewBinding;
  records: CaseAIReviewRecord[];
};
