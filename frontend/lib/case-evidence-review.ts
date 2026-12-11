import type { CaseEvidenceResult, CaseEvidenceSource } from "./case-evidence";
import type { CaseSearchResult } from "./api";

export type ReviewDecision = "ACCEPTED" | "REJECTED" | "REVIEW_REQUIRED";
export type ReviewReference = { source_id: string; document_version_id: string };
export type ClaimHumanReview = {
  fact_id: string;
  decision: ReviewDecision;
  rationale: string;
  corrected_text: string | null;
  origin?: "HUMAN_REVIEW";
};
export type HumanAddition = {
  addition_id: string;
  statement: string;
  source_references: ReviewReference[];
  origin?: "HUMAN_ADDITION";
};
export type ReviewDraft = {
  overall_decision: ReviewDecision | null;
  overall_rationale: string;
  claim_reviews: ClaimHumanReview[];
  human_additions: HumanAddition[];
};
export type ReviewBinding = {
  case_package_id: string;
  session_id: string;
  result_sha256: string;
  package_sha256: string | null;
  scope_sha256: string | null;
  members: CaseSearchResult["members"];
};
export type HumanReviewRecord = {
  format_version: "case_evidence_human_review_v1";
  submission_id: string;
  revision: number;
  binding: ReviewBinding;
  recorded_at: string;
  reviewer_id: null;
  recording_method: "local_review_form_submission";
  request_sha256: string;
  previous_record_sha256: string | null;
  review: ReviewDraft;
  addition_sources: Record<string, CaseEvidenceSource[]>;
  model_status: "DRAFT";
  calculation_eligible: false;
  semantic_support_verified: false;
};
export type ReviewContext = {
  result: CaseEvidenceResult;
  binding: ReviewBinding;
  records: HumanReviewRecord[];
};
export const reviewDecisionLabels: Record<ReviewDecision, string> = {
  ACCEPTED: "Elfogadva",
  REJECTED: "Elutasítva",
  REVIEW_REQUIRED: "További ellenőrzés"
};
export function emptyReview(): ReviewDraft {
  return { overall_decision: null, overall_rationale: "", claim_reviews: [], human_additions: [] };
}
export function sameSource(left: CaseEvidenceSource, right: CaseEvidenceSource) {
  return (
    Object.keys(left).length === Object.keys(right).length &&
    Object.entries(left).every(([key, value]) => right[key as keyof CaseEvidenceSource] === value)
  );
}
