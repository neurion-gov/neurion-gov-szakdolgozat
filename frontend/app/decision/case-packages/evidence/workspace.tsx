"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { apiBaseUrl, type CasePackageSummary } from "../../../../lib/api";
import {
  type CaseEvidenceResult,
  type CaseEvidenceSource,
  type CaseEvidenceHistory,
  type OpenAIProfileStatus,
  caseEvidenceOutcome,
  groupCaseEvidenceClaims
} from "../../../../lib/case-evidence";
import { documentRoleLabels } from "../../../../lib/case-package-labels";
import styles from "../../evidence/workspace.module.css";
import { AIReviewPanel } from "./ai-review-panel";

async function read<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(
      typeof body?.detail === "string"
        ? body.detail
        : (body?.detail?.message ?? `Sikertelen kérés (${response.status}).`)
    );
  }
  return response.json();
}

export function CaseEvidenceWorkspace({
  initialPackageId = "",
  initialSessionId = ""
}: {
  initialPackageId?: string;
  initialSessionId?: string;
}) {
  const [packages, setPackages] = useState<CasePackageSummary[]>([]);
  const [packageId, setPackageId] = useState("");
  const [question, setQuestion] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [searchMode, setSearchMode] = useState<"all_terms" | "any_term">("all_terms");
  const [mode, setMode] = useState<"mock" | "ollama" | "openai">("mock");
  const [cloudProfile, setCloudProfile] = useState<OpenAIProfileStatus | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [loading, setLoading] = useState(true),
    [busy, setBusy] = useState(false),
    [more, setMore] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<CaseEvidenceResult | null>(null);
  const claimGroups = groupCaseEvidenceClaims(result?.claims ?? []);
  const [history, setHistory] = useState<CaseEvidenceHistory[]>([]);
  const [picked, setPicked] = useState<CaseEvidenceSource | null>(null);
  const [source, setSource] = useState<CaseEvidenceSource | null>(null),
    [sourceError, setSourceError] = useState("");
  const [archivedId, setArchivedId] = useState("");
  const epoch = useRef(0),
    sourceEpoch = useRef(0),
    offset = useRef(0);
  const active = useRef<AbortController | null>(null),
    dialog = useRef<HTMLDialogElement>(null);
  const root = (id: string) =>
    `${apiBaseUrl}/api/case-packages/${encodeURIComponent(id)}/evidence-sessions`;

  function closeSource() {
    sourceEpoch.current++;
    setPicked(null);
    setSource(null);
    setSourceError("");
  }
  function clear() {
    epoch.current++;
    active.current?.abort();
    active.current = null;
    setLoading(false);
    setBusy(false);
    setError("");
    setResult(null);
    setConfirmed(false);
    closeSource();
  }
  function display(data: CaseEvidenceResult) {
    setResult(data);
    setQuestion(data.question);
    setSearchQuery(data.search_query);
    setSearchMode(data.search_mode);
    setMode(data.mode);
    setConfirmed(false);
    window.history.replaceState(
      null,
      "",
      `?package_id=${encodeURIComponent(data.case_package_id)}&session_id=${encodeURIComponent(data.request_id)}`
    );
  }
  useEffect(() => {
    clear();
    setLoading(true);
    setPackages([]);
    setHistory([]);
    setArchivedId("");
    setPackageId("");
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
      if (initialPackageId && !rows.some((p) => p.id === initialPackageId)) {
        const response = await fetch(
          `${apiBaseUrl}/api/case-packages/${encodeURIComponent(initialPackageId)}`,
          { signal: controller.signal }
        );
        if (response.status === 404 && initialSessionId) setArchivedId(initialPackageId);
        else {
          const entry = await read<CasePackageSummary>(response);
          if (entry.id !== initialPackageId) throw new Error("Másik ügycsomag érkezett.");
          rows.push(entry);
        }
      }
      if (id !== epoch.current) return;
      setPackageId(initialPackageId);
      if (initialSessionId) {
        const data = await read<CaseEvidenceResult>(
          await fetch(`${root(initialPackageId)}/${encodeURIComponent(initialSessionId)}`, {
            signal: controller.signal
          })
        );
        if (id !== epoch.current) return;
        if (data.case_package_id !== initialPackageId || data.request_id !== initialSessionId)
          throw new Error("Másik próba érkezett.");
        if (!rows.some((p) => p.id === initialPackageId))
          rows.push({
            id: initialPackageId,
            name: `${data.search?.package_name ?? "Törölt csomag"} (archívum)`,
            revision: data.search?.package_revision ?? 0,
            created_at: data.created_at,
            updated_at: data.created_at
          });
        display(data);
      }
      setPackages(rows);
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
  }, [initialPackageId, initialSessionId]);
  useEffect(() => {
    if (picked && dialog.current && !dialog.current.open) dialog.current.showModal();
    if (!picked) dialog.current?.close();
  }, [picked]);

  useEffect(() => {
    setCloudProfile(null);
    if (mode !== "openai" || !packageId) return;
    const controller = new AbortController();
    fetch(
      `${apiBaseUrl}/api/case-packages/${encodeURIComponent(packageId)}/openai-analysis-profile`,
      { signal: controller.signal }
    )
      .then((response) => read<OpenAIProfileStatus>(response))
      .then((profile) => {
        if (!controller.signal.aborted) setCloudProfile(profile);
      })
      .catch(() => {
        if (!controller.signal.aborted)
          setCloudProfile({ ready: false, message: "Az OpenAI-profil nem érhető el." });
      });
    return () => controller.abort();
  }, [mode, packageId, result?.request_id]);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (
      active.current ||
      loading ||
      !packageId ||
      packageId === archivedId ||
      !question.trim() ||
      !searchQuery.trim() ||
      (mode !== "mock" && !confirmed) ||
      (mode === "openai" && !cloudProfile?.ready)
    )
      return;
    clear();
    const id = epoch.current,
      requestId = crypto.randomUUID(),
      controller = new AbortController();
    active.current = controller;
    setBusy(true);
    try {
      const data = await read<CaseEvidenceResult>(
        await fetch(root(packageId), {
          method: "POST",
          signal: controller.signal,
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            request_id: requestId,
            question,
            search_query: searchQuery,
            search_mode: searchMode,
            mode,
            confirm_live: mode === "ollama" && confirmed,
            ...(mode === "openai"
              ? {
                  confirm_openai: confirmed,
                  expected_openai_profile_sha256: cloudProfile?.profile_sha256
                }
              : {})
          })
        })
      );
      if (id !== epoch.current) return;
      if (
        data.request_id !== requestId ||
        data.case_package_id !== packageId ||
        data.question !== question ||
        data.search_query !== searchQuery ||
        data.search_mode !== searchMode ||
        data.mode !== mode
      )
        throw new Error("A válasz nem a beküldött kéréshez tartozik.");
      display(data);
    } catch (reason) {
      if (id === epoch.current)
        setError(reason instanceof Error ? reason.message : "A próba sikertelen.");
    } finally {
      if (id === epoch.current) {
        active.current = null;
        setBusy(false);
      }
    }
  }
  async function loadMore() {
    if (loading) return;
    setLoading(true);
    const id = epoch.current;
    try {
      const rows = await read<CasePackageSummary[]>(
        await fetch(`${apiBaseUrl}/api/case-packages?limit=100&offset=${offset.current}`)
      );
      if (id !== epoch.current) return;
      offset.current += rows.length;
      setMore(rows.length === 100);
      setPackages((current) => [
        ...current,
        ...rows.filter((row) => !current.some((p) => p.id === row.id))
      ]);
    } catch (reason) {
      if (id === epoch.current) setError(String(reason));
    } finally {
      if (id === epoch.current) setLoading(false);
    }
  }
  async function loadHistory(sessionId?: string) {
    if (!packageId) return;
    clear();
    const id = epoch.current;
    try {
      if (sessionId) {
        const data = await read<CaseEvidenceResult>(
          await fetch(`${root(packageId)}/${encodeURIComponent(sessionId)}`)
        );
        if (id !== epoch.current) return;
        if (data.request_id !== sessionId || data.case_package_id !== packageId)
          throw new Error("Másik csomag próbája érkezett.");
        display(data);
      } else {
        const rows = await read<CaseEvidenceHistory[]>(await fetch(root(packageId)));
        if (id === epoch.current) setHistory(rows);
      }
    } catch (reason) {
      if (id === epoch.current)
        setError(reason instanceof Error ? reason.message : "Nem tölthető be.");
    }
  }
  async function openSource(claimId: string, citation: CaseEvidenceSource) {
    if (!result) return;
    const id = ++sourceEpoch.current;
    setPicked(citation);
    setSource(null);
    setSourceError("");
    try {
      const data = await read<{
        request_id: string;
        case_package_id: string;
        claim_id: string;
        package_sha256: string;
        source: CaseEvidenceSource;
      }>(
        await fetch(
          `${root(result.case_package_id)}/${encodeURIComponent(result.request_id)}/claims/${encodeURIComponent(claimId)}/sources/${encodeURIComponent(citation.source_id)}`
        )
      );
      if (id !== sourceEpoch.current) return;
      if (
        data.request_id !== result.request_id ||
        data.case_package_id !== result.case_package_id ||
        data.claim_id !== claimId ||
        data.package_sha256 !== result.package_sha256 ||
        Object.keys(citation).some(
          (key) =>
            data.source[key as keyof CaseEvidenceSource] !==
            citation[key as keyof CaseEvidenceSource]
        )
      )
        throw new Error("A forrás nem az állítás rögzített bizonyítéka.");
      setSource(data.source);
    } catch (reason) {
      if (id === sourceEpoch.current)
        setSourceError(reason instanceof Error ? reason.message : "Nem nyitható meg.");
    }
  }

  return (
    <>
      <header className={styles.header}>
        <div>
          <p className="eyebrow">DECISION · ügycsomag</p>
          <h1>Forrásalapú csomagválasz</h1>
        </div>
        <Link href="/decision/case-packages/search">Keresés és összevetés</Link>
      </header>
      <p className={styles.disclaimer}>
        Helyi prototípus, ACL nélkül. Minden válasz DRAFT; a pontos hivatkozás nem szemantikai
        igazolás. A kézi iratszerep nem elfogadási bizonyíték.
      </p>
      <div className={styles.layout}>
        <aside>
          <form className={styles.form} aria-label="Csomagalapú válaszadás" onSubmit={submit}>
            <fieldset disabled={loading}>
              <legend>Új helyi próba</legend>
              <label htmlFor="answer-package">Ügycsomag</label>
              <select
                id="answer-package"
                value={packageId}
                required
                onChange={(e) => {
                  clear();
                  setPackageId(e.target.value);
                  setHistory([]);
                }}
              >
                <option value="">Válasszon csomagot</option>
                {packages.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
              {more ? (
                <button type="button" onClick={loadMore}>
                  További csomagok
                </button>
              ) : null}
              <label htmlFor="case-question">Teljes kérdés</label>
              <textarea
                id="case-question"
                rows={5}
                required
                maxLength={6000}
                value={question}
                onChange={(e) => {
                  clear();
                  setQuestion(e.target.value);
                }}
              />
              <label htmlFor="case-search">Rövid keresőkifejezés</label>
              <input
                id="case-search"
                required
                maxLength={200}
                value={searchQuery}
                onChange={(e) => {
                  clear();
                  setSearchQuery(e.target.value);
                }}
              />
              <label htmlFor="answer-search-mode">Keresési mód</label>
              <select
                id="answer-search-mode"
                value={searchMode}
                onChange={(e) => {
                  clear();
                  setSearchMode(e.target.value as typeof searchMode);
                }}
              >
                <option value="all_terms">Minden keresőszó</option>
                <option value="any_term">Legalább egy keresőszó</option>
              </select>
              <label htmlFor="case-answer-mode">Válaszmód</label>
              <select
                id="case-answer-mode"
                value={mode}
                onChange={(e) => {
                  clear();
                  setMode(e.target.value as typeof mode);
                }}
              >
                <option value="mock">Mock tesztválasz</option>
                <option value="ollama">Helyi Ollama · qwen3.5:35b</option>
                <option value="openai">OpenAI · online adatküldés</option>
              </select>
              {mode === "openai" ? (
                <div role="status">
                  <p>{cloudProfile?.message ?? "OpenAI-profil betöltése…"}</p>
                  {cloudProfile?.model ? (
                    <p>
                      {cloudProfile.model} · kérésenként {cloudProfile.per_request_limit_usd} USD ·
                      összesen {cloudProfile.total_limit_usd} USD · foglalt{" "}
                      {cloudProfile.reserved_total_usd} USD
                    </p>
                  ) : null}
                </div>
              ) : null}
              {mode !== "mock" ? (
                <label>
                  <input
                    type="checkbox"
                    checked={confirmed}
                    onChange={(e) => setConfirmed(e.target.checked)}
                  />{" "}
                  {mode === "openai"
                    ? "Hozzájárulok a kérdés és a kiválasztott csomagból kikeresett források, iratnevek egyszeri OpenAI-adatküldéséhez."
                    : "Egyetlen helyi generálás indítását kérem."}
                </label>
              ) : (
                <span className={styles.mock}>MOCK · nincs valódi modellhívás</span>
              )}
              <button
                className={styles.submit}
                disabled={
                  busy ||
                  !packageId ||
                  packageId === archivedId ||
                  !question.trim() ||
                  !searchQuery.trim() ||
                  (mode !== "mock" && !confirmed) ||
                  (mode === "openai" && !cloudProfile?.ready)
                }
              >
                {busy ? "Feldolgozás…" : "Próba indítása"}
              </button>
              <button type="button" disabled={!packageId} onClick={() => loadHistory()}>
                Mentett próbák
              </button>
            </fieldset>
          </form>
          {archivedId === packageId && packageId ? (
            <p>A törölt csomag korábbi próbái visszanyithatók; új futás nem indítható.</p>
          ) : null}
          <ul>
            {history.map((row) => (
              <li key={row.request_id}>
                <button type="button" onClick={() => loadHistory(row.request_id)}>
                  {row.question} · {row.mode}
                </button>
              </li>
            ))}
          </ul>
        </aside>
        <section className={styles.results} aria-label="Csomagválasz eredménye">
          {error ? (
            <p role="alert" className={styles.error}>
              {error}
            </p>
          ) : null}
          {!result ? (
            <h2>{busy ? "Próba folyamatban…" : "Nincs megnyitott próba"}</h2>
          ) : (
            <>
              <span className={styles.draft}>
                DRAFT ·{" "}
                {result.mode === "mock"
                  ? "MOCK TESZTVÁLASZ"
                  : result.mode === "ollama"
                    ? "HELYI OLLAMA"
                    : result.request_metadata.transport_origin === "SUBSTITUTED_HTTP"
                      ? "OPENAI · HELYETTESÍTETT HTTP"
                      : "OPENAI · ONLINE"}
              </span>
              <h2>{caseEvidenceOutcome(result.outcome)}</h2>
              <p>{result.question}</p>
              <p>
                {result.search?.package_name} · keresés: {result.search_query} ·{" "}
                {result.search_mode === "all_terms" ? "Minden keresőszó" : "Legalább egy keresőszó"}
              </p>
              {result.error ? (
                <p role="alert" className={styles.error}>
                  {result.error}
                </p>
              ) : null}
              <p>Emberi felülvizsgálat szükséges; nincs szemantikai vagy számítási jóváhagyás.</p>
              {result.mode === "openai" ? (
                <details className={styles.context}>
                  <summary>OpenAI-kérés és költségbecslés</summary>
                  <p>
                    {result.request_metadata.model} ·{" "}
                    {result.request_metadata.response_id ?? "nincs válaszazonosító"} ·{" "}
                    {result.request_metadata.finish_reason ?? "nincs lezárási ok"}
                  </p>
                  <p>
                    Helyi becslés, nem szolgáltatói runtime-igazolás. Becsült költség:{" "}
                    {result.request_metadata.context_cost_estimate?.estimated_cost_usd ?? "–"} USD;
                    foglalás:{" "}
                    {result.request_metadata.context_cost_estimate?.reservation_usd ?? "–"} USD.
                  </p>
                  <p>A megszakítás nem vonja vissza a már elküldött kérést vagy annak költségét.</p>
                </details>
              ) : null}
              <Link
                href={`/decision/case-packages/review?package_id=${encodeURIComponent(result.case_package_id)}&session_id=${encodeURIComponent(result.request_id)}`}
              >
                Emberi ellenőrzés megnyitása
              </Link>
              {claimGroups.length < result.claims.length ? (
                <div role="alert" className={styles.warning}>
                  <p>Ismétlődő modellválasz</p>
                  <p>
                    {result.claims.length} tárolt állítás, {claimGroups.length} megjelenítési
                    csoport. Az azonos mezőket és pontos forrásokat ismétlő példányok nem külön
                    érdemi eredmények. A nyers válasz és a tárolt állítások változatlanok; az
                    összevont megjelenítés nem tartalmi javítás vagy teljességi igazolás.
                  </p>
                </div>
              ) : null}
              {result.search ? (
                <>
                  <p>
                    Rögzített összeállítás: {result.search.package_revision} · átvizsgálva{" "}
                    {result.search.searched_version_count}/{result.search.members.length}{" "}
                    iratverzió.
                  </p>
                  <p>
                    Találati korlát: {result.search.limit}; visszaadva: {result.search.hits.length}/
                    {result.search.total_hits} találat.
                  </p>
                  {!result.search.members.some((m) => m.role === "decision") ? (
                    <p className={styles.warning}>
                      A rögzített csomagban nincs kézzel „Határozat” szerephez rendelt irat. Ez nem
                      jelenti azt, hogy nem született döntés.
                    </p>
                  ) : null}
                  {result.search.scope_status === "PARTIAL_SCOPE" ||
                  result.search.has_more ||
                  result.package?.status === "PARTIAL_TRANSFER" ? (
                    <p className={styles.warning}>
                      Részleges forrásátadás vagy keresési hatókör; nem teljes dokumentumvizsgálat.
                    </p>
                  ) : null}
                  <details className={styles.context}>
                    <summary>Rögzített iratverziók és kimaradások</summary>
                    {result.search.members.map((m) => (
                      <p key={m.member_id}>
                        {m.original_filename ?? "Elérhetetlen irat"} · {m.version ?? "?"}. verzió ·{" "}
                        {documentRoleLabels[m.role]} (kézi) ·{" "}
                        {m.status === "SEARCHED" ? "kereshető" : `${m.error_code}: ${m.message}`}
                        <br />
                        {m.document_version_id}
                      </p>
                    ))}
                  </details>
                  <Link
                    href={`/decision/case-packages/search?package_id=${encodeURIComponent(result.case_package_id)}&search_id=${encodeURIComponent(result.search.id)}`}
                  >
                    Eredeti találatok és kétforrásos összevetés
                  </Link>
                </>
              ) : null}
              {result.package ? (
                <details className={styles.context}>
                  <summary>Bizonyítékcsomag és kihagyott találatok</summary>
                  <p>
                    {result.package.status} · átadva: {result.package.selected_hits.length} találat
                    · korlát: {result.package.max_bytes} UTF-8 bájt.
                  </p>
                  <p>
                    A teljesen átadott találati lista sem igazol dokumentumszintű teljességet. Nulla
                    találat nem dokumentumszintű hiányállítás.
                  </p>
                  {result.package.omitted_hits.map((h) => (
                    <p key={h.input_position}>
                      {h.rank}. találat · {h.segment_id} · {h.reason}
                    </p>
                  ))}
                  <p>{result.package_sha256}</p>
                </details>
              ) : null}
              {claimGroups.map(({ claim, factIds }) => (
                <article className={styles.fact} key={claim.fact_id}>
                  <h3>DRAFT · {claim.fact_id}</h3>
                  <p>{claim.statement}</p>
                  {factIds.length > 1 ? (
                    <>
                      <p>{factIds.length} előfordulás, egy megjelenítési csoport.</p>
                      <details className={styles.context}>
                        <summary>Eredeti állításazonosítók</summary>
                        <p>{factIds.join(", ")}</p>
                      </details>
                    </>
                  ) : null}
                  {claim.source_citations.map((c) => (
                    <section className={styles.evidence} key={c.source_id}>
                      <span>
                        {c.original_filename} · {c.version}. verzió · {documentRoleLabels[c.role]}{" "}
                        (kézi) ·{" "}
                        {c.page_number === null ? "oldalszám nélkül" : `${c.page_number}. oldal`}
                      </span>
                      <button type="button" onClick={() => openSource(claim.fact_id, c)}>
                        Állítás eredeti forrása
                      </button>
                    </section>
                  ))}
                </article>
              ))}
              <AIReviewPanel
                key={`${result.case_package_id}:${result.request_id}`}
                result={result}
              />
              <details className={styles.context}>
                <summary>Próbaazonosítás</summary>
                <p>
                  {result.request_id} · {result.duration_ms} ms
                </p>
                <p>
                  {result.request_metadata.prompt_version} · {result.request_metadata.sha256}
                </p>
                <p>
                  Keresés: {result.calls.search}, providerhívás: {result.calls.provider}, generálási
                  HTTP: {result.calls.generation}, retry: {result.calls.retry}, fallback:{" "}
                  {result.calls.fallback}
                </p>
              </details>
            </>
          )}
        </section>
      </div>
      <dialog
        ref={dialog}
        className={styles.dialog}
        onCancel={(e) => {
          e.preventDefault();
          closeSource();
        }}
      >
        <header className={styles.dialogHeader}>
          <h2>Állítás eredeti forrása</h2>
          <button type="button" onClick={closeSource}>
            Bezárás
          </button>
        </header>
        {picked ? (
          <p>
            {picked.original_filename} · {picked.version}. verzió ·{" "}
            {documentRoleLabels[picked.role]} (kézi) ·{" "}
            {picked.page_number === null ? "oldalszám nélkül" : `${picked.page_number}. oldal`}
            <br />
            {picked.document_version_id}
          </p>
        ) : null}
        {sourceError ? (
          <p role="alert" className={styles.error}>
            {sourceError}
          </p>
        ) : !source ? (
          <p role="status">Forrás ellenőrzése…</p>
        ) : (
          <>
            <p>
              {source.segment_id} · [{source.document_start}, {source.document_end})
            </p>
            <pre className={styles.target}>{source.exact_text}</pre>
            <p>A pontos forráshely nem szemantikai igazolás.</p>
          </>
        )}
      </dialog>
    </>
  );
}
