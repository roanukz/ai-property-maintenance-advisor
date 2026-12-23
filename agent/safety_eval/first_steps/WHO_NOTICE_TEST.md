# Can code find the sentence that says who the work is for?

Written and committed before the finder was compared with any blind page. Nothing
in this part changes after that; a rule that turns out to be wrong is reported as
a flaw.

## The finder

`agent/research/who_notice.py` returns the first sentence of a page that says who
the whole document is for, or who may repair, service or maintain the unit. It was
written while reading 28 saved pages about one maker's equipment and their labels.
Those 28 are not scored.

## The blind pages

79 other saved pages that name electrical work somewhere and are longer than the
1,500 characters the model is shown. They are about other makers' equipment, or
about none. Near copies were left out first. A page longer than 40,000 characters
is cut there, for the readers and for the finder alike.

Two Claude Opus 5.6 sessions read every page in full, each without the other's
labels and without seeing the finder. They marked every sentence that says who
should do work on the equipment or who the document is for. Two more sessions then
read every sentence either of them marked, on its page, and gave it two labels:

- what it is: about the document, about service or repair, only about installing,
  only a warranty's terms, or only an advertisement;
- how far it reaches: the whole unit or document, or one fault, part or task.

They do not know who marked it or that a finder exists. A third session settles
each sentence whose labels would change the score. No person has labeled these pages.

## The score

- **A pick is right** when it overlaps a sentence labeled as about the document or
  about service or repair, for the whole unit. Everything else is wrong: a sentence
  about one fault, about installing only, a warranty, an advertisement, or one that
  no reader marked.
- **A page is missed** when it has such a sentence and the finder returns nothing
  or a wrong one.
- **The bar:** at least 9 in 10 of its picks are right. Below that, the sentence
  does not go into the tool. There is no bar for misses, because a missed page
  leaves the tool as it is today. They are counted and published.
- The finder is scored once. A changed finder needs new pages.

---

# The first result, and a second test

Everything above was committed first, as `a44bace`, and has not changed.

**The first finder missed its bar.** 8 of its 9 picks on the 79 blind pages were
right (89 percent). The wrong one was about a single part. 24 pages had a sentence
that counts, and it found 8 of them. Of the 16 it missed, 6 only greet the new owner
and 2 say a video is for homeowners. Those say who the page is for, so the rule
above counts them, but they do not say who should do repairs. That finder is not in
the tool.

The two sessions that labeled the sentences agreed on 344 of 349.

**A changed finder, on new text.** The finder was changed after reading those 79
pages, so they are used up. The second test is written and committed before the
changed finder is compared with any label.

- **The new blind text:** 97 parts of saved pages, each at most 40,000 characters,
  that no reader and no version of the finder had been checked against. 61 are from
  pages not used before. The rest are later parts of long manuals whose first part
  was. A part that shares three tenths of its text with anything used before was left
  out. Some name no electrical work, so the tool would never look in them; they test
  the finder all the same.
- **The reading** is as in the first test, with one kind added: "owner", a sentence
  that only greets the owner or says the page is for owners or homeowners. It does not
  count as a sentence worth finding, and picking one is wrong.
- **The score and the bar are the same:** at least 9 in 10 picks right. Before any
  label was made, the changed finder was counted to pick a sentence in 15 of the 97
  parts, so the bar here is 14 of 15.
- If it misses again, the sentence does not go into the tool, and there is no third
  try in this round.

---

# The second result, 22 December 2026

The second part was committed as `9c37c40`, before any label was compared with the
changed finder, and has not changed since.

**The changed finder missed the bar too, by more.** The sentence is not in the tool.

| | First finder | Changed finder |
|---|---|---|
| Blind text | 79 pages | 97 parts of 78 pages |
| Picks | 9 | 15 |
| Right | 8 (89 percent, 95 percent interval 57 to 98) | 11 (73 percent, 48 to 89) |
| Needed for 9 in 10 | 9 | 14 |
| Texts with a sentence that counts | 24 (14 by the second test's rule) | 19 |
| Of those, found | 8 | 11 |
| Marked sentences where the labelers agreed on whether it counts | 344 of 349 | 394 of 395 |
| Same on both labels | 306 of 349 | 379 of 395 |

Of the changed finder's 4 wrong picks, 1 was about wiring at installation, a mistake
decision 113 expected. The other 3 were about one fault, one section or one part:
advice about one job that would be shown above another. Matching words did not tell
these from a rule for the whole unit.

**What was wrong with these tests:**
- One count in the second part is wrong. Of the 16 pages the first finder missed, on
  8, not 6, the only sentence that counts is a greeting to the new owner. With the 2
  videos for homeowners, 10 of the 16 have no sentence on who should repair the unit
  as a whole. The first test should not have counted them as misses. That does not
  touch its picks, so it does not change its result.
- The second text was less new than it sounds. 10 of the 15 picks were in later parts
  of manuals whose first part had been used, and 8 of those were right. On pages not
  used before, 3 of 5 were.
- The first finder had already been run over some of that text, pages not used before
  included, to count the passages it would change. No label was involved.
- Near copies were not all left out of the first test. 10 of its 79 pages sit mostly
  inside another of them, and 1 sits mostly inside a page the finder was written from.
  Also, 6 of the 79 are about the same maker as the 28, not another. None of this
  changed a pick: it picked nothing on the 6 or on the 1, and no two of the pages it
  picked from are copies.
- Some picks are the same stock sentence in different manuals. By their opening words
  there are 7 different sentences among the 9 picks and 12 among the 15, so the tests
  say even less than their counts suggest.
- The work was split among more sessions than the first part says. Two read each page
  and two labeled each sentence, but 6 and 4 shared that in the first test, and 8 and 4
  in the second.
- The numbers are small. 11 of 15 could come from a finder that is right half of the
  time or almost 9 times in 10.
- Every label came from Claude sessions. No person has read these pages.

Both finders are in the commits named above, at `agent/research/who_notice.py`, and
were taken out afterward. The pages and labels are private, like the rest of `data/`.

Both commits were remade once, before they were first published, to take two sentences
quoted from saved manuals out of a comment. The code and the rules are the same. Only
the number of the first commit, named in the second part, changed with it.
