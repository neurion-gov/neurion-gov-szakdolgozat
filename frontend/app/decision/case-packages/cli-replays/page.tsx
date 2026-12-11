import Link from "next/link";
import { CLIReplayWorkspace } from "./workspace";

export default async function CLIReplayPage({
  searchParams
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const id = (await searchParams).replay_id;
  const valid =
    id === undefined ||
    (typeof id === "string" &&
      /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id));
  return (
    <main className="page-shell">
      <nav className="breadcrumb" aria-label="Navigáció">
        <Link href="/">Neurion Gov</Link>
        <Link href="/decision/case-packages/evidence">Csomagalapú válasz</Link>
        <span>Mentett CLI-próbák</span>
      </nav>
      {valid ? (
        <CLIReplayWorkspace initialReplayId={typeof id === "string" ? id.toLowerCase() : ""} />
      ) : (
        <p role="alert">Hibás CLI-próbaazonosító.</p>
      )}
    </main>
  );
}
