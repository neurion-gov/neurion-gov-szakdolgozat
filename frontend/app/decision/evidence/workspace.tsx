"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import {
  apiBaseUrl,
  type DocumentChoice,
  type DocumentContent,
  type FactCitation,
  type EvidenceSessionResult
} from "../../../lib/api";
import styles from "./workspace.module.css";

async function readResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(
      typeof body?.detail?.message === "string"
        ? body.detail.message
        : `A kérés sikertelen (${response.status}).`
    );
  }
  return response.json();
}

function outcomeLabel(outcome: string, live = false) {
  if (outcome === "BLOCKED_NO_SEARCH_HITS") return "Nincs találat ebben a keresésben.";
  if (outcome === "BLOCKED_NO_SOURCES_FIT") return "Nincs átadható forrás a méretkorláton belül.";
  if (outcome.startsWith("BLOCKED_")) return "Futás blokkolva.";
  if (outcome === "FAILED_output_limit_exceeded") return "Csonkolt válasz: kimeneti tokenlimit.";
  if (outcome.startsWith("FAILED_"))
    return live ? "Hibás vagy elutasított modellválasz." : "Hibás vagy elutasított mock válasz.";
  if (outcome === "SUCCEEDED_EMPTY_MODEL_RESULT")
    return live ? "A modell nem adott állítást." : "A mock nem adott állítást.";
  return live ? "A helyi vizsgálat befejeződött." : "A mock vizsgálat befejeződött.";
}

