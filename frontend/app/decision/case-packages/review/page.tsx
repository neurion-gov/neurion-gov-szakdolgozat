import Link from "next/link";
import { CaseEvidenceReviewWorkspace } from "./workspace";

export default async function CaseEvidenceReviewPage({
  searchParams
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  const packageId = params.package_id,
    sessionId = params.session_id;
  return (
    <main className="page-shell">
      <nav className="breadcrumb" aria-label="Navigáció">
        <Link href="/">Neurion Gov</Link>
        <Link href="/decision">DECISION</Link>
        <Link href="/decision/case-packages">Ügycsomagok</Link>
        <span>Emberi ellenőrzés</span>
      </nav>
      {typeof packageId === "string" &&
      uuid.test(packageId) &&
      typeof sessionId === "string" &&
      uuid.test(sessionId) ? (
        <CaseEvidenceReviewWorkspace
          packageId={packageId.toLowerCase()}
          sessionId={sessionId.toLowerCase()}
        />
      ) : (
        <p role="alert">
          Válasszon egy <Link href="/decision/case-packages/evidence">mentett csomagválaszt</Link>{" "}
          az emberi ellenőrzéshez.
        </p>
      )}
    </main>
  );
}
