"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { apiBaseUrl } from "../../../../lib/api";
import {
  caseEvidenceOutcome,
  groupCaseEvidenceClaims,
  type CaseEvidenceSource
} from "../../../../lib/case-evidence";
import {
  emptyReview,
  reviewDecisionLabels,
  sameSource,
  type ClaimHumanReview,
  type HumanReviewRecord,
  type ReviewContext,
  type ReviewDecision,
  type ReviewDraft
} from "../../../../lib/case-evidence-review";
import { documentRoleLabels } from "../../../../lib/case-package-labels";
import shared from "../../evidence/workspace.module.css";
import styles from "./workspace.module.css";

async function read<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    const fields = Array.isArray(data?.detail)
      ? data.detail
          .filter(
            (item: { loc?: unknown; msg?: unknown }) =>
              Array.isArray(item?.loc) &&
              item.loc.every((part: unknown) => ["string", "number"].includes(typeof part)) &&
              typeof item.msg === "string"
          )
          .map(
            (item: { loc: Array<string | number>; msg: string }) =>
              `${item.loc.join(".")}: ${item.msg}`
          )
          .join("; ")
      : "";
    throw new Error(
      typeof data?.detail === "string"
        ? data.detail
        : fields || `Sikertelen kérés (${response.status}).`
    );
  }
  return response.json();
}
const referenceKey = (source: { source_id: string; document_version_id: string }) =>
  `${source.document_version_id}:${source.source_id}`;

