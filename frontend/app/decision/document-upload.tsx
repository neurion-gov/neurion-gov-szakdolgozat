"use client";

import { FormEvent, useState } from "react";
import {
  AnalysisRun,
  apiBaseUrl,
  ConsistencyFinding,
  DocumentContent,
  DocumentSummary,
  ExtractedFact,
  FinancialFinding,
  FinancialItem,
  FinancialReviewQuestion,
  GapFinding
} from "../../lib/api";

type UploadState = "idle" | "uploading" | "success" | "error";
type AnalysisState = "idle" | "running" | "success" | "error";

export function DocumentUpload() {
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [document, setDocument] = useState<DocumentSummary | null>(null);
  const [content, setContent] = useState<DocumentContent | null>(null);
  const [factAnalysis, setFactAnalysis] = useState<AnalysisRun | null>(null);
  const [gapAnalysis, setGapAnalysis] = useState<AnalysisRun | null>(null);
  const [consistencyAnalysis, setConsistencyAnalysis] = useState<AnalysisRun | null>(null);
  const [financialReview, setFinancialReview] = useState<AnalysisRun | null>(null);
  const [uploadState, setUploadState] = useState<UploadState>("idle");
  const [factAnalysisState, setFactAnalysisState] = useState<AnalysisState>("idle");
  const [gapAnalysisState, setGapAnalysisState] = useState<AnalysisState>("idle");
  const [consistencyAnalysisState, setConsistencyAnalysisState] = useState<AnalysisState>("idle");
  const [financialReviewState, setFinancialReviewState] = useState<AnalysisState>("idle");
  const [error, setError] = useState<string | null>(null);
  const [factAnalysisError, setFactAnalysisError] = useState<string | null>(null);
  const [gapAnalysisError, setGapAnalysisError] = useState<string | null>(null);
  const [consistencyAnalysisError, setConsistencyAnalysisError] = useState<string | null>(null);
  const [financialReviewError, setFinancialReviewError] = useState<string | null>(null);
  const [activeView, setActiveView] = useState<
    "details" | "content" | "facts" | "gaps" | "consistency" | "financial"
  >("details");

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedFile) {
      setError("Válassz ki egy PDF, DOCX vagy TXT dokumentumot.");
      setUploadState("error");
      return;
    }

    setUploadState("uploading");
    setError(null);
    setDocument(null);
    setContent(null);
    setFactAnalysis(null);
    setGapAnalysis(null);
    setConsistencyAnalysis(null);
    setFinancialReview(null);
    setFactAnalysisError(null);
    setGapAnalysisError(null);
    setConsistencyAnalysisError(null);
    setFinancialReviewError(null);
    setFactAnalysisState("idle");
    setGapAnalysisState("idle");
    setConsistencyAnalysisState("idle");
    setFinancialReviewState("idle");

    const formData = new FormData();
    formData.append("file", selectedFile);

    try {
      const uploadResponse = await fetch(`${apiBaseUrl}/api/documents`, {
        method: "POST",
        body: formData
      });

      if (!uploadResponse.ok) {
        const problem = await uploadResponse.json().catch(() => null);
        throw new Error(problem?.detail ?? "A dokumentum feltöltése sikertelen.");
      }

      const uploadedDocument = (await uploadResponse.json()) as DocumentSummary;
      setDocument(uploadedDocument);

      const contentResponse = await fetch(
        `${apiBaseUrl}/api/documents/${uploadedDocument.id}/content`
      );
      if (contentResponse.ok) {
        setContent((await contentResponse.json()) as DocumentContent);
      }

      setActiveView("details");
      setUploadState("success");
    } catch (caught) {
      setError(uploadErrorMessage(caught));
      setUploadState("error");
    }
  }

  async function handleFactAnalysis() {
    if (!document) return;

    setFactAnalysisState("running");
    setFactAnalysisError(null);

    try {
      const response = await fetch(`${apiBaseUrl}/api/documents/${document.id}/fact-analysis`, {
        method: "POST"
      });
      if (!response.ok) {
        const problem = await response.json().catch(() => null);
        throw new Error(problem?.detail ?? "A ténykinyerés nem sikerült.");
      }
      const analysisResponse = (await response.json()) as AnalysisRun;
      setFactAnalysis(analysisResponse);
      setGapAnalysis(null);
      setConsistencyAnalysis(null);
      setFinancialReview(null);
      setGapAnalysisError(null);
      setConsistencyAnalysisError(null);
      setFinancialReviewError(null);
      setGapAnalysisState("idle");
      setConsistencyAnalysisState("idle");
      setFinancialReviewState("idle");
      setActiveView("facts");
      setFactAnalysisState("success");
    } catch (caught) {
      setFactAnalysisError(analysisErrorMessage(caught, "ténykinyerés"));
      setFactAnalysisState("error");
    }
  }

  async function handleGapAnalysis() {
    if (!document) return;

    setGapAnalysisState("running");
    setGapAnalysisError(null);

    try {
      const response = await fetch(`${apiBaseUrl}/api/documents/${document.id}/gap-analysis`, {
        method: "POST"
      });
      if (!response.ok) {
        const problem = await response.json().catch(() => null);
        throw new Error(problem?.detail ?? "A hiányosságvizsgálat nem sikerült.");
      }
      const analysisResponse = (await response.json()) as AnalysisRun;
      setGapAnalysis(analysisResponse);
      setActiveView("gaps");
      setGapAnalysisState("success");
    } catch (caught) {
      setGapAnalysisError(analysisErrorMessage(caught, "hiányosságvizsgálat"));
      setGapAnalysisState("error");
    }
  }

  async function handleConsistencyAnalysis() {
    if (!document) return;

    setConsistencyAnalysisState("running");
    setConsistencyAnalysisError(null);

    try {
      const response = await fetch(
        `${apiBaseUrl}/api/documents/${document.id}/consistency-analysis`,
        {
          method: "POST"
        }
      );
      if (!response.ok) {
        const problem = await response.json().catch(() => null);
        throw new Error(problem?.detail ?? "Az ellentmondásvizsgálat nem sikerült.");
      }
      const analysisResponse = (await response.json()) as AnalysisRun;
      setConsistencyAnalysis(analysisResponse);
      setActiveView("consistency");
      setConsistencyAnalysisState("success");
    } catch (caught) {
      setConsistencyAnalysisError(analysisErrorMessage(caught, "ellentmondásvizsgálat"));
      setConsistencyAnalysisState("error");
    }
  }

  async function handleFinancialReview() {
    if (!document) return;

    setFinancialReviewState("running");
    setFinancialReviewError(null);

    try {
      const response = await fetch(`${apiBaseUrl}/api/documents/${document.id}/financial-review`, {
        method: "POST"
      });
      if (!response.ok) {
        const problem = await response.json().catch(() => null);
        throw new Error(problem?.detail ?? "A pénzügyi vizsgálat nem sikerült.");
      }
      const analysisResponse = (await response.json()) as AnalysisRun;
      setFinancialReview(analysisResponse);
      setActiveView("financial");
      setFinancialReviewState("success");
    } catch (caught) {
      setFinancialReviewError(analysisErrorMessage(caught, "pénzügyi vizsgálat"));
      setFinancialReviewState("error");
    }
  }

  return (
    <div className="decision-layout">
      <section className="upload-panel" aria-labelledby="new-analysis-title">
        <div className="section-heading">
          <p className="eyebrow">DECISION modul</p>
          <h2 id="new-analysis-title">Új elemzés</h2>
        </div>
        <p className="body-text">
          Tölts fel egy előterjesztést vagy döntés-előkészítő dokumentumot. A rendszer most
          kizárólag determinisztikus beolvasást és szövegkinyerést végez.
        </p>

        <form className="upload-form" onSubmit={handleSubmit}>
          <label className="file-drop">
            <span>Dokumentum kiválasztása</span>
            <strong>{selectedFile ? selectedFile.name : "PDF, DOCX vagy TXT fájl"}</strong>
            <input
              accept=".pdf,.docx,.txt,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/plain"
              type="file"
              onChange={(event) => setSelectedFile(event.target.files?.[0] ?? null)}
            />
          </label>

          <div className="upload-meta">
            <span>Támogatott formátum: PDF, DOCX, TXT</span>
            <span>Maximális fájlméret: 25 MB</span>
          </div>

          <button className="primary-button" disabled={uploadState === "uploading"} type="submit">
            {uploadState === "uploading" ? "Feltöltés folyamatban" : "Feltöltés indítása"}
          </button>
        </form>

        {error ? <div className="error-message">{error}</div> : null}
      </section>

      {document ? (
        <section className="document-panel" aria-labelledby="document-title">
          <div className="tab-list" role="tablist" aria-label="Dokumentum nézetek">
            <button
              className={activeView === "details" ? "tab-button tab-button-active" : "tab-button"}
              onClick={() => setActiveView("details")}
              type="button"
            >
              Dokumentum adatai
            </button>
            <button
              className={activeView === "content" ? "tab-button tab-button-active" : "tab-button"}
              onClick={() => setActiveView("content")}
              type="button"
            >
              Kinyert tartalom
            </button>
            <button
              className={activeView === "facts" ? "tab-button tab-button-active" : "tab-button"}
              onClick={() => setActiveView("facts")}
              type="button"
            >
              Tények
            </button>
            <button
              className={activeView === "gaps" ? "tab-button tab-button-active" : "tab-button"}
              onClick={() => setActiveView("gaps")}
              type="button"
            >
              Hiányosságok
            </button>
            <button
              className={
                activeView === "consistency" ? "tab-button tab-button-active" : "tab-button"
              }
              onClick={() => setActiveView("consistency")}
              type="button"
            >
              Ellentmondások
            </button>
            <button
              className={activeView === "financial" ? "tab-button tab-button-active" : "tab-button"}
              onClick={() => setActiveView("financial")}
              type="button"
            >
              Pénzügyi vizsgálat
            </button>
          </div>

          {activeView === "details" ? (
            <DocumentDetails
              document={document}
              factAnalysis={factAnalysis}
              factAnalysisError={factAnalysisError}
              factAnalysisState={factAnalysisState}
              gapAnalysis={gapAnalysis}
              gapAnalysisError={gapAnalysisError}
              gapAnalysisState={gapAnalysisState}
              consistencyAnalysis={consistencyAnalysis}
              consistencyAnalysisError={consistencyAnalysisError}
              consistencyAnalysisState={consistencyAnalysisState}
              financialReview={financialReview}
              financialReviewError={financialReviewError}
              financialReviewState={financialReviewState}
              onStartFactAnalysis={handleFactAnalysis}
              onStartGapAnalysis={handleGapAnalysis}
              onStartConsistencyAnalysis={handleConsistencyAnalysis}
              onStartFinancialReview={handleFinancialReview}
            />
          ) : activeView === "content" ? (
            <ExtractedContent document={document} content={content} />
          ) : activeView === "facts" ? (
            <FactAnalysisResult
              analysis={factAnalysis}
              analysisError={factAnalysisError}
              analysisState={factAnalysisState}
            />
          ) : activeView === "gaps" ? (
            <GapAnalysisResult
              analysis={gapAnalysis}
              analysisError={gapAnalysisError}
              analysisState={gapAnalysisState}
            />
          ) : activeView === "consistency" ? (
            <ConsistencyAnalysisResult
              analysis={consistencyAnalysis}
              analysisError={consistencyAnalysisError}
              analysisState={consistencyAnalysisState}
            />
          ) : (
            <FinancialReviewResult
              analysis={financialReview}
              analysisError={financialReviewError}
              analysisState={financialReviewState}
            />
          )}
        </section>
      ) : null}
    </div>
  );
}

