import Link from "next/link";
import { CaseEvidenceWorkspace } from "./workspace";

export default async function CaseEvidencePage({
  searchParams
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  const packageId = params.package_id,
    sessionId = params.session_id;
  const invalid =
    (packageId !== undefined && (typeof packageId !== "string" || !uuid.test(packageId))) ||
    (sessionId !== undefined &&
      (typeof sessionId !== "string" || !uuid.test(sessionId) || !packageId));
  return (
    <main className="page-shell">
      <nav className="breadcrumb" aria-label="Navigáció">
        <Link href="/">Neurion Gov</Link>
        <Link href="/decision">DECISION</Link>
        <Link href="/decision/case-packages">Ügycsomagok</Link>
        <span>Csomagalapú válasz</span>
        <Link href="/decision/case-packages/cli-replays">Mentett CLI-próbák</Link>
      </nav>
      {invalid ? (
        <p role="alert">Hibás ügycsomag-/próbaazonosítás.</p>
      ) : (
        <CaseEvidenceWorkspace
          initialPackageId={typeof packageId === "string" ? packageId.toLowerCase() : ""}
          initialSessionId={typeof sessionId === "string" ? sessionId.toLowerCase() : ""}
        />
      )}
    </main>
  );
}
