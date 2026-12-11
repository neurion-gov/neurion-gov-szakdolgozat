"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import {
  apiBaseUrl,
  type CasePackage,
  type CasePackageDeletion,
  type CasePackageMember,
  type CasePackageSummary,
  type DocumentChoice,
  type DocumentContent,
  type DocumentRole
} from "../../../lib/api";
import styles from "./workspace.module.css";
import { documentRoleLabels as roles } from "../../../lib/case-package-labels";

const eventNames: Record<string, string> = {
  case_package_created: "Ügycsomag létrehozva",
  case_package_search_completed: "Csomagkeresés pillanatképe mentve",
  case_package_renamed: "Átnevezés",
  case_member_added: "Irat hozzárendelve",
  case_member_removed: "Irat eltávolítva a csomagból",
  case_member_role_changed: "Iratszerep módosítva",
  case_relation_added: "Kézi iratkapcsolat létrehozva",
  case_relation_removed: "Kézi iratkapcsolat eltávolítva"
};

async function responseData<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new Error(
      typeof data?.detail === "string"
        ? data.detail
        : typeof data?.detail?.message === "string"
          ? data.detail.message
          : `A kérés sikertelen (${response.status}).`
    );
  }
  return response.json();
}

function message(reason: unknown) {
  return reason instanceof Error ? reason.message : "A kérés nem teljesült.";
}

