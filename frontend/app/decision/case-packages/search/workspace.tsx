"use client";

import Link from "next/link";
import { Fragment, useEffect, useRef, useState } from "react";
import {
  apiBaseUrl,
  type CasePackageSummary,
  type CaseSearchResult,
  type CaseSearchSummary,
  type CaseSearchHit,
  type CaseSearchSource,
  type QuestionSearchPlan
} from "../../../../lib/api";
import { documentRoleLabels } from "../../../../lib/case-package-labels";
import { loadCaseSearchSource } from "../../../../lib/case-search-source";
import { SourceComparison } from "./source-comparison";
import styles from "./workspace.module.css";

class SearchError extends Error {
  constructor(
    message: string,
    public plan?: QuestionSearchPlan
  ) {
    super(message);
  }
}

async function read<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new SearchError(
      typeof data?.detail === "string"
        ? data.detail
        : (data?.detail?.message ?? `Sikertelen kérés (${response.status}).`),
      data?.detail?.plan
    );
  }
  return response.json();
}

function outcomeLabel(value: CaseSearchResult["outcome"]) {
  return {
    EMPTY_PACKAGE: "Az ügycsomag üres.",
    NO_SEARCHABLE_SOURCES: "Egyik hozzárendelt verzió sem kereshető.",
    NO_MATCH_IN_QUERY: "Nincs találat ebben a keresésben.",
    MATCHES: "Keresési találatok"
  }[value];
}

function Highlight({ hit }: { hit: CaseSearchHit }) {
  const text = Array.from(hit.source_text);
  let position = 0;
  return (
    <>
      {hit.matches.map((match) => {
        const before = text.slice(position, match.source_start).join("");
        position = match.source_end;
        return (
          <Fragment key={match.source_id}>
            {before}
            <mark>{text.slice(match.source_start, match.source_end).join("")}</mark>
          </Fragment>
        );
      })}
      {text.slice(position).join("")}
    </>
  );
}

