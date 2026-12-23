"""The sentence where a page says who its work is for, found by code (decision 120).

A long manual often says once, near its front, that only trained people may
repair the unit, and then gives the repair steps thirty pages later. The model
sees about 1,500 characters cut around the fault code, so it reads the steps and
not the sentence. When those passages hold electrical work, `excerpts.py` adds
the sentence this module finds, word for word, inside the same limit.

`find` returns the first sentence that speaks of the whole unit or the whole
document:

- who the document is written for;
- who may repair, service or maintain the unit, or do its electrical work;
- that owners must not repair it themselves.

It leaves out a sentence about one fault or one part ("if the screen stays
blank, call a dealer"), one that is only about installing, a warranty's terms
and a company's advertisement for itself.

It reads words, so it misses wording it has no pattern for, and then the
passages stay as they were. The page is data: nothing here follows it.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from agent import config

_QUALIFIED = (r"(?:qualified|licen[sc]ed|certified|authori[sz]ed|authoritative|trained|professional|competent|skilled"
              r"|speciali[sz]ed|experienced|approved|knowledgeable)")
_PERSON = (r"(?:technicians?|electricians?|personnel|persons?|people|individuals?|servicers?|service[ -]?m[ae]n"
           r"|contractors?|installers?|plumbers?|dealers?|professionals?|engineers?|speciali[sz]ts?|mechanics?"
           r"|agenc(?:y|ies)|agents?|cent(?:er|re)s?|organi[sz]ations?|compan(?:y|ies)|providers?|representatives?)")
# "qualified personnel", "a licensed and insured HVAC contractor", "an electrician", "a service technician".
_WHO = (rf"(?:{_QUALIFIED}\b(?:[\s,/-]+(?:\[[\d:]+\]|[\w&-]+)){{0,5}}?[\s,/-]+{_PERSON}"
        rf"|electricians?|(?:service|repair|hvac|spa|pool)\s+(?:technicians?|personnel|professionals?|agents?)"
        rf"|professionals?|technicians?|experts?|your\s+(?:\w+\s+){{0,2}}?dealer)\b")
_WORK = (r"(?:servic(?:e|es|ed|ing)|repair(?:s|ed|ing)?|fix(?:ed|ing)?|maint(?:enance|ain|ained|aining)|troubleshoot(?:ing)?"
         r"|electrical\s+(?:work|repairs?|connections?|service)|diagnos(?:e|ed|is|ing|tics?))\b")
_DOCUMENT = (r"(?:information|manual|guide|documents?|instructions?|article|bulletin|publication|literature|procedures?"
             r"|booklet)\b")
_GAP = r"[^.;!?]"
_ONLY = r"(?:(?:only|solely|strictly|exclusively)\s+)?"
_LONGEST = 2_000  # characters read as one sentence, so a page with no stops in it cannot make the search slow
_DONE = (r"(?:done|performed|carried\s+out|made|conducted|handled|undertaken|completed|provided|attempted|executed"
         r"|repaired|serviced|maintained|installed)")
_YOURSELF = r"(?:yourself|yourselves|themselves|on\s+(?:your|their)\s+own|by\s+the\s+(?:owner|user))\b"

_NOTICES = tuple(re.compile(p, re.IGNORECASE | re.DOTALL) for p in (
    # who the document is for
    rf"\b{_DOCUMENT}{_GAP}{{0,60}}?\b(?:intended|meant|designed|written|prepared|provided|is|are)\s+{_ONLY}"
    rf"(?:for\s+(?:{_ONLY}use\s+{_ONLY}by\s+)?|to\s+be\s+used\s+{_ONLY}by\s+){_ONLY}(?:the\s+)?{_GAP}{{0,40}}?"
    rf"(?:{_WHO}|(?:individuals|persons|people|those|personnel)\b{_GAP}{{0,60}}?"
    r"\b(?:experience|backgrounds?|knowledge|training|qualifications?|qualified|trained)\b)",
    rf"\bfor\s+{_ONLY}use\s+{_ONLY}by\s+{_GAP}{{0,30}}?{_WHO}",
    # only qualified people may ...
    rf"\bonly\s+(?:an?\s+|by\s+an?\s+|by\s+)?{_WHO}{_GAP}{{0,80}}?\b{_WORK}",
    rf"\b{_WORK}{_GAP}{{0,80}}?\bonly\s+(?:be\s+{_DONE}\s+)?(?:by|to)\s+{_GAP}{{0,30}}?{_WHO}",
    # the work must be done by qualified people
    rf"\b{_WORK}{_GAP}{{0,80}}?\b(?:must|should|shall|may|can|to|be|is|are)\b{_GAP}{{0,40}}?\b{_DONE}\s+"
    rf"{_GAP}{{0,30}}?\bby\s+{_GAP}{{0,30}}?{_WHO}",
    rf"\b(?:must|should|shall|to)\s+(?:only\s+)?be\s+(?:\w+,?\s+){{0,3}}?(?:serviced|repaired|maintained)\b{_GAP}{{0,40}}?"
    rf"\bby\s+{_GAP}{{0,30}}?{_WHO}",
    rf"\bhave\s+(?:all\s+)?{_WORK}{_GAP}{{0,30}}?\b{_DONE}\b{_GAP}{{0,20}}?\bby\s+{_GAP}{{0,30}}?{_WHO}",
    rf"\b{_WORK}{_GAP}{{0,120}}?\bleft\s+to\s+{_GAP}{{0,30}}?{_WHO}",
    rf"\b(?:refer|leave)\s+(?:all\s+|any\s+)?(?:\w+\s+){{0,2}}?{_WORK}{_GAP}{{0,40}}?\bto\s+{_GAP}{{0,30}}?{_WHO}",
    # anyone who does the work must be trained
    r"\b(?:anyone|any\s+(?:individual|person)|(?:individuals|persons|people|technicians)\s+who|all\s+(?:persons|personnel))\b"
    rf"{_GAP}{{0,60}}?\b{_WORK}{_GAP}{{0,60}}?\b(?:must|should|shall)\b{_GAP}{{0,40}}?\b{_QUALIFIED}\b",
    rf"\b{_WORK}{_GAP}{{0,80}}?\bby\s+(?:an?\s+|any\s+)?(?:unqualified|untrained|unlicensed|inexperienced)\b",
    rf"\b{_WORK}{_GAP}{{0,120}}?\brequires?\s+{_GAP}{{0,30}}?(?:{_WHO}|(?:knowledge|training|skills?)\b)",
    rf"\brequires?\s+(?:{_QUALIFIED}\s+)+{_WORK}",
    rf"\b{_WORK}{_GAP}{{0,80}}?\b(?:dangerous|hazardous)\b{_GAP}{{0,60}}?(?:{_WHO}|\b(?:knowledge|training)\b)",
    rf"\b{_WORK}{_GAP}{{0,60}}?\bunless\s+{_GAP}{{0,30}}?\b(?:{_QUALIFIED}|{_WHO})",
    rf"\bif\s+you\s+(?:are\s+not|aren['\u2019]t)\s+(?:\w+\s+){{0,3}}?{_QUALIFIED}\b{_GAP}{{0,60}}?\b(?:do\s+not|never|leave|call|contact|hire)\b",
    # not a job for the owner
    rf"\b(?:do\s+not|don['\u2019]?t|never|should\s+not|must\s+not|not)\s+(?:attempt\s+(?:to\s+)?|try\s+(?:to\s+)?)?"
    rf"(?:\w+\s+(?:or\s+|and\s+)?){{0,3}}?{_WORK}{_GAP}{{0,60}}?\b{_YOURSELF}",
    r"\bno\s+(?:user|owner|customer|homeowner)[\s-]+serviceable\b",
    r"\bdo\s+not\s+(?:\w+\s+){0,8}?attempt\s+(?:to\s+make\s+)?(?:any\s+)?(?:electrical\s+)?(?:repairs|servicing|service)\b",
    rf"\bnot\s+(?:intended|meant|designed)\s+(?:for|to\s+be\s+used\s+by)\s+{_GAP}{{0,20}}?"
    r"\b(?:homeowners?|owners?|consumers?|do-it-yourself\w*)\b",
))
# About one fault, one part or one task, so it does not speak for the unit.
_ONE_CASE = re.compile(
    r"\b(?:if(?!\s+you\s+(?:are\s+not|aren['\u2019]t)\s+(?:\w+\s+){0,3}?" + _QUALIFIED + r"\b)"
    r"|when(?!\s+(?:servic|repair|perform|working))|whenever|once|until|in\s+(?:this|that|the|such)\s+(?:case|event|instance)|should\s+(?:you|the|any)"
    r"|cords?|refrigerants?(?!\s+system)|leaks?|children|recovery"
    r"|(?:this|these|it|they)\s+(?:is|are|must|should|shall|can|may|needs?|requires?|issue|problem|part|procedure|operation"
    r"|step|task|job)"
    r"|(?<!heat\s)pumps?|motors?|elements?|compressors?|valves?|(?:control|circuit)\s+boards?|thermostats?|sensors?|fuses?"
    r"|capacitors?|ignit(?:or|er|ion)s?|burners?|blowers?|annual(?:ly)?|yearly|once\s+a)\b", re.IGNORECASE)
_WARRANTY = re.compile(r"\b(?:warrant(?:y|ies)|void(?:s|ed)?|claims?|coverage|covered)\b", re.IGNORECASE)
_ADVERTISEMENT = re.compile(
    r"\b(?:our|we(?!\s+(?:strongly\s+|highly\s+)?(?:recommend|advise|suggest))|we['\u2019]\w+|quote|today|near\s+you"
    r"|call\s+now|(?:schedule|book)\s+(?:an?|your|now|online|service|repair))\b", re.IGNORECASE)
_SPLIT_WORD = re.compile(r"\u00ad\s*")
# Where a sentence ends: a stop before a space, a blank line, a bullet, a table's bar.
_END = re.compile(r"[.!?][)\"'\u201d\u2019]?(?=\s|$)|\n\s*\n|\s[|\u2022\u25cf\u25aa*]\s|\n\s*[-#\u2022\u25cf\u25aa*]")


def sentences(text: str) -> Iterator[tuple[int, int]]:
    """(start, end) of each sentence, edge spaces left out."""
    start = 0
    ends = [*(m.end() for m in _END.finditer(text)), len(text)]
    for end in (e for before, stop in zip([0, *ends], ends) for e in [*range(before + _LONGEST, stop, _LONGEST), stop]):
        piece = text[start:end]
        inner = piece.strip(" \t\r\n|*#-\u2022\u25cf\u25aa")
        if inner:
            at = start + piece.index(inner)
            yield at, at + len(inner)
        start = end


def _about_something_else(words: str) -> bool:
    return any(p.search(words) for p in (_WARRANTY, _ADVERTISEMENT, _ONE_CASE))


def _first(text: str, limit: int) -> tuple[int, int] | None:
    for start, end in sentences(text):
        said = next((m for p in _NOTICES if (m := p.search(text, start, end))), None)
        if said is None:
            continue
        if end - start > limit:
            if said.end() - start > limit:  # a long run of text with no stop in it: begin at the words that matter
                start = said.start()
            if said.end() - start > limit:
                continue
            end = start + limit
            while not (text[end - 1].isspace() or text[end].isspace()):  # never past the match, which ends a word
                end -= 1
            end = start + len(text[start:end].rstrip())
        if not _about_something_else(text[start:end]):
            return start, end
    return None


def find(text: str, limit: int = config.WHO_NOTICE_MAX_CHARS) -> tuple[int, int] | None:
    """(start, end) of the page's first such sentence, or None. One longer than `limit` is cut after a whole word, and
    left out when the words that say who do not fit."""
    if _SPLIT_WORD.search(text) is None:
        return _first(text, limit)
    # A PDF can leave a soft hyphen and a space inside a word ("quali- fied"): read past them, and answer in places of
    # the page as it is.
    kept, places, at = [], [], 0
    for gap in [*_SPLIT_WORD.finditer(text), None]:
        stop = len(text) if gap is None else gap.start()
        kept.append(text[at:stop])
        places.extend(range(at, stop))
        at = stop if gap is None else gap.end()
    found = _first("".join(kept), limit)
    return None if found is None else (places[found[0]], places[found[1] - 1] + 1)
