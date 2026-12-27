"""Tests for the generated claim PDF."""

import re
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase.pdfmetrics import getFont, stringWidth

from app.services.pdf_service import PdfGenerationService, _value_paragraph


def _jpeg(size):
    buffer = BytesIO()
    Image.new("RGB", size, (90, 140, 200)).save(buffer, format="JPEG")
    return buffer.getvalue()


def _generate(service, defect_images, issue_description="Stopped working"):
    receipt = SimpleNamespace(
        id="receipt-1",
        line_items=[],
        store_name="Example Store",
        purchase_date=None,
        invoice_number="INV-1",
        total_amount=None,
        currency="LKR",
        vendor_address=None,
        vendor_phone=None,
        vendor_email=None,
        vendor_url=None,
        s3_object_key=None,
        images=[],
    )
    user = SimpleNamespace(
        display_name="Example User", contact_number=None, email="user@example.com"
    )
    files = {f"defect-{i}": data for i, data in enumerate(defect_images)}
    return service.generate_claim_pdf(
        receipt=receipt,
        user=user,
        issue_description=issue_description,
        claim_type="warranty",
        s3_service=SimpleNamespace(get_file=files.get),
        claim_id="claim-1",
        defect_image_s3_keys=list(files),
    )


@pytest.mark.parametrize(
    "size",
    [(1080, 2400), (1500, 2000), (2000, 1500), (2400, 1080), (2000, 2000)],
)
def test_defect_image_stays_on_the_page_of_its_caption(size):
    pdf = _generate(PdfGenerationService(), [_jpeg(size), _jpeg(size)])

    # One page of details, then one page per defect image.
    assert len(re.findall(rb"/Type /Page\b", pdf)) == 3


def test_claim_pdf_uses_the_current_app_name(monkeypatch):
    service = PdfGenerationService()
    footers = []
    monkeypatch.setattr(
        service, "_add_page_footer", lambda canvas, doc, text: footers.append(text)
    )

    _generate(service, [])

    assert service._get_logo_image() is not None
    assert footers and all("customer using Reclaima." in text for text in footers)


def _value_lines(value):
    table = PdfGenerationService()._details_table([["Issue Description:", value]])
    paragraph = table._cellvalues[0][1]
    paragraph.wrap(4 * inch, 100 * inch)
    return paragraph.breakLines(4 * inch).lines


@pytest.mark.parametrize("value", ["The scroll wheel skips. " * 40, "x" * 2000])
def test_long_value_wraps_inside_its_column(value):
    lines = _value_lines(value)

    assert len(lines) > 1
    for _, words in lines:
        assert stringWidth(" ".join(words), "Helvetica", 9) <= 4 * inch


def test_value_keeps_line_breaks_and_special_characters():
    table = PdfGenerationService()._details_table(
        [["Issue Description:", "Size < 5 & loose\nSecond line"]]
    )
    paragraph = table._cellvalues[0][1]
    paragraph.wrap(4 * inch, 100 * inch)

    assert paragraph.getPlainText() == "Size < 5 & looseSecond line"
    assert paragraph.height == 2 * paragraph.style.leading


@pytest.mark.parametrize(
    "description", ["word " * 400, "x" * 2000, "\n" * 2000, "a\n" * 1000, "<b>&", ""]
)
def test_any_accepted_description_generates_a_pdf(description):
    assert _generate(PdfGenerationService(), [], description).startswith(b"%PDF")


def _embedded_fonts(pdf):
    return set(re.findall(rb"/BaseFont /\w+\+(NotoSans\w+)", pdf))


@pytest.mark.parametrize(
    ("text", "fonts"),
    [
        ("ශීතකරණය ක්‍රියා නොකරයි", {b"NotoSansSinhala"}),
        ("குளிர்சாதன பெட்டி", {b"NotoSansTamil"}),
        ("ශීතකරණය - பெட்டி <b>50%</b> & café", {b"NotoSansSinhala", b"NotoSansTamil"}),
        ("Stopped working", set()),
    ],
)
def test_sinhala_and_tamil_use_a_font_that_has_the_letters(text, fonts):
    embedded = _embedded_fonts(_generate(PdfGenerationService(), [], text))

    assert fonts <= {f.replace(b"Regular", b"") for f in embedded}
    assert bool(fonts) == bool(embedded)


def test_sinhala_text_is_shaped():
    """Without shaping, the sign in "ගෙ" is drawn after the letter, not before."""
    paragraph = _value_paragraph("ගෙ", ParagraphStyle("Value", fontName="Helvetica"))

    assert paragraph.style.shaping
    assert getFont(paragraph.style.fontName).shapable


@pytest.mark.parametrize(
    "text",
    [
        "(குளிர்சாதன) ශීතකරණය, RT28(ශීත)",
        "සිංහල/தமிழ்/English/ක්‍රියා",
        "ශ්‍රී😀 é₹ தமிழ்–€ \u200d \u200c ්‍ර ி",
        "සිං\u0000හල\tதமிழ்\n\nX",
        "ශීත" * 300,
        "தமிழ்" * 300,
        # ReportLab can't shape this one.
        "\u0df1\u0dcd\u0df0\u0d96 <\u0d81\u0b96\u0bd2\u0ba7\u0dbe\u0b86\u200d\u0dd7(\U0001f600"
        "\u0bce\u0bb7\u0dcd\u0de4\u0bf5\u0dd0\u0bbd\u0bd9\u0d89\u0be7\u0d85\u0d85",
    ],
)
def test_unusual_mixed_text_does_not_break_the_claim(text):
    assert _generate(PdfGenerationService(), [], text).startswith(b"%PDF")


def test_long_sinhala_text_wraps():
    pdf = _generate(PdfGenerationService(), [], "ශීතකරණය ක්‍රියා නොකරයි " * 400)

    assert len(re.findall(rb"/Type /Page\b", pdf)) > 1
