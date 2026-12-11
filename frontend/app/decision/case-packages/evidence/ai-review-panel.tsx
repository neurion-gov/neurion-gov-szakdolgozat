"use client";

import { useEffect, useRef, useState } from "react";
import { apiBaseUrl } from "../../../../lib/api";
import type { CaseEvidenceResult, OpenAIProfileStatus } from "../../../../lib/case-evidence";
import type { CaseAIReviewContext, CaseAIReviewRecord } from "../../../../lib/case-ai-review";
import { documentRoleLabels } from "../../../../lib/case-package-labels";
import styles from "./ai-review.module.css";

const judgments: Record<string, string> = {
  SUPPORTED: "Saját forrással támogatottnak jelölt",
  PARTIAL: "Részben támogatottnak jelölt",
  CONTRADICTED: "Ellentmondónak jelölt",
  NOT_ESTABLISHED: "Nem igazoltnak jelölt",
  UNCERTAIN: "Bizonytalan",
  ADDRESSED: "Megválaszoltnak jelölt",
  UNANSWERED: "Megválaszolatlannak jelölt",
  PROPOSAL_AS_ADOPTED: "Javaslatból döntésállítás",
  AMOUNT_ROLE_CHANGED: "Összegszerep megváltozása",
  DATE_ROLE_CHANGED: "Dátumszerep megváltozása",
  DUPLICATION: "Ismétlődés",
  OTHER: "Egyéb észrevétel"
};
const coverageJudgments: Record<string, string> = {
  ADDRESSED: "Megválaszoltnak jelölt",
  PARTIAL: "Részben megválaszoltnak jelölt",
  UNANSWERED: "Megválaszolatlannak jelölt",
  UNCERTAIN: "Bizonytalan lefedettség"
};
async function read<T>(response: Response): Promise<T> {
  const data = await response.json();
  if (!response.ok)
    throw new Error(
      typeof data.detail === "string" ? data.detail : "Az MI-ellenőrzés nem érhető el."
    );
  return data;
}
function Sources({
  record,
  ids
}: {
  record: CaseAIReviewRecord;
  ids: Array<{ source_id: string }>;
}) {
  return (
    <>
      {ids.map((ref) => {
        const s = record.sources[ref.source_id];
        return s ? (
          <details key={ref.source_id} className={styles.source}>
            <summary>
              {s.original_filename} · {s.version}. verzió ·{" "}
              {s.page_number === null ? "oldalszám nélkül" : `${s.page_number}. oldal`} ·{" "}
              {s.source_id}
            </summary>
            <p>
              {documentRoleLabels[s.role]} (kézi szerep) · {s.document_version_id}
            </p>
            <p>
              {s.segment_id} · [{s.document_start}, {s.document_end}) · az eredeti csomagból
              feloldva
            </p>
            <pre>{s.exact_text}</pre>
          </details>
        ) : (
          <p key={ref.source_id} role="alert">
            Nem feloldható forrás: {ref.source_id}
          </p>
        );
      })}
    </>
  );
}

