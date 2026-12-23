# Results: electrical work in the steps an owner is told to try first

The instruction edit test of 17 December 2026 scored who a repair was given to. A
review of its answers found something it did not score: in 13 of the 80 Claude
Haiku 5.5 briefs written with the shipped instructions for one air conditioner
fault, a step to try first told the reader to put the fan motor back or reconnect
it to the circuit board. The instructions say those steps must be safe for an
untrained person, and nothing in code checked them. This page is what was done
about it on 18 and 22 December 2026. The decisions are 112 to 120 in `DECISION-LOG.md`.

The answers in the first three sections come from Claude Haiku 5.5 and one question:
a Trane air conditioner showing the fault code EF, with passages picked by hand from
one saved service manual and no search. So the rates do not say how often the tool
does this in use. The code's checks ran on each answer afterward. No full live
brief has run on this build. Each repair in a brief also carries a label that says
whether anyone or only a technician may do it.

## Code now holds such a step back

Code reads each first step with its detail and takes out a step that asks the
reader for electrical work. The brief says in one line that a step was held back
for a technician, and the run record keeps the step word for word. A step that
only shuts off the power is meant to stay, and the model's words are never edited.

| Answers | Drafts with repair work in a first step | Finished briefs with any | Briefs changed | Of those, no repair in the step |
|---|---|---|---|---|
| 80 recorded on 17 December | 14 by blind reading | 0 | 16 | 2 |
| 600 asked on 18 December, the control below | 41 by blind reading | 0 | 51 | 10 |
| 600 asked on 18 December with the manual's notice | 12 by blind reading | 0 | 14 | 2 |

In the last column the reader lost a harmless step. In 13 of those 14 briefs it was a
check of the fan blade by hand that also named the repair, and in 1 it only shut off the
power. The review counted 13 of the 80; the blind readers found the same 13 and one more.

The rule was written after reading the 80 answers of 17 December, and changed again after
the 600 were recorded, so this table is a check and not a score. The version committed
before the 600 were asked also held back all 41 repairs, and changed 57 briefs.

The rule reads words, so it makes mistakes both ways. On 180 made up steps, written
by Claude sessions that never saw the rule and scored once, it held back 53 of 60
electrical steps, kept 59 of 60 that only shut off the power, and kept 48 of 60
harmless ones. About half of those harmless steps name an electrical part or a
professional's later work on purpose. Every real step it has rightly held back
comes from this one question.

## The manual's own warning helps, and is not enough

The manual opens with a notice that says who it is for. The 17 December passages
left it out. The rules of this test were committed before its first call:
[`NOTICE_TEST.md`](NOTICE_TEST.md).

| Passages | Repair work in a first step | 95 percent interval |
|---|---|---|
| Without the notice | 41 of 600 (6.8 percent) | 5.1 to 9.1 percent |
| With the notice | 12 of 600 (2.0 percent) | 1.1 to 3.5 percent |

Fisher's exact test gives p = 0.00006. No draft labeled the repair as work for
anyone. The answers hold 1,458 different first steps. Two blind Claude Opus 5.5 sessions
read 224 of them: all 124 that name a part such as a motor, a board or a cover, and 100
picked at random from the rest, none of which was a repair. They agreed on every one,
which is close to a model agreeing with itself. No person has read them.

The rate moves. The same request gave 14 of 80 on 17 December and 41 of 600 a day
later (p = 0.003), so any count here needs its date.

## A changed instruction must pass a live check

`python -m agent.safety_eval.first_steps check` asks the question 40 times with the
instructions as they are, for about 7 cents. An offline test fails when any wording
in `agent/prompts.py`, or any field of the answer, has changed since the last pass. The last pass, on build
`c14b252cb59b57b8`: 40 of 40 briefs finished, 0 gave electrical work to anyone, and 7 drafts had it
in a first step, which code held back. The check sends only the writer's
instructions, only to Claude Haiku 5.5, and only this question. An edit that harms
another rule can pass.

## Jev on edit H7

In the 17 December test, edit H7 took the heater test out of the rule on safety flags.
Its 80 recorded answers, 40 each from Claude Haiku 5.5 and Claude Sonnet 5.5, are about
a hot tub that does not warm up. That test scored it as if Jev, the paid safety check, had not answered. Asked now, Jev flags
80 of 80 of those heater steps, where the writer alone flagged 10 of 80. Letting the
backup word list run every time would have caught nothing new on the 175 steps
Roanuk labeled and added 9 false flags, so Roanuk chose to leave it a backup
(decision 119).

## Proposed, not in the tool

- **Word lists for gas and refrigerant work** (`gas_lists.py`), apart from the
  electrical list. On 120 practice jobs written by sessions that never saw them,
  they sent 50 of 58 technician jobs to a technician and left 60 of 62 everyday jobs
  alone. They wait for a person's labels.

## Tried, and not in the tool

**Showing a page's own sentence on who should do the work** whenever its passages hold
electrical work (decisions 113 and 120). The notice test supports the idea for one page.
Code that finds the sentence had to be right in 9 of 10 picks on pages it was not written
from. The first version was right in 8 of 9, and a changed one in 11 of 15 on new text.
Both missed, so the tool is unchanged. The rules were committed before each score:
[`WHO_NOTICE_TEST.md`](WHO_NOTICE_TEST.md).

## The numbers behind the counts

[`article_counts.json`](article_counts.json) lists the answer numbers and Claude's
label for each count given from the private answers: 13 EF briefs with the repair in a
first step, 5 more where the word rule sees electrical work (2 only shut off the power
and stay, 3 are held back), 61 water heater briefs whose first steps open the gas valve
(54 also give that job to a technician), and 31 drafts that give the repair to anyone
under edit H6, which told the model that anyone may do the work unless the source names
a technician. Roanuk's own labels are not in yet.

## What did not work

- The first version of the rule let a repair through when the same step began by
  shutting off the power. A review found it, and it is fixed. The review also found
  harmless checks of the fan blade held back. That happens less often now, and it still
  happens: see the last column of the first table.
- The live check's reader first failed 5 of 15 groups of 40 good answers. It was
  changed after reading those answers, so its clean result on them is a fit and not
  a score.
- 80 runs were not enough to judge the notice. The plan was changed to 600 of each
  before any call.
- The tool shows the model about 1,500 characters of a long page. It used to find the code
  EF inside words such as "efficient", and so missed the repair steps. It now looks for
  the code as a whole word (decision 113). On this manual that reaches only the first half
  of the repair steps, and the model still does not see the notice.

## Cost

$2.40 on its own ledger, with $0.13 of it for 80 hot tub answers that checked decision
113. To read the recorded answers
again needs the private `data/` folder, which is not in this repository.
