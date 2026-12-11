"""A provider that never leaves the process: scripted for tests, canned for local dev
(baseline §14: docker compose runs without a cloud account).

It also plays the Batch API and explicit context caches: a job reports `running` for
`batch_polls` polls and then `batch_final_state`; a request that names a live cache is
billed as if the cached tokens were part of its input, as Vertex reports them.
"""

import datetime
import hashlib
import itertools
import json
import random
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from kshitij.llm.types import (
    BatchResults,
    BatchState,
    CacheHandle,
    ConverseRequest,
    ConverseResponse,
    EmbedRequest,
    EmbedResponse,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    ToolCall,
)

Script = Callable[[ProviderRequest], ProviderResponse]
Dialogue = Callable[[ConverseRequest], ConverseResponse]


def plain_reply(request: ConverseRequest) -> ConverseResponse:
    """A canned tutor turn for local dev without a cloud account (B43): look at the student's
    recent answers, then answer citing the first id they returned (or [[none]])."""
    last = request.turns[-1] if request.turns else None
    if request.tools and (last is None or last.role == "user"):
        call = ToolCall("get_my_recent_reports", {"limit": 5}, "fake-1")
        return ConverseResponse("", "STOP", 100, 0, 10, 0, calls=(call,))
    ids = [i for t in request.turns if t.role == "tool" for i in (t.result or {}).get("ids", [])]
    text = (
        f"This is the fake tutor. I looked at your recent answers. [[{ids[0]}]]"
        if ids
        else "[[none]]"
    )
    return ConverseResponse(text, "STOP", 100, 0, len(text) // 4, 0)


AUTHOR_MODEL = "gemini-4-argon"


def build_dummy(request: ProviderRequest) -> str:
    """B18's dummy contract, played so its exit runs locally: the first answer breaks both
    rules, the repair fixes one, the escalation passes; a "stubborn" entity never passes."""
    if "stubborn" in request.prompt:
        return json.dumps({"title": "", "summary": "no"})
    if request.model == AUTHOR_MODEL:
        return json.dumps(
            {"title": "Domain of a function", "summary": "Every condition on x must hold."}
        )
    if "[[build_repair]]" in request.prompt:
        return json.dumps({"title": "Domain of a function", "summary": "Too short"})
    return json.dumps({"title": "", "summary": "Too short"})


def _section(prompt: str, start: str, end: str) -> list[str]:
    body = prompt.split(start, 1)[1] if start in prompt else ""
    return (body.split(end, 1)[0] if end in body else body).splitlines()


def graph(request: ProviderRequest) -> str:
    """B10's passes, played from the prompt so the graph builds locally: one topic group
    and subtopic per chapter, a concept per CBSE line (up to three), each citing that line
    and the first JEE line that names the chapter; phrasings from the concept's name; and
    each chapter's concepts chained in order."""
    prompt = request.prompt
    if "[[graph_hierarchy]]" in prompt:
        chapter = re.search(r"2 Chapter \(given: ([A-Z0-9_.]+), \"([^\"]*)\"", prompt)
        assert chapter is not None  # noqa: S101 - the prompt always names it
        cid, name = chapter.group(1), chapter.group(2)
        lines = re.findall(r"^\[((?:CBSE|JEE)\.\d+)\] (.*)$", prompt, re.MULTILINE)
        focus = re.search(r"(JEE\.\d+)-JEE\.\d+", prompt)
        word = next((w for w in re.findall(r"[A-Za-z]{4,}", name)), name).lower()
        jee = next((c for c, t in lines if c.startswith("JEE.") and word in t.lower()), None)
        own = [(c, t) for c, t in lines if c.startswith("CBSE.")][:3]
        if not own and focus:
            own = [(c, t) for c, t in lines if c == focus.group(1)]
            jee = focus.group(1)
        topic, sub = f"{cid}.CORE", f"{cid}.CORE.MAIN"
        nodes = [
            {
                "concept_id": topic,
                "level": 3,
                "parent_id": cid,
                "name": name,
                "sources": [own[0][0]] if own else [jee],
            },
            {
                "concept_id": sub,
                "level": 4,
                "parent_id": topic,
                "name": f"{name}: essentials",
                "sources": [own[0][0]] if own else [jee],
            },
        ]
        for k, (cite, text) in enumerate(own, 1):
            label = " ".join(re.findall(r"[A-Za-z][A-Za-z'-]*", text)[:6]) or f"Idea {k}"
            nodes.append(
                {
                    "concept_id": f"{sub}.C{k}",
                    "level": 5,
                    "parent_id": sub,
                    "name": f"{label} ({k})",
                    "sources": [cite] + ([jee] if jee and jee != cite else []),
                }
            )
        return json.dumps({"chapter_id": cid, "nodes": nodes})
    if "[[graph_properties]]" in prompt:
        found = re.findall(r"^- ([A-Z0-9_.]+) \| (.*?) \|", prompt, re.MULTILINE)
        return json.dumps(
            {
                "nodes": [
                    {
                        "concept_id": c,
                        "typical_phrasing": [
                            f"Which statement about {n} is correct?",
                            f"Solve a short problem on {n}.",
                        ],
                    }
                    for c, n in found
                ]
            }
        )
    chapter = re.search(r"concepts of the chapter ([A-Z0-9_.]+) ", prompt)
    cid = chapter.group(1) if chapter else ""
    targets = [
        m.group(1)
        for line in _section(prompt, "Target concepts", "All concepts")
        if (m := re.match(r"^- ([A-Z0-9_.]+) \|", line))
    ]
    edges = [
        {
            "from_concept_id": a,
            "to_concept_id": b,
            "prior_tier": "sometimes",
            "category": "topical",
            "reason": "It builds directly on the previous concept.",
        }
        for a, b in itertools.pairwise(targets)
    ]
    return json.dumps({"chapter_id": cid, "edges": edges, "new_nodes": []})


EXPECTED = re.compile(r"(\d+) (MCQ (\d+) options|numeric)")


def transcribe(request: ProviderRequest) -> str:
    """B12's transcription, played from the prompt so a paper transcribes locally: every
    expected question, as fake text with balanced LaTeX; question 7 is marked uncertain and
    every tenth has a diagram boxed on the chunk's first page."""
    expected = _section(request.prompt, "in this order:\n", "\n\n")
    first = re.search(r"pages (\d+) to", request.prompt)
    page = int(first.group(1)) if first else 1
    out = []
    for number, _, count in EXPECTED.findall(expected[0] if expected else ""):
        n = int(number)
        options = [f"Option {i} of question {n}: $x = {i}$" for i in range(1, int(count or 0) + 1)]
        out.append(
            {
                "question_number": n,
                "question_text": f"Fake transcription of question {n}: if $x^2 = {n}$, find $x$."
                + (" The last word is [illegible]." if n == 7 else ""),
                "options": options,
                "has_diagram": n % 10 == 0,
                "diagram_note": "A labelled figure." if n % 10 == 0 else "",
                "diagrams": [{"page": page, "box": [100, 100, 400, 600]}] if n % 10 == 0 else [],
                "uncertain": n == 7,
            }
        )
    return json.dumps({"questions": out})


CANDIDATE = re.compile(r"^\d+\. (\S+) -- ", re.MULTILINE)


def concept(request: ProviderRequest) -> str:
    """B15's mapping calls, played from the prompt: the pick is the first candidate at 0.9;
    no supporting concept."""
    if "[[concept_support]]" in request.prompt:
        return json.dumps({"supporting": []})
    first = CANDIDATE.search(request.prompt)
    concept_id = first.group(1) if first else "none"
    return json.dumps({"concept_id": concept_id, "confidence": 0.9, "reason": "Fake pick."})


LAYER_CONCEPT = re.compile(r"^Concept: (\S+)$", re.MULTILINE)


def layer_l1(request: ProviderRequest) -> str:
    """B20: a factsheet that passes every L1 rule, for the concept the prompt names."""
    found = LAYER_CONCEPT.search(request.prompt)
    return json.dumps(
        {
            "concept_id": found.group(1) if found else "none",
            "definitions": [{"term": "Fake term", "text": "A fake definition of the concept."}],
            "formulae": [
                {"id": "F1", "name": "Fake rule", "latex": "$a + b = c$", "conditions": ""}
            ],
            "no_formulae_reason": "",
            "solution_path": [
                {
                    "id": "S1",
                    "parent": "",
                    "action": "Read what is given.",
                    "uses": [],
                    "wrong_branches": [],
                },
                {
                    "id": "S2",
                    "parent": "S1",
                    "action": "Apply $a + b = c$.",
                    "uses": ["F1"],
                    "wrong_branches": [],
                },
            ],
            "traps": ["Dropping a sign.", "Forgetting the condition."],
        }
    )


def canned(request: ProviderRequest) -> ProviderResponse:
    """Valid-looking output of a plausible size: '{}' for schema calls, a sentence otherwise."""
    if "[[build_dummy]]" in request.prompt:
        text = build_dummy(request)
    elif "[[graph_" in request.prompt and "[[build_repair]]" not in request.prompt:
        text = graph(request)
    elif "[[paper_transcribe]]" in request.prompt:
        text = transcribe(request)
    elif "[[concept_pick]]" in request.prompt or "[[concept_support]]" in request.prompt:
        text = concept(request)
    elif "[[layer_l" in request.prompt and "[[build_repair]]" not in request.prompt:
        task = LAYER_TASK.search(request.prompt)
        text = {
            "layer_l1": layer_l1,
            "layer_l2": layer_l2,
            "layer_l3": layer_l3,
            "layer_l4": layer_l4,
            "layer_l5": layer_l5,
            "layer_l9": layer_l9,
            "layer_l6": layer_l6,
            "layer_l8": layer_l8,
            "layer_l8_verify": layer_l8_verify,
            "layer_l1b": layer_l1b,
        }[task.group(1) if task else ""](request)
    elif "[[option_match]]" in request.prompt and "[[build_repair]]" not in request.prompt:
        text = option_match(request)
    elif "[[vocabulary]]" in request.prompt and "[[build_repair]]" not in request.prompt:
        text = vocabulary(request)
    else:
        text = "{}" if request.response_schema else "This is a fake model response."
    return ProviderResponse(text, "STOP", len(request.prompt) // 4, 0, len(text) // 4, 0)


LAYER_EDGE = re.compile(r"^EDGE: (\S+) -> ", re.MULTILINE)


def layer_l2(request: ProviderRequest) -> str:
    """B21: an exam overlay that passes every L2 rule, and states no count."""
    found = LAYER_CONCEPT.search(request.prompt)
    return json.dumps(
        {
            "concept_id": found.group(1) if found else "none",
            "templates": [
                {
                    "name": "Find the domain",
                    "shape": "An expression with a restricted argument; find the set where it "
                    "is defined.",
                    "param_slots": ["ARGUMENT", "BASE"],
                }
            ],
            "difficulty": "Easy-Medium",
            "difficulty_reason": "One condition to apply, with a sign to track.",
        }
    )


def layer_l3(request: ProviderRequest) -> str:
    """B21: learning objectives that pass every L3 rule."""
    found = LAYER_CONCEPT.search(request.prompt)
    return json.dumps(
        {
            "concept_id": found.group(1) if found else "none",
            "objectives": [
                {
                    "technical": "Determine the domain from the argument's condition.",
                    "student_facing": "You can tell where an expression makes sense.",
                    "bloom": "apply",
                    "mastery": "80% correct over the last 5 attempts",
                    "weekly_volume": 3,
                }
            ],
        }
    )


def layer_l4(request: ProviderRequest) -> str:
    """B21: every locked edge the prompt lists, annotated as hard; nothing missing."""
    found = LAYER_CONCEPT.search(request.prompt)
    return json.dumps(
        {
            "concept_id": found.group(1) if found else "none",
            "edges": [
                {
                    "from_concept_id": a,
                    "strength": "hard",
                    "blocking_weight": 0.8,
                    "rationale": "The concept is applied directly in every step.",
                }
                for a in LAYER_EDGE.findall(request.prompt)
            ],
            "missing": [],
        }
    )


def layer_l9(request: ProviderRequest) -> str:
    """B22: three templates that pass every L9 rule, one numeric, with two trigger tokens."""
    found = LAYER_CONCEPT.search(request.prompt)
    calibration = {
        "easier": "A linear argument with a positive coefficient.",
        "harder": "A quadratic argument whose sign changes twice.",
    }
    shapes = (
        ("Domain of a log", "MCQ", "Generate a JEE MCQ: find the domain of log base [PARAM_BASE] "
         "of ([PARAM_ARGUMENT]).", ["BASE", "ARGUMENT"], ["domain_condition", "log_argument"]),
        ("Domain of a sum", "MCQ", "Generate a JEE MCQ: find the domain of the sum of "
         "[PARAM_FIRST] and [PARAM_SECOND].", ["FIRST", "SECOND"], ["domain_condition"]),
        ("Count integers in the domain", "numeric", "Generate a JEE numeric question: count the "
         "integers in the domain of [PARAM_EXPRESSION] within [PARAM_LIMIT].",
         ["EXPRESSION", "LIMIT"], ["domain_condition", "interval_answer"]),
    )  # fmt: skip
    return json.dumps(
        {
            "concept_id": found.group(1) if found else "none",
            "templates": [
                {
                    "name": name,
                    "question_type": kind,
                    "difficulty": "Medium",
                    "prompt_structure": structure,
                    "parameter_slots": slots,
                    "difficulty_calibration": calibration,
                    "required_components": components,
                    "bloom": "apply",
                }
                for name, kind, structure, slots, components in shapes
            ],
        }
    )


L5_QUESTION = re.compile(r"^QUESTION (\S+) \(", re.MULTILINE)
L5_TOKEN = re.compile(r"^- ([a-z][a-z0-9_]+): ", re.MULTILINE)


def layer_l5(request: ProviderRequest) -> str:
    """B23: three misconceptions that pass every L5 rule, keyed to the first locked token and
    citing the first keyed question shown, if any."""
    found = LAYER_CONCEPT.search(request.prompt)
    locked = request.prompt.split("Locked trigger vocabulary", 1)[-1]
    tokens = L5_TOKEN.findall(locked) or ["domain_condition"]
    cited = L5_QUESTION.findall(request.prompt)[:1]
    beliefs = (
        ("The student takes the argument of a logarithm to be non-negative instead of "
         "strictly positive.", "The argument of a logarithm must be strictly positive; zero "
         "is excluded from every domain.", "Critical"),
        ("The student multiplies an inequality by a negative quantity and keeps its "
         "direction.", "Multiplying both sides by a negative number reverses the inequality "
         "sign every time.", "High"),
        ("The student drops the base condition and accepts a base equal to one.",
         "A logarithm's base must be positive and different from one; base one is "
         "undefined.", "Medium"),
    )  # fmt: skip
    return json.dumps(
        {
            "concept_id": found.group(1) if found else "none",
            "misconceptions": [
                {
                    "statement": statement,
                    "correct_conception": correct,
                    "why_held": "Earlier work only ever used positive values, so the edge "
                    "case was never met.",
                    "symptom": "Includes an endpoint the correct answer excludes.",
                    "paper_evidence": cited if i == 0 else [],
                    "remediation": "Test the endpoint in the original expression before "
                    "writing the answer.",
                    "student_friendly_explanation": "Check the edge values: plug them in and "
                    "see whether the expression still makes sense.",
                    "trigger_features": tokens[:1],
                    "severity": severity,
                }
                for i, (statement, correct, severity) in enumerate(beliefs)
            ],
            "vocabulary_gaps": [],
        }
    )


LAYER_TASK = re.compile(r"\[\[(layer_l[0-9a-z_]+)\]\]")
L6_PAIR = re.compile(r"^PAIR: (\S+) x (\S+) \| shared tokens: ([a-z0-9_, ]+) \| suggested "
                     r"priority: (HIGH|LOW)$", re.MULTILINE)  # fmt: skip
L6_TEMPLATE = re.compile(r"^TEMPLATE (\S+): .*\n.*\n  slots: \[PARAM_([A-Z0-9_]+)\]", re.MULTILINE)
L8_ORDER = re.compile(r"in this order: (.+)$", re.MULTILINE)
L1B_STEP = re.compile(r"^STEP (\S+) \(", re.MULTILINE)
L1B_MIS = re.compile(r"^MISCONCEPTION (\S+) \(", re.MULTILINE)


def layer_l6(request: ProviderRequest) -> str:
    """B24: one distractor template per eligible pair, using the template's first slot."""
    found = LAYER_CONCEPT.search(request.prompt)
    first = dict(L6_TEMPLATE.findall(request.prompt))
    out = []
    for mid, tid, shared, priority in L6_PAIR.findall(request.prompt):
        slot = first.get(tid, "X")
        out.append(
            {
                "misconception_id": mid,
                "question_type_id": tid,
                "trigger_condition": [shared.split(", ")[0]],
                "wrong_reasoning_chain": f"Takes [PARAM_{slot}] = 4 as allowed and writes "
                "$4 - 4 = 0 \\geq 0$, so keeps the endpoint the answer excludes.",
                "how_it_catches": "Zero looks like a harmless boundary value.",
                "fix_cue": "Is the expression still defined at this endpoint?",
                "param_defaults": [{"slot": slot, "value": "4"}],
                "report_display_priority": priority,
            }
        )
    return json.dumps({"concept_id": found.group(1) if found else "none", "distractors": out})


def layer_l8(request: ProviderRequest) -> str:
    """B24: one probe pair per misconception; the key is A, the wrong belief gives B."""
    found = LAYER_CONCEPT.search(request.prompt)
    order = L8_ORDER.search(request.prompt)
    ids = [i.strip() for i in order.group(1).split(",")] if order else []
    probes = [
        {
            "misconception_id": mid,
            "stem": "For which value of $x$ is $\\log_2(x - 3)$ defined: $x = 4$, $x = 3$, "
            "$x = 2$ or $x = 1$?",
            "options": [{"label": label, "text": f"${value}$"}
                        for label, value in zip("ABCD", (4, 3, 2, 1), strict=True)],
            "correct_label": "A",
            "misconception_label": "B",
            "practice_problem": "Find the number of integers $x$ with $0 < x < 10$ for which "
            "$\\log_2(x - 3)$ is defined and $\\log_2(x - 3) < 2$.",
            "practice_answer": "3",
        }
        for mid in ids
    ]  # fmt: skip
    return json.dumps({"concept_id": found.group(1) if found else "none", "probes": probes})


def layer_l8_verify(request: ProviderRequest) -> str:
    """B24: the independent solver agrees with the fake L8 keys (A, and 3)."""
    return json.dumps({"diagnostic_label": "A", "practice_result": "3",
                       "practice_verdict": "agrees", "work": "x - 3 > 0 gives x = 4."})  # fmt: skip


def layer_l1b(request: ProviderRequest) -> str:
    """B25: every misconception branches off the first step."""
    found = LAYER_CONCEPT.search(request.prompt)
    steps = L1B_STEP.findall(request.prompt)
    ids = L1B_MIS.findall(request.prompt)
    branches = [{"step_id": steps[0], "misconception_ids": ids}] if steps and ids else []
    return json.dumps({"concept_id": found.group(1) if found else "none", "branches": branches})


MATCH_QUESTION = re.compile(r"^Question (\S+), on ", re.MULTILINE)
MATCH_WRONG = re.compile(r"^  ([A-D])\) .*\[wrong\]$", re.MULTILINE)
MATCH_MIS = re.compile(r"^MISCONCEPTION (\S+): ", re.MULTILINE)
MATCH_TEMPLATE = re.compile(r"^  TEMPLATE (\S+): ", re.MULTILINE)


def option_match(request: ProviderRequest) -> str:
    """B25: the first wrong option is the first misconception (via its first template), the
    second a sign slip, any other unmapped."""
    found = MATCH_QUESTION.search(request.prompt)
    wrong = MATCH_WRONG.findall(request.prompt)
    mis = MATCH_MIS.findall(request.prompt)
    templates = MATCH_TEMPLATE.findall(request.prompt.split("MISCONCEPTION", 2)[1]) if mis else []
    out: list[dict[str, object]] = []
    for i, label in enumerate(wrong):
        if i == 0 and mis:
            out.append({"label": label, "kind": "misconception", "misconception_id": mis[0],
                        "distractor_template_id": templates[0] if templates else "",
                        "confidence": 0.9, "reasoning": "The wrong belief gives this value.",
                        "what_you_calculated": "You kept the endpoint: $4 - 4 = 0$.",
                        "params": []})  # fmt: skip
        elif i == 1:
            out.append({"label": label, "kind": "execution_slip", "slip_pattern": "sign_error",
                        "confidence": 0.8, "reasoning": "A sign flip gives this value.",
                        "what_happened": "A minus became a plus: $-3$ was read as $3$.",
                        "correct_step": "Keep the sign: $x - 3 > 0$."})  # fmt: skip
        else:
            out.append({"label": label, "kind": "unmapped", "confidence": 0.2,
                        "reasoning": "No listed belief or slip gives this value."})  # fmt: skip
    return json.dumps({"question_id": found.group(1) if found else "none", "options": out})


VOCAB_SUBJECT = re.compile(r"^Subject: (.+)$", re.MULTILINE)
VOCAB_SCOPE = re.compile(r"^Built from: (\S+)$", re.MULTILINE)
VOCAB_TOKEN = re.compile(r"^TOKEN: ([a-z][a-z0-9_]+) \|", re.MULTILINE)


def vocabulary(request: ProviderRequest) -> str:
    """B22: every listed template token added as it is, with a definition."""
    subject = VOCAB_SUBJECT.search(request.prompt)
    scope = VOCAB_SCOPE.search(request.prompt)
    return json.dumps(
        {
            "subject": subject.group(1) if subject else "none",
            "scope_id": scope.group(1) if scope else "none",
            "additions": [
                {"token": t, "definition": f"The question contains a {t.replace('_', ' ')}."}
                for t in VOCAB_TOKEN.findall(request.prompt)
            ],
            "aliases": [],
        }
    )


def tokens_of(text: str) -> int:
    return len(text) // 4


@dataclass
class FakeJob:
    requests: dict[str, ProviderRequest]
    polls: int = 0
    lost: set[str] = field(default_factory=set)


class FakeProvider:
    def __init__(self, script: Script = canned) -> None:
        self.script = script
        self.requests: list[ProviderRequest] = []
        self.caches: dict[str, CacheHandle] = {}
        self.jobs: dict[str, FakeJob] = {}
        self.batch_polls = 1
        self.batch_final_state: BatchState = "succeeded"
        self.embeds: list[EmbedRequest] = []
        self.embed_script: Callable[[EmbedRequest], EmbedResponse] | None = None
        self.lose_labels: set[str] = set()  # results the provider "drops" from the output
        self.now: Callable[[], datetime.datetime] = lambda: datetime.datetime.now(datetime.UTC)
        self.dialogue: Dialogue = plain_reply
        self.conversations: list[ConverseRequest] = []

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        self.requests.append(request)
        response = self.script(request)
        cache = self.caches.get(request.cached_content or "")
        if cache is not None and response.cached_tokens == 0:
            response = replace(
                response,
                input_tokens=response.input_tokens + cache.tokens,
                cached_tokens=cache.tokens,
            )
        return response

    async def converse(self, request: ConverseRequest) -> ConverseResponse:
        self.conversations.append(request)
        return self.dialogue(request)

    async def count_tokens(self, model: str, location: str, text: str) -> int:
        return tokens_of(text)

    async def embed(self, request: EmbedRequest) -> EmbedResponse:
        self.embeds.append(request)
        if self.embed_script is not None:
            return self.embed_script(request)
        return EmbedResponse(
            fake_vector(request.text, request.task_type, request.dimensions),
            max(1, tokens_of(request.text)),
        )

    async def create_cache(
        self, model: str, location: str, text: str, ttl_seconds: int
    ) -> CacheHandle:
        name = f"fake-cache-{len(self.caches) + 1}"
        expires = self.now() + datetime.timedelta(seconds=ttl_seconds)
        self.caches[name] = CacheHandle(name, tokens_of(text), expires)
        return self.caches[name]

    async def update_cache(self, location: str, name: str, ttl_seconds: int) -> datetime.datetime:
        handle = self._cache(name)
        expires = self.now() + datetime.timedelta(seconds=ttl_seconds)
        self.caches[name] = replace(handle, expires_at=expires)
        return expires

    async def delete_cache(self, location: str, name: str) -> None:
        self._cache(name)
        del self.caches[name]

    def _cache(self, name: str) -> CacheHandle:
        if name not in self.caches:
            raise ProviderError(404, False, f"no cache {name}")
        return self.caches[name]

    async def submit_batch(
        self, batch_id: str, model: str, location: str, requests: dict[str, ProviderRequest]
    ) -> str:
        name = f"fake-batch-{len(self.jobs) + 1}"
        self.jobs[name] = FakeJob(dict(requests), lost=set(self.lose_labels))
        return name

    async def batch_state(self, location: str, job: str) -> BatchState:
        fake = self.jobs[job]
        fake.polls += 1
        return "running" if fake.polls <= self.batch_polls else self.batch_final_state

    async def batch_results(
        self, location: str, job: str, requests: dict[str, ProviderRequest]
    ) -> BatchResults:
        results: BatchResults = {}
        for label, request in self.jobs[job].requests.items():
            if label in self.jobs[job].lost:
                continue
            try:
                results[label] = self.script(request)
            except ProviderError as exc:
                results[label] = exc
        return results


def fake_vector(text: str, task_type: str, dimensions: int) -> list[float]:
    """Deterministic and deliberately not unit length, so normalisation is exercised. Same
    text and task type, same vector; no meaning beyond that."""
    seed = int.from_bytes(hashlib.sha256(f"{task_type}|{text}".encode()).digest()[:8], "big")
    rng = random.Random(seed)  # noqa: S311 - test data, not security
    return [rng.uniform(-2.0, 2.0) for _ in range(dimensions)]


def json_response(payload: object, **tokens: int) -> ProviderResponse:
    """A finished response carrying `payload` as JSON, for scripting."""
    counts = {"input_tokens": 100, "cached_tokens": 0, "output_tokens": 20, "thinking_tokens": 0}
    counts.update(tokens)
    return ProviderResponse(text=json.dumps(payload), finish_reason="STOP", **counts)
