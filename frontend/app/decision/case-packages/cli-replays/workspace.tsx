"use client";

import { useEffect, useRef, useState } from "react";
import { apiBaseUrl } from "../../../../lib/api";
import { documentRoleLabels } from "../../../../lib/case-package-labels";
import {
  caseEvidenceOutcome,
  groupCaseEvidenceClaims,
  type CaseEvidenceSource
} from "../../../../lib/case-evidence";
import type { CLIReplay, CLIReplaySummary } from "../../../../lib/openai-cli-replay";
import styles from "../../evidence/workspace.module.css";

const root = `${apiBaseUrl}/api/openai-cli-replays`;

async function read<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new Error(
      typeof data?.detail === "string" ? data.detail : "A mentett CLI-próba nem ellenőrizhető."
    );
  }
  return response.json();
}

function Citation({
  replay,
  claimId,
  citation
}: {
  replay: CLIReplay;
  claimId: string;
  citation: CaseEvidenceSource;
}) {
  const [source, setSource] = useState<CaseEvidenceSource | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);
  async function open() {
    active.current?.abort();
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError("");
    setSource(null);
    try {
      const data = await read<{
        replay_id: string;
        claim_id: string;
        result_sha256: string;
        package_sha256: string;
        source: CaseEvidenceSource;
      }>(
        await fetch(
          `${root}/${encodeURIComponent(replay.replay_id)}/claims/${encodeURIComponent(claimId)}/sources/${encodeURIComponent(citation.source_id)}`,
          { signal: controller.signal }
        )
      );
      if (controller.signal.aborted) return;
      if (
        data.replay_id !== replay.replay_id ||
        data.claim_id !== claimId ||
        data.result_sha256 !== replay.result_sha256 ||
        data.package_sha256 !== replay.result.package_sha256 ||
        Object.keys(citation).some(
          (key) =>
            data.source[key as keyof CaseEvidenceSource] !==
            citation[key as keyof CaseEvidenceSource]
        )
      )
        throw new Error("A forrás nem ehhez a mentett állításhoz tartozik.");
      setSource(data.source);
    } catch (e) {
      if (!controller.signal.aborted)
        setError(e instanceof Error ? e.message : "A forrás nem nyitható meg.");
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  return (
    <section className={styles.evidence}>
      <span>
        {citation.original_filename} · {citation.version}. verzió ·{" "}
        {documentRoleLabels[citation.role]} (kézi) ·{" "}
        {citation.page_number === null ? "oldalszám nélkül" : `${citation.page_number}. oldal`}
      </span>
      <span>Verzióazonosító: {citation.document_version_id}</span>
      <button type="button" onClick={open} disabled={busy}>
        {busy ? "Forrás ellenőrzése…" : "Eredeti idézet megnyitása"}
      </button>
      {error ? <p role="alert">{error}</p> : null}
      {source ? (
        <details open className={styles.sourceText}>
          <summary>Hivatkozott pontos forrásszöveg</summary>
          <blockquote>{source.exact_text}</blockquote>
          <p>
            {source.segment_id} · dokumentum [{source.document_start}, {source.document_end}) ·
            szegmens [{source.source_start}, {source.source_end})
          </p>
          <p>A pontos forráshely nem szemantikai jóváhagyás.</p>
        </details>
      ) : null}
    </section>
  );
}

export function CLIReplayWorkspace({ initialReplayId = "" }: { initialReplayId?: string }) {
  const [rows, setRows] = useState<CLIReplaySummary[]>([]);
  const [selected, setSelected] = useState(initialReplayId);
  const [replay, setReplay] = useState<CLIReplay | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(Boolean(initialReplayId));
  const [catalogLoading, setCatalogLoading] = useState(true);
  const epoch = useRef(0);
  useEffect(() => {
    const controller = new AbortController();
    fetch(root, { signal: controller.signal })
      .then(read<CLIReplaySummary[]>)
      .then((data) => {
        if (!controller.signal.aborted) {
          setRows(data);
          setCatalogLoading(false);
        }
      })
      .catch((e) => {
        if (!controller.signal.aborted) {
          setError(e instanceof Error ? e.message : "Nem érhető el a katalógus.");
          setCatalogLoading(false);
        }
      });
    return () => controller.abort();
  }, []);
  useEffect(() => {
    const controller = new AbortController(),
      id = ++epoch.current;
    setReplay(null);
    setError("");
    if (!selected) {
      setLoading(false);
      return () => controller.abort();
    }
    setLoading(true);
    fetch(`${root}/${encodeURIComponent(selected)}`, { signal: controller.signal })
      .then(read<CLIReplay>)
      .then((data) => {
        if (controller.signal.aborted || id !== epoch.current) return;
        if (
          data.replay_id !== selected ||
          data.result.request_id !== selected ||
          data.source_search_id !== data.result.search?.id ||
          !data.read_only ||
          data.origin !== "SAVED_OPENAI_CLI_CONTINUATION"
        )
          throw new Error("Másik vagy nem ellenőrzött CLI-próba érkezett.");
        setReplay(data);
        setLoading(false);
      })
      .catch((e) => {
        if (!controller.signal.aborted && id === epoch.current) {
          setError(e instanceof Error ? e.message : "Nem nyitható meg.");
          setLoading(false);
        }
      });
    return () => controller.abort();
  }, [selected]);
  const result = replay?.result;
  const groups = groupCaseEvidenceClaims(result?.claims ?? []);
  return (
    <>
      <header className={styles.header}>
        <div>
          <span className={styles.draft}>DRAFT · MENTETT CLI-FUTÁS VISSZAJÁTSZÁSA</span>
          <h1>Mentett OpenAI-elemzés</h1>
        </div>
      </header>
      <p className={styles.disclaimer}>
        Csak olvasható szintetikus próba. A külön végrehajtott élő ellenőrzőpróba nem része ennek az
        elemzésnek. Emberi minősítés nem történt.
      </p>
      <div className={styles.layout}>
        <aside className={styles.form} aria-label="Mentett CLI-próbák">
          <label htmlFor="cli-replay">Mentett próba</label>
          <select
            id="cli-replay"
            value={selected}
            onChange={(e) => {
              epoch.current++;
              setReplay(null);
              setError("");
              setLoading(Boolean(e.target.value));
              setSelected(e.target.value);
              window.history.replaceState(
                null,
                "",
                e.target.value
                  ? `?replay_id=${encodeURIComponent(e.target.value)}`
                  : window.location.pathname
              );
            }}
          >
            <option value="">Válasszon mentett próbát</option>
            {rows.map((row) => (
              <option key={row.replay_id} value={row.replay_id}>
                {row.question}
              </option>
            ))}
          </select>
          {!catalogLoading && !rows.length ? <p>Nincs importált CLI-próba.</p> : null}
        </aside>
        <section className={styles.results} aria-label="CLI-visszajátszás eredménye">
          {error ? (
            <p role="alert" className={styles.error}>
              {error}
            </p>
          ) : null}
          {loading || catalogLoading ? <p role="status">Mentett bizonyíték ellenőrzése…</p> : null}
          {result && replay ? (
            <>
              <h2>{caseEvidenceOutcome(result.outcome)}</h2>
              <p>{result.question}</p>
              <p>
                {result.search?.package_name} · keresőkifejezés: {result.search_query}
              </p>
              <p>Emberi felülvizsgálat szükséges. Nincs szemantikai vagy számítási jóváhagyás.</p>
              {groups.length < result.claims.length ? (
                <p role="alert" className={styles.warning}>
                  {result.claims.length} tárolt állítás, {groups.length} megjelenítési csoport. Az
                  összevonás nem tartalmi javítás.
                </p>
              ) : null}
              {groups.map(({ claim, factIds }) => (
                <article className={styles.fact} key={claim.fact_id}>
                  <h3>DRAFT · {claim.fact_id}</h3>
                  <p>{claim.statement}</p>
                  {factIds.length > 1 ? (
                    <p>
                      {factIds.length} előfordulás · {factIds.join(", ")}
                    </p>
                  ) : null}
                  {claim.source_citations.map((c) => (
                    <Citation
                      key={`${replay.replay_id}:${claim.fact_id}:${c.source_id}`}
                      replay={replay}
                      claimId={claim.fact_id}
                      citation={c}
                    />
                  ))}
                </article>
              ))}
              <details className={styles.context}>
                <summary>Eredeti futás és eredetazonosítás</summary>
                <p>
                  Technikai állapot: {result.outcome} · modell: {result.request_metadata.model}
                </p>
                <p>CLI-folytatás: {replay.replay_id}</p>
                <p>Eredeti keresés: {replay.source_search_id}</p>
                <p>Ügycsomag: {result.case_package_id}</p>
                <p>Kérés SHA-256: {replay.request_sha256}</p>
                <p>Eredmény SHA-256: {replay.result_sha256}</p>
                <p>Bizonyítékcsomag SHA-256: {result.package_sha256}</p>
                <p>
                  Az eltérő futás- és keresésazonosító az eredeti, kifejezetten rögzített
                  CLI-folytatáshoz tartozik; nem új HTTP-próba.
                </p>
              </details>
            </>
          ) : null}
        </section>
      </div>
    </>
  );
}
