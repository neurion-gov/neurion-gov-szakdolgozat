"""Read-only Word snapshot of one saved human review, never a model generation."""

import hashlib
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from fastapi import HTTPException

from app.schemas.case_evidence import CaseEvidenceResult
from app.schemas.case_evidence_review import CaseHumanReviewRecord
from app.services.case_evidence_review import review_context
from app.services.evidence_package import canonical_json

EXPORT_VERSION = "case_human_review_docx_v1"
DECISIONS = {"ACCEPTED": "Elfogadva", "REJECTED": "Elutasítva", "REVIEW_REQUIRED": "További ellenőrzés"}
ROLES = {
    "proposal": "Előterjesztés",
    "attachment": "Melléklet",
    "decision": "Határozat",
    "contract": "Szerződés",
    "background": "Egyéb előzmény",
}


def _groups(claims, reviews):
    groups = {}
    for claim in claims:
        review = reviews.get(claim.fact_id)
        key = canonical_json(
            {
                "claim": claim.model_dump(mode="json", exclude={"fact_id"}),
                "review": review.model_dump(mode="json", exclude={"fact_id"}) if review else None,
            }
        )
        groups.setdefault(key, {"claim": claim, "review": review, "ids": []})["ids"].append(claim.fact_id)
    return list(groups.values())


def _document(record):
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.top_margin = section.bottom_margin = Cm(1.8)
    section.left_margin = section.right_margin = Cm(2)
    for name, size in [("Normal", 10.5), ("Title", 22), ("Heading 1", 14), ("Heading 2", 11)]:
        style = doc.styles[name]
        style.font.name, style.font.size, style.font.color.rgb = "Arial", Pt(size), RGBColor(0, 0, 0)
        style.paragraph_format.space_after = Pt(6)
    for style in doc.styles:
        for border in style.element.xpath(".//w:pBdr"):
            border.getparent().remove(border)
    doc.styles["Normal"].paragraph_format.line_spacing = 1.1
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    footer.add_run("Belső munkapéldány | ")
    for instruction in ("PAGE", "NUMPAGES"):
        if instruction == "NUMPAGES":
            footer.add_run(" / ")
        field = OxmlElement("w:fldSimple")
        field.set(qn("w:instr"), instruction)
        footer._p.append(field)
    doc.core_properties.title = "Csomagválasz emberi értékelése"
    doc.core_properties.author = "Neurion Gov"
    doc.core_properties.last_modified_by = "Neurion Gov"
    doc.core_properties.created = doc.core_properties.modified = record.recorded_at
    doc.core_properties.identifier = f"{record.binding.session_id}:r{record.revision}:{record.submission_id}"
    return doc


def export_review(package_id: str, session_id: str, revision: int, submission_id: str) -> bytes:
    context = review_context(package_id, session_id)
    record = next((r for r in context.records if r.revision == revision), None)
    if record is None:
        raise HTTPException(404, detail="A kiválasztott mentett értékelési változat nem található.")
    if str(record.submission_id) != submission_id:
        raise HTTPException(409, detail="Az értékelésazonosító nem ehhez a próbához és változathoz tartozik.")
    try:
        return _render_review(context.result, record)
    except ValueError as exc:
        raise HTTPException(
            409,
            detail="A kiválasztott szöveg nem ábrázolható Word formátumban. A mentett adatokat nem módosítottuk; nem készült javított vagy részleges export.",
        ) from exc


