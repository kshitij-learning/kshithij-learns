"""B12's page work with poppler: a page range cut into its own PDF, pages rendered to PNG,
and a diagram cropped by a 0..1000 box. The box arithmetic runs everywhere; the poppler
tests run where poppler is installed (CI and the image), on a PDF written by `pdfgen`."""

import shutil

import pytest

from kshitij.papers import pdf
from tests.papers.pdfgen import pdf as make_pdf

needs_poppler = pytest.mark.skipif(
    shutil.which("pdftoppm") is None, reason="poppler is not installed"
)
THREE = make_pdf(["page one", "page two", "page three"])


def test_a_box_becomes_a_pixel_window() -> None:
    assert pdf.window([100, 200, 500, 800], 1000, 2000) == (200, 200, 600, 800)
    assert pdf.window([0, 0, 1000, 1000], 827, 1169) == (0, 0, 827, 1169)
    for bad in ([500, 0, 400, 100], [0, 0, 0, 10], [0, 0, 1001, 10], [-1, 0, 10, 10]):
        with pytest.raises(pdf.PdfError, match="not inside the page"):
            pdf.window(bad, 100, 100)


def test_png_size_reads_the_header() -> None:
    header = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        + (827).to_bytes(4, "big")
        + (1169).to_bytes(4, "big")
    )
    assert pdf.png_size(header) == (827, 1169)
    with pytest.raises(pdf.PdfError):
        pdf.png_size(b"GIF89a")


@needs_poppler
def test_render_cut_and_crop_with_poppler() -> None:
    pages = pdf.render(THREE)
    assert [p.page for p in pages] == [1, 2, 3]
    # A4 at 100 dpi
    assert {(p.width, p.height) for p in pages} == {(827, 1170)}
    assert all(pdf.png_size(p.png) == (p.width, p.height) for p in pages)

    two = pdf.cut(THREE, 2, 3)
    assert [p.page for p in pdf.render(two)] == [1, 2]

    crop = pdf.crop(THREE, 2, [0, 0, 500, 1000], 827, 1170)
    width, height = pdf.png_size(crop)
    assert (abs(width - 1240), abs(height - 877)) <= (2, 2)  # the top half at 150 dpi


@needs_poppler
def test_poppler_failures_are_pdf_errors() -> None:
    with pytest.raises(pdf.PdfError):
        pdf.cut(THREE, 3, 2)
    with pytest.raises(pdf.PdfError, match="pdfseparate failed"):
        pdf.cut(b"%PDF-1.4 not a pdf", 1, 1)
