import type { CaseEvidenceResult } from "./case-evidence";

export type CLIReplay = {
  format_version: "openai_cli_replay_v1";
  read_only: true;
  origin: "SAVED_OPENAI_CLI_CONTINUATION";
  replay_id: string;
  source_search_id: string;
  frozen_manifest_sha256: string;
  result_sha256: string;
  request_sha256: string;
  result: CaseEvidenceResult;
};

export type CLIReplaySummary = Pick<CLIReplay, "replay_id"> &
  Pick<CaseEvidenceResult, "question" | "created_at" | "outcome">;
