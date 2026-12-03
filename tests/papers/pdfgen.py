"""A minimal PDF writer for tests: each page is a list of text lines in Courier.

It lets the real `pdftotext` run in CI without committing an NTA PDF (B11 decision 2): the
committed text layer of a real paper is written back into a PDF, and the parser must read the
same layout from it.
"""

from pathlib import Path

FIXTURES = Path(__file__).with_name("fixtures")
SOURCES = Path(__file__).parents[2] / "sources" / "nta"


def fixture_pages(name: str) -> list[str]:
    pages = (FIXTURES / f"{name}.txt").read_text().split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    return pages


def _escape(line: str) -> str:
    return line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def pdf(pages: list[str]) -> bytes:
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>")
    page_ids: list[int] = []
    pages_id = 1 + 2 * len(pages) + 1  # after the font and each page's two objects
    for page in pages:
        lines = [ln.rstrip() for ln in page.splitlines()] or [""]
        size = 5.0
        stream_lines = [b"BT", f"/F1 {size} Tf {size + 1:.1f} TL 20 830 Td".encode()]
        for line in lines:
            text = _escape(line.encode("latin-1", "replace").decode("latin-1"))
            stream_lines.append(f"({text}) Tj T*".encode("latin-1"))
        stream_lines.append(b"ET")
        stream = b"\n".join(stream_lines)
        content = add(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
        page_ids.append(
            add(
                b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 595 842] "
                b"/Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>"
                % (pages_id, font, content)
            )
        )
    kids = b" ".join(b"%d 0 R" % i for i in page_ids)
    assert add(b"<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, len(page_ids))) == pages_id
    catalog = add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id)

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        catalog,
        xref,
    )
    return bytes(out)
