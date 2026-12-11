import Link from "next/link";
import { CasePackageWorkspace } from "./workspace";

export default async function CasePackagesPage({
  searchParams
}: {
  searchParams: Promise<{ package_id?: string | string[] }>;
}) {
  const { package_id: packageId } = await searchParams;
  return (
    <main className="page-shell">
      <nav className="breadcrumb" aria-label="Navigáció">
        <Link href="/">Neurion Gov</Link>
        <Link href="/decision">DECISION</Link>
        <span>Ügycsomagok</span>
      </nav>
      <CasePackageWorkspace initialPackageId={typeof packageId === "string" ? packageId : ""} />
    </main>
  );
}