export function CasePackageWorkspace({ initialPackageId = "" }: { initialPackageId?: string }) {
  const [packages, setPackages] = useState<CasePackageSummary[]>([]);
  const [documents, setDocuments] = useState<DocumentChoice[]>([]);
  const [morePackages, setMorePackages] = useState(false);
  const [moreDocuments, setMoreDocuments] = useState(false);
  const [selected, setSelected] = useState<CasePackage | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [newName, setNewName] = useState("");
  const [name, setName] = useState("");
  const [documentId, setDocumentId] = useState("");
  const [versionId, setVersionId] = useState("");
  const [role, setRole] = useState<DocumentRole>("proposal");
  const [decisionId, setDecisionId] = useState("");
  const [proposalId, setProposalId] = useState("");
  const [note, setNote] = useState("");
  const [sourceMember, setSourceMember] = useState<CasePackageMember | null>(null);
  const [source, setSource] = useState<DocumentContent | null>(null);
  const [sourceError, setSourceError] = useState("");
  const [deleteConfirmed, setDeleteConfirmed] = useState(false);
  const epoch = useRef(0);
  const sourceEpoch = useRef(0);
  const writeLock = useRef(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const packageOffset = useRef(0);
  const pagedPackageIds = useRef(new Set<string>());

  function display(data: CasePackage) {
    setDeleteConfirmed(false);
    setSelected(data);
    setName(data.name);
    setPackages((rows) => {
      const existing = rows.find((row) => row.id === data.id);
      return existing ? rows.map((row) => (row.id === data.id ? data : row)) : [data, ...rows];
    });
    window.history.replaceState(null, "", `?package_id=${encodeURIComponent(data.id)}`);
  }

  useEffect(() => {
    setSelected(null);
    setLoading(true);
    setBusy(writeLock.current);
    setError("");
    setNotice("");
    setDocumentId("");
    setVersionId("");
    setDecisionId("");
    setProposalId("");
    setNote("");
    setDeleteConfirmed(false);
    closeSource();
    const controller = new AbortController();
    const id = ++epoch.current;
    Promise.all([
      fetch(`${apiBaseUrl}/api/case-packages?limit=100&offset=0`, {
        signal: controller.signal
      }).then(responseData<CasePackageSummary[]>),
      fetch(`${apiBaseUrl}/api/documents?limit=100&offset=0`, { signal: controller.signal }).then(
        responseData<DocumentChoice[]>
      )
    ])
      .then(async ([rows, docs]) => {
        if (id !== epoch.current) return;
        setPackages(rows);
        packageOffset.current = rows.length;
        pagedPackageIds.current = new Set(rows.map((row) => row.id));
        setDocuments(docs);
        setMorePackages(rows.length === 100);
        setMoreDocuments(docs.length === 100);
        if (initialPackageId) {
          const data = await responseData<CasePackage>(
            await fetch(`${apiBaseUrl}/api/case-packages/${encodeURIComponent(initialPackageId)}`, {
              signal: controller.signal
            })
          );
          if (id !== epoch.current) return;
          if (data.id !== initialPackageId) throw new Error("Másik ügycsomag érkezett.");
          display(data);
        }
      })
      .catch((reason) => {
        if (id === epoch.current && !controller.signal.aborted) setError(message(reason));
      })
      .finally(() => {
        if (id === epoch.current) setLoading(false);
      });
    return () => {
      controller.abort();
      epoch.current++;
      sourceEpoch.current++;
    };
  }, [initialPackageId]);

  useEffect(() => {
    if (sourceMember && dialog.current && !dialog.current.open) dialog.current.showModal();
    if (!sourceMember) dialog.current?.close();
  }, [sourceMember]);

  function closeSource() {
    sourceEpoch.current++;
    setSourceMember(null);
    setSource(null);
  }

  async function openPackage(id: string) {
    if (writeLock.current) return;
    const request = ++epoch.current;
    closeSource();
    setSelected(null);
    setLoading(true);
    setError("");
    setNotice("");
    setDocumentId("");
    setVersionId("");
    setDecisionId("");
    setProposalId("");
    setNote("");
    setDeleteConfirmed(false);
    try {
      const data = await responseData<CasePackage>(
        await fetch(`${apiBaseUrl}/api/case-packages/${encodeURIComponent(id)}`)
      );
      if (request !== epoch.current) return;
      if (data.id !== id) throw new Error("Másik ügycsomag érkezett.");
      display(data);
    } catch (reason) {
      if (request === epoch.current) setError(message(reason));
    } finally {
      if (request === epoch.current) setLoading(false);
    }
  }

  async function mutate(
    path: string,
    method: string,
    body: object,
    creating = false,
    deleting = false
  ) {
    if (writeLock.current || loading) return false;
    writeLock.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    const id = epoch.current;
    const packageId = selected?.id;
    try {
      const data = await responseData<CasePackage | CasePackageDeletion>(
        await fetch(`${apiBaseUrl}/api/case-packages${path}`, {
          method,
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body)
        })
      );
      if (id !== epoch.current) return false;
      if (!creating && data.id !== packageId) throw new Error("Másik ügycsomag érkezett.");
      closeSource();
      if (deleting) {
        if (!("deleted" in data) || data.deleted !== true)
          throw new Error("A törlés nincs visszaigazolva.");
        setSelected(null);
        setName("");
        setDeleteConfirmed(false);
        setPackages((rows) => rows.filter((row) => row.id !== data.id));
        if (pagedPackageIds.current.delete(data.id)) packageOffset.current--;
        window.history.replaceState(null, "", window.location.pathname);
        setNotice("Az ügycsomag törölve. Az eredeti iratok és elemzések megmaradtak.");
        return true;
      }
      if ("deleted" in data) throw new Error("Nem ügycsomag érkezett.");
      display(data);
      if (creating) {
        packageOffset.current++;
        pagedPackageIds.current.add(data.id);
        setDocumentId("");
        setVersionId("");
        setDecisionId("");
        setProposalId("");
        setNote("");
      }
      setNotice("A módosítás mentve.");
      return true;
    } catch (reason) {
      if (id === epoch.current) setError(message(reason));
      return false;
    } finally {
      writeLock.current = false;
      setBusy(false);
    }
  }

  async function loadMore(kind: "documents" | "case-packages") {
    if (writeLock.current || loading) return;
    setLoading(true);
    setError("");
    const id = epoch.current;
    try {
      const offset = kind === "documents" ? documents.length : packageOffset.current;
      const response = await fetch(`${apiBaseUrl}/api/${kind}?limit=100&offset=${offset}`);
      if (kind === "documents") {
        const rows = await responseData<DocumentChoice[]>(response);
        if (id !== epoch.current) return;
        setDocuments((current) => [...current, ...rows]);
        setMoreDocuments(rows.length === 100);
      } else {
        const rows = await responseData<CasePackageSummary[]>(response);
        if (id !== epoch.current) return;
        packageOffset.current += rows.length;
        rows.forEach((row) => pagedPackageIds.current.add(row.id));
        setPackages((current) => [
          ...current,
          ...rows.filter((row) => !current.some((item) => item.id === row.id))
        ]);
        setMorePackages(rows.length === 100);
      }
    } catch (reason) {
      if (id === epoch.current) setError(message(reason));
    } finally {
      if (id === epoch.current) setLoading(false);
    }
  }

  async function openSource(member: CasePackageMember) {
    const id = ++sourceEpoch.current;
    setSourceMember(member);
    setSource(null);
    setSourceError("");
    try {
      const data = await responseData<DocumentContent>(
        await fetch(
          `${apiBaseUrl}/api/documents/${encodeURIComponent(member.document_id)}/versions/${encodeURIComponent(member.document_version_id)}/content`
        )
      );
      if (id !== sourceEpoch.current) return;
      if (
        data.document_id !== member.document_id ||
        data.document_version_id !== member.document_version_id
      )
        throw new Error("A forrás nem a hozzárendelt dokumentumverzióhoz tartozik.");
      setSource(data);
    } catch (reason) {
      if (id === sourceEpoch.current) setSourceError(message(reason));
    }
  }

  const versions = documents.find((doc) => doc.id === documentId)?.versions ?? [];
  const root = selected ? `/${encodeURIComponent(selected.id)}` : "";
  const revision = { expected_revision: selected?.revision };
  const decisions = selected?.members.filter((member) => member.role === "decision") ?? [];
  const proposals = selected?.members.filter((member) => member.role === "proposal") ?? [];
  const disabled = busy || loading;

  return (
    <>
      <header className={styles.header}>
        <div>
          <p className="eyebrow">DECISION · kézi összeállítás</p>
          <h1>Ügycsomagok</h1>
        </div>
        <Link href="/decision">Dokumentum feltöltése</Link>
      </header>
      <p className={styles.boundary}>Helyi prototípus, felhasználói jogosultságkezelés nélkül.</p>
      {error ? (
        <div role="alert" className={styles.error}>
          {error}
          {selected ? (
            <button type="button" disabled={disabled} onClick={() => openPackage(selected.id)}>
              Újratöltés
            </button>
          ) : null}
        </div>
      ) : null}
      {notice ? <p role="status">{notice}</p> : null}
      <div className={styles.layout}>
        <aside className={styles.sidebar} aria-label="Mentett ügycsomagok">
          <form
            onSubmit={async (event) => {
              event.preventDefault();
              if (await mutate("", "POST", { name: newName }, true)) setNewName("");
            }}
            aria-label="Új ügycsomag"
          >
            <label htmlFor="new-package">Új ügycsomag neve</label>
            <input
              id="new-package"
              value={newName}
              required
              maxLength={200}
              disabled={disabled}
              onChange={(event) => setNewName(event.target.value)}
            />
            <button className={styles.primary} disabled={disabled || !newName.trim()}>
              Létrehozás
            </button>
          </form>
          <h2>Mentett csomagok</h2>
          {loading ? <p role="status">Betöltés…</p> : null}
          {!loading && packages.length === 0 ? <p>Még nincs ügycsomag.</p> : null}
          <ul className={styles.packageList}>
            {packages.map((item) => (
              <li key={item.id}>
                <button
                  type="button"
                  disabled={busy}
                  aria-current={selected?.id === item.id ? "true" : undefined}
                  onClick={() => openPackage(item.id)}
                >
                  {item.name}
                </button>
              </li>
            ))}
          </ul>
          {morePackages ? (
            <button disabled={disabled} onClick={() => loadMore("case-packages")}>
              További ügycsomagok
            </button>
          ) : null}
        </aside>
        <section className={styles.detail} aria-label="Ügycsomag összeállítása" aria-busy={busy}>
          {!selected ? (
            <h2>Válasszon vagy hozzon létre ügycsomagot</h2>
          ) : (
            <>
              <div className={styles.title}>
                <h2>{selected.name}</h2>
                <span>Mentett módosítás: {selected.revision}</span>
                <Link
                  href={`/decision/case-packages/search?package_id=${encodeURIComponent(selected.id)}`}
                >
                  Keresés ebben az ügycsomagban
                </Link>
                <Link
                  href={`/decision/case-packages/evidence?package_id=${encodeURIComponent(selected.id)}`}
                >
                  Csomagalapú DRAFT válasz
                </Link>
              </div>
              <form
                className={styles.rename}
                aria-label="Ügycsomag átnevezése"
                onSubmit={(event) => {
                  event.preventDefault();
                  void mutate(root, "PATCH", { ...revision, name });
                }}
              >
                <label htmlFor="package-name">Név</label>
                <input
                  id="package-name"
                  value={name}
                  required
                  maxLength={200}
                  disabled={disabled}
                  onChange={(event) => setName(event.target.value)}
                />
                <button disabled={disabled || !name.trim() || name.trim() === selected.name}>
                  Név mentése
                </button>
              </form>
              <section className={styles.band}>
                <h3>Irat hozzáadása</h3>
                <form
                  className={styles.add}
                  aria-label="Irat hozzárendelése"
                  onSubmit={async (event) => {
                    event.preventDefault();
                    if (
                      await mutate(`${root}/members`, "POST", {
                        ...revision,
                        document_id: documentId,
                        document_version_id: versionId,
                        role
                      })
                    ) {
                      setDocumentId("");
                      setVersionId("");
                    }
                  }}
                >
                  <div>
                    <label htmlFor="case-document">Dokumentum</label>
                    <select
                      id="case-document"
                      required
                      value={documentId}
                      disabled={disabled}
                      onChange={(event) => {
                        setDocumentId(event.target.value);
                        setVersionId("");
                      }}
                    >
                      <option value="">Válasszon iratot</option>
                      {documents.map((doc) => (
                        <option key={doc.id} value={doc.id}>
                          {doc.original_filename}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label htmlFor="case-version">Konkrét verzió</label>
                    <select
                      id="case-version"
                      required
                      value={versionId}
                      disabled={disabled || !documentId}
                      onChange={(event) => setVersionId(event.target.value)}
                    >
                      <option value="">Válasszon verziót</option>
                      {versions.map((version) => (
                        <option key={version.id} value={version.id}>
                          {version.version}. verzió · {version.extraction_status}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label htmlFor="case-role">Iratszerep</label>
                    <select
                      id="case-role"
                      value={role}
                      disabled={disabled}
                      onChange={(event) => setRole(event.target.value as DocumentRole)}
                    >
                      {Object.entries(roles).map(([value, label]) => (
                        <option key={value} value={value}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </div>
                  <button className={styles.primary} disabled={disabled || !versionId}>
                    Hozzárendelés
                  </button>
                </form>
                {moreDocuments ? (
                  <button disabled={disabled} onClick={() => loadMore("documents")}>
                    További dokumentumok
                  </button>
                ) : null}
              </section>
              <section className={styles.band}>
                <h3>Hozzárendelt iratok ({selected.members.length})</h3>
                {!selected.members.length ? <p>Még nincs hozzárendelt irat.</p> : null}
                {selected.members.map((member) => (
                  <article className={styles.member} key={member.id}>
                    <h4>{member.original_filename}</h4>
                    <p>
                      {member.version}. verzió · {roles[member.role]} · kézi hozzárendelés
                    </p>
                    <details>
                      <summary>Verzióazonosítás és eredet</summary>
                      <dl className={styles.meta}>
                        <dt>Dokumentum</dt>
                        <dd>{member.document_id}</dd>
                        <dt>Verzió</dt>
                        <dd>{member.document_version_id}</dd>
                        <dt>Hozzárendelés</dt>
                        <dd>{new Date(member.added_at).toLocaleString("hu-HU")}</dd>
                      </dl>
                    </details>
                    <div className={styles.actions}>
                      <button type="button" onClick={() => openSource(member)}>
                        Kinyert szöveg megnyitása
                      </button>
                      <Link
                        href={`/decision/evidence?document_id=${encodeURIComponent(member.document_id)}&document_version_id=${encodeURIComponent(member.document_version_id)}&package_id=${encodeURIComponent(selected.id)}`}
                      >
                        Forrásalapú vizsgálat
                      </Link>
                    </div>
                    <MemberRole
                      key={`${member.id}-${member.role}`}
                      member={member}
                      disabled={disabled}
                      onSave={(value) =>
                        mutate(`${root}/members/${encodeURIComponent(member.id)}`, "PATCH", {
                          ...revision,
                          role: value
                        })
                      }
                    />
                    <button
                      type="button"
                      className={styles.remove}
                      disabled={disabled}
                      onClick={() =>
                        mutate(
                          `${root}/members/${encodeURIComponent(member.id)}`,
                          "DELETE",
                          revision
                        )
                      }
                    >
                      Eltávolítás a csomagból
                    </button>
                  </article>
                ))}
              </section>
              <section className={styles.band}>
                <h3>Kézi iratkapcsolatok</h3>
                <p>A határozatszerep és a kézi kapcsolat nem igazolja egy javaslat elfogadását.</p>
                {selected.relations.map((relation) => (
                  <div className={styles.relation} key={relation.id}>
                    <p>
                      {
                        selected.members.find((member) => member.id === relation.decision_member_id)
                          ?.original_filename
                      }
                      {" → "}
                      {
                        selected.members.find((member) => member.id === relation.proposal_member_id)
                          ?.original_filename
                      }
                    </p>
                    <p>{relation.note}</p>
                    <span>Kézi kapcsolat · elfogadás nincs igazolva</span>
                    <button
                      type="button"
                      disabled={disabled}
                      onClick={() =>
                        mutate(
                          `${root}/relations/${encodeURIComponent(relation.id)}`,
                          "DELETE",
                          revision
                        )
                      }
                    >
                      Kapcsolat eltávolítása
                    </button>
                  </div>
                ))}
                <form
                  className={styles.relationForm}
                  aria-label="Kézi iratkapcsolat"
                  onSubmit={async (event) => {
                    event.preventDefault();
                    if (
                      await mutate(`${root}/relations`, "POST", {
                        ...revision,
                        decision_member_id: decisionId,
                        proposal_member_id: proposalId,
                        note
                      })
                    ) {
                      setDecisionId("");
                      setProposalId("");
                      setNote("");
                    }
                  }}
                >
                  <div>
                    <label htmlFor="relation-decision">Határozat</label>
                    <select
                      id="relation-decision"
                      required
                      disabled={disabled}
                      value={decisionId}
                      onChange={(event) => setDecisionId(event.target.value)}
                    >
                      <option value="">Válasszon határozatot</option>
                      {decisions.map((m) => (
                        <option value={m.id} key={m.id}>
                          {m.original_filename} · v{m.version}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label htmlFor="relation-proposal">Kapcsolódó előterjesztés</label>
                    <select
                      id="relation-proposal"
                      required
                      disabled={disabled}
                      value={proposalId}
                      onChange={(event) => setProposalId(event.target.value)}
                    >
                      <option value="">Válasszon előterjesztést</option>
                      {proposals.map((m) => (
                        <option value={m.id} key={m.id}>
                          {m.original_filename} · v{m.version}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label htmlFor="relation-note">A kézi kapcsolat indoka</label>
                    <textarea
                      id="relation-note"
                      required
                      maxLength={1000}
                      value={note}
                      disabled={disabled}
                      onChange={(event) => setNote(event.target.value)}
                    />
                  </div>
                  <button disabled={disabled || !decisionId || !proposalId || !note.trim()}>
                    Kapcsolat rögzítése
                  </button>
                </form>
              </section>
              <details className={styles.band}>
                <summary>Módosítási napló ({selected.audit_history.length})</summary>
                <ol className={styles.audit}>
                  {selected.audit_history.map((event) => (
                    <li key={event.id}>
                      <strong>{eventNames[event.event_type] ?? event.event_type}</strong>
                      <p>
                        {new Date(event.created_at).toLocaleString("hu-HU")} · kézi helyi művelet ·
                        nincs hitelesített felhasználó
                      </p>
                      <pre>{JSON.stringify(event.context, null, 2)}</pre>
                    </li>
                  ))}
                </ol>
              </details>
              <p className={styles.boundary}>
                Az egyiratos vizsgálat és a külön indítható csomagválasz is DRAFT. A kézi iratszerep
                nem igazol elfogadást; nincs automatikus jóváhagyás.
              </p>
              <form
                className={styles.band}
                aria-label="Ügycsomag törlése"
                onSubmit={(event) => {
                  event.preventDefault();
                  if (deleteConfirmed) void mutate(root, "DELETE", revision, false, true);
                }}
              >
                <label className={styles.confirmDelete}>
                  <input
                    type="checkbox"
                    checked={deleteConfirmed}
                    disabled={disabled}
                    onChange={(event) => setDeleteConfirmed(event.target.checked)}
                  />
                  Megerősítem az ügycsomag törlését
                </label>
                <p>
                  Az eredeti iratok és a korábbi elemzések megmaradnak. Csak az összeállítás és kézi
                  kapcsolatai törlődnek.
                </p>
                <button className={styles.remove} disabled={disabled || !deleteConfirmed}>
                  Ügycsomag törlése
                </button>
              </form>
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
        <div className={styles.title}>
          <h2>Kinyert forrásszöveg</h2>
          <button type="button" onClick={closeSource}>
            Bezárás
          </button>
        </div>
        {sourceMember ? (
          <p>
            {sourceMember.original_filename} · {sourceMember.version}. verzió
            <br />
            {sourceMember.document_version_id}
          </p>
        ) : null}
        {sourceError ? (
          <p role="alert">{sourceError}</p>
        ) : !source ? (
          <p role="status">Forrás betöltése…</p>
        ) : (
          source.segments.map((segment) => (
            <section className={styles.segment} key={segment.id}>
              <h3>
                {segment.page_number === null
                  ? "Oldalszám nem áll rendelkezésre"
                  : `${segment.page_number}. oldal`}
                {segment.section ? ` · ${segment.section}` : ""}
              </h3>
              <p className={styles.identification}>
                {segment.id} · [{segment.character_start}, {segment.character_end})
              </p>
              <pre>{segment.text}</pre>
            </section>
          ))
        )}
      </dialog>
    </>
  );
}

function MemberRole({
  member,
  disabled,
  onSave
}: {
  member: CasePackageMember;
  disabled: boolean;
  onSave: (value: DocumentRole) => Promise<boolean>;
}) {
  const [value, setValue] = useState(member.role);
  return (
    <form
      className={styles.roleForm}
      aria-label={`Iratszerep: ${member.original_filename}`}
      onSubmit={(event) => {
        event.preventDefault();
        void onSave(value);
      }}
    >
      <label htmlFor={`role-${member.id}`}>Iratszerep módosítása</label>
      <select
        id={`role-${member.id}`}
        disabled={disabled}
        value={value}
        onChange={(event) => setValue(event.target.value as DocumentRole)}
      >
        {Object.entries(roles).map(([role, name]) => (
          <option key={role} value={role}>
            {name}
          </option>
        ))}
      </select>
      <button disabled={disabled || value === member.role}>Szerep mentése</button>
    </form>
  );
}