function DocumentDetails({
  document,
  factAnalysis,
  factAnalysisError,
  factAnalysisState,
  gapAnalysis,
  gapAnalysisError,
  gapAnalysisState,
  consistencyAnalysis,
  consistencyAnalysisError,
  consistencyAnalysisState,
  financialReview,
  financialReviewError,
  financialReviewState,
  onStartFactAnalysis,
  onStartGapAnalysis,
  onStartConsistencyAnalysis,
  onStartFinancialReview
}: {
  document: DocumentSummary;
  factAnalysis: AnalysisRun | null;
  factAnalysisError: string | null;
  factAnalysisState: AnalysisState;
  gapAnalysis: AnalysisRun | null;
  gapAnalysisError: string | null;
  gapAnalysisState: AnalysisState;
  consistencyAnalysis: AnalysisRun | null;
  consistencyAnalysisError: string | null;
  consistencyAnalysisState: AnalysisState;
  financialReview: AnalysisRun | null;
  financialReviewError: string | null;
  financialReviewState: AnalysisState;
  onStartFactAnalysis: () => void;
  onStartGapAnalysis: () => void;
  onStartConsistencyAnalysis: () => void;
  onStartFinancialReview: () => void;
}) {
  const canStartFactAnalysis = document.extraction_status === "processed";
  const canStartGapAnalysis = canStartFactAnalysis && Boolean(factAnalysis?.facts.length);
  const canStartConsistencyAnalysis = canStartGapAnalysis;
  const canStartFinancialReview = canStartGapAnalysis;
  return (
    <div>
      <h2 id="document-title">Dokumentum adatai</h2>
      <dl className="metadata-grid">
        <MetadataItem label="Eredeti fájlnév" value={document.original_filename} />
        <MetadataItem label="Dokumentumtípus" value={document.document_type.toUpperCase()} />
        <MetadataItem label="MIME típus" value={document.mime_type} />
        <MetadataItem label="Fájlméret" value={formatBytes(document.file_size)} />
        <MetadataItem label="Feltöltés időpontja" value={formatDate(document.uploaded_at)} />
        <MetadataItem
          label="Feldolgozási státusz"
          value={statusLabel(document.processing_status)}
        />
        <MetadataItem label="Kinyerési státusz" value={statusLabel(document.extraction_status)} />
        <MetadataItem
          label="Oldalak száma"
          value={document.page_count?.toString() ?? "Nem értelmezhető"}
        />
        <MetadataItem label="Kinyert karakterek" value={document.character_count.toString()} />
        <MetadataItem label="Dokumentumazonosító" value={document.id} />
        <MetadataItem label="SHA-256" value={document.sha256} />
        <MetadataItem
          label="Parser"
          value={
            document.latest_version?.parser_name
              ? `${document.latest_version.parser_name}`
              : "Nem érhető el"
          }
        />
      </dl>

      {document.extraction_status === "needs_ocr" ? (
        <div className="notice compact-notice">
          A dokumentumból nem nyerhető ki elegendő gépi szöveg. OCR-feldolgozás szükséges.
        </div>
      ) : null}

      <div className="analysis-action">
        <button
          className="primary-button"
          disabled={!canStartFactAnalysis || factAnalysisState === "running"}
          onClick={onStartFactAnalysis}
          type="button"
        >
          {factAnalysisState === "running" ? "Ténykinyerés folyamatban" : "Ténykinyerés indítása"}
        </button>
        <button
          className="primary-button secondary-action"
          disabled={!canStartGapAnalysis || gapAnalysisState === "running"}
          onClick={onStartGapAnalysis}
          type="button"
        >
          {gapAnalysisState === "running"
            ? "Hiányosságvizsgálat folyamatban"
            : "Hiányosságvizsgálat indítása"}
        </button>
        <button
          className="primary-button secondary-action"
          disabled={!canStartConsistencyAnalysis || consistencyAnalysisState === "running"}
          onClick={onStartConsistencyAnalysis}
          type="button"
        >
          {consistencyAnalysisState === "running"
            ? "Ellentmondásvizsgálat folyamatban"
            : "Ellentmondásvizsgálat indítása"}
        </button>
        <button
          className="primary-button secondary-action"
          disabled={!canStartFinancialReview || financialReviewState === "running"}
          onClick={onStartFinancialReview}
          type="button"
        >
          {financialReviewState === "running"
            ? "Pénzügyi vizsgálat folyamatban"
            : "Pénzügyi vizsgálat indítása"}
        </button>
        <p className="body-text">
          Az eredmény AI által előállított DRAFT, emberi ellenőrzés nélkül nem hivatalos
          dokumentumtartalom.
        </p>
      </div>

      {!canStartFactAnalysis ? (
        <div className="notice compact-notice">
          Ténykinyerés csak feldolgozott dokumentumnál indítható.
        </div>
      ) : null}
      {canStartFactAnalysis && !canStartGapAnalysis ? (
        <div className="notice compact-notice">
          Hiányosság- és ellentmondásvizsgálat előtt futtasd a ténykinyerést.
        </div>
      ) : null}
      {factAnalysisError ? <div className="error-message">{factAnalysisError}</div> : null}
      {gapAnalysisError ? <div className="error-message">{gapAnalysisError}</div> : null}
      {consistencyAnalysisError ? (
        <div className="error-message">{consistencyAnalysisError}</div>
      ) : null}
      {financialReviewError ? <div className="error-message">{financialReviewError}</div> : null}
      {factAnalysis ? (
        <div className="analysis-summary">
          <MetadataItem
            label="Legutóbbi ténykinyerés státusza"
            value={analysisStatusLabel(factAnalysis.status)}
          />
          <MetadataItem label="Ténykinyerés provider" value={factAnalysis.provider} />
          <MetadataItem label="Ténykinyerés modell" value={factAnalysis.model} />
          <MetadataItem label="Ténykinyerés futása" value={formatDate(factAnalysis.started_at)} />
        </div>
      ) : null}
      {gapAnalysis ? (
        <div className="analysis-summary">
          <MetadataItem
            label="Legutóbbi hiányosságvizsgálat státusza"
            value={analysisStatusLabel(gapAnalysis.status)}
          />
          <MetadataItem label="Hiányosság provider" value={gapAnalysis.provider} />
          <MetadataItem label="Hiányosság modell" value={gapAnalysis.model} />
          <MetadataItem label="Hiányosság futása" value={formatDate(gapAnalysis.started_at)} />
        </div>
      ) : null}
      {consistencyAnalysis ? (
        <div className="analysis-summary">
          <MetadataItem
            label="Legutóbbi ellentmondásvizsgálat státusza"
            value={analysisStatusLabel(consistencyAnalysis.status)}
          />
          <MetadataItem label="Ellentmondás provider" value={consistencyAnalysis.provider} />
          <MetadataItem label="Ellentmondás modell" value={consistencyAnalysis.model} />
          <MetadataItem
            label="Ellentmondás futása"
            value={formatDate(consistencyAnalysis.started_at)}
          />
        </div>
      ) : null}
      {financialReview ? (
        <div className="analysis-summary">
          <MetadataItem
            label="Legutóbbi pénzügyi vizsgálat státusza"
            value={analysisStatusLabel(financialReview.status)}
          />
          <MetadataItem label="Pénzügyi provider" value={financialReview.provider} />
          <MetadataItem label="Pénzügyi modell" value={financialReview.model} />
          <MetadataItem
            label="Pénzügyi vizsgálat futása"
            value={formatDate(financialReview.started_at)}
          />
        </div>
      ) : null}
    </div>
  );
}