export function EvidenceWorkspace({
  initialScope
}: {
  initialScope?: { documentId: string; versionId: string };
}) {
  const [documents, setDocuments] = useState<DocumentChoice[]>([]);
  const [loading, setLoading] = useState(true);
  const [more, setMore] = useState(false);
  const [documentId, setDocumentId] = useState("");
  const [versionId, setVersionId] = useState("");
  const [query, setQuery] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [mode, setMode] = useState<"mock" | "ollama">("mock");
  const [confirmed, setConfirmed] = useState(false);
  const [history, setHistory] = useState<
    Array<{ request_id: string; question: string; mode: string; outcome: string }>
  >([]);
  const [searchMode, setSearchMode] = useState<"all_terms" | "any_term">("all_terms");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<EvidenceSessionResult | null>(null);
  const [citation, setCitation] = useState<FactCitation | null>(null);
  const [content, setContent] = useState<DocumentContent | null>(null);
  const [sourceError, setSourceError] = useState("");
  const requestId = useRef(0);
  const activeAnalysis = useRef<AbortController | null>(null);
  const sourceRequest = useRef(0);
  const dialog = useRef<HTMLDialogElement>(null);
  const documentOffset = useRef(0);
  const paging = useRef(false);

  useEffect(() => {
    clearResult();
    setDocumentId("");
    setVersionId("");
    setQuery("");
    setSearchQuery("");
    setMode("mock");
    setHistory([]);
    setLoading(true);
    const controller = new AbortController();
    Promise.all([
      fetch(`${apiBaseUrl}/api/documents?limit=100&offset=0`, { signal: controller.signal }).then(
        readResponse<DocumentChoice[]>
      ),
      initialScope
        ? fetch(
            `${apiBaseUrl}/api/documents/${encodeURIComponent(initialScope.documentId)}/versions`,
            { signal: controller.signal }
          ).then(readResponse<DocumentChoice>)
        : Promise.resolve(null)
    ])
      .then(([rows, scopedDocument]) => {
        if (controller.signal.aborted) return;
        if (
          initialScope &&
          (!scopedDocument ||
            scopedDocument.id !== initialScope.documentId ||
            !scopedDocument.versions.some((version) => version.id === initialScope.versionId))
        )
          throw new Error(
            "A kiválasztott dokumentumverzió nem található. Nem választottunk helyette újabb verziót."
          );
        setDocuments(
          scopedDocument && !rows.some((row) => row.id === scopedDocument.id)
            ? [...rows, scopedDocument]
            : rows
        );
        setMore(rows.length === 100);
        documentOffset.current = rows.length;
        if (initialScope) {
          setDocumentId(initialScope.documentId);
          setVersionId(initialScope.versionId);
        }
      })
      .catch((reason) => {
        if (!controller.signal.aborted) setError(reason.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => {
      controller.abort();
      requestId.current++;
      activeAnalysis.current?.abort();
      activeAnalysis.current = null;
      sourceRequest.current++;
    };
  }, [initialScope?.documentId, initialScope?.versionId]);

  useEffect(() => {
    if (citation && dialog.current && !dialog.current.open) dialog.current.showModal();
    if (!citation) dialog.current?.close();
  }, [citation]);

  function clearResult() {
    requestId.current++;
    activeAnalysis.current?.abort();
    activeAnalysis.current = null;
    setBusy(false);
    sourceRequest.current++;
    setResult(null);
    setCitation(null);
    setContent(null);
    setError("");
    setConfirmed(false);
  }

  async function loadMore() {
    if (paging.current) return;
    paging.current = true;
    setLoading(true);
    setError("");
    try {
      const rows = await readResponse<DocumentChoice[]>(
        await fetch(`${apiBaseUrl}/api/documents?limit=100&offset=${documentOffset.current}`)
      );
      documentOffset.current += rows.length;
      setDocuments((current) => [
        ...current,
        ...rows.filter((row) => !current.some((item) => item.id === row.id))
      ]);
      setMore(rows.length === 100);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "A dokumentumlista nem tölthető be.");
    } finally {
      paging.current = false;
      setLoading(false);
    }
  }

  async function analyze(event: React.FormEvent) {
    event.preventDefault();
    // A ref closes the same-render submit window; state only controls presentation.
    if (
      activeAnalysis.current ||
      !documentId ||
      !versionId ||
      !query.trim() ||
      !searchQuery.trim() ||
      (mode === "ollama" && !confirmed)
    )
      return;
    clearResult();
    const id = ++requestId.current;
    const controller = new AbortController();
    activeAnalysis.current = controller;
    setBusy(true);
    try {
      const data = await readResponse<EvidenceSessionResult>(
        await fetch(
          `${apiBaseUrl}/api/documents/${encodeURIComponent(documentId)}/versions/${encodeURIComponent(versionId)}/evidence-sessions`,
          {
            method: "POST",
            signal: controller.signal,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              request_id: crypto.randomUUID(),
              question: query,
              search_query: searchQuery,
              search_mode: searchMode,
              mode,
              confirm_live: mode === "ollama"
            })
          }
        )
      );
      if (id !== requestId.current) return;
      if (
        data.mode !== mode ||
        (data.analysis &&
          (data.analysis.provider !== mode ||
            data.analysis.document_id !== documentId ||
            data.analysis.document_version_id !== versionId)) ||
        data.document_id !== documentId ||
        data.document_version_id !== versionId
      )
        throw new Error("A válasz módja vagy dokumentumhatóköre eltér a kéréstől.");
      setResult(data);
    } catch (reason) {
      if (id === requestId.current)
        setError(reason instanceof Error ? reason.message : "A mock vizsgálat sikertelen.");
    } finally {
      if (id === requestId.current) {
        activeAnalysis.current = null;
        setBusy(false);
      }
    }
  }

  async function loadHistory(sessionId?: string) {
    clearResult();
    const id = ++requestId.current;
    try {
      const base = `${apiBaseUrl}/api/documents/${encodeURIComponent(documentId)}/versions/${encodeURIComponent(versionId)}/evidence-sessions`;
      if (!sessionId) {
        const rows = await readResponse<typeof history>(await fetch(base));
        if (id === requestId.current) setHistory(rows);
      } else {
        const data = await readResponse<EvidenceSessionResult>(
          await fetch(`${base}/${encodeURIComponent(sessionId)}`)
        );
        if (id !== requestId.current) return;
        if (
          data.document_id !== documentId ||
          data.document_version_id !== versionId ||
          (data.analysis &&
            (data.analysis.document_id !== documentId ||
              data.analysis.document_version_id !== versionId ||
              data.analysis.provider !== data.mode))
        )
          throw new Error("Másik dokumentumverzió eredménye.");
        setMode(data.mode);
        setQuery(data.question);
        setSearchQuery(data.search_query);
        setSearchMode(data.search_mode ?? data.package?.search.search_mode ?? "all_terms");
        setResult(data);
      }
    } catch (reason) {
      if (id === requestId.current)
        setError(reason instanceof Error ? reason.message : "Nem tölthető be.");
    }
  }

  async function openSource(selected: FactCitation) {
    const id = ++sourceRequest.current;
    setCitation(selected);
    setContent(null);
    setSourceError("");
    try {
      if (
        selected.document_id !== result?.analysis?.document_id ||
        selected.document_version_id !== result?.analysis?.document_version_id
      )
        throw new Error("A hivatkozás nem a vizsgált dokumentumverzióhoz tartozik.");
      const data = await readResponse<DocumentContent>(
        await fetch(
          `${apiBaseUrl}/api/documents/${encodeURIComponent(selected.document_id)}/versions/${encodeURIComponent(selected.document_version_id)}/content`
        )
      );
      if (id !== sourceRequest.current) return;
      const segment = data.segments.find((item) => item.id === selected.segment_id);
      if (
        data.document_id !== selected.document_id ||
        data.document_version_id !== selected.document_version_id ||
        !segment ||
        selected.source_start < 0 ||
        selected.source_end <= selected.source_start ||
        selected.source_end > Array.from(segment.text).length ||
        Array.from(segment.text).slice(selected.source_start, selected.source_end).join("") !==
          selected.source_excerpt
      )
        throw new Error("Az eredeti forrás és a hivatkozott tartomány nem egyezik.");
      setContent(data);
    } catch (reason) {
      if (id === sourceRequest.current)
        setSourceError(reason instanceof Error ? reason.message : "A forrás nem nyitható meg.");
    }
  }

  function closeSource() {
    sourceRequest.current++;
    setCitation(null);
    setContent(null);
  }

  const versions = documents.find((item) => item.id === documentId)?.versions ?? [];
  const sources = new Map(result?.package?.sources.map((source) => [source.source_id, source]));
  return (
    <>
      <header className={styles.header}>
        <div>
          <p className="eyebrow">DECISION · helyi prototípus</p>
          <h1>Forrásalapú vizsgálat</h1>
        </div>
        <span className={styles.mock}>
          {mode === "mock" ? "MOCK · TESZTVÁLASZ" : "HELYI OLLAMA · DRAFT"}
        </span>
      </header>
      <div className={styles.layout}>
        <form
          className={styles.form}
          onSubmit={analyze}
          aria-label={mode === "mock" ? "Mock vizsgálat" : "Élő helyi vizsgálat"}
        >
          <fieldset>
            <legend>Dokumentum és kérdés</legend>
            <label htmlFor="evidence-document">Dokumentum</label>
            <select
              id="evidence-document"
              value={documentId}
              required
              onChange={(event) => {
                clearResult();
                setDocumentId(event.target.value);
                setVersionId("");
                setHistory([]);
              }}
            >
              <option value="">Válasszon dokumentumot</option>
              {documents.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.original_filename}
                </option>
              ))}
            </select>
            {loading ? <p role="status">Dokumentumok betöltése…</p> : null}
            {!loading && !documents.length ? (
              <Link href="/decision">Dokumentum feltöltése</Link>
            ) : null}
            {more ? (
              <button type="button" disabled={loading} onClick={loadMore}>
                További dokumentumok
              </button>
            ) : null}
            <label htmlFor="evidence-version">Konkrét verzió</label>
            <select
              id="evidence-version"
              value={versionId}
              required
              disabled={!documentId}
              onChange={(event) => {
                clearResult();
                setVersionId(event.target.value);
                setHistory([]);
              }}
            >
              <option value="">Válasszon verziót</option>
              {versions.map((item) => (
                <option
                  key={item.id}
                  value={item.id}
                  disabled={item.extraction_status !== "processed"}
                >
                  v{item.version} ·{" "}
                  {item.extraction_status === "processed" ? "Feldolgozva" : "Nem kereshető"}
                </option>
              ))}
            </select>
            <label htmlFor="evidence-query">Kérdés</label>
            <textarea
              id="evidence-query"
              value={query}
              maxLength={6000}
              rows={3}
              required
              onChange={(event) => {
                clearResult();
                setQuery(event.target.value);
              }}
            />
            <label htmlFor="evidence-search">Keresőkifejezés</label>
            <input
              id="evidence-search"
              value={searchQuery}
              required
              maxLength={200}
              onChange={(event) => {
                clearResult();
                setSearchQuery(event.target.value);
              }}
            />
            <label htmlFor="evidence-provider">Válaszmód</label>
            <select
              id="evidence-provider"
              value={mode}
              onChange={(event) => {
                clearResult();
                setMode(event.target.value as "mock" | "ollama");
              }}
            >
              <option value="mock">Mock tesztválasz</option>
              <option value="ollama">Élő helyi Ollama</option>
            </select>
            {mode === "ollama" ? (
              <>
                <p>qwen3.5:35b · think:false · source_evidence_analysis_v1</p>
                <label>
                  <input
                    type="checkbox"
                    checked={confirmed}
                    onChange={(event) => setConfirmed(event.target.checked)}
                  />
                  Engedélyezem az egyszeri helyi generálást
                </label>
              </>
            ) : null}
            <label htmlFor="evidence-mode">Keresési mód</label>
            <select
              id="evidence-mode"
              value={searchMode}
              onChange={(event) => {
                clearResult();
                setSearchMode(event.target.value as "all_terms" | "any_term");
              }}
            >
              <option value="all_terms">Minden keresőszó</option>
              <option value="any_term">Legalább egy keresőszó</option>
            </select>
            <button
              className={styles.submit}
              disabled={
                !documentId ||
                !versionId ||
                !query.trim() ||
                !searchQuery.trim() ||
                busy ||
                (mode === "ollama" && !confirmed)
              }
              type="submit"
            >
              {busy
                ? "Vizsgálat folyamatban…"
                : mode === "mock"
                  ? "Mock elemzés indítása"
                  : "Élő helyi elemzés indítása"}
            </button>
          </fieldset>
          <button type="button" disabled={!versionId || busy} onClick={() => loadHistory()}>
            Korábbi próbák betöltése
          </button>
          {history.map((item) => (
            <button
              key={item.request_id}
              type="button"
              disabled={busy}
              onClick={() => loadHistory(item.request_id)}
            >
              {item.mode} · {item.question} · {item.outcome}
            </button>
          ))}
        </form>
        <section className={styles.results} aria-label="Vizsgálati eredmények" aria-busy={busy}>
          {error ? (
            <p className={styles.error} role="alert">
              {error}
            </p>
          ) : null}
          {busy ? <p role="status">A vizsgálat folyamatban van.</p> : null}
          {!result && !busy ? <h2>Még nincs vizsgálati eredmény</h2> : null}
          {result ? (
            <>
              <h2>{outcomeLabel(result.outcome, result.mode === "ollama")}</h2>
              {result.error ? <p role="alert">{result.error}</p> : null}
              <p className={styles.disclaimer}>
                {result.mode === "mock" ? "Mock teszteredmény" : "Helyi modelljavaslat"} · DRAFT ·
                emberi felülvizsgálat szükséges. A hivatkozás egyezése nem tartalmi igazolás.
              </p>
              <dl className={styles.metadata}>
                <div>
                  <dt>Futás állapota</dt>
                  <dd>{result.analysis?.status ?? "BLOKKOLT"}</dd>
                </div>
                <div>
                  <dt>Eredménykód</dt>
                  <dd>{result.outcome}</dd>
                </div>
                <div>
                  <dt>Verzió</dt>
                  <dd>{result.analysis?.document_version_id ?? result.document_version_id}</dd>
                </div>
                <div>
                  <dt>Kereső</dt>
                  <dd>{result.package?.search.retrieval_version ?? "—"}</dd>
                </div>
              </dl>
              {result.package?.status === "PARTIAL_TRANSFER" ? (
                <p className={styles.warning}>
                  Méret miatt részleges csomag. Kihagyott találatok:{" "}
                  {result.package.omitted_hits.map((hit) => hit.rank).join(", ")}.
                </p>
              ) : null}
              {result.package?.search.has_more ? (
                <p className={styles.warning}>
                  A keresésnek további, át nem adott találatai vannak.
                </p>
              ) : null}
              {result.package?.status === "ALL_RETURNED_HITS_INCLUDED" ? (
                <p>Az összes visszaadott találat átadva; ez nem dokumentumszintű teljesség.</p>
              ) : null}
              {result.analysis?.facts.map((fact) => (
                <article className={styles.fact} key={fact.id}>
                  <span className={styles.draft}>
                    DRAFT · {result.mode === "mock" ? "mock" : "Ollama"}
                  </span>
                  <p>{fact.statement}</p>
                  {fact.citations.map((item) => (
                    <div className={styles.evidence} key={item.id}>
                      <strong>Hivatkozott eredeti bizonyíték</strong>
                      <span>
                        Dokumentum:{" "}
                        {documents.find((doc) => doc.id === item.document_id)?.original_filename ??
                          item.document_id}
                        {" · "}verzió: {item.document_version_id}
                      </span>
                      <span>
                        {item.page_number === null
                          ? "Oldalszám nélkül"
                          : `${item.page_number}. oldal`}{" "}
                        · szegmens: {item.segment_id} · [{item.source_start}, {item.source_end})
                      </span>
                      <details className={styles.sourceText}>
                        <summary>Teljes hivatkozott szöveg</summary>
                        <blockquote>{item.source_excerpt}</blockquote>
                      </details>
                      <button type="button" onClick={() => openSource(item)}>
                        Forráshely megnyitása
                      </button>
                    </div>
                  ))}
                </article>
              ))}
              {result.package?.selected_hits.length ? (
                <details className={styles.context}>
                  <summary>Találati környezet — nem az állítás hivatkozott bizonyítéka</summary>
                  {result.package.selected_hits.map((hit) => (
                    <section key={hit.rank}>
                      <h3>
                        {hit.rank}. találat · rangsorpont: {hit.score}
                      </h3>
                      <p>A pontszám szóegyezési rangsor, nem tartalmi bizonyosság.</p>
                      <strong>Elsődleges találat</strong>
                      <pre>{sources.get(hit.primary_source_id)?.exact_text}</pre>
                      {hit.context_source_ids
                        .filter((id) => id !== hit.primary_source_id)
                        .map((id) => (
                          <div key={id}>
                            <strong>Környező forrás</strong>
                            <pre>{sources.get(id)?.exact_text}</pre>
                          </div>
                        ))}
                    </section>
                  ))}
                </details>
              ) : null}
            </>
          ) : null}
        </section>
      </div>
      <dialog ref={dialog} className={styles.dialog} onCancel={closeSource}>
        <div className={styles.dialogHeader}>
          <h2>Eredeti dokumentumverzió</h2>
          <button type="button" onClick={closeSource}>
            Forrás bezárása
          </button>
        </div>
        {citation ? <p>Verzió: {citation.document_version_id}</p> : null}
        {sourceError ? (
          <p role="alert" className={styles.error}>
            {sourceError}
          </p>
        ) : null}
        {citation && !content && !sourceError ? <p role="status">Forrás betöltése…</p> : null}
        {content?.segments.map((segment) => {
          const target = segment.id === citation?.segment_id;
          const text = Array.from(segment.text);
          return (
            <section key={segment.id} className={target ? styles.target : styles.surrounding}>
              <h3>
                {target ? "Hivatkozott szegmens" : "Környező szegmens"} ·{" "}
                {segment.page_number ?? "—"}. oldal
              </h3>
              <pre>
                {target && citation ? (
                  <>
                    {text.slice(0, citation.source_start).join("")}
                    <mark>{text.slice(citation.source_start, citation.source_end).join("")}</mark>
                    {text.slice(citation.source_end).join("")}
                  </>
                ) : (
                  segment.text
                )}
              </pre>
            </section>
          );
        })}
      </dialog>
    </>
  );
}
