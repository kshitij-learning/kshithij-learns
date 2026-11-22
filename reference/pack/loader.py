import re, subprocess, os, tempfile, glob, psycopg2
from dataclasses import dataclass
import nta_layout as L

@dataclass
class Transcribed:
    question_text: str
    options: list            # 4 strings for MCQ, [] for SA
    flags: list              # e.g. ['has_diagram','low_confidence']

class Transcriber:
    """Contract for the ONLY model-dependent step. Implementations must return one Transcribed per expected question, in order."""
    def transcribe(self, pdf_path, expected): raise NotImplementedError

class OcrDryRunTranscriber(Transcriber):
    """Tesseract stand-in used ONLY to prove DB mechanics offline. Not a quality baseline for Gemini."""
    def transcribe(self, pdf_path, expected):
        tmp = tempfile.mkdtemp(); text = ""
        n = L.page_count(pdf_path); first = min(q["page"] for q in expected)
        subprocess.run(["pdftoppm", "-f", str(first), "-l", str(n), "-r", "110", "-png", pdf_path, f"{tmp}/p"], check=True)
        for img in sorted(glob.glob(f"{tmp}/p-*.png")):
            text += subprocess.run(["tesseract", img, "-"], capture_output=True, text=True).stdout + "\n"
        marks = [(m.start(), int(m.group(1))) for m in re.finditer(r"Question Number\s*:\s*(\d+)", text)]
        chunks = {}
        for i, (pos, num) in enumerate(marks):
            end = marks[i + 1][0] if i + 1 < len(marks) else len(text)
            chunks.setdefault(num, text[pos:end])
        out = []
        for q in expected:
            body = re.sub(r"Question Number.*?(?=\n\n|\Z)", "", chunks.get(q["number"], ""), count=1, flags=re.S).strip()
            opts = []
            if q["qtype"] == "MCQ":
                parts = re.split(r"(?m)^\s*\(?([1-4])[\.\)]\s+", body)
                if len(parts) >= 9: opts = [parts[i + 1].strip() for i in range(0, 8, 2)]; body = parts[0].strip()
                else: opts = ["[unsplit]"] * 4
            out.append(Transcribed(body[:2000] or "[empty]", opts, ["dry_run_ocr"]))
        return out

PAPER_RE = re.compile(r"(\d+)(?:st|nd|rd|th)_april(\d\d)_shift(\d)")
def paper_identity(path):
    m = PAPER_RE.search(os.path.basename(path)); d, yy, s = m.groups()
    return dict(paper_id=f"JEE_APR{yy}_{d}S{s}", year=2000 + int(yy), session=f"{d} Apr Shift {s}")

def load_paper(conn, pdf_path, transcriber):
    ident = paper_identity(pdf_path); parsed = L.parse(pdf_path); issues = L.validate(parsed)
    if issues: raise RuntimeError(f"structure validation failed: {issues[:3]}")
    h = L.file_hash(pdf_path); cur = conn.cursor()
    cur.execute("SELECT paper_id FROM papers WHERE source_file_hash=%s", (h,))
    if cur.fetchone(): return ident["paper_id"], "duplicate_file_skipped"
    cur.execute("INSERT INTO papers(paper_id,exam_type,year,session,source_format,source_file_hash) VALUES (%s,'jee_mains',%s,%s,'nta_pdf',%s)",
                (ident["paper_id"], ident["year"], ident["session"], h))
    tr = transcriber.transcribe(pdf_path, parsed["questions"])
    for q, t in zip(parsed["questions"], tr):
        qid = f"{ident['paper_id']}_Q{q['number']:03d}"
        qtype = "MCQ" if q["qtype"] == "MCQ" else "numeric"
        cur.execute("""INSERT INTO questions(question_id,paper_id,exam_type,subject,question_text,question_type,order_in_paper,section,
                       source_question_id,needs_review) VALUES (%s,%s,'jee_mains',%s,%s,%s,%s,%s,%s,%s)""",
                    (qid, ident["paper_id"], q["subject"], t.question_text, qtype, q["number"], q["section"], q["nta_question_id"], bool(t.flags)))
        for k, (oid, otext) in enumerate(zip(q["option_ids"], t.options)):
            cur.execute("INSERT INTO question_options(question_id,option_label,option_text,source_option_id) VALUES (%s,%s,%s,%s)", (qid, "ABCD"[k], otext, oid))
    conn.commit(); return ident["paper_id"], f"loaded {len(parsed['questions'])} questions"

def apply_answer_key(conn, paper_id, key):
    """key: {nta_question_id: correct_option_id (MCQ) or numeric string (SA)}. Deterministic join on NTA ids; unknown ids reported."""
    cur = conn.cursor(); matched = unmatched = 0
    cur.execute("SELECT question_id, source_question_id, question_type FROM questions WHERE paper_id=%s", (paper_id,))
    for qid, sid, qtype in cur.fetchall():
        if sid not in key: unmatched += 1; continue
        ans = key[sid]
        if qtype == "MCQ":
            cur.execute("UPDATE question_options SET is_correct=(source_option_id=%s) WHERE question_id=%s", (ans, qid))
            cur.execute("SELECT option_label FROM question_options WHERE question_id=%s AND source_option_id=%s", (qid, ans))
            r = cur.fetchone()
            if not r: unmatched += 1; continue
            ans = r[0]
        cur.execute("UPDATE questions SET correct_answer=%s, answer_status='nta_key' WHERE question_id=%s", (ans, qid)); matched += 1
    conn.commit(); return matched, unmatched
