# mat-conics-v2: student-voiced L5 text and Q011 (baseline v0.51)

15 Dec 2026, dev. Plan approved by the owner in the v0.50 brief.

## 1. Scan of L5 "how to fix" text (read only, $0)

Smoke `read,L5,<concept>` on the five Conic Sections concepts with an approved L5:
**19 of 25** remediation lines were written to a teacher ("Have students…", "Train
students…", "Reinforce…", "Emphasize…"). The other 6 already spoke to the student.

| Concept | Teacher-voiced |
|---|---|
| CIRCLE.EQUATIONS.STANDARD_AND_GENERAL | 01, 02, 03, 04, 06 |
| CIRCLE.LINE_INTERSECTION.CENTRE_AT_ORIGIN | 01, 02, 03 |
| ELLIPSE.STANDARD_FORMS.EQUATIONS_AND_PROPERTIES | 01, 02, 03, 05 |
| HYPERBOLA.STANDARD_FORMS.EQUATIONS_AND_PROPERTIES | 02, 03, 04 |
| PARABOLA.STANDARD_FORMS.EQUATIONS_AND_PROPERTIES | 01, 02, 04, 05 |

## 2. Corrections (no model calls, $0)

- `revise,L5,<concept>` staged each approved L5 again, unchanged, flagged `revise`.
- The first two rounds were approved unchanged (bulk approve, 06:15:03 and 06:43:39): a
  `revise` item can be approved without an edit. Nothing changed on either round.
- Third round: the rewrites in `l5-student-voice.md` were entered with **Edit** on each item
  as demo-admin, at the owner's request (items `d872f463`, `0c110d4b`, `07ef7973`,
  `d278c1f7`, `881832fc`; all `edited`, version 2).
- Read back on dev and diffed against the scan: **exactly 19 remediation lines changed, each
  equal to its draft; no other field and no misconception id changed.**

## 3. Q011 re-match ($0.074)

`match,MAT.CONICS.HYPERBOLA.STANDARD_FORMS.EQUATIONS_AND_PROPERTIES,0.10,fresh`
(`kshitij-smoke-rm9pw`): four approved questions skipped; `JEE_APR26_6S2_Q011` staged
(item `5b4498fb`), **$0.074288** against a $0.02 estimate. `explain questions:JEE_APR26_6S2_Q011`
shows why: on 15 Dec the validator rejected the first two attempts and the third was
escalated to the next model before it passed (as on 13 Dec, twice). Q011's matching has cost
$0.344 over 9 calls in all. The match was approved by demo-admin at 06:15:03, in the same
bulk approve as the first L5 round. Its options: A and B execution slips, C unmapped (concept
fallback), D correct.

## 4. Compile and release

`compile,MAT.CONICS,mat-conics-v2` (`kshitij-smoke-v5qdp`, no model calls): **16 questions,
42 cards** (11 misconception, 9 execution slip, 22 concept fallback), no problems, none left
out. Release item `39c19ecc` approved by the owner. v1 was 15 questions, 39 cards.

Key sheet: `python -m kshitij.content.keysheet mat-conics-v2` (`kshitij-db-admin-8x4q5`) →
`web/e2e/content/mat-conics-v2.json`. Against v1's sheet, the 15 shared questions have the
same keys and the same option diagnoses; Q011 is new. Card ids are new (v2 compiled its own
cards).

## 5. Switch-over

Terraform `content_version` → `mat-conics-v2` (owner's OK needed for the apply); e2e reads
the v2 sheet; Demo 2's explain step names Asha's v2 card (Q012 B, `8a73ffe0…`).
`mat-conics-v1` stays published but unserved.

## 6. After the switch-over

Applied with the owner's OK: api-00054 and chat-00044 serve `mat-conics-v2`; `/readyz` 200
once release `39c19ecc` was approved. Main run after the merge passed deploy and e2e on v2.

`demo-reset` (`kshitij-smoke-mv29s`) re-seeded Asha from v2 cards (12 answers, 2 probe
answers, 1 chapter test); 8 demo drafts pending (7 staged, `JEE_APR26_6S1_Q003:B` already
pending).

`explain,diagnostic_cards:8a73ffe0-2556-42dd-9c2c-c24ceaf4613f` (`kshitij-smoke-xc4jp`):
**62 decisions over 22 records, $0.73707205**, not truncated, none unreadable. Output in
[explain-card-v2.txt](explain-card-v2.txt). v1's card showed 59 over 19; the extra entries
are this round's L5 review items and v2's compile, all at $0.
