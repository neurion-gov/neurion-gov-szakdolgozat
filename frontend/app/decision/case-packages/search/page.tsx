import Link from "next/link";
import { CaseSearchWorkspace } from "./workspace";

export default async function CaseSearchPage({
  searchParams
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  const packageId = params.package_id,
    searchId = params.search_id;
  const invalid =
    (packageId !== undefined && (typeof packageId !== "string" || !uuid.test(packageId))) ||
    (searchId !== undefined &&
      (typeof searchId !== "string" || !uuid.test(searchId) || !packageId));
  return (
    <main className="page-shell">
      <nav className="breadcrumb" aria-label="Navigáció">
        <Link href="/">Neurion Gov</Link>
        <Link href="/decision">DECISION</Link>
        <Link href="/decision/case-packages">Ügycsomagok</Link>
        <span>Csomagkeresés</span>
      </nav>
      {invalid ? (
        <p role="alert">Hibás vagy hiányzó ügycsomag-/keresésazonosítás.</p>
      ) : (
        <CaseSearchWorkspace
          initialPackageId={typeof packageId === "string" ? packageId.toLowerCase() : ""}
          initialSearchId={typeof searchId === "string" ? searchId.toLowerCase() : ""}
        />
      )}
    </main>
  );
}
