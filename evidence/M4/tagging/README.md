# Tagging sheet: 20 April 2026 Mathematics questions

This is job C in `docs/REVIEW_RUNBOOK.md`. It measures how often the automatic concept mapper (B15) agrees with faculty.

## The questions

`tagging-sheet.csv` lists 20 approved Mathematics questions:
- **Papers:** four from each of the five April 2026 papers.
- **Chapters:** spread across 19 chapters, with Conic Sections twice because it's the pilot chapter.

Each row gives:
- the paper;
- the question's number within the Mathematics section (1–25);
- its `question_id`.

## How to tag

1. **Read the question:** in the paper PDF, or in the Studio under the approved `paper_subject` item.
2. **Write one concept id:** the single locked concept the question **mainly** tests, in the `concept_id` column.
   - The concept ids are listed in the Studio under **Manifest** (Mathematics).
   - Use the id exactly as shown, for example `MAT.CONICS.ELLIPSE.STANDARD_FORMS.EQUATIONS_AND_PROPERTIES`.
3. **Don't look at the mapper's answer first.** That means not opening the question's mapping or the `concept_map` items before you've tagged it. The sheet doesn't contain the mapper's answers.
4. **Notes:** if two concepts are tested equally, pick the one a student must get right to score, and name the other in the note.

## When it's done

Send the filled CSV back. Dev then runs the agreement check (`POST /v1/mapping/agreement`) and reports:
- the share of questions where the mapper agrees with you, broken down by signal;
- every disagreement, listed.

## Status (8 Dec 2026): filled by an AI stand-in for the demo

The owner had no faculty reviewer available and asked dev to fill the sheet for the demo.

**Who tagged.** Claude tagged the 20 questions. It read each one from the paper's page images.

**It was not blind.** Claude had already seen some of the mapper's answers in the mapping run's logs, among them the first question of several papers. That is one more reason this figure is optimistic.

**What it is not.** It is **not** the faculty check that B15's exit asks for. It is one AI grading another, so the agreement figure is not evidence that faculty would trust the mappings.

**Result (computed locally).** 19 of 20 agree (95%). The one disagreement is 5 April Shift 1 Q22, a counting question (the first player to win 5 games):
- tagged: `COMBINATIONS.APPLICATIONS.SELECTION`;
- mapped: `COUNTING.FPC.MULT_ADD`;
- both are in Permutations and Combinations;
- the mapper had already sent this question to review, with confidence 0.4.

**Still open.** The real check stays open until a faculty reviewer tags a fresh sample.

**How the agreement was computed.** It was computed locally against the run's mapped concepts, not through `POST /v1/mapping/agreement`.

**Concept list.** The concepts were chosen from the 135 the mapper's candidate lists named, not from the Studio Manifest. All 174 are in the Manifest.
