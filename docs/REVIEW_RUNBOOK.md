# Milestone 4 review runbook

This runbook covers what faculty review in dev to close Milestone 4. It also unblocks B15's live mapping and the pilot chapter for Milestone 5.

There are three jobs, in this order:

| # | Job | Who | Unblocks |
|---|---|---|---|
| A | Review the 15 transcribed paper subjects | Faculty | Answers from the NTA key reach the questions; questions are usable |
| B | Review the Mathematics concept graph, then lock it | Faculty reviews; the owner says go for each paid run and for the lock | B15 mapping, the pilot chapter |
| C | Tag about 20 Mathematics questions with their concept | Faculty | B15's agreement exit |

Jobs A and B can run in parallel. Job C waits for both.

## Signing in

- **Studio:** <https://kshitij-web-548372255010.asia-south1.run.app/studio>
  - Use this address exactly. The other `…run.app` address that `gcloud` shows is blocked by the browser key.
- **Account:** the dev demo account `demo-admin`, which has the faculty role.
  - Its test phone number and code are in Secret Manager as `kshitij-dev-demo-accounts`. Ask the owner; codes are never written into documents or chat logs.
- **Separate logins per reviewer:** only test phone numbers can sign in to dev. Every reviewer shares `demo-admin` until a named faculty account is added, which is a separate decision for the owner.
- **Audit trail:** every action is recorded against the account that took it.
- **Keyboard shortcuts:** press `?` in the Studio to list them.

## Reviewing any item

Open **Queue**, filter by **Kind**, and open an item. The source is on the left and the draft on the right.

| Action | When | What it records |
|---|---|---|
| **Approve** | The draft is right as it stands | Approved, by you |
| **Edit** | Small fixes are needed | Your version, checked by the same rules as the model's; it counts as an approval |
| **Reject** | The draft is wrong and editing it would be a rewrite | A reason code plus a sentence. The codes are `factually_wrong`, `off_syllabus`, `wrong_concept`, `source_mismatch`, `duplicate`, `unclear_wording`, `incomplete` and `other` |

**Flags on an item:** read every flag before deciding. A flag means the system was unsure.

**Bulk approve:** it's in the queue, at most 50 items at a time. Use it only for items you have actually read.

## A. Transcribed paper subjects (15 items)

- **Filter:** kind **`paper_subject`**.
- **What there is:** one item per subject per paper, 25 questions each, from five April 2026 papers. Those are 4 April Shift 2, 5 April Shift 1, 5 April Shift 2, 6 April Shift 1 and 6 April Shift 2.

For each question, check against the page image on the left:

1. **Question text and options match the paper word for word.** That includes numbers, units, signs and LaTeX that renders the same.
2. **Each option is next to the right NTA option id.** The answer key joins on these ids, so a swapped option gives the wrong correct answer.
3. **Diagrams:** each crop shows the whole figure. If the crop is wrong, the item keeps the full page image; say so in an edit note.
4. **Flagged questions** are marked uncertain, has a diagram, retried, or failed. A **failed** question is empty on purpose, because the model was not trusted to guess. Type it in by hand with **Edit**, or **Reject** the subject with `incomplete` if several are missing.

**When you approve a subject,** its questions are written to the question bank. The NTA answers are attached to them at the same moment (key version 1). You don't enter answers.

**Known cases you will see:**
- One 5 April Shift 1 question is printed as "Any non-negative Integer" (every answer got the marks). It's stored as dropped and stays without an answer. That is correct.
- Some numeric answers accept two values, such as 41 or 42.
- Some multiple-choice questions accept two options.

**Suggested order:** do Mathematics first in every paper. Job C and the pilot chapter need Mathematics questions approved; Physics and Chemistry can follow.

## B. Mathematics concept graph

The graph is built in passes. Faculty review each pass before the next one runs.

| Step | Who | What |
|---|---|---|
| B1 | Faculty | Review the 27 **`graph_chapter`** items: one per chapter, already staged |
| B2 | Owner's go, then dev runs it | Pass 2 (typical question phrasings). A small model cost, quoted before it runs |
| B3 | Faculty | Review the **`graph_properties`** items |
| B4 | Owner's go, then dev runs it | Pass 3 (prerequisite edges). A small model cost, quoted before it runs |
| B5 | Faculty | Review the **`graph_edges`** items. Pass 3 may add `EXT.` foundational nodes; dev then re-runs Pass 2, which phrases only concepts that have none (a few cents at most) |
| B6 | Owner's go | **Lock.** Dev runs `kshitij-smoke graph-lock Mathematics`. The system checks the P1 gate and refuses with a list of what is still open |