function ExtractedContent({
  document,
  content
}: {
  document: DocumentSummary;
  content: DocumentContent | null;
}) {
  if (document.extraction_status === "needs_ocr") {
    return (
      <div>
        <h2>Kinyert tartalom</h2>
        <div className="notice compact-notice">
          A dokumentumból nem nyerhető ki elegendő gépi szöveg. OCR-feldolgozás szükséges.
        </div>
      </div>
    );
  }

  if (!content || content.segments.length === 0) {
    return (
      <div>
        <h2>Kinyert tartalom</h2>
        <p className="body-text">Nincs megjeleníthető kinyert szöveg.</p>
      </div>
    );
  }

  return (
    <div>
      <h2>Kinyert tartalom</h2>
      <div className="segment-list">
        {content.segments.map((segment) => (
          <article className="segment" key={segment.id}>
            <div className="segment-meta">
              <span>
                {segment.page_number ? `${segment.page_number}. oldal` : segment.segment_type}
              </span>
              <span>
                Karakter: {segment.character_start}–{segment.character_end}
              </span>
            </div>
            <p>{segment.text}</p>
          </article>
        ))}
      </div>
    </div>
  );
}

function FactAnalysisResult({
  analysis,
  analysisError,
  analysisState
}: {
  analysis: AnalysisRun | null;
  analysisError: string | null;
  analysisState: AnalysisState;
}) {
  if (analysisState === "running") {
    return (
      <div>
        <h2>Kinyert tények</h2>
        <p className="body-text">A ténykinyerés folyamatban van.</p>
      </div>
    );
  }

  if (analysisError) {
    return (
      <div>
        <h2>Kinyert tények</h2>
        <div className="error-message">{analysisError}</div>
      </div>
    );
  }

  if (!analysis) {
    return (
      <div>
        <h2>Kinyert tények</h2>
        <p className="body-text">Még nem indult ténykinyerés ehhez a dokumentumhoz.</p>
      </div>
    );
  }

  return (
    <div>
      <h2>Kinyert tények</h2>
      {analysis.status === "SUCCEEDED_WITH_WARNINGS" ? (
        <div className="notice compact-notice" role="status">
          A ténykinyerés részleges: érvénytelen hivatkozásokat különítettünk el. A megmaradt
          tényjelöltek forrásegyezése nem jelent tartalmi jóváhagyást.
        </div>
      ) : null}
      <div className="analysis-run-meta">
        <MetadataItem label="Státusz" value={analysisStatusLabel(analysis.status)} />
        <MetadataItem label="Provider" value={analysis.provider} />
        <MetadataItem label="Modell" value={analysis.model} />
        <MetadataItem label="Futás időpontja" value={formatDate(analysis.started_at)} />
        <MetadataItem
          label="Érvényes hivatkozások"
          value={analysis.valid_citation_count.toString()}
        />
        <MetadataItem
          label="Elutasított hivatkozások"
          value={analysis.invalid_citation_count.toString()}
        />
      </div>

      {analysis.facts.length === 0 ? (
        <p className="body-text">
          A rendszer nem talált valid forráshivatkozással rendelkező tényt.
        </p>
      ) : (
        <div className="fact-list">
          {analysis.facts.map((fact) => (
            <FactCard fact={fact} key={fact.id} />
          ))}
        </div>
      )}
    </div>
  );
}