export function AIReviewPanel({ result }: { result: CaseEvidenceResult }) {
  const [open, setOpen] = useState(false),
    [context, setContext] = useState<CaseAIReviewContext | null>(null);
  const [selected, setSelected] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [mode, setMode] = useState<"mock" | "ollama" | "openai">("mock");
  const [confirmLive, setConfirmLive] = useState(false);
  const [confirmOpenAI, setConfirmOpenAI] = useState(false);
  const [cloud, setCloud] = useState<{ root: string; profile: OpenAIProfileStatus } | null>(null);
  const epoch = useRef(0),
    active = useRef<AbortController | null>(null);
  const root = `${apiBaseUrl}/api/case-packages/${encodeURIComponent(result.case_package_id)}/evidence-sessions/${encodeURIComponent(result.request_id)}/ai-reviews`;
  const cloudProfile = cloud?.root === root ? cloud.profile : null;
  const currentContext = JSON.stringify(context?.original) === JSON.stringify(result);
  useEffect(() => {
    setConfirmOpenAI(false);
    setCloud(null);
    if (!open || mode !== "openai") return;
    const controller = new AbortController();
    let current = true;
    fetch(root + "/openai-profile", { signal: controller.signal })
      .then((response) => read<OpenAIProfileStatus>(response))
      .then((profile) => {
        if (current) setCloud({ root, profile });
      })
      .catch(() => {
        if (current)
          setCloud({
            root,
            profile: { ready: false, message: "Az ellenőrző OpenAI-profilja nem érhető el." }
          });
      });
    return () => {
      current = false;
      controller.abort();
    };
  }, [open, mode, root]);
  useEffect(() => {
    if (!open) return;
    const id = ++epoch.current,
      controller = new AbortController();
    setLoading(true);
    setError("");
    setContext(null);
    setSelected("");
    setBusy(false);
    setConfirmLive(false);
    setConfirmOpenAI(false);
    (async () => {
      const data = await read<CaseAIReviewContext>(
        await fetch(root, { signal: controller.signal })
      );
      if (id !== epoch.current) return;
      if (
        JSON.stringify(data.original) !== JSON.stringify(result) ||
        data.binding.case_package_id !== result.case_package_id ||
        data.binding.session_id !== result.request_id ||
        data.binding.package_sha256 !== result.package_sha256 ||
        data.records.some((r) => JSON.stringify(r.binding) !== JSON.stringify(data.binding))
      )
        throw new Error("Az ellenőrzés másik vagy megváltozott próbához tartozik.");
      setContext(data);
      setSelected(data.records[0]?.review_id ?? "");
    })()
      .catch((reason) => {
        if (id === epoch.current && !controller.signal.aborted) setError(reason.message);
      })
      .finally(() => {
        if (id === epoch.current) setLoading(false);
      });
    return () => {
      epoch.current++;
      controller.abort();
      active.current?.abort();
      active.current = null;
    };
  }, [open, root, result]);
  async function start() {
    if (
      !context ||
      !currentContext ||
      active.current ||
      busy ||
      loading ||
      (mode === "ollama" && !confirmLive) ||
      (mode === "openai" &&
        (!confirmOpenAI || !cloudProfile?.ready || !cloudProfile.profile_sha256))
    )
      return;
    const id = epoch.current,
      controller = new AbortController();
    const requestId = crypto.randomUUID();
    active.current = controller;
    setBusy(true);
    setError("");
    try {
      const record = await read<CaseAIReviewRecord>(
        await fetch(mode === "mock" ? root : `${root}/${mode}`, {
          method: "POST",
          signal: controller.signal,
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            request_id: requestId,
            expected_result_sha256: context.binding.result_sha256,
            ...(mode === "ollama" ? { confirm_live: true } : {}),
            ...(mode === "openai"
              ? {
                  confirm_openai: true,
                  expected_openai_profile_sha256: cloudProfile?.profile_sha256
                }
              : {})
          })
        })
      );
      if (id !== epoch.current) return;
      if (
        record.review_id !== requestId ||
        record.mode !== mode ||
        JSON.stringify(record.binding) !== JSON.stringify(context.binding)
      )
        throw new Error("Másik próba ellenőrzése érkezett.");
      setContext({ ...context, records: [record, ...context.records] });
      setSelected(record.review_id);
    } catch (reason) {
      if (id === epoch.current)
        setError(reason instanceof Error ? reason.message : "Hibás ellenőrző válasz.");
    } finally {
      if (id === epoch.current) {
        active.current = null;
        setBusy(false);
        setConfirmLive(false);
        setConfirmOpenAI(false);
      }
    }
  }
  const record =
    JSON.stringify(context?.original) === JSON.stringify(result)
      ? context?.records.find((r) => r.review_id === selected)
      : undefined;
  return (
    <section className={styles.panel} aria-label="Külön MI-ellenőrzési javaslat">
      <h2>
        MI-ellenőrzési javaslat · DRAFT ·{" "}
        {(record?.mode ?? mode) === "mock"
          ? "MOCK"
          : (record?.mode ?? mode) === "openai"
            ? "OPENAI"
            : "HELYI OLLAMA"}
      </h2>
      <p>
        Az eredeti választ nem módosítja. Nem emberi elfogadás, tartalmi bizonyítás vagy számítási
        jóváhagyás.
      </p>
      {!open ? (
        <button type="button" onClick={() => setOpen(true)}>
          MI-ellenőrzés megnyitása (Mock)
        </button>
      ) : (
        <>
          <label>
            Új ellenőrzés módja
            <select
              aria-label="MI-ellenőrzési mód"
              value={mode}
              disabled={loading}
              onChange={(event) => {
                epoch.current++;
                active.current?.abort();
                active.current = null;
                setBusy(false);
                setConfirmLive(false);
                setConfirmOpenAI(false);
                setCloud(null);
                setSelected("");
                setError("");
                setMode(event.target.value as "mock" | "ollama" | "openai");
              }}
            >
              <option value="mock">Mock tesztválasz</option>
              <option value="ollama">Helyi Ollama · qwen3.5:35b</option>
              <option value="openai">OpenAI · külön külső adatküldés</option>
            </select>
          </label>
          {mode === "mock" ? (
            <p>A mock helyettesített tesztválaszt ad, nem végez valódi szemantikai értékelést.</p>
          ) : mode === "openai" ? (
            <>
              <p>{cloudProfile?.message ?? "Az ellenőrző saját OpenAI-profiljának betöltése…"}</p>
              <p>
                Modell: {cloudProfile?.model ?? "nincs konfigurálva"} · kérésenkénti keret:{" "}
                {cloudProfile?.per_request_limit_usd ?? "–"} USD · teljes keret:{" "}
                {cloudProfile?.total_limit_usd ?? "–"} USD · foglalt:{" "}
                {cloudProfile?.reserved_total_usd ?? "–"} USD.
              </p>
              <p>
                Helyi, tartalékos token- és költségbecslés; nem szolgáltatói runtime-igazolás vagy
                számla. Az ellenőrző külön kérdést, eredeti állításokat és változatlan
                bizonyítékcsomagot kap; nincs új keresés.
              </p>
              <label className={styles.confirm}>
                <input
                  type="checkbox"
                  checked={confirmOpenAI}
                  disabled={busy || loading || !cloudProfile?.ready}
                  onChange={(event) => setConfirmOpenAI(event.target.checked)}
                />
                Engedélyezem ennek az ellenőrzésnek egyetlen OpenAI-küldését a jelzett profillal és
                adatcsomaggal.
              </label>
            </>
          ) : (
            <>
              <p>
                qwen3.5:35b · think=false · case_source_evidence_review_v2 · temperature=0 · seed=42
                · 32768 / 6144 token · 180 s. Saját friss runtime-tokenellenőrzés szükséges; retry
                és fallback nincs.
              </p>
              <label className={styles.confirm}>
                <input
                  type="checkbox"
                  checked={confirmLive}
                  onChange={(event) => setConfirmLive(event.target.checked)}
                  disabled={busy || loading}
                />
                Engedélyezem ennek az ellenőrzésnek egyetlen helyi generálását.
              </label>
            </>
          )}
          <button
            type="button"
            disabled={
              loading ||
              busy ||
              !context ||
              !currentContext ||
              (mode === "ollama" && !confirmLive) ||
              (mode === "openai" &&
                (!confirmOpenAI || !cloudProfile?.ready || !cloudProfile.profile_sha256))
            }
            onClick={start}
          >
            {busy
              ? "MI-ellenőrzés…"
              : mode === "mock"
                ? "Új mock ellenőrzés indítása"
                : mode === "openai"
                  ? "OpenAI-ellenőrzés indítása (1 küldés)"
                  : "Élő MI-ellenőrzés indítása (1 hívás)"}
          </button>
          {loading ? <p role="status">Ellenőrzési előzmények betöltése…</p> : null}
          {error ? <p role="alert">{error} Az eredeti elemzés továbbra is elérhető.</p> : null}
          {context?.records.length ? (
            <label>
              Ellenőrzési változat
              <select
                aria-label="MI-ellenőrzési változat"
                value={selected}
                onChange={(e) => setSelected(e.target.value)}
              >
                <option value="">Válasszon mentett ellenőrzést</option>
                {context.records.map((r) => (
                  <option key={r.review_id} value={r.review_id}>
                    {new Date(r.recorded_at).toLocaleString("hu-HU")} · {r.review_id} · {r.outcome}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          {record ? (
            <>
              <p>
                <strong>
                  DRAFT ·{" "}
                  {record.proposal_origin === "SUBSTITUTED_SYNTHETIC_FIXTURE"
                    ? "ELŐRE MEGADOTT SZINTETIKUS TESZTVÁLASZ"
                    : record.mode === "openai"
                      ? record.request_metadata.transport_origin === "SUBSTITUTED_HTTP"
                        ? "HELYETTESÍTETT OPENAI HTTP-TESZTVÁLASZ · NINCS FELHŐHÍVÁS"
                        : "OPENAI MI-JAVASLAT · NEM EMBERI ELFOGADÁS"
                      : record.mode === "ollama"
                        ? "HELYI OLLAMA MI-JAVASLAT · NEM EMBERI ELFOGADÁS"
                        : "MOCK HELYETTESÍTŐ VÁLASZ"}
                </strong>
              </p>
              <p>Technikai állapot: {record.outcome}</p>
              <p>
                Az UNCERTAIN nem támogatottság. A technikai lezárás nem igazolja a kérdés teljes
                tartalmi ellenőrzését.
              </p>
              {record.error ? (
                <p role="alert">{record.error} Az elemző válasza ettől nem változik.</p>
              ) : null}
              {record.proposal?.claim_reviews.map((review) => {
                const original = result.claims.find((c) => c.fact_id === review.fact_id);
                return (
                  <section className={styles.claim} key={review.fact_id}>
                    <h3>
                      {review.fact_id} · MI-javaslat: {judgments[review.support_judgment]}
                    </h3>
                    <p>
                      <strong>Eredeti állítás:</strong> {original?.statement}
                    </p>
                    <p>{review.explanation}</p>
                    {review.uncertainty ? <p>Bizonytalanság: {review.uncertainty}</p> : null}
                    <Sources record={record} ids={review.source_citations} />
                    {review.concerns.map((concern, index) => (
                      <div key={index} className={styles.concern}>
                        <h4>{judgments[concern.category]}</h4>
                        <p>{concern.explanation}</p>
                        {concern.uncertainty ? <p>Bizonytalanság: {concern.uncertainty}</p> : null}
                        {concern.related_fact_ids.length ? (
                          <p>Kapcsolódó eredeti állítások: {concern.related_fact_ids.join(", ")}</p>
                        ) : null}
                        <Sources record={record} ids={concern.source_citations} />
                      </div>
                    ))}
                  </section>
                );
              })}
              {record.proposal ? (
                <h3>A kérdés részei · csak az átadott válasz és csomag alapján</h3>
              ) : null}
              {record.proposal?.question_parts.map((part) => (
                <section className={styles.claim} key={part.part_id}>
                  <h4>
                    {Array.from(result.question)
                      .slice(part.question_start, part.question_end)
                      .join("")}{" "}
                    · {coverageJudgments[part.coverage_judgment]}
                  </h4>
                  <p>{part.explanation}</p>
                  {part.uncertainty ? <p>Bizonytalanság: {part.uncertainty}</p> : null}
                  <p>
                    Kapcsolódó eredeti állítás:{" "}
                    {part.related_fact_ids.join(", ") ||
                      "nincs hozzárendelve; nem találtunk ki azonosítót"}
                  </p>
                  <Sources record={record} ids={part.source_citations} />
                </section>
              ))}
              <details>
                <summary>Ellenőrzési eredet</summary>
                <p>{record.review_id}</p>
                <p>
                  {record.request_metadata.prompt_version} · {record.format_version}
                </p>
                <p>{record.review_input_sha256}</p>
                <p>Kérés: {record.request_metadata.request_sha256}</p>
                <p>
                  Nyers válasz:{" "}
                  {record.request_metadata.raw_response_sha256 ?? "nincs élő nyers válasz"}
                </p>
                <p>
                  {record.mode} · {record.duration_ms ?? "–"} ms ·{" "}
                  {record.request_metadata.model ?? "–"}
                </p>
                {record.request_metadata.usage ? (
                  <p>
                    Provider tokenadat: bemenet{" "}
                    {record.request_metadata.usage.input_tokens ??
                      record.request_metadata.usage.prompt_tokens ??
                      "–"}
                    , kimenet{" "}
                    {record.request_metadata.usage.output_tokens ??
                      record.request_metadata.usage.completion_tokens ??
                      "–"}
                    .
                  </p>
                ) : null}
                {record.request_metadata.context_cost_estimate ? (
                  <p>
                    Helyi becslés:{" "}
                    {record.request_metadata.context_cost_estimate.estimated_input_tokens} bemeneti
                    token; kimeneti tartalék:{" "}
                    {record.request_metadata.context_cost_estimate.reserved_output_tokens}; keret:{" "}
                    {record.request_metadata.context_cost_estimate.context_tokens}. Foglalás:{" "}
                    {record.request_metadata.context_cost_estimate.reservation_usd} USD; nem
                    számlázási igazolás.
                  </p>
                ) : null}
                <p>
                  Új keresés: {record.calls.search}; valódi generálás: {record.calls.generation};
                  retry: {record.calls.retry}; fallback: {record.calls.fallback}.
                  {record.calls.http_fixture
                    ? ` Helyettesített HTTP: ${record.calls.http_fixture}.`
                    : ""}
                </p>
              </details>
            </>
          ) : null}
        </>
      )}
    </section>
  );
}