export function CaseEvidenceReviewWorkspace({
  packageId,
  sessionId
}: {
  packageId: string;
  sessionId: string;
}) {
  const root = `${apiBaseUrl}/api/case-packages/${encodeURIComponent(packageId)}/evidence-sessions/${encodeURIComponent(sessionId)}`;
  const [context, setContext] = useState<ReviewContext | null>(null);
  const [draft, setDraft] = useState<ReviewDraft>(emptyReview);
  const [revision, setRevision] = useState(0);
  const [reload, setReload] = useState(0);
  const [pickedIds, setPickedIds] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [message, setMessage] = useState("");
  const [cache, setCache] = useState<Record<string, CaseEvidenceSource>>({});
  const [picker, setPicker] = useState<string | null>(null),
    [version, setVersion] = useState("");
  const [catalog, setCatalog] = useState<CaseEvidenceSource[]>([]),
    [offset, setOffset] = useState(0),
    [total, setTotal] = useState(0);
  const [catalogLoading, setCatalogLoading] = useState(false),
    [catalogError, setCatalogError] = useState("");
  const [opened, setOpened] = useState<CaseEvidenceSource | null>(null),
    [original, setOriginal] = useState<CaseEvidenceSource | null>(null),
    [sourceError, setSourceError] = useState("");
  const epoch = useRef(0),
    sourceEpoch = useRef(0),
    dialog = useRef<HTMLDialogElement>(null);
  const active = useRef<AbortController | null>(null);
  const pending = useRef<{ key: string; body: unknown } | null>(null);
  const latest = context?.records.at(-1)?.revision ?? 0;
  const historical = revision > 0 && revision !== latest;
  const groups = groupCaseEvidenceClaims(context?.result.claims ?? []);
  const selectedRecord = context?.records.find(
    (r) =>
      r.revision === revision &&
      r.binding.case_package_id === packageId &&
      r.binding.session_id === sessionId
  );
  const savedReview = selectedRecord?.review ?? emptyReview();
  const unsaved = JSON.stringify(draft) !== JSON.stringify(savedReview);

  function cacheSources(sources: CaseEvidenceSource[]) {
    setCache((previous) => ({
      ...previous,
      ...Object.fromEntries(sources.map((s) => [referenceKey(s), s]))
    }));
  }
  function selectRecord(record?: HumanReviewRecord) {
    closeSource();
    setDraft(record ? structuredClone(record.review) : emptyReview());
    setRevision(record?.revision ?? 0);
    if (record) cacheSources(Object.values(record.addition_sources).flat());
    setMessage("");
    setError("");
    setPicker(null);
    pending.current = null;
  }
  useEffect(() => {
    const id = ++epoch.current,
      controller = new AbortController();
    active.current?.abort();
    active.current = null;
    setContext(null);
    setDraft(emptyReview());
    setCache({});
    setOpened(null);
    setOriginal(null);
    setPicker(null);
    setError("");
    setMessage("");
    setBusy(false);
    setRevision(0);
    setPickedIds({});
    (async () => {
      const data = await read<ReviewContext>(
        await fetch(`${root}/human-reviews`, { signal: controller.signal })
      );
      if (id !== epoch.current) return;
      if (
        data.binding.case_package_id !== packageId ||
        data.binding.session_id !== sessionId ||
        data.result.request_id !== sessionId ||
        data.result.case_package_id !== packageId
      )
        throw new Error("Másik próbához tartozó értékelés érkezett.");
      setContext(data);
      cacheSources(data.result.package?.sources ?? []);
      selectRecord(data.records.at(-1));
    })().catch((reason) => {
      if (id === epoch.current && !controller.signal.aborted) setError(reason.message);
    });
    return () => {
      controller.abort();
      active.current?.abort();
      active.current = null;
      epoch.current++;
      sourceEpoch.current++;
    };
  }, [root, packageId, sessionId, reload]);
  useEffect(() => {
    if (opened && dialog.current && !dialog.current.open) dialog.current.showModal();
    if (!opened) dialog.current?.close();
  }, [opened]);
  useEffect(() => {
    const controller = new AbortController(),
      id = epoch.current;
    setCatalog([]);
    setCatalogError("");
    setTotal(0);
    if (!picker || !version) {
      setCatalogLoading(false);
      return;
    }
    setCatalogLoading(true);
    (async () => {
      const data = await read<{
        case_package_id: string;
        session_id: string;
        document_version_id: string;
        sources: CaseEvidenceSource[];
        total: number;
      }>(
        await fetch(
          `${root}/review-sources?document_version_id=${encodeURIComponent(version)}&limit=25&offset=${offset}`,
          { signal: controller.signal }
        )
      );
      if (id !== epoch.current || controller.signal.aborted) return;
      if (
        data.case_package_id !== packageId ||
        data.session_id !== sessionId ||
        data.document_version_id !== version ||
        data.sources.some((s) => s.document_version_id !== version)
      )
        throw new Error("Eltérő verzió forrásai érkeztek.");
      setCatalog(data.sources);
      setTotal(data.total);
      cacheSources(data.sources);
    })()
      .catch((reason) => {
        if (id === epoch.current && !controller.signal.aborted) setCatalogError(reason.message);
      })
      .finally(() => {
        if (id === epoch.current && !controller.signal.aborted) setCatalogLoading(false);
      });
    return () => controller.abort();
  }, [root, packageId, sessionId, picker, version, offset]);

  function closeSource() {
    sourceEpoch.current++;
    setOpened(null);
    setOriginal(null);
    setSourceError("");
  }
  async function openSource(source: CaseEvidenceSource) {
    const id = ++sourceEpoch.current,
      sessionEpoch = epoch.current;
    setOpened(source);
    setOriginal(null);
    setSourceError("");
    try {
      const data = await read<{
        case_package_id: string;
        session_id: string;
        source: CaseEvidenceSource;
      }>(
        await fetch(
          `${root}/review-sources/${encodeURIComponent(source.source_id)}?document_version_id=${encodeURIComponent(source.document_version_id)}`
        )
      );
      if (id !== sourceEpoch.current || sessionEpoch !== epoch.current) return;
      if (
        data.case_package_id !== packageId ||
        data.session_id !== sessionId ||
        !sameSource(source, data.source)
      )
        throw new Error("A forrás nem a rögzített bizonyítéknak felel meg.");
      setOriginal(data.source);
    } catch (reason) {
      if (id === sourceEpoch.current && sessionEpoch === epoch.current)
        setSourceError((reason as Error).message);
    }
  }
  function updateClaim(factId: string, fields: Partial<ClaimHumanReview>) {
    setDraft((previous) => {
      const found = previous.claim_reviews.find((r) => r.fact_id === factId);
      const next = {
        fact_id: factId,
        decision: "REVIEW_REQUIRED" as ReviewDecision,
        rationale: "",
        corrected_text: null,
        ...found,
        ...fields
      };
      return {
        ...previous,
        claim_reviews: [...previous.claim_reviews.filter((r) => r.fact_id !== factId), next]
      };
    });
  }
  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!context || historical || active.current) return;
    if (draft.claim_reviews.some((r) => r.corrected_text !== null && !r.corrected_text.trim())) {
      setError("A javított szöveg nem lehet csupa szóköz; törölje vagy adjon meg érdemi szöveget.");
      return;
    }
    const key = JSON.stringify({ draft, latest, binding: context.binding.result_sha256 });
    if (pending.current?.key !== key)
      pending.current = {
        key,
        body: {
          submission_id: crypto.randomUUID(),
          base_revision: latest,
          expected_result_sha256: context.binding.result_sha256,
          review: draft
        }
      };
    const controller = new AbortController(),
      id = epoch.current;
    active.current = controller;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const record = await read<HumanReviewRecord>(
        await fetch(`${root}/human-reviews`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(pending.current.body),
          signal: controller.signal
        })
      );
      if (id !== epoch.current) return;
      if (
        record.binding.case_package_id !== packageId ||
        record.binding.session_id !== sessionId ||
        record.binding.result_sha256 !== context.binding.result_sha256
      )
        throw new Error("Másik próbához tartozó mentés érkezett.");
      setContext((previous) =>
        previous
          ? {
              ...previous,
              records: [
                ...previous.records.filter((r) => r.revision !== record.revision),
                record
              ].sort((a, b) => a.revision - b.revision)
            }
          : previous
      );
      selectRecord(record);
      setMessage(`${record.revision}. értékelési változat mentve.`);
    } catch (reason) {
      if (id === epoch.current && !controller.signal.aborted) setError((reason as Error).message);
    } finally {
      if (id === epoch.current && active.current === controller) {
        active.current = null;
        setBusy(false);
      }
    }
  }
  const metadata = (source: CaseEvidenceSource) =>
    `${source.original_filename} · ${source.version}. verzió · ${documentRoleLabels[source.role]} (kézi) · ${source.page_number === null ? "oldalszám nélkül" : `${source.page_number}. oldal`}`;
  const options = (
    <>
      <option value="">Nem minősített</option>
      {Object.entries(reviewDecisionLabels).map(([value, label]) => (
        <option key={value} value={value}>
          {label}
        </option>
      ))}
    </>
  );

  return (
    <>
      <header className={styles.header}>
        <h1>Emberi ellenőrzés</h1>
        <p className={shared.disclaimer}>
          Helyi prototípus, ACL nélkül. Az emberi minősítés nem állít PROVEN vagy számítási
          alkalmasságot. A modellválasz DRAFT marad.
        </p>
      </header>
      {error ? (
        <p role="alert" className={shared.error}>
          {error}
        </p>
      ) : null}
      {!context ? (
        <p role="status">
          {error ? "Az értékelési nézet nem elérhető." : "Értékelési nézet betöltése…"}
        </p>
      ) : (
        <>
          <h2>{context.result.question}</h2>
          <p>
            {context.result.search?.package_name} ·{" "}
            {context.result.mode === "mock" ? "MOCK" : "mentett Ollama-válasz"} ·{" "}
            {caseEvidenceOutcome(context.result.outcome)}
          </p>
          <p className={styles.metadata}>
            Próba: {sessionId} · rögzített iratverziók:{" "}
            {context.binding.members
              .map((m) => `${m.original_filename ?? "Elérhetetlen irat"} v${m.version ?? "?"}`)
              .join("; ")}
          </p>
          <Link
            href={`/decision/case-packages/evidence?package_id=${encodeURIComponent(packageId)}&session_id=${encodeURIComponent(sessionId)}`}
          >
            Eredeti csomagválasz megnyitása
          </Link>
          <div className={styles.toolbar}>
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                if (
                  window.confirm(
                    "A nem mentett módosítások elvesznek. Betölti a legutóbbi értékeléseket?"
                  )
                )
                  setReload((value) => value + 1);
              }}
            >
              Értékelések frissítése
            </button>
            <label>
              Értékelési változat
              <select
                aria-label="Értékelési változat"
                value={revision}
                disabled={busy || !context.records.length}
                onChange={(e) => {
                  if (
                    unsaved &&
                    !window.confirm(
                      "A nem mentett módosítások elvesznek. Megnyitja a másik értékelési változatot?"
                    )
                  )
                    return;
                  selectRecord(context.records.find((r) => r.revision === Number(e.target.value)));
                }}
              >
                {!context.records.length ? (
                  <option value={0}>Még nincs mentett értékelés</option>
                ) : (
                  context.records.map((r) => (
                    <option key={r.revision} value={r.revision}>
                      {r.revision}. változat · {new Date(r.recorded_at).toLocaleString("hu-HU")}
                    </option>
                  ))
                )}
              </select>
            </label>
            {historical ? (
              <button type="button" onClick={() => selectRecord(context.records.at(-1))}>
                Legutóbbi változat szerkesztése
              </button>
            ) : null}
            {selectedRecord ? (
              <a
                href={`${root}/human-reviews/${selectedRecord.revision}/export.docx?submission_id=${encodeURIComponent(selectedRecord.submission_id)}`}
                aria-describedby="human-review-export-note"
              >
                Word letöltése (.docx)
              </a>
            ) : null}
          </div>
          {selectedRecord ? (
            <p id="human-review-export-note" className={styles.metadata}>
              Kiválasztott mentett értékelés: {selectedRecord.revision}. változat. A nem mentett
              módosítások nem kerülnek a Word-dokumentumba.
            </p>
          ) : null}
          <p>
            Ellenőrző személy: nincs hitelesített személyazonosítás. A rögzítés időpontját a
            kiszolgáló naplózza.
          </p>
          {historical ? (
            <p className={styles.status}>Korábbi értékelési változat, csak olvasható.</p>
          ) : null}
          {message ? (
            <p role="status" className={styles.status}>
              {message}
            </p>
          ) : null}
          <form className={styles.form} aria-label="Emberi értékelőlap" onSubmit={save}>
            <fieldset disabled={busy}>
              <legend>A válasz egészének emberi értékelése</legend>
              <label>
                Összesített emberi minősítés
                <select
                  disabled={historical}
                  value={draft.overall_decision ?? ""}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      overall_decision: (e.target.value || null) as ReviewDecision | null
                    })
                  }
                >
                  {options}
                </select>
              </label>
              <label>
                Összesített indoklás
                <textarea
                  disabled={historical}
                  aria-label="Összesített indoklás"
                  maxLength={1000}
                  rows={2}
                  value={draft.overall_rationale}
                  onChange={(e) => setDraft({ ...draft, overall_rationale: e.target.value })}
                />
              </label>
              <h2>Eredeti modellállítások és emberi értékelésük</h2>
              {!context.result.claims.length ? (
                <p>
                  Nincs tárolt modellállítás. Emberi minősítés és forráshoz kötött kiegészítés ettől
                  még rögzíthető; ez nem helyes üres modellválasz igazolása.
                </p>
              ) : null}
              {groups.length < context.result.claims.length ? (
                <p className={shared.warning}>
                  Ismétlődő modellválasz: {context.result.claims.length} eredeti állítás,{" "}
                  {groups.length} megjelenítési csoport. A minősítés csak a külön kiválasztott
                  állításazonosítóhoz tartozik.
                </p>
              ) : null}
              {groups.map(({ claim, factIds }) => {
                const factId = pickedIds[claim.fact_id] ?? claim.fact_id;
                const entry = draft.claim_reviews.find((r) => r.fact_id === factId);
                return (
                  <article className={styles.claim} key={claim.fact_id}>
                    <section>
                      <h3>DRAFT modellállítás · {factId}</h3>
                      <p>{claim.statement}</p>
                      {factIds.length > 1 ? (
                        <label>
                          {factIds.length} előfordulás · Állításazonosító
                          <select
                            aria-label={`Állításazonosító ${claim.fact_id}`}
                            value={factId}
                            onChange={(e) =>
                              setPickedIds({ ...pickedIds, [claim.fact_id]: e.target.value })
                            }
                          >
                            {factIds.map((id) => (
                              <option key={id} value={id}>
                                {id} ·{" "}
                                {reviewDecisionLabels[
                                  draft.claim_reviews.find((r) => r.fact_id === id)
                                    ?.decision as ReviewDecision
                                ] ?? "nem minősített"}
                              </option>
                            ))}
                          </select>
                        </label>
                      ) : null}
                      {claim.source_citations.map((s) => (
                        <details className={styles.source} key={s.source_id}>
                          <summary>{metadata(s)}</summary>
                          <pre>{s.exact_text}</pre>
                          <p>
                            {s.document_version_id} · [{s.document_start}, {s.document_end})
                          </p>
                          <button type="button" onClick={() => openSource(s)}>
                            Eredeti forrás ellenőrzése
                          </button>
                        </details>
                      ))}
                    </section>
                    <section className={styles.human}>
                      <h3>Emberi értékelés · {factId}</h3>
                      <label>
                        Minősítés {factId}
                        <select
                          aria-label={`Minősítés ${factId}`}
                          value={entry?.decision ?? ""}
                          disabled={historical}
                          onChange={(e) =>
                            e.target.value
                              ? updateClaim(factId, { decision: e.target.value as ReviewDecision })
                              : setDraft({
                                  ...draft,
                                  claim_reviews: draft.claim_reviews.filter(
                                    (r) => r.fact_id !== factId
                                  )
                                })
                          }
                        >
                          {options}
                        </select>
                      </label>
                      <label>
                        Indoklás {factId}
                        <textarea
                          disabled={!entry || historical}
                          aria-label={`Indoklás ${factId}`}
                          rows={3}
                          maxLength={1000}
                          value={entry?.rationale ?? ""}
                          onChange={(e) => updateClaim(factId, { rationale: e.target.value })}
                        />
                      </label>
                      <label>
                        Javított szöveg {factId}
                        <textarea
                          disabled={!entry || historical}
                          aria-label={`Javított szöveg ${factId}`}
                          rows={3}
                          maxLength={1200}
                          value={entry?.corrected_text ?? ""}
                          onChange={(e) =>
                            updateClaim(factId, { corrected_text: e.target.value || null })
                          }
                        />
                      </label>
                      <p>
                        A javított szöveg emberi javaslat; az eredeti modellállítás nem módosul.
                      </p>
                    </section>
                  </article>
                );
              })}
              <h2>Emberi kiegészítések</h2>
              <p>
                Az itt rögzített információ nem a modell találata. A kézi iratszerep nem elfogadási
                bizonyíték.
              </p>
              {draft.human_additions.map((addition, index) => (
                <article className={styles.addition} key={addition.addition_id}>
                  <span className={styles.tag}>EMBERI KIEGÉSZÍTÉS</span>
                  <h3>{index + 1}. kiegészítés</h3>
                  <label>
                    Kiegészítés szövege {index + 1}
                    <textarea
                      required
                      disabled={historical}
                      aria-label={`Kiegészítés szövege ${index + 1}`}
                      rows={3}
                      maxLength={1200}
                      value={addition.statement}
                      onChange={(e) =>
                        setDraft({
                          ...draft,
                          human_additions: draft.human_additions.map((a) =>
                            a.addition_id === addition.addition_id
                              ? { ...a, statement: e.target.value }
                              : a
                          )
                        })
                      }
                    />
                  </label>
                  {addition.source_references.map((ref) => {
                    const s = cache[referenceKey(ref)];
                    return (
                      <section key={referenceKey(ref)} className={styles.source}>
                        <p>{s ? metadata(s) : ref.source_id}</p>
                        {s ? (
                          <>
                            <pre>{s.exact_text}</pre>
                            <button type="button" onClick={() => openSource(s)}>
                              Eredeti forrás ellenőrzése
                            </button>
                          </>
                        ) : null}
                        <button
                          type="button"
                          disabled={historical}
                          onClick={() =>
                            setDraft({
                              ...draft,
                              human_additions: draft.human_additions.map((a) =>
                                a.addition_id === addition.addition_id
                                  ? {
                                      ...a,
                                      source_references: a.source_references.filter(
                                        (r) => referenceKey(r) !== referenceKey(ref)
                                      )
                                    }
                                  : a
                              )
                            })
                          }
                        >
                          Hivatkozás eltávolítása
                        </button>
                      </section>
                    );
                  })}
                  <div className={styles.actions}>
                    <button
                      type="button"
                      disabled={historical}
                      onClick={() => {
                        setPicker(picker === addition.addition_id ? null : addition.addition_id);
                        setVersion(
                          context.binding.members.find((m) => m.document_id)?.document_version_id ??
                            ""
                        );
                        setOffset(0);
                      }}
                    >
                      Forrás hozzárendelése
                    </button>
                    <button
                      type="button"
                      disabled={historical}
                      onClick={() => {
                        setDraft({
                          ...draft,
                          human_additions: draft.human_additions.filter(
                            (a) => a.addition_id !== addition.addition_id
                          )
                        });
                        setPicker(null);
                      }}
                    >
                      Kiegészítés eltávolítása
                    </button>
                  </div>
                  {!addition.source_references.length ? (
                    <p>Pontos forráshivatkozás szükséges a mentéshez.</p>
                  ) : null}
                  {picker === addition.addition_id ? (
                    <section className={styles.catalog} aria-label="Forrásválasztó">
                      <label>
                        Rögzített iratverzió
                        <select
                          value={version}
                          onChange={(e) => {
                            setVersion(e.target.value);
                            setOffset(0);
                          }}
                        >
                          {context.binding.members
                            .filter((m) => m.document_id)
                            .map((m) => (
                              <option key={m.document_version_id} value={m.document_version_id}>
                                {m.original_filename} · {m.version}. verzió
                              </option>
                            ))}
                        </select>
                      </label>
                      {catalogError ? (
                        <p role="alert">{catalogError}</p>
                      ) : catalogLoading ? (
                        <p role="status">Források betöltése…</p>
                      ) : (
                        <>
                          {catalog.map((s) => {
                            const selected = addition.source_references.some(
                              (r) => referenceKey(r) === referenceKey(s)
                            );
                            return (
                              <label key={s.source_id} className={styles.option}>
                                <input
                                  type="checkbox"
                                  aria-label={`Forrás kijelölése ${s.source_id}`}
                                  checked={selected}
                                  disabled={!selected && addition.source_references.length >= 5}
                                  onChange={(e) =>
                                    setDraft({
                                      ...draft,
                                      human_additions: draft.human_additions.map((a) =>
                                        a.addition_id === addition.addition_id
                                          ? {
                                              ...a,
                                              source_references: e.target.checked
                                                ? [
                                                    ...a.source_references,
                                                    {
                                                      source_id: s.source_id,
                                                      document_version_id: s.document_version_id
                                                    }
                                                  ]
                                                : a.source_references.filter(
                                                    (r) => referenceKey(r) !== referenceKey(s)
                                                  )
                                            }
                                          : a
                                      )
                                    })
                                  }
                                />
                                {metadata(s)}
                                <pre>{s.exact_text}</pre>
                                <span>
                                  {s.source_id} · [{s.document_start}, {s.document_end})
                                </span>
                              </label>
                            );
                          })}
                          <p>
                            Forráshelyek: {Math.min(offset + 1, total)}–
                            {Math.min(offset + 25, total)} / {total}
                          </p>
                          <div className={styles.actions}>
                            <button
                              type="button"
                              disabled={offset === 0}
                              onClick={() => setOffset(Math.max(0, offset - 25))}
                            >
                              Előző források
                            </button>
                            <button
                              type="button"
                              disabled={offset + 25 >= total}
                              onClick={() => setOffset(offset + 25)}
                            >
                              További források
                            </button>
                          </div>
                        </>
                      )}
                    </section>
                  ) : null}
                </article>
              ))}
              <button
                type="button"
                disabled={historical || draft.human_additions.length >= 20}
                onClick={() =>
                  setDraft({
                    ...draft,
                    human_additions: [
                      ...draft.human_additions,
                      { addition_id: crypto.randomUUID(), statement: "", source_references: [] }
                    ]
                  })
                }
              >
                Emberi kiegészítés hozzáadása
              </button>
              <div className={styles.actions}>
                <button
                  className={styles.save}
                  disabled={
                    historical ||
                    draft.human_additions.some(
                      (a) => !a.statement.trim() || !a.source_references.length
                    )
                  }
                  type="submit"
                >
                  {busy ? "Mentés…" : "Új értékelési változat mentése"}
                </button>
              </div>
              <p>
                {draft.claim_reviews.length} / {context.result.claims.length} modellállításhoz
                rögzített minősítés. A többi nem minősített.
              </p>
            </fieldset>
          </form>
        </>
      )}
      <dialog
        ref={dialog}
        className={shared.dialog}
        onCancel={(e) => {
          e.preventDefault();
          closeSource();
        }}
      >
        <header className={shared.dialogHeader}>
          <h2>Hivatkozott eredeti forrás</h2>
          <button type="button" onClick={closeSource}>
            Bezárás
          </button>
        </header>
        {opened ? (
          <>
            <p>{metadata(opened)}</p>
            <p>
              {opened.document_version_id} · {opened.segment_id}
            </p>
          </>
        ) : null}
        {sourceError ? (
          <p role="alert" className={shared.error}>
            {sourceError}
          </p>
        ) : original ? (
          <>
            <pre className={shared.target}>{original.exact_text}</pre>
            <p>
              [{original.document_start}, {original.document_end}) · a forrásegyezés nem szemantikai
              igazolás.
            </p>
          </>
        ) : (
          <p role="status">Eredeti forrás ellenőrzése…</p>
        )}
      </dialog>
    </>
  );
}