function GapAnalysisResult({
  analysis,
  analysisError,
  analysisState
}: {
  analysis: AnalysisRun | null;
  analysisError: string | null;
  analysisState: AnalysisState;
}) {
  if (analysisState === "running") {
    return (
      <div>
        <h2>Hiányosságok</h2>
        <p className="body-text">A hiányosságvizsgálat folyamatban van.</p>
      </div>
    );
  }

  if (analysisError) {
    return (
      <div>
        <h2>Hiányosságok</h2>
        <div className="error-message">{analysisError}</div>
      </div>
    );
  }

  if (!analysis) {
    return (
      <div>
        <h2>Hiányosságok</h2>
        <p className="body-text">Még nem indult hiányosságvizsgálat ehhez a dokumentumhoz.</p>
      </div>
    );
  }

  return (
    <div>
      <h2>Hiányosságok</h2>
      <div className="analysis-run-meta">
        <MetadataItem label="Státusz" value={analysisStatusLabel(analysis.status)} />
        <MetadataItem label="Provider" value={analysis.provider} />
        <MetadataItem label="Modell" value={analysis.model} />
        <MetadataItem label="Futás időpontja" value={formatDate(analysis.started_at)} />
        <MetadataItem label="Hiányosságok száma" value={analysis.gap_count.toString()} />
        <MetadataItem
          label="Elutasított hivatkozások"
          value={analysis.invalid_citation_count.toString()}
        />
      </div>

      {analysis.gap_findings.length === 0 ? (
        <p className="body-text">A rendszer nem talált validált hiányosságot.</p>
      ) : (
        <div className="fact-list">
          {analysis.gap_findings.map((gap) => (
            <GapCard gap={gap} key={gap.id} />
          ))}
        </div>
      )}
    </div>
  );
}

