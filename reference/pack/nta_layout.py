"""Deterministic parser for NTA JEE Main question-paper PDFs (hybrid format: metadata text layer + question images).
Reads ONLY the text layer: no model call. Gemini is needed only for the images (question text, option text, diagrams)."""
import re, subprocess, hashlib
Q_RE   = re.compile(r"Question Number\s*:\s*(\d+)\s+Question Id\s*:\s*(\d+)\s+Question Type\s*:\s*(MCQ|SA)")
SEC_RE = re.compile(r"^\s*(Mathematics|Physics|Chemistry)\s+Section\s+([AB])\s*$", re.M)
OPT_RE = re.compile(r"^\s*(\d{6,})\.\s*$")
MARKS_RE = re.compile(r"Section Marks\s*:\s*(\d+)")
def file_hash(path): return hashlib.sha256(open(path, "rb").read()).hexdigest()
def page_count(path):
    return int(re.search(r"Pages:\s+(\d+)", subprocess.run(["pdfinfo", path], capture_output=True, text=True).stdout).group(1))
def page_text(path, p):
    return subprocess.run(["pdftotext", "-f", str(p), "-l", str(p), "-layout", path, "-"], capture_output=True, text=True).stdout

def parse(path):
    n = page_count(path); subject = section = None; marks = None
    qs = []; cur = None
    for p in range(1, n + 1):
        lines = page_text(path, p).splitlines()
        for i, ln in enumerate(lines):
            m = SEC_RE.match(ln)
            if m: subject, section = m.group(1), "Section " + m.group(2); cur = None; continue
            mm = Q_RE.search(ln)
            if mm:
                cur = dict(number=int(mm.group(1)), nta_question_id=mm.group(2), qtype=mm.group(3),
                           subject=subject, section=section, page=p, option_ids=[])
                qs.append(cur); continue
            if cur is not None and cur["qtype"] == "MCQ":
                o = OPT_RE.match(ln)
                if o and len(cur["option_ids"]) < 6: cur["option_ids"].append(o.group(1))
    return dict(pages=n, questions=qs)

def validate(parsed):
    qs = parsed["questions"]; issues = []
    nums = [q["number"] for q in qs]
    if nums != list(range(1, len(nums) + 1)): issues.append(f"question numbers not 1..N contiguous: {nums[:5]}...")
    if len(set(q["nta_question_id"] for q in qs)) != len(qs): issues.append("duplicate NTA question ids")
    for q in qs:
        if q["qtype"] == "MCQ" and len(q["option_ids"]) != 4: issues.append(f"Q{q['number']}: {len(q['option_ids'])} option ids")
        if q["subject"] is None: issues.append(f"Q{q['number']}: no subject/section")
    return issues