def _render_review(result: CaseEvidenceResult, record: CaseHumanReviewRecord) -> bytes:
    reviews = {r.fact_id: r for r in record.review.claim_reviews}
    groups = _groups(result.claims, reviews)
    doc = _document(record)
    doc.add_heading("Csomagválasz emberi értékelése", 0)
    doc.add_paragraph(
        "Belső munkapéldány a kiválasztott mentett értékelésről. A modell eredeti adatai DRAFT állapotúak. "
        "A helyben rögzített emberi minősítés nem hivatalos döntés, nem hitelesített jóváhagyás és nem számítási igazolás. "
        "Az export nem módosítja a modellválaszt vagy az értékelést."
    )
    for label, value in [
        ("Ügycsomag", result.search.package_name if result.search else "Nincs rögzített csomagnév"),
        ("Eredeti kérdés", result.question),
        ("Értékelési változat", str(record.revision)),
        ("Értékelés rögzítése UTC", record.recorded_at.isoformat()),
        ("Ellenőrző", "Nincs hitelesített személyazonosítás"),
        ("Válasz egészének minősítése", DECISIONS.get(record.review.overall_decision, "Nem minősített")),
        ("Összesített indoklás", record.review.overall_rationale or "Nincs rögzítve"),
    ]:
        p = doc.add_paragraph()
        p.add_run(label + ": ").bold = True
        p.add_run(value)
    doc.add_paragraph(
        f"{len(result.claims)} eredeti modellállítás, {len(groups)} minősítés szerint elkülönített megjelenítési csoport. "
        f"{len(result.claims) - len(groups)} pontos ismétlés szövegét nem ismételjük meg. "
        "Az eltérő minősítésű, jelentésű vagy forrású állításokat nem vonjuk össze."
    )
    sources = {}

    def citations(items):
        labels = []
        for source in items:
            key = canonical_json(source.model_dump(mode="json"))
            if key not in sources:
                sources[key] = (f"F{len(sources) + 1}", source)
            labels.append(sources[key][0])
        doc.add_paragraph("Forrás: " + ", ".join(labels))

    def claim_block(group, include_correction=False):
        start = len(doc.paragraphs)
        claim, review, ids = group["claim"], group["review"], group["ids"]
        doc.add_heading("Állítás " + ", ".join(ids), 2)
        doc.add_paragraph("Emberi minősítés: " + (DECISIONS[review.decision] if review else "Nem minősített"))
        if len(ids) > 1:
            doc.add_paragraph(
                f"{len(ids)} pontosan azonos példány; {len(ids) - 1} ismételt szöveg elhagyva. A felsorolt azonosítók minősítése azonos."
            )
        doc.add_paragraph("Eredeti modellállítás DRAFT: " + claim.statement)
        if review and review.rationale:
            doc.add_paragraph("Emberi indoklás: " + review.rationale)
        citations(claim.source_citations)
        if include_correction:
            doc.add_paragraph("Emberi javított szöveg: " + review.corrected_text)
        for paragraph in doc.paragraphs[start:-1]:
            paragraph.paragraph_format.keep_with_next = True

    doc.add_heading("Elfogadott modellállítások", 1)
    accepted = [g for g in groups if g["review"] and g["review"].decision == "ACCEPTED"]
    for group in accepted:
        claim_block(group)
    if not accepted:
        doc.add_paragraph("Ebben az értékelési változatban nincs elfogadott modellállítás.")

    doc.add_heading("Rögzített emberi javítások", 1)
    corrections = [g for g in groups if g["review"] and g["review"].corrected_text is not None]
    doc.add_paragraph(
        "Külön emberi szövegjavaslatok, nem átírt modellválaszok. A feltüntetett minősítés az eredeti állításhoz tartozik; a javítás nem kap külön automatikus jóváhagyást."
    )
    for group in corrections:
        claim_block(group, include_correction=True)
    if not corrections:
        doc.add_paragraph("Nincs rögzített emberi javítás.")

    doc.add_heading("Emberi kiegészítések", 1)
    doc.add_paragraph(
        "Külön emberi eredetű információk, nem a modell találatai. Nincs hozzájuk külön elfogadási minősítés vagy hitelesített személyazonosság."
    )
    for addition in record.review.human_additions:
        doc.add_heading("Emberi kiegészítés " + str(addition.addition_id), 2)
        doc.add_paragraph(addition.statement)
        citations(record.addition_sources[str(addition.addition_id)])
    if not record.review.human_additions:
        doc.add_paragraph("Nincs rögzített emberi kiegészítés.")

    doc.add_heading("Nyitott ellenőrzési tételek", 1)
    doc.add_paragraph(
        "További ellenőrzésre jelölt vagy még nem minősített modellállítások. Ezek nem elfogadott tartalmak és nem automatikus dokumentumhiány megállapítások."
    )
    pending = [g for g in groups if not g["review"] or g["review"].decision == "REVIEW_REQUIRED"]
    for group in pending:
        claim_block(group)
    if not pending:
        doc.add_paragraph("Nincs ilyen modellállítás. Ez nem a dokumentum teljességének igazolása.")

    doc.add_heading("Elutasított modellállítások", 1)
    rejected = [g for g in groups if g["review"] and g["review"].decision == "REJECTED"]
    for group in rejected:
        claim_block(group)
    if not rejected:
        doc.add_paragraph("Nincs elutasított modellállítás.")

    doc.add_page_break()
    doc.add_heading("Forrásjegyzék", 1)
    doc.add_paragraph(
        "A mentett próbából és értékelésből származó pontos forráspillanatképek. Az iratszerep kézi besorolás; önmagában nem igazolja egy döntés elfogadását. A forrásegyezés nem igazolja a javítás vagy állítás jelentését."
    )
    for label, source in sources.values():
        doc.add_heading(f"{label} {source.original_filename}", 2)
        page = f"{source.page_number}. oldal" if source.page_number is not None else "Oldalszám nem áll rendelkezésre"
        doc.add_paragraph(f"{source.version}. verzió | {page} | kézi iratszerep: {ROLES[source.role]}")
        doc.add_paragraph(source.exact_text)
        for text in [
            f"Dokumentum: {source.document_id}; verzióazonosító: {source.document_version_id}",
            f"Forrás: {source.source_id}; szegmens: {source.segment_id}",
            f"Szegmensen belül: [{source.source_start}, {source.source_end}); dokumentumban: [{source.document_start}, {source.document_end})",
        ]:
            p = doc.add_paragraph(text)
            for run in p.runs:
                run.font.size = Pt(8)
    if not sources:
        doc.add_paragraph("Nincs hivatkozott forrás ebben az értékelésben.")

    doc.add_heading("Azonosítók és eredet", 1)
    for label, value in [
        ("Próbaazonosító", record.binding.session_id),
        ("Ügycsomag azonosítója", record.binding.case_package_id),
        ("Értékelésazonosító", str(record.submission_id)),
        ("Modellválasz SHA 256", record.binding.result_sha256),
        ("Értékelési pillanatkép SHA 256", hashlib.sha256(canonical_json(record.model_dump(mode="json"))).hexdigest()),
        ("Export formátuma", EXPORT_VERSION),
    ]:
        p = doc.add_paragraph(f"{label}: {value}")
        for run in p.runs:
            run.font.size = Pt(8)

    output = BytesIO()
    doc.save(output)
    # Stable ZIP metadata makes the same immutable revision byte-identical,
    # independent of later saves and the time of a repeated download.
    stable = BytesIO()
    with ZipFile(output) as original, ZipFile(stable, "w", ZIP_DEFLATED) as archive:
        for name in sorted(original.namelist()):
            info = ZipInfo(name, date_time=(2000, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            archive.writestr(info, original.read(name))
    return stable.getvalue()