function ConsistencyAnalysisResult({
  analysis,
  analysisError,
  analysisState
}: {
  analysis: AnalysisRun | null;
  analysisError: string | null;
  analysisState: AnalysisState;
}) {
  if (analysisState === "running") {
    return (
      <div>
        <h2>Ellentmondások</h2>
        <p className="body-text">Az ellentmondásvizsgálat folyamatban van.</p>
      </div>
    );
  }

  if (analysisError) {
    return (
      <div>
        <h2>Ellentmondások</h2>
        <div className="error-message">{analysisError}</div>
      </div>
    );
  }

  if (!analysis) {
    return (
      <div>
        <h2>Ellentmondások</h2>
        <p className="body-text">Még nem indult ellentmondásvizsgálat ehhez a dokumentumhoz.</p>
      </div>
    );
  }

  return (
    <div>
      <h2>Ellentmondások</h2>
      <div className="analysis-run-meta">
        <MetadataItem label="Státusz" value={analysisStatusLabel(analysis.status)} />
        <MetadataItem label="Provider" value={analysis.provider} />
        <MetadataItem label="Modell" value={analysis.model} />
        <MetadataItem label="Futás időpontja" value={formatDate(analysis.started_at)} />
        <MetadataItem label="Ellentmondások száma" value={analysis.consistency_count.toString()} />
        <MetadataItem
          label="Érvényes hivatkozások"
          value={analysis.valid_citation_count.toString()}
        />
        <MetadataItem
          label="Elutasított hivatkozások"
          value={analysis.invalid_citation_count.toString()}
        />
      </div>

      {analysis.consistency_findings.length === 0 ? (
        <p className="body-text">A rendszer nem talált validált belső ellentmondást.</p>
      ) : (
        <div className="fact-list">
          {analysis.consistency_findings.map((finding) => (
            <ConsistencyCard finding={finding} key={finding.id} />
          ))}
        </div>
      )}
    </div>
  );
}

