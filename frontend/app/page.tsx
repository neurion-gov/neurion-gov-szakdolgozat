import Link from "next/link";

const modules = [
  {
    code: "DECISION",
    title: "Előterjesztés-elemzés és vezetői döntéstámogatás",
    status: "MVP – fejlesztés alatt",
    active: true
  },
  {
    code: "CASES",
    title: "Közérdekű bejelentések és panaszok",
    status: "Tervezett modul",
    active: false
  },
  {
    code: "DATA",
    title: "Közérdekűadat-igénylések és erőforrás-elemzés",
    status: "Tervezett modul",
    active: false
  },
  {
    code: "COMMS",
    title: "Önkormányzati és hivatali kommunikáció",
    status: "Tervezett modul",
    active: false
  },
  {
    code: "ENGAGE",
    title: "Közérdekű tájékoztatás és társadalmasítás",
    status: "Tervezett modul",
    active: false
  },
  {
    code: "INSIGHTS",
    title: "Társadalmi visszacsatolás és véleményelemzés",
    status: "Tervezett modul",
    active: false
  }
];

export default function Home() {
  return (
    <main className="page-shell">
      <section className="intro" aria-labelledby="page-title">
        <div>
          <p className="eyebrow">Kutatási prototípus</p>
          <h1 id="page-title">Neurion Gov</h1>
          <p className="subtitle">
            AI-alapú döntéstámogató és ügyintézést támogató kutatási prototípus
          </p>
        </div>
        <div className="notice" role="status">
          Kutatási és fejlesztési prototípus. Az AI által előállított tartalom emberi ellenőrzést
          igényel.
        </div>
      </section>

      <section className="module-section" aria-labelledby="modules-title">
        <div className="section-heading">
          <p className="eyebrow">Moduláris platform</p>
          <h2 id="modules-title">Tervezett modulok</h2>
        </div>

        <div className="module-grid">
          {modules.map((module) => (
            <article
              className={module.active ? "module-card module-card-active" : "module-card"}
              key={module.code}
            >
              <div className="module-header">
                <h3>{module.code}</h3>
                <span className={module.active ? "status status-active" : "status"}>
                  {module.status}
                </span>
              </div>
              <p>{module.title}</p>
              {module.active ? (
                <Link className="module-link" href="/decision">
                  Megnyitás
                </Link>
              ) : null}
            </article>
          ))}
        </div>
      </section>
    </main>
  );
}
