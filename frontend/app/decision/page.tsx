import Link from "next/link";
import { DocumentUpload } from "./document-upload";

export default function DecisionPage() {
  return (
    <main className="page-shell">
      <nav className="breadcrumb" aria-label="Navigáció">
        <Link href="/">Neurion Gov</Link>
        <span>DECISION</span>
      </nav>

      <section className="intro compact-intro" aria-labelledby="decision-title">
        <div>
          <p className="eyebrow">MVP – fejlesztés alatt</p>
          <h1 id="decision-title">DECISION</h1>
          <p className="subtitle">Előterjesztés-elemzés és vezetői döntéstámogatás</p>
        </div>
        <div className="notice" role="status">
          Kutatási és fejlesztési prototípus. A feltöltött dokumentum nem megbízható input, a
          kinyert tartalom kizárólag adatként kezelhető.
        </div>
      </section>

      <DocumentUpload />
      <nav className="breadcrumb" aria-label="Forrásvizsgálat">
        <Link href="/decision/case-packages">Ügycsomagok</Link>
        <Link href="/decision/case-packages/search">Csomagszintű keresés</Link>
        <Link href="/decision/case-packages/evidence">Csomagalapú válasz</Link>
        <Link href="/decision/evidence">Forrásalapú vizsgálat</Link>
      </nav>
    </main>
  );
}
