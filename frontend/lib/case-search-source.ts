import {
  apiBaseUrl,
  type CaseSearchHit,
  type CaseSearchResult,
  type CaseSearchSource
} from "./api";

function sameSegment(actual: CaseSearchSource["primary"], expected: CaseSearchSource["primary"]) {
  return (
    actual.id === expected.id &&
    actual.sequence === expected.sequence &&
    actual.page_number === expected.page_number &&
    actual.section === expected.section &&
    actual.segment_type === expected.segment_type &&
    actual.character_start === expected.character_start &&
    actual.character_end === expected.character_end &&
    actual.text === expected.text
  );
}

export async function loadCaseSearchSource(
  result: CaseSearchResult,
  hit: CaseSearchHit,
  signal?: AbortSignal
): Promise<CaseSearchSource> {
  if (
    !result.hits.some(
      (candidate) =>
        candidate.segment_id === hit.segment_id &&
        candidate.document_id === hit.document_id &&
        candidate.document_version_id === hit.document_version_id
    )
  )
    throw new Error("A forrás nem a rögzített találathoz tartozik.");
  const response = await fetch(
    `${apiBaseUrl}/api/case-packages/${encodeURIComponent(result.case_package_id)}/searches/${encodeURIComponent(result.id)}/hits/${encodeURIComponent(hit.segment_id)}/source`,
    { signal }
  );
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new Error(
      typeof data?.detail === "string"
        ? data.detail
        : (data?.detail?.message ?? `Sikertelen forrásmegnyitás (${response.status}).`)
    );
  }
  const data: CaseSearchSource = await response.json();
  const primary = hit.context_segments.find((segment) => segment.id === hit.segment_id);
  const context = hit.context_segments.filter((segment) => segment.id !== hit.segment_id);
  if (
    data.search_id !== result.id ||
    data.case_package_id !== result.case_package_id ||
    data.document_id !== hit.document_id ||
    data.document_version_id !== hit.document_version_id ||
    data.original_filename !== hit.original_filename ||
    data.version !== hit.version ||
    data.role !== hit.role ||
    !primary ||
    !data.primary ||
    !sameSegment(data.primary, primary) ||
    data.primary.page_number !== hit.page_number ||
    data.primary.text !== hit.source_text ||
    data.primary.character_start !== hit.character_start ||
    data.primary.character_end !== hit.character_end ||
    !Array.isArray(data.context_segments) ||
    data.context_segments.length !== context.length ||
    !data.context_segments.every((segment, index) => sameSegment(segment, context[index]))
  )
    throw new Error("A forrás nem a rögzített találathoz tartozik.");
  return data;
}
