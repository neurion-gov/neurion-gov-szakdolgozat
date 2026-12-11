"use client";

import { useEffect, useRef, useState } from "react";
import type { CaseSearchHit, CaseSearchResult, CaseSearchSource } from "../../../../lib/api";
import { documentRoleLabels } from "../../../../lib/case-package-labels";
import { loadCaseSearchSource } from "../../../../lib/case-search-source";
import styles from "./source-comparison.module.css";

type SourceState = { source?: CaseSearchSource; error?: string };

export function SourceComparison({
  result,
  hits,
  onClose
}: {
  result: CaseSearchResult;
  hits: [CaseSearchHit, CaseSearchHit];
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [states, setStates] = useState<SourceState[]>([{}, {}]);
  useEffect(() => {
    const node = dialog.current;
    node?.showModal();
    const controller = new AbortController();
    let active = true;
    hits.forEach((hit, index) => {
      loadCaseSearchSource(result, hit, controller.signal)
        .then((source) => {
          if (active) setStates((current) => current.map((s, i) => (i === index ? { source } : s)));
        })
        .catch((reason) => {
          if (active)
            setStates((current) =>
              current.map((s, i) =>
                i === index
                  ? {
                      error: reason instanceof Error ? reason.message : "A forrás nem nyitható meg."
                    }
                  : s
              )
            );
        });
    });
    return () => {
      active = false;
      controller.abort();
      node?.close();
    };
  }, [result, hits]);

  return (
    <dialog
      ref={dialog}
      className={styles.dialog}
      aria-labelledby="source-comparison-title"
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
    >
      <header className={styles.header}>
        <h2 id="source-comparison-title">Források összevetése</h2>
        <button type="button" onClick={onClose} autoFocus>
          Bezárás
        </button>
      </header>
      <p>
        {result.package_name} · rögzített összeállítás: {result.package_revision}
      </p>
      <p className={styles.boundary}>
        Kézi összevetés, automatikus tartalmi minősítés nélkül. A „Határozat” iratszerep nem
        igazolja egy javaslat elfogadását.
      </p>
      <div className={styles.columns}>
        {hits.map((hit, index) => (
          <section
            key={hit.segment_id}
            className={styles.pane}
            aria-label={`${index + 1}. összevetett forrás`}
          >
            <header>
              <h3>{hit.original_filename}</h3>
              <p>
                {hit.version}. verzió · {documentRoleLabels[hit.role]} (kézi) ·{" "}
                {hit.page_number === null ? "Oldalszám nélkül" : `${hit.page_number}. oldal`}
              </p>
              <p className={styles.identifier}>{hit.document_version_id}</p>
            </header>
            {states[index].error ? (
              <p role="alert" className={styles.error}>
                {states[index].error}
              </p>
            ) : !states[index].source ? (
              <p role="status">Forrás ellenőrzése…</p>
            ) : (
              <>
                <p className={styles.identifier}>
                  {states[index].source.primary.id} · [
                  {states[index].source.primary.character_start},{" "}
                  {states[index].source.primary.character_end})
                  {states[index].source.primary.section
                    ? ` · ${states[index].source.primary.section}`
                    : ""}
                </p>
                <pre tabIndex={0} aria-label="Pontos forrásszöveg" className={styles.text}>
                  {states[index].source.primary.text}
                </pre>
                <details className={styles.context}>
                  <summary>Környező forrásszöveg</summary>
                  {states[index].source.context_segments.map((segment) => (
                    <section key={segment.id}>
                      <p>
                        {segment.page_number === null
                          ? "Oldalszám nélkül"
                          : `${segment.page_number}. oldal`}
                        {" · "}
                        {segment.id}
                      </p>
                      <pre>{segment.text}</pre>
                    </section>
                  ))}
                </details>
              </>
            )}
          </section>
        ))}
      </div>
    </dialog>
  );
}