### B1: chapters (the most important review)

Each chapter item is a tree: chapter, then topics, then subtopics, then concepts. Every node cites the syllabus lines it came from.

**Granularity:** a concept should be one thing a student can get wrong on its own. Merge concepts that are really the same idea; split a concept that hides two separate skills.

**Coverage:** nothing from the JEE Main 2026 Mathematics syllabus for that chapter is missing.

**Flags:**
- `near_duplicate`: there are 23. These concepts look like another one. Merge them, or keep both if they really differ.
- `cbse_only`: there are 9. These are in CBSE but not in JEE Main. Keep them only if they are a prerequisite students need; otherwise remove them.
- `no_jee`: there are 2. These are chapters with no JEE Main content. Reject them with `off_syllabus` unless the chapter is needed as a prerequisite.

**Citations:** each node's cited line actually says what the node claims.

**Concept ids:** keep existing ids when you edit a node. Questions, cards and answers will point at these ids for good after the lock.

**Approve or reject every chapter.** Pass 3 refuses to run while any chapter is still undecided.

### B3: properties

Each concept gets 2–4 typical ways JEE phrases a question on it. These help match past questions to concepts in B15.

- Remove phrasings that are wrong or belong to a different concept.
- Add the obvious ones that are missing.

### B5: prerequisite edges

An edge "A → B" means a student must know A before B. Each one has a starting weight.

- Reject edges that aren't true prerequisites, such as "taught earlier" without being needed.
- Add missing ones that matter.
- The lock refuses a cycle, such as A needing B and B needing A. The system names any cycle it finds.

### B6: lock

The lock refuses with a named list of whatever is still open:
- a chapter not decided;
- edges not approved;
- concepts without phrasings;
- pending graph items;
- a cycle.

Once the gate passes, the Mathematics manifest is locked. After that, changes to the graph go through a new version, not edits in place.

## C. Tagging about 20 questions

This measures how often the automatic concept mapper (B15) agrees with faculty.

1. After A and B are done, dev runs the mapper over the approved Mathematics questions. That needs the owner's go and costs well under $0.05.
2. **Mapping items to review:** mappings the system is less sure of (confidence below 0.7) arrive in the Studio as **`concept_map`** items, one per paper. Review them like any other item; you can change a mapping to any locked concept.
3. **The tagging sheet:** dev prepares a sheet of 20 approved Mathematics questions, spread across chapters. It has a column for the question text and an empty column for the concept.
   - For each question, write the single locked concept it mainly tests. **Don't look at the mapper's answer first.**
   - Return the sheet. Dev runs the agreement check and reports the share that agrees, broken down by signal, with every disagreement listed.

## D. Layers for the pilot chapter (Milestone 5)

The pilot chapter is **Conic Sections**. Its concepts are built one layer at a time, in this order: L1 → L2 → L3 → L4 → L9 core, then the vocabulary lock, then L5 (misconceptions), which starts with a model bake-off, then L6+7 (distractor templates) and L8 (probes), then the back-links and the matching of each past question's wrong options, and last one release of cards. A layer runs only for concepts whose previous layer you have approved, and dev quotes the cost before each run.