function FinancialReviewResult({
  analysis,
  analysisError,
  analysisState
}: {
  analysis: AnalysisRun | null;
  analysisError: string | null;
  analysisState: AnalysisState;
}) {
  if (analysisState === "running") {
    return (
      <div>
        <h2>Pénzügyi vizsgálat</h2>
        <p className="body-text">A pénzügyi vizsgálat folyamatban van.</p>
      </div>
    );
  }

  if (analysisError) {
    return (
      <div>
        <h2>Pénzügyi vizsgálat</h2>
        <div className="error-message">{analysisError}</div>
      </div>
    );
  }

  if (!analysis) {
    return (
      <div>
        <h2>Pénzügyi vizsgálat</h2>
        <p className="body-text">Még nem indult pénzügyi vizsgálat ehhez a dokumentumhoz.</p>
      </div>
    );
  }

  return (
    <div>
      <h2>Pénzügyi vizsgálat</h2>
      <div className="analysis-run-meta">
        <MetadataItem label="Státusz" value={analysisStatusLabel(analysis.status)} />
        <MetadataItem label="Provider" value={analysis.provider} />
        <MetadataItem label="Modell" value={analysis.model} />
        <MetadataItem label="Futás időpontja" value={formatDate(analysis.started_at)} />
        <MetadataItem label="Pénzügyi tételek" value={analysis.financial_item_count.toString()} />
        <MetadataItem label="Megállapítások" value={analysis.financial_finding_count.toString()} />
        <MetadataItem
          label="Ellenőrzési kérdések"
          value={analysis.financial_question_count.toString()}
        />
        <MetadataItem
          label="Elutasított hivatkozások"
          value={analysis.invalid_citation_count.toString()}
        />
      </div>

      {analysis.financial_items.length === 0 &&
      analysis.financial_findings.length === 0 &&
      analysis.financial_review_questions.length === 0 ? (
        <p className="body-text">A rendszer nem talált validált pénzügyi vizsgálati eredményt.</p>
      ) : (
        <div className="fact-list">
          {analysis.financial_items.map((item) => (
            <FinancialItemCard item={item} key={item.id} />
          ))}
          {analysis.financial_findings.map((finding) => (
            <FinancialFindingCard finding={finding} key={finding.id} />
          ))}
          {analysis.financial_review_questions.map((question) => (
            <FinancialQuestionCard question={question} key={question.id} />
          ))}
        </div>
      )}
    </div>
  );
}

function FactCard({ fact }: { fact: ExtractedFact }) {
  return (
    <article className="fact-card">
      <div className="fact-card-header">
        <span className="draft-badge">AI által előállított - DRAFT</span>
        <span className="fact-category">{categoryLabel(fact.category)}</span>
      </div>
      <p className="fact-statement">{fact.statement}</p>
      <dl className="fact-meta">
        <MetadataItem label="Confidence" value={`${Math.round(fact.confidence * 100)}%`} />
        <MetadataItem label="Státusz" value={fact.status} />
        {fact.normalized_value ? (
          <MetadataItem label="Normalizált érték" value={fact.normalized_value} />
        ) : null}
      </dl>
      <div className="citation-list">
        {fact.citations.map((citation) => (
          <div className="citation" key={citation.id}>
            <strong>
              {citation.page_number ? `${citation.page_number}. oldal` : "Forrásszegmens"}
            </strong>
            <span>
              Karakter: {citation.source_start}-{citation.source_end}
            </span>
            <blockquote>{citation.source_excerpt}</blockquote>
          </div>
        ))}
      </div>
    </article>
  );
}

function FinancialItemCard({ item }: { item: FinancialItem }) {
  return (
    <article className="fact-card">
      <div className="fact-card-header">
        <span className="draft-badge">AI által előállított - DRAFT</span>
        <span className="fact-category">Pénzügyi tétel</span>
      </div>
      <p className="fact-statement">{item.statement}</p>
      <dl className="fact-meta">
        <MetadataItem label="Pénzügyi tárgy" value={item.financial_subject ?? "Nem ismert"} />
        <MetadataItem label="Összeg" value={item.amount ?? "Nem normalizálható"} />
        <MetadataItem label="Pénznem" value={financialCurrencyLabel(item.currency)} />
        <MetadataItem label="Nettó/bruttó" value={vatBasisLabel(item.vat_basis)} />
        <MetadataItem label="Időszak" value={financialPeriodLabel(item.period)} />
        <MetadataItem label="Összegtípus" value={amountTypeLabel(item.amount_type)} />
        <MetadataItem
          label="Költségvetési év"
          value={item.fiscal_year?.toString() ?? "Nem ismert"}
        />
        <MetadataItem label="Confidence" value={`${Math.round(item.confidence * 100)}%`} />
        <MetadataItem label="Státusz" value={item.status} />
      </dl>
      {item.funding_source ? (
        <div className="absence-basis">
          <strong>Fedezetre utaló adat</strong>
          <p>{item.funding_source}</p>
        </div>
      ) : null}
      <CitationList citations={item.citations} />
    </article>
  );
}

function FinancialFindingCard({ finding }: { finding: FinancialFinding }) {
  return (
    <article className="fact-card">
      <div className="fact-card-header">
        <span className="draft-badge">AI által előállított - DRAFT</span>
        <span className="fact-category">{financialFindingCategoryLabel(finding.category)}</span>
      </div>
      <h3 className="gap-title">{finding.title}</h3>
      <p className="fact-statement">{finding.description}</p>
      <dl className="fact-meta">
        <MetadataItem label="Severity" value={severityLabel(finding.severity)} />
        <MetadataItem label="Confidence" value={`${Math.round(finding.confidence * 100)}%`} />
        <MetadataItem label="Státusz" value={finding.status} />
      </dl>
      {finding.absence_basis ? (
        <div className="absence-basis">
          <strong>Vizsgálati alap</strong>
          <span>Vizsgált szegmensek: {finding.absence_basis.checked_segments_count}</span>
          <p>{finding.absence_basis.reason}</p>
        </div>
      ) : null}
      <CitationList citations={finding.citations} />
    </article>
  );
}

