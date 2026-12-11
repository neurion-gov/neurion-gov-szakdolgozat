import type { CaseSearchResult, DocumentRole } from "./api";

export type CaseEvidenceSource = {
  source_id: string;
  document_id: string;
  document_version_id: string;
  segment_id: string;
  member_id: string;
  original_filename: string;
  version: number;
  role: DocumentRole;
  role_origin: "manual_local_user";
  page_number: number | null;
  section: string | null;
  sequence: number;
  segment_type: string;
  source_start: number;
  source_end: number;
  document_start: number;
  document_end: number;
  exact_text: string;
};

export type CaseEvidenceResult = {
  result_version: "case_evidence_session_v1";
  request_id: string;
  case_package_id: string;
  question: string;
  search_query: string;
  search_mode: "all_terms" | "any_term";
  mode: "mock" | "ollama" | "openai";
  created_at: string;
  outcome: string;
  error: string | null;
  search: CaseSearchResult | null;
  package: {
    package_version: "case_source_evidence_package_v1";
    status: string;
    max_bytes: number;
    selected_hits: Array<{ input_position: number; primary_source_id: string }>;
    omitted_hits: Array<{
      input_position: number;
      rank: number;
      score: number;
      segment_id: string;
      reason: string;
    }>;
    sources: CaseEvidenceSource[];
  } | null;
  package_sha256: string | null;
  request_metadata: {
    prompt_version?: string;
    sha256?: string;
    byte_size?: number;
    model?: string;
    transport_origin?: "SUBSTITUTED_HTTP" | "OPENAI_API";
    response_id?: string;
    returned_model?: string;
    finish_reason?: string;
    context_cost_estimate?: {
      estimated_cost_usd: string;
      reservation_usd: string;
      provider_runtime_verified: false;
    };
  };
  claims: Array<{
    fact_id: string;
    statement: string;
    category?: string;
    normalized_value?: string | null;
    value_type?: string | null;
    confidence?: number;
    status: "DRAFT";
    source_citations: CaseEvidenceSource[];
  }>;
  calls: {
    search: number;
    provider: number;
    generation: number;
    retry: number;
    fallback: number;
    http_fixture?: number;
  };
  duration_ms: number;
  status: "DRAFT";
  human_review_required: true;
  semantic_support_verified: false;
  calculation_eligible: false;
};

export type OpenAIProfileStatus = {
  ready: boolean;
  message: string;
  model?: string;
  purpose?: "live" | "synthetic_fixture";
  profile_sha256?: string;
  per_request_limit_usd?: string;
  total_limit_usd?: string;
  reserved_total_usd?: string;
};

export type CaseEvidenceHistory = Pick<
  CaseEvidenceResult,
  "request_id" | "question" | "search_query" | "mode" | "outcome" | "created_at"
>;

type Claim = CaseEvidenceResult["claims"][number];
export type CaseEvidenceClaimGroup = { claim: Claim; factIds: string[] };

function exactJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(exactJson).join(",")}]`;
  if (value !== null && typeof value === "object")
    return `{${Object.entries(value)
      .sort(([left], [right]) => (left < right ? -1 : left > right ? 1 : 0))
      .map(([key, item]) => `${JSON.stringify(key)}:${exactJson(item)}`)
      .join(",")}}`;
  return JSON.stringify(value) ?? "undefined";
}

export function groupCaseEvidenceClaims(claims: Claim[]): CaseEvidenceClaimGroup[] {
  const groups = new Map<string, CaseEvidenceClaimGroup>();
  for (const claim of claims) {
    // Presentation only: compare every field and the complete ordered evidence, except the fact ID.
    const { fact_id, ...content } = claim;
    const key = exactJson(content);
    const group = groups.get(key);
    if (group) group.factIds.push(fact_id);
    else groups.set(key, { claim, factIds: [fact_id] });
  }
  return [...groups.values()];
}

export function caseEvidenceOutcome(outcome: string) {
  if (outcome === "BLOCKED_EMPTY_PACKAGE") return "Az ügycsomag üres.";
  if (outcome === "BLOCKED_NO_SEARCHABLE_SOURCES") return "Nincs kereshető iratverzió.";
  if (outcome === "BLOCKED_NO_SEARCH_HITS") return "Nincs találat ebben a keresésben.";
  if (outcome === "BLOCKED_NO_SOURCES_FIT") return "Egyik találat sem fér a bizonyítékcsomagba.";
  if (outcome === "FAILED_output_limit_exceeded") return "Csonkolt válasz: kimeneti korlát.";
  if (outcome.startsWith("FAILED_")) return "Hibás vagy elutasított válasz.";
  if (outcome.startsWith("BLOCKED_")) return "Futás blokkolva.";
  if (outcome === "SUCCEEDED_EMPTY_MODEL_RESULT") return "Nem érkezett válaszállítás.";
  return "DRAFT válaszállítások";
}