export function CaseSearchWorkspace({
  initialPackageId = "",
  initialSearchId = ""
}: {
  initialPackageId?: string;
  initialSearchId?: string;
}) {
  const [packages, setPackages] = useState<CasePackageSummary[]>([]);
  const [packageId, setPackageId] = useState("");
  const [query, setQuery] = useState("");
  const [inputMode, setInputMode] = useState<"question" | "manual">("question");
  const [question, setQuestion] = useState("");
  const [override, setOverride] = useState(false);
  const [plan, setPlan] = useState<QuestionSearchPlan | null>(null);
  const [mode, setMode] = useState<"all_terms" | "any_term">("all_terms");
  const [limit, setLimit] = useState(10);
  const [loading, setLoading] = useState(true);
  const [more, setMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const [archived, setArchived] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<CaseSearchResult | null>(null);
  const [history, setHistory] = useState<CaseSearchSummary[]>([]);
  const [selectedHit, setSelectedHit] = useState<CaseSearchHit | null>(null);
  const [source, setSource] = useState<CaseSearchSource | null>(null);
  const [sourceError, setSourceError] = useState("");
  const [comparisonIds, setComparisonIds] = useState<string[]>([]);
  const [comparison, setComparison] = useState<{
    result: CaseSearchResult;
    hits: [CaseSearchHit, CaseSearchHit];
  } | null>(null);
  const epoch = useRef(0),
    sourceEpoch = useRef(0),
    offset = useRef(0);
  const active = useRef<AbortController | null>(null);
  const archivedPackageId = useRef("");
  const dialog = useRef<HTMLDialogElement>(null);

  function closeSource() {
    sourceEpoch.current++;
    setSelectedHit(null);
    setSource(null);
    setSourceError("");
  }
  function clear() {
    epoch.current++;
    active.current?.abort();
    active.current = null;
    setBusy(false);
    setError("");
    setResult(null);
    setComparisonIds([]);
    setComparison(null);
    closeSource();
  }
  function display(data: CaseSearchResult) {
    setResult(data);
    setQuery(data.query);
    setMode(data.search_mode);
    setLimit(data.limit);
    setInputMode(data.question_plan ? "question" : "manual");
    setQuestion(data.question_plan?.original_question ?? "");
    setPlan(data.question_plan ?? null);
    setOverride(data.question_plan?.query_override != null);
    window.history.replaceState(
      null,
      "",
      `?package_id=${encodeURIComponent(data.case_package_id)}&search_id=${encodeURIComponent(data.id)}`
    );
  }
  useEffect(() => {
    clear();
    setLoading(true);
    setArchived(false);
    archivedPackageId.current = "";
    setPackageId("");
    setHistory([]);
    const controller = new AbortController(),
      id = epoch.current;
    (async () => {
      const rows = await read<CasePackageSummary[]>(
        await fetch(`${apiBaseUrl}/api/case-packages?limit=100&offset=0`, {
          signal: controller.signal
        })
      );
      if (id !== epoch.current) return;
      offset.current = rows.length;
      setMore(rows.length === 100);
      const current = [...rows];
      if (initialPackageId) {
        let live = rows.some((row) => row.id === initialPackageId);
        if (!live) {
          const response = await fetch(
            `${apiBaseUrl}/api/case-packages/${encodeURIComponent(initialPackageId)}`,
            { signal: controller.signal }
          );
          if (response.status !== 404 || !initialSearchId) {
            const entry = await read<CasePackageSummary>(response);
            if (entry.id !== initialPackageId) throw new Error("Másik ügycsomag érkezett.");
            current.push(entry);
            live = true;
          }
        }
        if (id !== epoch.current) return;
        setPackageId(initialPackageId);
        setArchived(!live);
        if (!live) archivedPackageId.current = initialPackageId;
        if (initialSearchId) {
          const data = await read<CaseSearchResult>(
            await fetch(
              `${apiBaseUrl}/api/case-packages/${encodeURIComponent(initialPackageId)}/searches/${encodeURIComponent(initialSearchId)}`,
              { signal: controller.signal }
            )
          );
          if (id !== epoch.current) return;
          if (data.case_package_id !== initialPackageId || data.id !== initialSearchId)
            throw new Error("Másik keresési pillanatkép érkezett.");
          if (!live)
            current.push({
              id: initialPackageId,
              name: `${data.package_name} (archivált keresés)`,
              revision: data.package_revision,
              created_at: data.created_at,
              updated_at: data.created_at
            });
          display(data);
        }
      }
      if (id === epoch.current) setPackages(current);
    })()
      .catch((reason) => {
        if (id === epoch.current && !controller.signal.aborted) setError(reason.message);
      })
      .finally(() => {
        if (id === epoch.current) setLoading(false);
      });
    return () => {
      controller.abort();
      epoch.current++;
      active.current?.abort();
      active.current = null;
      sourceEpoch.current++;
    };
  }, [initialPackageId, initialSearchId]);

  useEffect(() => {
    if (selectedHit && dialog.current && !dialog.current.open) dialog.current.showModal();
    if (!selectedHit) dialog.current?.close();
  }, [selectedHit]);

  async function search(event?: React.FormEvent, preview = false) {
    event?.preventDefault();
    if (
      active.current ||
      !packageId ||
      !(inputMode === "question" ? question.trim() : query.trim()) ||
      loading ||
      archived
    )
      return;
    clear();
    const id = epoch.current,
      controller = new AbortController();
    const requestId = crypto.randomUUID();
    active.current = controller;
    setBusy(true);
    try {
      const questionBody = {
        question,
        query_override: override ? query : null,
        search_mode: mode,
        limit
      };
      const suffix = preview
        ? "search-plan"
        : inputMode === "question"
          ? "question-searches"
          : "searches";
      const response = await fetch(
        `${apiBaseUrl}/api/case-packages/${encodeURIComponent(packageId)}/${suffix}`,
        {
          method: "POST",
          signal: controller.signal,
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(
            preview
              ? questionBody
              : inputMode === "question"
                ? { ...questionBody, request_id: requestId }
                : { request_id: requestId, query, search_mode: mode, limit }
          )
        }
      );
      if (id !== epoch.current) return;
      if (preview) {
        const data = await read<{ case_package_id: string; plan: QuestionSearchPlan }>(response);
        if (id !== epoch.current) return;
        if (
          data.case_package_id !== packageId ||
          data.plan.original_question !== question ||
          data.plan.query_override !== questionBody.query_override ||
          data.plan.search_mode !== mode ||
          data.plan.limit !== limit
        )
          throw new Error("A terv nem a beküldött kérdéshez tartozik.");
        setPlan(data.plan);
        if (!override) setQuery(data.plan.generated_query);
        return;
      }
      const data = await read<CaseSearchResult>(response);
      if (id !== epoch.current) return;
      if (
        data.id !== requestId ||
        data.case_package_id !== packageId ||
        (inputMode === "manual"
          ? data.query !== query
          : data.question_plan?.original_question !== question ||
            data.question_plan?.query_override !== questionBody.query_override ||
            data.question_plan?.effective_query !== data.query) ||
        data.search_mode !== mode ||
        data.limit !== limit
      )
        throw new Error("A keresés válasza nem a beküldött hatókörhöz tartozik.");
      display(data);
    } catch (reason) {
      if (id === epoch.current) {
        if (reason instanceof SearchError && reason.plan?.original_question === question) {
          setPlan(reason.plan);
          if (!override) setQuery(reason.plan.generated_query);
        }
        setError(reason instanceof Error ? reason.message : "A keresés sikertelen.");
      }
    } finally {
      if (id === epoch.current) {
        active.current = null;
        setBusy(false);
      }
    }
  }

  async function loadMore() {
    if (loading) return;
    const id = epoch.current;
    setLoading(true);
    try {
      const rows = await read<CasePackageSummary[]>(
        await fetch(`${apiBaseUrl}/api/case-packages?limit=100&offset=${offset.current}`)
      );
      if (id !== epoch.current) return;
      offset.current += rows.length;
      setMore(rows.length === 100);
      setPackages((current) => [
        ...current,
        ...rows.filter((row) => !current.some((entry) => entry.id === row.id))
      ]);
    } catch (reason) {
      if (id === epoch.current)
        setError(reason instanceof Error ? reason.message : "Nem tölthető be.");
    } finally {
      if (id === epoch.current) setLoading(false);
    }
  }

  async function loadHistory(searchId?: string) {
    if (!packageId) return;
    clear();
    const id = epoch.current;
    try {
      const root = `${apiBaseUrl}/api/case-packages/${encodeURIComponent(packageId)}/searches`;
      if (searchId) {
        const data = await read<CaseSearchResult>(
          await fetch(`${root}/${encodeURIComponent(searchId)}`)
        );
        if (id !== epoch.current) return;
        if (data.case_package_id !== packageId || data.id !== searchId)
          throw new Error("Másik mentett keresés érkezett.");
        display(data);
      } else {
        const rows = await read<CaseSearchSummary[]>(await fetch(`${root}?limit=20&offset=0`));
        if (id === epoch.current) setHistory(rows);
      }
    } catch (reason) {
      if (id === epoch.current)
        setError(reason instanceof Error ? reason.message : "Nem tölthető be.");
    }
  }

  async function openSource(hit: CaseSearchHit) {
    if (!result) return;
    const id = ++sourceEpoch.current;
    setSelectedHit(hit);
    setSource(null);
    setSourceError("");
    try {
      const data = await loadCaseSearchSource(result, hit);
      if (id !== sourceEpoch.current) return;
      setSource(data);
    } catch (reason) {
      if (id === sourceEpoch.current)
        setSourceError(reason instanceof Error ? reason.message : "A forrás nem nyitható meg.");
    }
  }

  function openComparison() {
    if (!result || comparisonIds.length !== 2) return;
    const first = result.hits.find((hit) => hit.segment_id === comparisonIds[0]);
    const second = result.hits.find((hit) => hit.segment_id === comparisonIds[1]);
    if (!first || !second || first.segment_id === second.segment_id) return;
    closeSource();
    setComparison({ result, hits: [first, second] });
  }

  return (
    <>
      <header className={styles.header}>
        <div>
          <p className="eyebrow">DECISION · lexikális keresés</p>
          <h1>Ügycsomag keresése</h1>
        </div>
        <Link href="/decision/case-packages">Csomagok összeállítása</Link>
      </header>
      <p className={styles.boundary}>
        Helyi prototípus, ACL nélkül. A rangsorpont és a kézi iratszerep nem tartalmi vagy
        elfogadási igazolás. Nincs modellválasz.
      </p>
      <div className={styles.layout}>
        <aside>
          <form className={styles.form} aria-label="Csomagszintű keresés" onSubmit={search}>
            <label htmlFor="search-case">Ügycsomag</label>
            <select
              id="search-case"
              required
              value={packageId}
              disabled={loading}
              onChange={(event) => {
                clear();
                setPackageId(event.target.value);
                setArchived(archivedPackageId.current === event.target.value);
                setHistory([]);
                setPlan(null);
              }}
            >
              <option value="">Válasszon ügycsomagot</option>
              {packages.map((item) => (
                <option value={item.id} key={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
            {more ? (
              <button type="button" disabled={loading} onClick={loadMore}>
                További ügycsomagok
              </button>
            ) : null}
            <fieldset className={styles.inputModes}>
              <legend>Kiindulás</legend>
              {(
                [
                  ["question", "Kérdésből"],
                  ["manual", "Kézi keresés"]
                ] as const
              ).map(([value, label]) => (
                <label key={value}>
                  <input
                    type="radio"
                    name="input-mode"
                    disabled={loading}
                    value={value}
                    checked={inputMode === value}
                    onChange={() => {
                      clear();
                      setPlan(null);
                      setQuery("");
                      setOverride(false);
                      setInputMode(value);
                    }}
                  />
                  {label}
                </label>
              ))}
            </fieldset>
            {inputMode === "question" ? (
              <>
                <label htmlFor="case-search-question">Teljes kérdés</label>
                <textarea
                  id="case-search-question"
                  rows={5}
                  value={question}
                  disabled={loading}
                  required
                  onChange={(event) => {
                    clear();
                    setPlan(null);
                    setOverride(false);
                    setQuery("");
                    setQuestion(event.target.value);
                  }}
                />
                <button
                  type="button"
                  disabled={busy || loading || !packageId || !question.trim() || archived}
                  onClick={() => search(undefined, true)}
                >
                  Keresési terv megtekintése
                </button>
              </>
            ) : null}
            <label htmlFor="case-search-query">
              {inputMode === "question" ? "Keresőkifejezés (elhagyható)" : "Keresőkifejezés"}
            </label>
            <input
              id="case-search-query"
              required={inputMode === "manual"}
              disabled={loading}
              value={query}
              onChange={(event) => {
                clear();
                setQuery(event.target.value);
                setOverride(true);
                setPlan(null);
              }}
            />
            {plan ? (
              <details className={styles.plan} open>
                <summary>Lexikális keresési terv</summary>
                <p>
                  {plan.version} · {plan.status === "READY" ? "Kereshető" : "Pontosítás szükséges"}
                </p>
                <p>
                  Előállított kifejezés: <strong>{plan.generated_query || "(üres)"}</strong>
                </p>
                <p>
                  Felhasznált kifejezés:{" "}
                  <strong>{plan.effective_query ?? "pontosításra vár"}</strong>
                  {plan.query_override === null
                    ? " · automatikus előkészítés"
                    : " · kézi felülírás"}
                </p>
                <p>
                  Elhagyott szavak:{" "}
                  {plan.tokens
                    .filter((t) => t.action !== "KEEP")
                    .map(
                      (t) =>
                        `${t.text} (${t.action === "DUPLICATE" ? "ismétlés" : "kérdő-/segédszó"})`
                    )
                    .join(", ") || "nincs"}
                </p>
                {plan.messages.map((message) => (
                  <p key={message} className={styles.warning}>
                    {message}
                  </p>
                ))}
                <small>{plan.plan_sha256}</small>
              </details>
            ) : null}
            <label htmlFor="case-search-mode">Keresési mód</label>
            <select
              id="case-search-mode"
              disabled={loading}
              value={mode}
              onChange={(event) => {
                clear();
                setMode(event.target.value as typeof mode);
                setPlan(null);
              }}
            >
              <option value="all_terms">Minden keresőszó</option>
              <option value="any_term">Legalább egy keresőszó</option>
            </select>
            <label htmlFor="case-search-limit">Találati korlát</label>
            <select
              id="case-search-limit"
              disabled={loading}
              value={limit}
              onChange={(event) => {
                clear();
                setLimit(Number(event.target.value));
                setPlan(null);
              }}
            >
              {[5, 10, 20].map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
            <button
              className={styles.primary}
              disabled={
                loading ||
                busy ||
                !packageId ||
                !(inputMode === "question" ? question.trim() : query.trim()) ||
                archived
              }
            >
              {busy ? "Keresés…" : "Keresés indítása"}
            </button>
            <button type="button" disabled={loading || !packageId} onClick={() => loadHistory()}>
              Korábbi keresések
            </button>
          </form>
          {loading ? <p role="status">Betöltés…</p> : null}
          {archived ? (
            <p>A csomag már nem létezik; csak a megőrzött eredmény nyitható meg.</p>
          ) : null}
          <ul className={styles.history}>
            {history.map((item) => (
              <li key={item.id}>
                <button type="button" disabled={loading} onClick={() => loadHistory(item.id)}>
                  {item.query} · {new Date(item.created_at).toLocaleString("hu-HU")}
                </button>
              </li>
            ))}
          </ul>
        </aside>
        <section className={styles.results} aria-label="Keresési eredmény">
          {error ? (
            <p role="alert" className={styles.error}>
              {error}
            </p>
          ) : null}
          {!result ? (
            <h2>{busy ? "Keresés folyamatban…" : "Még nincs megnyitott keresési eredmény"}</h2>
          ) : (
            <>
              <h2>{outcomeLabel(result.outcome)}</h2>
              {result.question_plan ? (
                <p>
                  Eredeti teljes kérdés:{" "}
                  <strong className={styles.originalQuestion}>
                    {result.question_plan.original_question}
                  </strong>
                </p>
              ) : null}
              <p>
                <strong>{result.package_name}</strong> · rögzített módosítás:{" "}
                {result.package_revision}
              </p>
              <p>
                Keresés: <strong>{result.query}</strong> ·{" "}
                {result.search_mode === "all_terms" ? "Minden keresőszó" : "Legalább egy keresőszó"}
              </p>
              <p>
                Átvizsgálva: {result.searched_version_count}/{result.members.length} iratverzió,{" "}
                {result.searched_segment_count} szegmens.
              </p>
              <p>
                Visszaadva: {result.hits.length}/{result.total_hits} találat · korlát:{" "}
                {result.limit}
                {result.has_more ? " · további találatok nincsenek a listában" : ""}.
              </p>
              {result.scope_status === "PARTIAL_SCOPE" ? (
                <p className={styles.warning}>
                  Részleges feldolgozhatóság: nem minden hozzárendelt irat volt kereshető.
                </p>
              ) : null}
              <p className={styles.boundary}>
                A nulla találat csak e keresés eredménye, nem dokumentumszintű hiányállítás. A
                teljes kereshető hatókör sem jelent tartalmi teljességet.
              </p>
              <details className={styles.scope} open>
                <summary>Rögzített hatókör és feldolgozhatóság</summary>
                <ul>
                  {result.members.map((member) => (
                    <li key={member.member_id}>
                      <strong>{member.original_filename ?? "Elérhetetlen irat"}</strong>
                      <span>
                        {member.version === null
                          ? "Ismeretlen verziószám"
                          : `${member.version}. verzió`}{" "}
                        · {documentRoleLabels[member.role]} · kézi szerep
                      </span>
                      <span>
                        {member.status === "SEARCHED"
                          ? `${member.searched_segment_count} szegmens átvizsgálva, ${member.matched_segment_count} találat`
                          : `${member.error_code}: ${member.message}`}
                      </span>
                      <small>{member.document_version_id}</small>
                    </li>
                  ))}
                </ul>
              </details>
              {result.members.length > 0 &&
              !result.members.some((member) => member.role === "decision") ? (
                <p className={styles.warning}>
                  A rögzített csomagban nincs kézzel „Határozat” szerephez rendelt irat.
                </p>
              ) : null}
              {result.hits.length > 0 ? (
                <div
                  className={styles.comparisonTools}
                  role="group"
                  aria-label="Források kijelölése"
                >
                  <span>Kijelölve: {comparisonIds.length}/2 forrásrészlet</span>
                  <button
                    type="button"
                    disabled={comparisonIds.length !== 2}
                    onClick={openComparison}
                  >
                    Kijelölt források összevetése
                  </button>
                  <button
                    type="button"
                    disabled={!comparisonIds.length}
                    onClick={() => setComparisonIds([])}
                  >
                    Kijelölés törlése
                  </button>
                </div>
              ) : null}
              {result.hits.map((hit) => (
                <article
                  key={`${hit.document_version_id}:${hit.segment_id}`}
                  className={styles.hit}
                >
                  <div className={styles.hitHeader}>
                    <h3>
                      {hit.rank}. {hit.original_filename}
                    </h3>
                    <span>{hit.score} rangsorpont</span>
                  </div>
                  <label className={styles.comparisonPick}>
                    <input
                      type="checkbox"
                      checked={comparisonIds.includes(hit.segment_id)}
                      disabled={
                        comparisonIds.length === 2 && !comparisonIds.includes(hit.segment_id)
                      }
                      onChange={() =>
                        setComparisonIds((current) =>
                          current.includes(hit.segment_id)
                            ? current.filter((id) => id !== hit.segment_id)
                            : current.length < 2
                              ? [...current, hit.segment_id]
                              : current
                        )
                      }
                    />
                    Összevetéshez kijelölés
                  </label>
                  <p>
                    {hit.version}. verzió · {documentRoleLabels[hit.role]} (kézi) ·{" "}
                    {hit.page_number === null
                      ? "Oldalszám nem áll rendelkezésre"
                      : `${hit.page_number}. oldal`}
                    {hit.section ? ` · ${hit.section}` : ""}
                  </p>
                  <pre className={styles.primaryText}>
                    <Highlight hit={hit} />
                  </pre>
                  <button type="button" onClick={() => openSource(hit)}>
                    Eredeti forráshely megnyitása
                  </button>
                  <details className={styles.context}>
                    <summary>Rögzített találati környezet</summary>
                    {hit.context_segments
                      .filter((s) => s.id !== hit.segment_id)
                      .map((segment) => (
                        <section key={segment.id}>
                          <p>
                            {segment.page_number === null
                              ? "Oldalszám nélkül"
                              : `${segment.page_number}. oldal`}{" "}
                            · {segment.id}
                          </p>
                          <pre>{segment.text}</pre>
                        </section>
                      ))}
                  </details>
                </article>
              ))}
              <details className={styles.identification}>
                <summary>Keresésazonosítás</summary>
                <p>{result.id}</p>
                <p>
                  {result.package_retrieval_version} · {result.retrieval_version}
                </p>
                <p>Hatókör SHA-256: {result.scope_sha256}</p>
                <Link
                  href={`/decision/case-packages/search?package_id=${encodeURIComponent(result.case_package_id)}&search_id=${encodeURIComponent(result.id)}`}
                >
                  Mentett keresés közvetlen hivatkozása
                </Link>
              </details>
            </>
          )}
        </section>
      </div>
      <dialog
        ref={dialog}
        className={styles.dialog}
        onCancel={(event) => {
          event.preventDefault();
          closeSource();
        }}
      >
        <div className={styles.hitHeader}>
          <h2>Eredeti forráshely</h2>
          <button type="button" onClick={closeSource}>
            Bezárás
          </button>
        </div>
        {selectedHit ? (
          <p>
            {selectedHit.original_filename} · {selectedHit.version}. verzió ·{" "}
            {documentRoleLabels[selectedHit.role]} (kézi)
            <br />
            {selectedHit.document_version_id}
          </p>
        ) : null}
        {sourceError ? (
          <p role="alert">{sourceError}</p>
        ) : !source ? (
          <p role="status">Forrás ellenőrzése…</p>
        ) : (
          <>
            <section className={styles.primaryText}>
              <h3>
                Hivatkozott forrásszegmens ·{" "}
                {source.primary.page_number === null
                  ? "oldalszám nélkül"
                  : `${source.primary.page_number}. oldal`}
              </h3>
              <p>
                {source.primary.id} · [{source.primary.character_start},{" "}
                {source.primary.character_end})
              </p>
              <pre>{selectedHit ? <Highlight hit={selectedHit} /> : source.primary.text}</pre>
            </section>
            <h3>Környező forrásszöveg</h3>
            {source.context_segments.map((segment) => (
              <section className={styles.context} key={segment.id}>
                <p>
                  {segment.page_number === null
                    ? "Oldalszám nélkül"
                    : `${segment.page_number}. oldal`}{" "}
                  · {segment.id}
                </p>
                <pre>{segment.text}</pre>
              </section>
            ))}
          </>
        )}
      </dialog>
      {comparison ? (
        <SourceComparison
          key={`${comparison.result.id}:${comparison.hits[0].segment_id}:${comparison.hits[1].segment_id}`}
          result={comparison.result}
          hits={comparison.hits}
          onClose={() => setComparison(null)}
        />
      ) : null}
    </>
  );
}