| Filter (kind) | Layer | What to check |
|---|---|---|
| `layer_l1` | Core factsheet | Definitions and formulae are correct, with their conditions. The solution path is a sensible decision tree. The traps are slips, not misconceptions. |
| `layer_l2` | Exam overlay | The templates are question *shapes*, not questions, and match the past questions shown on the left. The difficulty label fits. The counts and weightage come from SQL; you can't edit them. |
| `layer_l3` | Learning objectives | The student-facing text reads well for your students. Mastery is achievable in a week. Set the weekly volume you want. |
| `layer_l4` | Prerequisite strength | Each locked edge is marked `hard` or `soft` correctly, with a sensible weight. Anything under `missing` is a suggestion for the next graph version, not a change. |
| `layer_l9` | Question templates | 3–5 templates per concept. Each `prompt_structure` reads as an instruction a generator could follow, with every changing value as `[PARAM_X]`. The difficulty calibration is right. The `required_components` name the features a question must contain. |
| `vocabulary` | Trigger vocabulary (one item for the subject) | Each token names one feature, once, with a clear definition. Where two template tokens mean the same thing, keep one and alias the other to it (edit: remove it from `additions`, add `{"from_token", "to_token"}` to `aliases`). **Approving this item locks the version: it can never be changed.** Later tokens become a new version. |
| `l5_bakeoff` | Misconceptions, blind (bake-off) | Two items per concept, labelled **A** and **B**; each was written by a different model, and you are not told which. Judge each on its own: keep a good record unchanged, fix one that is nearly right, delete one that is wrong or vague, add one the model missed. Reject the item only if it is wrong throughout. Your edits are the score: unchanged counts as accepted, changed as edited, deleted as rejected. |
| `l5_recall` | Golden-set matches (one item per bake-off) | Each old-bank misconception is shown with the closest statement each model wrote, if any was close. Where the match is wrong (the two say different things), set it to `null`. Keep every old-bank record in the list. |
| `layer_l5` | Misconceptions | Up to 12 per concept. Each `statement` is a precise wrong rule, not "confuses X with Y"; the `correct_conception` contradicts it; `paper_evidence` cites only questions shown on the left; the `trigger_features` are locked tokens; `student_friendly_explanation` is accurate and kind. Severity is an estimate until student answers can measure it. |
| `layer_l6` | Distractor templates (L6+7) | One template per misconception × question-template pair that share a trigger token. The `wrong_reasoning_chain` is the actual wrong calculation with numbers, not a description; every `[PARAM_X]` it uses has a realistic default; the `fix_cue` would stop a student at the wrong step. |
| `layer_l8` | Diagnostic probes | One probe pair per misconception. The MCQ has four plain values (no explanations), the `correct_label` is right and the `misconception_label` is exactly what the wrong belief gives; the practice problem has one clear step where the belief goes wrong. Every key was solved independently first: see the flags. |
| `layer_l1b` | Back-links | Each misconception sits on the solution-path step where it first changes the student's work. |
| `option_match` | Wrong options of one past question | Each wrong option is a `misconception` (only when you are sure it produces exactly that value; check "what you calculated" uses this question's numbers), an `execution_slip` (a careless step, not a belief), or `unmapped`. When unsure, choose `unmapped`: the student then gets the concept card, which is safe. |
| `content_release` | A release of cards (one item per compile) | The summary counts the cards by type and lists questions left out. Open the samples. **Approving publishes the version to students**; its cards can then never change. |

**Flags you will see:**
- `no_evidence`: no April question is mapped to the concept. L1 was built from the syllabus alone. L2 is counts-only (LOW) with no templates; you may add shapes.
- `no_prerequisites`: the locked graph has no edge into the concept, so there is nothing to annotate in L4.
- A blind `l5_bakeoff` item that disappears from your queue as rejected with code `other` and the reason "bake-off … voided" belongs to a run that dev voided (for example, one that failed part-way). Nothing you decided before is lost; the run is rerun as a new one.
- `bakeoff`: a `layer_l5` item built from the chosen model's bake-off output, already edited by you; the flag gives your verdicts. Approve it again to write it.
- `key_mismatch` / `practice_mismatch`: an independent solve (with code) got a different answer from the probe's key. Fix the key or the question, or reject; approving it unchanged is refused.
- `key_unverified`: the solver could not decide; check that key by hand.
- `no_eligible_pairs`: no approved misconception shares a trigger token with an approved template, so L6+7 has nothing to write for the concept.
- A `content_release` item rejected with code `other` and the reason "… was compiled again" was replaced by a newer compile of the same version.

**After the lock:** an L9 template using a token outside the locked vocabulary can't be approved. Dev proposes an addition (the next version) for you to approve first.

**Messages to send dev:** "L1 reviewed", "L2 reviewed", "L3 reviewed", "L4 reviewed", "L9 reviewed", "Vocabulary locked", "Bake-off reviewed", "Recall confirmed", "L5 reviewed". Dev then quotes the next step.

## What to tell dev when you're done

Send one message per milestone reached:

- "Mathematics subjects approved". Dev then checks that the key has joined those questions.
- "All 15 subjects reviewed".
- "Chapters reviewed". Dev then quotes the cost of Pass 2 and waits for your go.
- "Properties reviewed", then "Edges reviewed". Dev quotes the next step each time.
- "Lock it". Dev locks, then quotes the mapping run.
- "Tagging sheet filled".

## If something looks wrong

| You see | Likely cause | What to do |
|---|---|---|
| A page image is blank or cut | The page wasn't rendered | Reject the subject with `incomplete` and note the page |
| An option looks right but sits next to the wrong id | Transcription error | Edit it. Don't approve it, because the key joins on ids |
| An answer is missing after approval | That question was dropped or isn't in the key | Expected for 5 April Shift 1's "Any non-negative Integer" question. Otherwise, tell dev the paper and question number |
| The lock says "cannot be locked yet" | One of the gate conditions | Fix the items it names, then ask again |
| Studio shows "not allowed" | Signed in with a student account | Sign out and use `demo-admin` |