function FinancialQuestionCard({ question }: { question: FinancialReviewQuestion }) {
  return (
    <article className="fact-card">
      <div className="fact-card-header">
        <span className="draft-badge">AI által előállított - DRAFT</span>
        <span className="fact-category">Ellenőrzési kérdés</span>
      </div>
      <h3 className="gap-title">{question.question}</h3>
      <p className="fact-statement">{question.rationale}</p>
      <dl className="fact-meta">
        <MetadataItem label="Prioritás" value={severityLabel(question.priority)} />
        <MetadataItem label="Confidence" value={`${Math.round(question.confidence * 100)}%`} />
        <MetadataItem label="Státusz" value={question.status} />
      </dl>
      <CitationList citations={question.citations} />
    </article>
  );
}

function CitationList({ citations }: { citations: FinancialItem["citations"] }) {
  if (citations.length === 0) return null;
  return (
    <div className="citation-list">
      {citations.map((citation) => (
        <div className="citation" key={citation.id}>
          <strong>
            {citation.page_number ? `${citation.page_number}. oldal` : "Forrásszegmens"}
          </strong>
          <span>
            Karakter: {citation.source_start}-{citation.source_end}
          </span>
          <blockquote>{citation.source_excerpt}</blockquote>
        </div>
      ))}
    </div>
  );
}

function ConsistencyCard({ finding }: { finding: ConsistencyFinding }) {
  const claimACitations = finding.citations.filter(
    (citation) => citation.citation_role === "claim_a"
  );
  const claimBCitations = finding.citations.filter(
    (citation) => citation.citation_role === "claim_b"
  );

  return (
    <article className="fact-card">
      <div className="fact-card-header">
        <span className="draft-badge">AI által előállított - DRAFT</span>
        <span className="fact-category">{consistencyCategoryLabel(finding.category)}</span>
      </div>
      <h3 className="gap-title">{finding.summary}</h3>
      <div className="claim-grid">
        <div className="claim-box">
          <strong>Állítás A</strong>
          <p>{finding.claim_a}</p>
        </div>
        <div className="claim-box">
          <strong>Állítás B</strong>
          <p>{finding.claim_b}</p>
        </div>
      </div>
      <p className="fact-statement">{finding.explanation}</p>
      <dl className="fact-meta">
        <MetadataItem label="Severity" value={severityLabel(finding.severity)} />
        <MetadataItem label="Confidence" value={`${Math.round(finding.confidence * 100)}%`} />
        <MetadataItem label="Státusz" value={finding.status} />
      </dl>
      <div className="citation-list">
        <ClaimCitationGroup title="Állítás A forrása" citations={claimACitations} />
        <ClaimCitationGroup title="Állítás B forrása" citations={claimBCitations} />
      </div>
    </article>
  );
}

function ClaimCitationGroup({
  title,
  citations
}: {
  title: string;
  citations: ConsistencyFinding["citations"];
}) {
  return (
    <div className="claim-citation-group">
      <strong>{title}</strong>
      {citations.map((citation) => (
        <div className="citation" key={citation.id}>
          <strong>
            {citation.page_number ? `${citation.page_number}. oldal` : "Forrásszegmens"}
          </strong>
          <span>
            Karakter: {citation.source_start}-{citation.source_end}
          </span>
          <blockquote>{citation.source_excerpt}</blockquote>
        </div>
      ))}
    </div>
  );
}

function GapCard({ gap }: { gap: GapFinding }) {
  return (
    <article className="fact-card">
      <div className="fact-card-header">
        <span className="draft-badge">AI által előállított - DRAFT</span>
        <span className="fact-category">{gapCategoryLabel(gap.category)}</span>
      </div>
      <h3 className="gap-title">{gap.title}</h3>
      <p className="fact-statement">{gap.description}</p>
      <dl className="fact-meta">
        <MetadataItem label="Severity" value={severityLabel(gap.severity)} />
        <MetadataItem label="Confidence" value={`${Math.round(gap.confidence * 100)}%`} />
        <MetadataItem label="Státusz" value={gap.status} />
      </dl>
      {gap.absence_basis ? (
        <div className="absence-basis">
          <strong>Hiány igazolási alapja</strong>
          <span>Vizsgált szegmensek: {gap.absence_basis.checked_segments_count}</span>
          <p>{gap.absence_basis.reason}</p>
        </div>
      ) : null}
      {gap.citations.length > 0 ? (
        <div className="citation-list">
          {gap.citations.map((citation) => (
            <div className="citation" key={citation.id}>
              <strong>
                {citation.page_number ? `${citation.page_number}. oldal` : "Forrásszegmens"}
              </strong>
              <span>
                Karakter: {citation.source_start}-{citation.source_end}
              </span>
              <blockquote>{citation.source_excerpt}</blockquote>
            </div>
          ))}
        </div>
      ) : null}
    </article>
  );
}

