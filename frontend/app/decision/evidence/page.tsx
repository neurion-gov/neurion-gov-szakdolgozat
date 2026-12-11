import Link from "next/link";
import { EvidenceWorkspace } from "./workspace";

export default async function EvidencePage({
  searchParams
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  const documentId = params.document_id;
  const versionId = params.document_version_id;
  const scoped = documentId !== undefined || versionId !== undefined;
  const valid =
    typeof documentId === "string" &&
    typeof versionId === "string" &&
    uuid.test(documentId) &&
    uuid.test(versionId);
  const packageId =
    typeof params.package_id === "string" && uuid.test(params.package_id)
      ? params.package_id
      : null;
  return (
    <main className="page-shell">
      <nav className="breadcrumb" aria-label="Navigáció">
        <Link href="/">Neurion Gov</Link>
        <Link href="/decision">DECISION</Link>
        <Link
          href={
            packageId
              ? `/decision/case-packages?package_id=${encodeURIComponent(packageId)}`
              : "/decision/case-packages"
          }
        >
          Ügycsomagok
        </Link>
        <span>Forrásalapú vizsgálat</span>
      </nav>
      {scoped && !valid ? (
        <p role="alert">Hiányzó vagy hibás dokumentum-/verzióazonosítás.</p>
      ) : (
        <EvidenceWorkspace
          initialScope={
            valid
              ? { documentId: documentId.toLowerCase(), versionId: versionId.toLowerCase() }
              : undefined
          }
        />
      )}
    </main>
  );
}
