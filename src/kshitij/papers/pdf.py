"""Page work on a paper's PDF with poppler (B12 decision 2), which the image already carries
for B11's `pdftotext`: cut a page range into its own PDF for the model, render pages to PNG
for the Studio, and crop a diagram from a page by the model's box.

No new dependency: `pdfseparate`/`pdfunite` keep the original page objects, and `pdftoppm`
renders and crops (its -x/-y/-W/-H window) in one step.
"""

import struct
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

TIMEOUT_S = 120
PAGE_DPI = 100  # the Studio's page view: about 230 KB a page
CROP_DPI = 150  # diagrams are cropped sharper than the page view
SCALE = 1000  # the model's boxes are [ymin, xmin, ymax, xmax] on 0..1000


class PdfError(Exception):
    pass


@dataclass(frozen=True)
class Page:
    page: int
    png: bytes
    width: int
    height: int


def _run(argv: list[str]) -> None:
    try:
        done = subprocess.run(argv, capture_output=True, timeout=TIMEOUT_S, check=False)  # noqa: S603 - fixed argv; the files are ours
    except subprocess.TimeoutExpired as exc:
        raise PdfError(f"{argv[0]} took longer than {TIMEOUT_S}s") from exc
    if done.returncode != 0:
        detail = done.stderr.decode(errors="replace").strip().splitlines()[-1:] or ["no detail"]
        raise PdfError(f"{argv[0]} failed: {detail[0]}")


def png_size(png: bytes) -> tuple[int, int]:
    """(width, height) from the PNG header."""
    if png[:8] != b"\x89PNG\r\n\x1a\n" or png[12:16] != b"IHDR":
        raise PdfError("not a PNG")
    width, height = struct.unpack(">II", png[16:24])
    return width, height


def cut(pdf: bytes, first: int, last: int) -> bytes:
    """Pages first..last (from 1, inclusive) as a PDF of their own."""
    if not 1 <= first <= last:
        raise PdfError(f"bad page range {first}-{last}")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "in.pdf").write_bytes(pdf)
        source, pattern = str(root / "in.pdf"), str(root / "p-%d.pdf")
        _run(["pdfseparate", "-f", str(first), "-l", str(last), source, pattern])
        parts = [str(root / f"p-{n}.pdf") for n in range(first, last + 1)]
        _run(["pdfunite", *parts, str(root / "out.pdf")])
        return (root / "out.pdf").read_bytes()


def render(pdf: bytes, dpi: int = PAGE_DPI) -> list[Page]:
    """Every page as a PNG, in order."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "in.pdf").write_bytes(pdf)
        _run(["pdftoppm", "-r", str(dpi), "-png", str(root / "in.pdf"), str(root / "p")])
        pages = []
        for path in root.glob("p-*.png"):
            png = path.read_bytes()
            width, height = png_size(png)
            pages.append(Page(int(path.stem.rsplit("-", 1)[1]), png, width, height))
    return sorted(pages, key=lambda p: p.page)


def window(box: list[int], width: int, height: int) -> tuple[int, int, int, int]:
    """(x, y, w, h) in pixels of a page `width` x `height` for a [ymin, xmin, ymax, xmax] box
    on 0..1000; refuses a box that is empty or leaves the page."""
    ymin, xmin, ymax, xmax = box
    if not (0 <= ymin < ymax <= SCALE and 0 <= xmin < xmax <= SCALE):
        raise PdfError(f"box {box} is not inside the page")
    x, y = xmin * width // SCALE, ymin * height // SCALE
    return x, y, max(1, xmax * width // SCALE - x), max(1, ymax * height // SCALE - y)


def crop(pdf: bytes, page: int, box: list[int], width: int, height: int) -> bytes:
    """The box on `page` as a PNG at CROP_DPI; `width` and `height` are the page's size at
    PAGE_DPI, as rendered."""
    scale = CROP_DPI / PAGE_DPI
    x, y, w, h = window(box, round(width * scale), round(height * scale))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "in.pdf").write_bytes(pdf)
        argv = ["pdftoppm", "-r", str(CROP_DPI), "-f", str(page), "-l", str(page)]
        argv += ["-x", str(x), "-y", str(y), "-W", str(w), "-H", str(h), "-png", "-singlefile"]
        _run([*argv, str(root / "in.pdf"), str(root / "crop")])
        return (root / "crop.png").read_bytes()
