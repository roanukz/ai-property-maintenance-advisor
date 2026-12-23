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