function MetadataItem({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat("hu-HU", {
    dateStyle: "medium",
    timeStyle: "short"
  }).format(new Date(value));
}

function statusLabel(status: string) {
  const labels: Record<string, string> = {
    uploaded: "Feltöltve",
    processing: "Feldolgozás alatt",
    processed: "Feldolgozva",
    failed: "Sikertelen",
    needs_ocr: "OCR szükséges",
    pending: "Várakozik"
  };
  return labels[status] ?? status;
}

function analysisStatusLabel(status: string) {
  const labels: Record<string, string> = {
    PENDING: "Várakozik",
    RUNNING: "Folyamatban",
    SUCCEEDED: "Befejezve",
    SUCCEEDED_WITH_WARNINGS: "Befejezve, figyelmeztetésekkel",
    FAILED: "Sikertelen",
    pending: "Várakozik",
    running: "Folyamatban",
    completed: "Befejezve",
    failed: "Sikertelen"
  };
  return labels[status] ?? status;
}

function categoryLabel(category: string) {
  const labels: Record<string, string> = {
    organization: "Szervezet",
    person: "Személy",
    role: "Szerepkör",
    date: "Dátum",
    deadline: "Határidő",
    amount: "Összeg",
    quantity: "Mennyiség",
    identifier: "Azonosító",
    location: "Helyszín",
    legal_reference: "Jogszabályi hivatkozás",
    responsibility: "Felelősség",
    action: "Cselekvés",
    decision: "Döntés",
    objective: "Cél",
    condition: "Feltétel",
    other: "Egyéb"
  };
  return labels[category] ?? category;
}

function uploadErrorMessage(caught: unknown) {
  if (caught instanceof Error) {
    if (caught.message === "Load failed" || caught.message === "Failed to fetch") {
      return "A dokumentum feltöltése nem sikerült. A háttérszolgáltatás nem érhető el.";
    }
    return caught.message;
  }
  return "A dokumentum feltöltése nem sikerült. Ismeretlen hiba történt.";
}

function gapCategoryLabel(category: string) {
  const labels: Record<string, string> = {
    missing_objective: "Hiányzó cél",
    missing_decision_proposal: "Hiányzó döntési javaslat",
    missing_responsibility: "Hiányzó felelősség",
    missing_deadline: "Hiányzó határidő",
    missing_amount: "Hiányzó összeg",
    missing_funding_source: "Hiányzó finanszírozási forrás",
    missing_implementation_detail: "Hiányzó végrehajtási részlet",
    missing_legal_reference: "Hiányzó jogszabályi hivatkozás",
    ambiguous_information: "Nem egyértelmű információ",
    other: "Egyéb"
  };
  return labels[category] ?? category;
}

function consistencyCategoryLabel(category: string) {
  const labels: Record<string, string> = {
    date_conflict: "Dátumütközés",
    deadline_conflict: "Határidőütközés",
    amount_conflict: "Összegütközés",
    quantity_conflict: "Mennyiségi ütközés",
    responsibility_conflict: "Felelősségi ütközés",
    organization_conflict: "Szervezeti ütközés",
    identifier_conflict: "Azonosító ütközés",
    status_conflict: "Státuszütközés",
    scope_conflict: "Hatókörütközés",
    condition_conflict: "Feltételütközés",
    other: "Egyéb"
  };
  return labels[category] ?? category;
}

function financialFindingCategoryLabel(category: string) {
  const labels: Record<string, string> = {
    funding_reference_present: "Fedezeti hivatkozás",
    missing_funding_reference: "Hiányzó fedezeti hivatkozás",
    missing_vat_basis: "Hiányzó nettó/bruttó jelleg",
    missing_period: "Hiányzó időszak",
    missing_fiscal_year: "Hiányzó költségvetési év",
    missing_currency: "Hiányzó pénznem",
    amount_mismatch: "Összegeltérés",
    non_numeric_financial_risk: "Nem számszerűsített kockázat",
    prompt_injection_attempt: "Utasításnak látszó tartalom",
    other: "Egyéb"
  };
  return labels[category] ?? category;
}

function financialCurrencyLabel(currency: string) {
  const labels: Record<string, string> = {
    HUF: "forint",
    EUR: "euró",
    USD: "dollár",
    UNKNOWN: "Nem ismert"
  };
  return labels[currency] ?? currency;
}

function vatBasisLabel(value: string) {
  const labels: Record<string, string> = {
    NET: "Nettó",
    GROSS: "Bruttó",
    UNKNOWN: "Nem ismert"
  };
  return labels[value] ?? value;
}

function financialPeriodLabel(value: string) {
  const labels: Record<string, string> = {
    ONE_TIME: "Egyszeri",
    MONTHLY: "Havi",
    ANNUAL: "Éves",
    MULTI_YEAR: "Többéves",
    UNKNOWN: "Nem ismert"
  };
  return labels[value] ?? value;
}

function amountTypeLabel(value: string) {
  const labels: Record<string, string> = {
    ESTIMATED: "Becsült",
    PLANNED: "Tervezett",
    APPROPRIATED: "Előirányzott",
    CONTRACTED: "Szerződött",
    PAID: "Kifizetett",
    UNKNOWN: "Nem ismert"
  };
  return labels[value] ?? value;
}

function severityLabel(severity: string) {
  const labels: Record<string, string> = {
    LOW: "Alacsony",
    MEDIUM: "Közepes",
    HIGH: "Magas"
  };
  return labels[severity] ?? severity;
}

function analysisErrorMessage(caught: unknown, analysisName: string) {
  if (caught instanceof Error) {
    if (caught.message === "Load failed" || caught.message === "Failed to fetch") {
      return `A ${analysisName} nem sikerült. A háttérszolgáltatás nem érhető el.`;
    }
    return caught.message;
  }
  return `A ${analysisName} nem sikerült. Ismeretlen hiba történt.`;
}
