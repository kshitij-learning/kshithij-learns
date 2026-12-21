"""Reading NTA's published answer key PDF (B13; decision D7, settled 8 Dec 2026 on the real
JEE Main 2026 Session 2 final key).

The key is a table per shift, `QUESTION ID  CORRECT OPTION ID` three subjects wide, with a
page for centres in India and another, with other ids, for centres outside India. Its text
layer is read with poppler's `pdftotext -layout` (as B11 reads papers): no model call.

An answer is one of:
- the correct option's NTA id, or several (`6911214242, 6911214244`) when NTA accepted more
  than one; kept as B13's comma-separated ids;
- a number, or alternatives (`41 or 42`); kept as comma-separated numbers;
- `Drop` / `Dropped`; kept as B13's `DROP`;
- any other words (`Any non -negative Integer`: every answer earned the marks). No single
  answer is right, so it is kept as `DROP` (the question stays `pending`, out of L5) and its
  words are reported, never guessed.
"""

import asyncio
import hashlib
import re
from dataclasses import dataclass

from kshitij.papers.keys import DROP, AnswerKeyError, AnswerKeys, KeyReport, layout_of

QUESTION_ID = r"(?<!\d)(\d{6,12})"
NUMBER = r"-?\d+(?:\.\d+)?"
ANSWER = (
    rf"(?P<answer>{NUMBER}(?:\s*,\s*{NUMBER}|\s+or\s+{NUMBER})*"  # ids or numbers
    r"|[A-Za-z][A-Za-z -]*?)"  # words: Drop, Dropped, Any non -negative Integer
)
PAIR = re.compile(rf"{QUESTION_ID}\s+{ANSWER}(?=\s{{2,}}|\s*$)", re.MULTILINE)
DROPPED = re.compile(r"^drop(ped)?$", re.IGNORECASE)


@dataclass(frozen=True)
class KeyLine:
    nta_question_id: str
    answer: str  # as B13 takes it: ids or numbers comma separated, or DROP
    printed: str  # as the key prints it


def read_key(pages: list[str]) -> list[KeyLine]:
    """Every (question id, answer) pair of the key, in the order printed."""
    return [_line(m.group(1), m.group("answer")) for page in pages for m in PAIR.finditer(page)]


def _line(qid: str, printed: str) -> KeyLine:
    printed = " ".join(printed.split())
    if printed[0].isdigit() or printed[0] == "-":
        values = re.split(r"\s*,\s*|\s+or\s+", printed)
        return KeyLine(qid, ",".join(values), printed)
    return KeyLine(qid, DROP, printed)


def unusual(lines: list[KeyLine]) -> list[KeyLine]:
    """Answers worth a look in the import report: words other than Drop, and anything that
    names more than one answer."""
    return [
        x for x in lines if (x.answer == DROP and not DROPPED.match(x.printed)) or "," in x.answer
    ]


@dataclass
class PaperKey:
    paper_id: str
    status: str  # stored | already_stored (a version with these entries exists)
    report: KeyReport


@dataclass
class KeyImport:
    source: str
    lines: int  # pairs read from the key
    papers: list[PaperKey]
    unmatched: int  # pairs for papers not in the corpus (other shifts, outside India)
    unusual: list[KeyLine]


async def import_key(keys: AnswerKeys, uri: str, by: str) -> KeyImport:
    """Read the key PDF in the papers bucket and store each valid paper's part of it as that
    paper's next key version (B13's upload: joined, reported). A paper that already has a
    version with these entries is reported `already_stored`, so the import can run again."""
    if not uri.lower().endswith(".pdf"):
        raise AnswerKeyError(422, "not_pdf", "only a .pdf object is imported")
    try:
        data = await keys.intake.store.get(uri)
    except ValueError as exc:
        raise AnswerKeyError(422, "not_in_store", str(exc)) from exc
    except FileNotFoundError as exc:
        raise AnswerKeyError(404, "not_found", f"no object {uri!r} in the papers bucket") from exc
    return await _import(keys, await _read(keys, data), f"NTA key {uri.rsplit('/', 1)[-1]}", by)


async def store_and_import_key(keys: AnswerKeys, data: bytes, filename: str, by: str) -> KeyImport:
    """The key PDF sent from the Studio (B46): read first, so only a real key is kept; then
    stored in the papers bucket under its hash (written once) and imported as `import_key`
    does. The same file sent again stores nothing new and reports `already_stored`."""
    if not data.startswith(b"%PDF-"):
        raise AnswerKeyError(415, "not_pdf", "the file is not a PDF")
    lines = await _read(keys, data)
    await keys.intake.store.put(f"keys/{hashlib.sha256(data).hexdigest()}.pdf", data)
    return await _import(keys, lines, f"NTA key {filename}", by)


async def _read(keys: AnswerKeys, data: bytes) -> list[KeyLine]:
    lines = read_key(await asyncio.to_thread(keys.intake.extract, data))
    if not lines:
        raise AnswerKeyError(422, "not_a_key", "no (question id, answer) pairs were found")
    return lines


async def _import(keys: AnswerKeys, lines: list[KeyLine], source: str, by: str) -> KeyImport:
    async with keys.pool.connection() as conn:
        rows = await (
            await conn.execute("SELECT paper_id FROM papers WHERE state = 'valid' ORDER BY 1")
        ).fetchall()
        layouts = {str(r[0]): await layout_of(conn, str(r[0])) for r in rows}
    out, used = [], set()
    for paper_id, layout in layouts.items():
        ids = {q.source_question_id for q in layout}
        mine = [x for x in lines if x.nta_question_id in ids]
        if not mine:
            continue
        used |= {x.nta_question_id for x in mine}
        entries = [{"nta_question_id": x.nta_question_id, "answer": x.answer} for x in mine]
        out.append(await _store(keys, paper_id, source, entries, by))
    unmatched = sum(1 for x in lines if x.nta_question_id not in used)
    return KeyImport(source, len(lines), out, unmatched, unusual(lines))


async def _store(
    keys: AnswerKeys, paper_id: str, source: str, entries: list[dict[str, str]], by: str
) -> PaperKey:
    try:
        return PaperKey(paper_id, "stored", await keys.upload(paper_id, source, entries, by))
    except AnswerKeyError as exc:
        if exc.code != "same_key":
            raise
    current = await keys.current(paper_id)
    assert current is not None  # noqa: S101 - same_key means a version exists
    return PaperKey(paper_id, "already_stored", current)
