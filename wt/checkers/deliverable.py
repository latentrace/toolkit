"""Structure lints for a Latent Trace evidence document (the markdown source).

Adopted from the teardown of a partner's briefing
(recs A to E, G to I, N). The teardown's hardest finding was a cover tile whose share covered part of the population, on a different counting convention and down from an earlier figure, a scope stated only in the body. The
prose half of that rule belongs to the editorial judge; this module holds the
STRUCTURAL half, the part a build can refuse:

  * tiles    - a cover band is a `<!-- tiles -->` mark followed by a three-row table:
               values, labels, scope lines. A tile with no scope line does not build,
               and every tile value must appear in the body (or resolve to a meta date).
  * figures  - `![FIGURE N: title](path)`, then an italic subtitle line naming the
               population and exclusions, then an optional `Data: [anchor](url)` line.
               No number or no subtitle does not build; numbers run 1..n in order.
  * methods  - a `## Methodology` section names every figure ("Figures 1 and 2 count
               only...; Figure 3 excludes...").
  * stamps   - a `<!-- meta: k=v; ... -->` line carries published= and asof= as ISO
               dates with asof <= published, plus number= when label=BRIEFING. Owed
               once a document uses tiles or figures; a legacy memo owes nothing.

Warn class (reported, never blocking): a subtitle with no population word, a figure with
no data link, a forward number with no condition in its paragraph, a numbered chapter
with no claim heading beneath it, research machinery or an unagreed promise in partner
prose, and a source-table row with no hyperlink (the last three from an
annex retro on one project: the maintainer's plain-language rule, "describe the record, the
evidentiary status and the gap; do not describe the research machinery unless it is
necessary to reproduce the finding", and the rule that every source row links). And a
tile label over five words or a tile scope line over twenty-four (the cover-band redesign: the renderer sets each value as a hero figure with the label as its caption
and the scope line beneath, and a caption that outgrows the numeral is what the band
looked like before the redesign; write the label as a short noun phrase and the scope
in one sentence). And the dark-field register: a `<!-- band: dark -->` block sits
only at its three positions and carries no evidence (fail class), the fields stay within the
budget and a cover number is not repeated on the findings page (warn class).

The renderer (tools/lt_doc_pdf.py) imports THIS parser and refuses to build on any
fail-class violation, so a construct cannot pass the lint and fail the build, or the
reverse. Static and read-only: no network, no canon. ASCII-only stdout (cp1252 lane).
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from wt.checkers import counts as _counts
from wt.checkers import derived as _derived
from wt.checkers import identifiers as _identifiers
from wt.checkers.prose import LintResult
from wt.sources._base import fold as _script_fold

META_LINE = re.compile(r"^\s*<!--\s*meta:\s*(.*?)\s*-->\s*$")
TILES_MARK = re.compile(r"^\s*<!--\s*tiles\s*-->\s*$")
ADDS_MARK = re.compile(r"^\s*<!--\s*adds(?::\s*(.+?))?\s*-->\s*$")   # an optional eyebrow: <!-- adds: WHAT THIS ADDS -->
TABLE_ROW = re.compile(r"^\s*\|")
FIGURE_LINE = re.compile(r"^!\[\s*FIGURE\s+(\d+)\s*[:.]\s*(.+?)\s*\]\(\s*(.+?)\s*\)\s*$", re.I)
IMAGE_LINE = re.compile(r"^!\[(.*?)\]\(\s*(.+?)\s*\)\s*$")
SUBTITLE_LINE = re.compile(r"^\*(?!\*)(.+?)\*\s*$")
DATA_LINE = re.compile(r"^Data:\s*\[([^\]]+)\]\(([^)]+)\)\s*$", re.I)
H2_LINE = re.compile(r"^##\s+(.+?)\s*$")
# A statutory citation in reader prose, and the cue that says whether it was read (a conveyances
# retro). A document may cite a statute for what the instrument invoking it recites; what
# it may not do is leave the reader unable to tell that from a reading of the statute itself.
# Sentences that announce the logic instead of giving it (one report's prose read).
# Each of these shipped in a draft and each was struck on the same objection: it is
# memorable, and it calls attention to the writing rather than to the evidence. State the record,
# state the consequence, move on. High precision by design: a style lint nobody trusts is noise.
PROSE_TELL = re.compile(
    r"\b(?:two|three|four|several) things (?:follow|to note|are worth|matter)\b"
    r"|\band a (?:second|third|fourth) does not\b"
    r"|\b(?:is|are|was|were) the point\b"
    r"|\bthe (?:cheapest|easiest|quickest|shortest|simplest) (?:next step|path|way|thing|route)\b"
    r"|\bpoints? (?:forward|back|backward) rather than\b"
    r"|\bruns? the other way\b"
    r"|\brather than beside it\b"
    r"|\b(?:is|was) one line\b"
    r"|\bthe first thing to (?:read|ask|check|do|pull)\b"
    r"|\bnot cosmetic\b"
    r"|\b(?:does|do) real work\b"
    r"|\b(?:is|are) doing the work\b"
    r"|\bwhat (?:follows|comes next) is\b"
    r"|\bthat is not nothing\b"
    r"|\bit is worth (?:pausing|noting) (?:here|that)\b"
    r"|\bserves as a testament\b"
    r"|\bunderscor(?:e|es|ing)\b",
    re.I)

# The voice check. The two tells precise enough to warn per hit,
# shared with tools/prose_scan.py so the counter and the lint read one definition. A negation reveal
# argues against a framing nobody proposed and then presents the replacement as a finding ("It is not
# a list a church keeps. It is the record layer..."); the bare ", not a finding." shape is left out,
# because in a deliverable it is usually a plain distinction.
NEGATION_REVEAL = re.compile(
    r"\bnot (?:just|only|merely|simply)\b[^.;:!?]{1,80}?\bbut\b"
    r"|\b(?:is|are|was|were)(?:\s+not|n't)\s[^.;:!?]{1,60}?[.;,]\s+"
    r"(?:it|they|this|that)(?:\s+(?:is|are|was|were)|'s|'re)\s", re.I)
MANNERED = re.compile(
    r"\bearns? (?:its|their|a) (?:place|keep)\b|\bload-bearing\b"
    r"|\b(?:does|do|doing|did) (?:the|real) (?:heavy )?(?:work|lifting)\b"
    r"|\bthe move (?:that|here|is)\b|\bthe (?:real )?tell\b"
    r"|\b(?:lands|landed) (?:hard|flat|with)\b|\bthe spine\b"
    r"|\bunpack(?:s|ed|ing)?\b|\btease apart\b|\bsit with\b|\bdive (?:in|into)\b"
    r"|\bat (?:its|the) (?:core|heart)\b|\bworth (?:noting|pausing|flagging|naming)\b"
    # the maintainer on a deck: "dont use killed ... dont use 'feed' etc overdone words";
    # a reading is ruled out, and one record informs the next
    r"|\bkill(?:s|ed|ing)? (?:a|the|that|this|one) (?:reading|claim|lead|theory|hypothesis|thread|line)\b"
    r"|\bfeeds? (?:into )?the next\b", re.I)
# The hedge words the voice rule's Hard nos name on a stated fact ("Appears to", "may have", "possibly",
# "potentially"). Rare in the judged deliverables (four hits in twelve), so each goes to the judge, who
# keeps it where it states a real limit ("appears to bundle", for a file nobody opened). "may have" is
# held to "may have been", because "may have the trip's dates" is possession.
HEDGE_WORD = re.compile(
    r"\b(?:appears?|appeared|seems?|seemed) to\b|\b(?:possibly|potentially|arguably|presumably|apparently|perhaps)\b"
    r"|\b(?:may|might) have been\b|\bit is (?:possible|unclear) (?:that|whether)\b", re.I)
# A be-verb, an optional negation or adverb ("not", "never", "also", "still", "then", "-ly"), then a
# past participle (ASD-STE100 rule 3.6, active voice). The counter cannot tell a stative adjective
# ("is located") from a passive, so it is read as a rate. It counts
# the negated forms ("is not filed", "were not read") and the irregular participles a regular
# ending does not show ("was read", "is sought").
PASSIVE = re.compile(
    r"\b(?:is|are|was|were|be|been|being)\s+(?:(?:not|never|also|still|then|since|later|first|so)\s+)?"
    r"(?:[a-z]+ly\s+)?"
    r"([a-z]+ed|made|held|done|given|taken|known|shown|seen|found|sent|paid|built|sold|bought|written"
    r"|set|put|kept|told|brought|won|drawn|struck|cut|led|left|hidden|chosen|spent|lent|met|sworn"
    r"|signed|frozen|seized|withheld|granted|issued"
    r"|read|run|cast|hit|let|shut|split|spread|lost|heard|said|laid|sought|taught|caught|fought|thought"
    r"|bound|wound|dealt|felt|meant|torn|worn|born|borne|begun|broken|spoken|stolen|driven|forgotten"
    r"|undone|overridden|overruled|withdrawn|redrawn|upheld|rebuilt|misled|overseen|foreseen|undertaken"
    r"|mistaken|forbidden|forgiven|proven|woven|stricken|shaken|understood|lit|fed|shot|swept|slept"
    r"|rung|sung|sunk|flung|thrown|overthrown|blown|grown|flown|ridden|risen|beaten|eaten|gotten|become)\b",
    re.I)
# A record, number or search doing what a person does (a thing is an actor only when
# the verb states its condition or contents, so "the deed records", "the page prints" and "the
# accounts list" are active, and "the cost identifies", "the invitation settles", "the records
# establish" are agentless passives in disguise; companies and organisations are persons and act).
# Scoped to sentence-initial subjects so a person's record ("Lindqvist's filing") is not caught twice.
THING_ACTOR = re.compile(
    r"(?:^|(?<=[.;:!?]\s)|(?<=[.;:!?]\s\s))(?:[Tt]he|[Tt]his|[Tt]hat|[Tt]hese|[Tt]hose|[Ii]ts|[Ee]ach|[Ee]very|[Nn]o|[Oo]ne|[Aa]n?)\s+"
    r"(?:[a-z0-9'-]+\s+){0,3}?"
    r"(?:records?|filings?|deeds?|accounts?|registers?|reports?|pages?|lists?|listings?|ledgers?|tables?|columns?|rows?"
    r"|notices?|documents?|invitations?|costs?|numbers?|dates?|lines?|searche?s?|runs?|lots?|briefings?|annex(?:es)?"
    r"|updates?|packages?|chapters?|sections?|entries|entry|extracts?|forms?|hash(?:es)?|manifests?|copies|copy"
    r"|captions?|posts?|streams?|emails?|remarks?|statements?|figures?|totals?|absences?|zeros?|results?|data|evidence)"
    r"(?:'s\s+[a-z]+)?\s+(?:[a-z0-9',-]+\s+){0,7}?(?:(?:does|do|did|would|could|can|cannot|will|should|may|might)\s+(?:not\s+)?)?"
    r"(?:settles?|decides?|identif(?:y|ies)|answers?|establish(?:es)?|prov(?:e|es)|resolv(?:e|es)|confirms?"
    r"|contradicts?|argues?|suggests?|demonstrat(?:e|es)|determin(?:e|es)|explains?|tells?|asks?|decid(?:e|es)"
    r"|choos(?:e|es)|favours?|favors?|points? to|means?|implies|imply|reveals?|undermines?|weakens?"
    r"|strengthens?"
    # posture and life (things do not sit, stand, live, wait, want, know or see)
    r"|sits?|sat|stands?|stood|lives?|lived|waits?|waited|wants?|wanted|hides?|hid|sleeps?|slept|speaks?|spoke"
    r"|knows?|knew|sees?|saw|watch(?:es)?|looks?|hears?|heard|remembers?|believes?|thinks?|thought|struggles?"
    r"|goes|went|comes?|came|arrives?|arrived|travels?|travelled|walks?|walked|enjoys?|tries|try|tried)\b")
NOT_PARTICIPLE = frozenset({"indeed", "hundred", "kindred", "sacred", "naked", "wicked", "rugged", "ragged",
                            "red", "bed", "need", "seed", "speed", "feed", "shed", "embed", "bred"})
INLINE_QUOTE = re.compile('"[^"\\n]{1,400}"|\u201c[^\u201d\\n]{1,400}\u201d')
VOICE_LONG_WORDS = 25            # ASD-STE100 rule 6.3: a descriptive sentence of 25 words at most
VOICE_LONG_SHARE_MAX = 0.25      # a page where more than a quarter run past it reads as composed
VOICE_MIN_SENTENCES = 20         # below this a share is noise
VOICE_PASSIVE_PER_1K_MAX = 8.0   # chapter prose; the tightest three judged deliverables ran 3.3 to 6.5
VOICE_PASSIVE_MIN_WORDS = 600    # below this a rate is noise
VOICE_JOINED_PER_1K_MAX = 4.0    # ASD-STE100 rule 8.1; the judged deliverables ran 2.1 to 13.0
_LIST_LINE = re.compile(r"^(?:[-*]\s|\d+\.\s|\*\*Next records?\b)")
_PROSE_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"\[(0-9])")
# Sections where the passive is the convention and the template's fixed wording sits.
VOICE_PASSIVE_SKIP_H2 = re.compile(r"^##\s+(?:Methodology|Source ledger|Previously reported)\b", re.I)


STATUTE_CITE = re.compile(r"(?:\bLa\.\s*)?\bR\.S\.\s*\d+:\d+(?:\.\d+)?|\b\d+\s+U\.S\.C\.\s*(?:\u00a7\s*)?\d+")
STATUTE_READ_CUE = re.compile(r"\b(?:read|re-read|reread|unread|reviewed)\b", re.I)
H3_LINE = re.compile(r"^###\s+(.+?)\s*$")
CHAPTER_LINE = re.compile(r"^##\s+(\d{2})\s+(.+?)\s*$")
ANNEX_LINE = re.compile(r"^##\s+Annex\s+[A-Z]:\s+\S")
# "Figure 3", "Figures 1, 2 and 3", "Figures 1 to 3", "Figures 6-8", "Figures 1 through 4"
FIG_REF = re.compile(r"\bfigures?\s+(\d+(?:\s*(?:,|and|to|through|-)\s*\d+)*)", re.I)
_BOLD = re.compile(r"\*\*(.+?)\*\*")

# --- the deliverable architecture --------------------------
# Adopted from the maintainer's second read of a partner's report: the labels are defined before
# their first use; a decision layer ("## What matters", three to six bold findings, each
# wearing a chip and naming the chapter that carries it) stands before the evidence layer;
# a `<!-- contents -->` mark renders a contents page from the render; an exhibit carries the
# record (an image, or an EXHIBIT N heading over a quoted excerpt) with why it matters, what
# it establishes, what it does not, and its source; cross-references resolve; a chronology
# table reads in date order. These lints fire only on a stamped document (a meta line), so
# a legacy memo owes nothing, and only where the construct exists.
CHIP = re.compile(r"\[(Primary|Secondary|Inferred|Lead|Summary)\b[^\]]*\]")
LEGEND_LINE = re.compile(r"^\s*(?:\*\*)?(?:Source labels\b|How to read\b)|\[Primary\]\s+means", re.I)
CONTENTS_MARK = re.compile(r"^\s*<!--\s*contents\s*-->\s*$")
# `<!-- pagebreak -->`: the author's page break, where the next section opens a page of its own (as when
# chapter 01 opens page two; each annex and the ledger open their own page)
PAGEBREAK_MARK = re.compile(r"^\s*<!--\s*pagebreak\s*-->\s*$", re.I)
EXHIBIT_MARK = re.compile(r"^\s*<!--\s*exhibit\s*-->\s*$")
EXHIBIT_IMAGE = re.compile(r"^!\[\s*EXHIBIT(?:\s+(\d+))?\s*[:.]?\s*(.*?)\s*\]\(\s*(.+?)\s*\)\s*$", re.I)
EXHIBIT_HEAD = re.compile(r"^EXHIBIT(?:\s+(\d+))?\s*[:.]\s*(.+?)\s*$", re.I)
QUOTE_LINE = re.compile(r"^>\s?(.*)$")
EXHIBIT_LABELS = ("why it matters", "establishes", "does not establish", "source")
EXHIBIT_LABEL_LINE = re.compile(
    r"^\s*(?:\*\*)?(why it matters|does not establish|establishes|source)\s*(?::\s*\*\*|\*\*\s*:|:)\s*(.*)$", re.I)
SOURCE_ID = re.compile(r"\bS\d{3,5}\b")
WHAT_MATTERS_H2 = re.compile(r"^(what matters|key findings)$", re.I)
NUMBERED_LINE = re.compile(r"^(\d{1,2})\.\s+(.*)$")
CHAPTER_REF = re.compile(r"\bchapters?\s+(\d{2})\b", re.I)
EXHIBIT_REF = re.compile(r"\bexhibits?\s+(\d+(?:\s*(?:,|and|to|through|-)\s*\d+)*)", re.I)
NEXT_RECORDS_TITLE = re.compile(
    r"open question|next record|what to pull|what remains|still unknown|records? to obtain|where to look|which record", re.I)
QUALIFICATION_CUE = re.compile(r"\b(not established|does not establish|not yet established)\b", re.I)
NEXT_RECORD_CUE = re.compile(r"\bnext records?\b", re.I)
CHRONO_HEADS = ("date", "when")
MONEY_VALUE = re.compile(r"^[$\u20ac\u00a3]")
# A money tile's scope line names how the number was arrived at (the Figure 4 caption lesson:
# known, estimated, or missing, and the direction the gap pushes the total).
PROVENANCE_WORDS = ("declared", "observed", "confirmed", "recorded", "estimated", "imputed", "face value",
                    "of which", "contract", "paid", "obligated", "apportioned", "reported", "committed",
                    "awarded", "disclosed", "known", "invoiced", "collected", "budgeted", "appropriated",
                    "per the", "as filed", "as stated")
ACRONYM = re.compile(r"\b[A-Z]{3,6}\b")
ACRONYM_DEFINED = re.compile(r"\(([A-Z]{3,6})(?:'s|s)?\)")
ACRONYM_ALLOW = frozenset({"PDF", "USA", "LLC", "LLP", "INC", "LTD", "PLLC", "ISO", "URL", "HTML", "CSV", "JSON",
                           "API", "PAC", "GOP", "CEO", "CFO", "COO", "FAQ", "SHA", "USD", "EUR", "GBP", "HTTP",
                           "HTTPS", "FIGURE", "EXHIBIT", "CONTENTS", "TABLE", "PAGE", "NOTE"})
ROMAN = re.compile(r"^[IVXLCM]+$")
# Latin-1 and Latin Extended-A letters, the multiplication and division signs left out, so a
# Turkish, Polish or Czech name is a name token.
NAME_TOKEN = re.compile(r"[A-Z\u00c0-\u00d6\u00d8-\u00de\u0100-\u017f]"
                        r"[a-z\u00df-\u00f6\u00f8-\u00ff\u0100-\u017f]{4,}")
SENTENCE_STARTERS = ".!?:;|*>-#([\"\u201c'\u2018"
ADVERSE_CUE = re.compile(
    r"\b(alleg\w*|indict\w*|charged with|convict\w*|sanctioned|accused|sued|pleaded guilty|guilty plea|"
    r"under investigation|forfeiture|bribery|money laundering|misconduct)\b", re.I)
RESPONSE_CUE = re.compile(
    r"\b(denies|denied|deny|disputes?|disputed|did not respond|has not responded|have not responded|no response|"
    r"not answered|declined to comment|declined comment|could not be reached|maintains? (?:his|her|their|its) innocence|"
    r"comment was (?:not )?sought|sought comment|request for comment|response received|said in a statement|"
    r"statement in response|rejects? the allegation|no comment)\b", re.I)

# --- the handoff gate (lt-prepublication-review) ---
# Three closing-section obligations a package owes the partner, from the Reporters Committee
# pre-publication review guide adapted to a desk that hands packages to newsrooms rather than
# publishing them. All warn class: they surface to the judge and to the human and never refuse a
# build, because a gate that blocks a send on a missing sentence gets routed around the first
# time it is wrong.
#
# The desk's OWN comment posture, as its own sentence: who was approached and what came back, or
# that no one was and the request is the newsroom's. RESPONSE_CUE above is satisfied by a third
# party's denial quoted in a chapter; this is not. Briefing 3 carried the line in the last third
# of a methodology paragraph, behind eleven other sentences, and it is the most consequential
# legal line in the package.
COMMENT_POSTURE = re.compile(
    r"\b(?:sought|seeking|requested|request(?:s|ed)? for|asked for|approached|wrote to|put (?:the )?questions?)\b"
    r"[^.;]{0,90}?\bcomment\b"
    r"|\bcomment\b[^.;]{0,70}?\b(?:was|were|is|are)\s+(?:not\s+)?(?:sought|requested|put)\b"
    r"|\bright of reply\b", re.I)
# Rights in anything reproduced: a frame, a photograph, a map, a document image, a chart. Fair use
# is a defense raised afterward, not a permission granted in advance, so the partner's picture desk
# needs to know there is something to clear, or that there is not.
RIGHTS_CUE = re.compile(
    r"\b(copyright|rights? (?:in|to|over|holder|are held|remain|rest)|licen[cs]\w+|public domain|"
    r"fair use|rights clearance|clear(?:s|ed|ing|ance)?[^.;]{0,30}\brights\b|permission of|"
    r"credit(?:ed)? to)\b", re.I)
# A record that did not come from its public custodian by an ordinary request. Newsgathering
# conduct is judged on the conduct, not on what was published, so it does not transfer to the
# partner and the partner cannot assess what it cannot see.
CAPTURE_CUE = re.compile(
    r"\b(downloaded|scrap(?:ed|ing)|mirrored|captur(?:ed|e) (?:the |from )|frame grabs?|screen ?(?:shot|grab)\w*|"
    r"extracted from the (?:video|footage|stream|recording)|"
    r"(?:read|retrieved|obtained|held) through (?:an? |the )?(?:archive|mirror|cache)|wayback machine|"
    r"a source (?:supplied|provided|handed)|supplied by a source|leaked)\b", re.I)
# Deliberately NOT satisfied by "read through September 10, 2026": a date cutoff is not a route,
# and the boilerplate first sentence of every methodology would otherwise clear the lint.
ROUTE_CUE = re.compile(
    r"\b(fetched from|retrieved from|obtained (?:from|by|through)|acquired (?:as|from|at)|"
    r"downloaded from|as posted|custodians?|terms of (?:service|use)|no credential|"
    r"without credentials|nothing was (?:scraped|bypassed)|under its own name)\b"
    # a record the partner or a named party handed over says so in those words, which is
    # a route (a source annex: "the outlet shared six records")
    r"|\b(?:shared|supplied|provided|furnished|handed)\b[^.;]{0,60}?"
    r"\b(?:records?|scans?|documents?|files?|copies|copy|folder|materials?|instruments?)\b"
    r"|\b(?:records?|scans?|documents?|files?|copies|copy|materials?|instruments?)\b[^.;]{0,60}?"
    r"\bwere (?:shared|supplied|provided|furnished|handed)\b", re.I)

_EXTRA_DATE_FORMATS = ("%B %Y", "%b %Y", "%Y", "%B %d %Y", "%b %d %Y", "%m/%d/%Y", "%Y-%m")

# --- the dark-field register --------------------------------------
# The maintainer's brainstorm on a report's tonal fields, adopted as a rule with a frequency
# budget: a
# `<!-- band: dark -->` ... `<!-- /band -->` block renders as a dark field, and a dark field
# means orientation (the cover plinth, before the legend and every section) or synthesis (the
# What-matters closer; the closing chapter's opener), never decoration. The evidence lives on
# paper: no figure, exhibit, table or heading inside a field. Budget: two fields for any
# document (orientation and synthesis), a third from eight chapters, never more; the render QA
# reads the dark fraction of every page back and holds the same budget by page count.
BAND_OPEN = re.compile(r"^\s*<!--\s*band:\s*dark\s*-->\s*$", re.I)
BAND_CLOSE = re.compile(r"^\s*<!--\s*/band\s*-->\s*$", re.I)
BAND_POSITIONS = ("cover", "what_matters", "closing")
BAND_MAX = 3
# The owner's verbatim block: text the maintainer supplies goes in as written (the editorial-judge
# skill, "Supplied text is verbatim"), and when a lint cannot take it the tool changes, not the text.
# `<!-- verbatim -->` ... `<!-- /verbatim -->` marks it. The voice warns (prose tells, process and
# revision narration, a long sentence, a front-page hedge) skip it, prose_scan skips it and the judge
# proposes no edit inside it; fail-class lints still read it, and the renderer drops the two marks.
VERBATIM_OPEN = re.compile(r"^\s*<!--\s*verbatim\s*-->\s*$", re.I)
VERBATIM_CLOSE = re.compile(r"^\s*<!--\s*/verbatim\s*-->\s*$", re.I)


def verbatim_lines(lines: List[str]) -> Set[int]:
    """1-based numbers of the marks and every line between an open mark and its close. An open
    mark with no close runs to the end, which `verbatim_blocks` refuses."""
    out: Set[int] = set()
    inside = False
    for n, ln in enumerate(lines, 1):
        if VERBATIM_OPEN.match(ln):
            inside = True
        if inside:
            out.add(n)
        if VERBATIM_CLOSE.match(ln):
            out.add(n)
            inside = False
    return out


# The handoff never says what a newsroom may publish ("be leery of saying
# 'publishable now'; language should be qualified; don't directly mention 'publish'"). The record
# supports; the newsroom decides. Read over the decision layer: What matters through Reporting value.
# The past tense reports what an outlet did ("the weekly published it on March 3", the front of one
# briefing's third version) and is not a handoff; "can be published" still is.
HANDOFF_CUE = re.compile(r"\b(publish(?!ed\b)\w*|(?:can|could|may|might|should|will|would)\s+(?:now\s+|safely\s+)?be\s+"
                         r"published|safe to (?:say|run|print|report|use)|ready to (?:run|print|publish)|cleared for)\b", re.I)
REPORTING_VALUE_H2 = re.compile(r"^reporting value$", re.I)
BAND_BASE = 2            # orientation (the cover plinth) and synthesis (one band), for any document
BAND_THIRD_AT = 8        # chapters from which a third field is allowed
GROUNDS = ("white", "paper")

# --- the template critique ------------------------------
# The third read of the template, over a four-page briefing: a reporter
# answers four questions from any Latent Trace document (what did you find, how do you know,
# what does it not establish, what should I do next), and every rule below serves one. The
# cover's slots carry substance before research volume (a record-base tile never leads and
# never multiplies; two to four tiles), the dek is the one-sentence finding (records show X),
# the findings page carries at most three findings each dominated by
# its proposition (the provenance is one short line), the closer is the bottom line (what the
# record establishes), every finding chapter says why it matters, the cautions
# read as what-not-to-conclude lines, and the source ledger names what each source establishes
# and holds every id an exhibit cites. All warn class: the judge rules, the build never refuses
# on a critique rule. The renderer shares RECORD_BASE (the quiet tile), STATUS_LEADIN (the
# status block) and CAUTIONS_H2 (the side section), so both read one grammar.
RECORD_BASE = re.compile(r"\b(reviewed|examined|consulted|searched|analy[sz]ed|read|cited|held)\b"
                         r"|\b(evidence base|record base|source base|sources)\b", re.I)
TILE_MIN, TILE_MAX = 2, 4
WHAT_MATTERS_MAX = 3
FINDING_SUPPORT_MAX_WORDS = 24
STATUS_LEADIN = re.compile(r"\*\*(Why it matters|Established|Observed|Inferred|Not established|Next record):\*\*\s*", re.I)
# A report does not hedge up front; a limit goes at the end. The dek and the bottom line owe a finding and no unresolved
# clause (records show X; Y remains unresolved), which would put a limit into the two most-read
# sentences of every package. A gap belongs there when the gap is the finding (money no public
# filing can trace); it is not required. FRONT_HEDGE holds the
# constructions struck from one case's front pages that day, each of which described an
# absence as the desk's own shortfall; the fix is the subject's non-disclosure stated plainly, or
# the limit moved to What not to conclude. It reads the front pages only, because a chapter's
# Not established line is where a limit binds.
FRONT_HEDGE = re.compile(
    r"\bthe records?(?: reviewed| held| in hand| we hold| we reviewed| examined)? (?:do|does|did) not "
    r"(?:show|establish|reveal|identify)\b"
    r"|\bnot (?:yet )?established (?:in|by|from) the records?\b"
    r"|\b(?:is|are|was|were) not (?:yet )?established\b|\b(?:has|have) not (?:yet )?been established\b"
    r"|\bestablish(?:es|ed)? (?:at least one|most of)\b"
    r"|\bit is (?:possible|not possible|unclear|not clear) (?:to|that|whether)\b"
    r"|\b(?:appears?|appeared|seems?|seemed) (?:to\b|legal\b|lawful\b)"
    r"|\b(?:we|the desk) (?:could not|cannot|was unable to|were unable to) (?:establish|confirm|determine|verify)\b",
    re.I)
WHY_LEADIN = re.compile(r"\*\*Why it matters:\*\*", re.I)
ESTABLISHED_CUE = re.compile(
    r"\b(shows?|showed|establish(?:es|ed)?|records?|recorded|signed|awarded|carr(?:y|ies)|names?|named|lists?|listed|"
    r"paid|filed|holds?|held|documents?|documented|confirms?|states?|on the record)\b", re.I)
GAP_CUE = re.compile(
    r"\b(not|no|none|nothing|remains?|unresolved|unknown|unclear|unanswered|unsettled|open questions?|"
    r"leaves? open|still open|has yet to|have yet to)\b", re.I)
CAUTIONS_H2 = re.compile(r"^(what not to conclude|landmines|cautions|evidentiary limits|evidence boundaries)$", re.I)
NEGATION_CUE = re.compile(
    r"\b(does not (?:establish|show|prove|mean|settle|identify|make)|do not (?:establish|show|prove)|"
    r"is not (?:evidence|proof) of|are not evidence of|not (?:in itself|by itself|alone|on its own)|"
    r"establishes nothing|proves nothing)\b", re.I)
CLAIM_COLUMN = re.compile(r"establish|claim", re.I)

# A forward-looking number owes its condition in the same paragraph (teardown rec G/N:
# a projection that assumed a volume the report's own thesis said had collapsed).
FORECAST_CUE = re.compile(
    r"\b(could (?:see|reach|hit|total|exceed)|projected|projections?|on track to|"
    r"expected to (?:reach|hit|total|exceed|grow)|we estimate|will (?:reach|hit|exceed|total)|"
    r"forecasts?)\b", re.I)
CONDITION_CUE = re.compile(
    r"\b(if|assum\w*|range|between|scenario|provided that|unless|depending on)\b", re.I)
NUMBER = re.compile(r"\$?\d[\d,.]*\s*(?:[MBK]\b|million|billion|thousand|%)?")

# A figure subtitle names its population: at least one of these appears (warn class).
SCOPE_WORDS = ("only", "exclud", "includ", "counting", "each ", "per ", "as of", "through",
               "between", "since", "until", "before", "after", "within", "subset",
               "limited to", "restricted to", "indexed by")

# Partner-facing register (warn class; the maintainer's plain-language rule): the words
# that narrate the research machinery instead of the record, and the promises a partner
# never agreed to. Both are reported for the editor, never blocking.
PROCESS_NARRATION = re.compile(
    r"\b(receipts|resolves? to|the map (?:assigns|leaves open)|our route|connectors?|"
    r"drill-?downs?|crosswalks?|chain of custody|travels? with|shipped|ours to (?:run|send)|"
    r"scoped zeros?|fifteen words|audit log|"
    # the correction-pass vocabulary one report shipped and had to scrub by hand (its retro)
    r"(?:exact-name|name|the) gate|(?:match|review) band|capped at review|read afterward|"
    r"for this version|page-not-found|single survivors?|fuzzy (?:path|match(?:es)?|candidates?)|"
    r"from this lane|canonical|at the keyboard|search summar(?:y|ies)|spreadsheet library|"
    r"browser session|subagents?|worktrees?|UTC|v(?:ersion )?\d+\.\d+|"
    # the package described as a graph: struck for "map" eight times in one briefing's judge
    # rounds, the first proposal tools/loops/findings_mine.py surfaced
    r"as (?:a|one|a single) graph|part [a-z]'s graph)\b", re.I)
# A negative about a named party or record ("matches no registered entity") is a claim about
# the whole record; each one is surfaced so the search and the near-name reads get stated.
NEGATIVE_CLAIM = re.compile(
    r"\b(match(?:es|ed)? no(?: registered entity)?\b|no registered entity|do(?:es)? not correspond to|"
    r"no record (?:of|for|in)\b|not (?:listed|found|present) in (?:\w+ ){0,3}?(?:registry|register|index|database|records?)\b|"
    r"none (?:is|was|were|are) (?:found|filed|listed|returned)|returned no (?:records?|results?|match(?:es)?)|"
    r"no (?:results?|match(?:es)?) (?:for|on|in)\b)", re.I)
# A negative from a court or registry search owes the portal's matching rule: one
# state's court portal matches a business name exactly, so "Acme Homes" returned no results
# while "Acme Homes Inc" returned a case. Without the rule the zero reads as
# an absence in the world when it is a zero for one string.
COURT_SEARCH_CUE = re.compile(
    r"\b(courts?|e-?courts?|dockets?|portals?|registry|register|registers|registries|"
    r"secretary of state|case (?:look-?up|search)|re:Search)\b", re.I)
MATCH_RULE_CUE = re.compile(
    r"\b(exact(?:[- ]match\w*)?|exactly|starts?[- ]with|starting with|begins? with|contains?|containing|"
    r"matching rule|match rule|partial[- ]match\w*|token[- ]match\w*|fuzzy|substring|wildcard)\b", re.I)
PROMISE_CUE = re.compile(
    r"\b(we will|we'll|we would be glad to|on request|same day|send you)\b", re.I)
# A delivered document reads in final form: it never narrates
# its own revision history ("a partial transcript", "supplied on September 23", "the earlier
# version").
REVISION_NARRATION = re.compile(
    r"\b(partial transcripts?|breaks? off (?:mid-sentence|before)|supplied (?:on|to Latent Trace) "
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December)|"
    r"newly (?:supplied|obtained|received)|now (?:that we have|in hand)|earlier (?:version|draft|transcripts?|files?)|"
    r"(?:this|the latest|the last) (?:revision|round)|in the transcribed portion)\b", re.I)
# A cover cell is for the reader's story, not the lab's: checksums, byte counts and text captures
# belong in the annex body (the maintainer on the annex cover: "who cares about this? ... I don't
# need a machine checker number for him").
TILE_PROCESS_TERM = re.compile(
    r"\b(checksums?|SHA-?256|hash(?:es)?|bytes?|byte for byte|OCR|optical character|text captures?|"
    r"typed out|registry|machine[- ]read\w*|fingerprints?)\b", re.I)
# A commitment on the cover carries its "by when" (on a cover that set two job counts side by side with no date on either): a tile about jobs, payments or targets names a year, a date or a trigger.
TILE_COMMITMENT = re.compile(r"\b(jobs?|hires?|employ\w*|targets?|payments?|due|owed|invest\w*|deadline)\b", re.I)
TIME_ANCHOR = re.compile(
    r"\b(?:19|20)\d\d\b|\bYear \d+\b|\b(?:by|after|before|within|until|since|from|through|at any time|"
    r"per year|a year|each year|annual(?:ly)?|months?|days?|weeks?|years?|no date|undated)\b", re.I)
# The next-records agenda (the house style): numbered, ranked by how far each record
# would move the story, and every item names who holds it.
CUSTODIAN_CUE = re.compile(
    r"\b(custodians?|held by|holds? (?:it|them)|in (?:the )?(?:hands|files?) of|request(?:ed)? from|"
    r"(?:from|through|at) the [\w' -]{0,40}?(?:register|docket|office|agent|clerk|authority|board|jury|sheriff)|"
    r"\w+'s (?:[\w-]+ ){0,3}(?:file|files|register|docket|records?|minutes|schedule|agreement))\b", re.I)

_DATE_FORMATS = ("%Y-%m-%d", "%d %B %Y", "%B %d, %Y", "%d %b %Y", "%b %d, %Y")

WARN_LINTS = frozenset({"figure_scope_words", "figure_data_links",
                        "projection_conditions", "chapter_claims",
                        "process_narration", "unagreed_promises", "source_row_links",
                        "tile_text_length", "adds_text_length", "negative_claims",
                        "permission_by_silence",
                        # the deliverable architecture
                        "decision_layer", "chapter_questions", "next_records", "chapter_blocks",
                        "tile_money_provenance", "acronyms", "name_variants", "right_of_reply",
                        "legend_inoculation", "legend_placement", "chronology_dates", "self_reference",
                        # the dark-field register
                        "band_budget", "tile_repeat",
                        # the handoff language
                        "handoff_language",
                        # the template critique
                        "tile_roles", "dek_finding", "finding_support", "bottom_line", "cautions", "ledger",
                        # the front-page hedge
                        "front_hedge",
                        # the reader's pass
                        "sentence_length", "leadin_case",
                        # one report's retro
                        "statutes_read", "statutes_sourced", "prose_tells",
                        # the handoff gate
                        "comment_status", "exhibit_rights", "acquisition_route",
                        # one report's retro and house style
                        "revision_narration", "tile_process_terms", "tile_timeframe", "next_records_ranked",
                        # the conference lessons, leg B.5: a run failure is never an absence
                        "limit_vs_failure",
                        # the conference lessons, leg A.2: what was already public, and by whom
                        "prior_coverage",
                        # a conference session: a mention count is not a tie
                        "mention_counts",
                        # the voice check
                        "voice_tells", "voice_register", "limit_repeats",
                        # the partner register and the control bound
                        "partner_register", "control_absence",
                        # ids printed with no custodian receipt beside them
                        "identifiers_unreceipted",
                        # a computed money figure with no derived sidecar row
                        "derived_unrecorded",
                        # a mention count with no counts sidecar row
                        "counts_unrecorded",
                        # a mixed figure printed in the body without its split
                        "derived_state_split_body",
                        # the published / earlier / new sentence recurring
                        "front_history_repeats",
                        # the ledger's promised columns, a count against its chip's range
                        "ledger_promise", "count_range"})
WARN_LINT_KINDS = ("figure_subtitle_no_scope", "figure_no_data_link",
                   "projection_without_condition", "chapter_no_claim_heading",
                   "process_narration", "promise_phrase", "source_row_unlinked",
                   "tile_label_long", "tile_scope_long", "negative_claim",
                   "adds_count_off", "adds_label_long", "adds_text_long", "adds_category_long",
                   "no_decision_layer", "what_matters_count", "chapter_title_not_question",
                   "no_next_records_chapter", "chapter_no_qualification", "chapter_no_next_record",
                   "tile_money_no_provenance", "acronym_undefined", "name_variant", "name_near_variant",
                   "right_of_reply_absent", "legend_no_inoculation", "legend_after_chips", "self_reference",
                   "chronology_row_undated", "prior_coverage_no_verdict",
                   "band_over_budget", "tile_value_in_findings", "handoff_publish_word",
                   "tile_count_off", "tile_record_base_first", "tile_record_base_many", "dek_not_a_finding",
                   "finding_support_long", "bottom_line_missing", "bottom_line_shape", "chapter_no_why",
                   "cautions_missing", "cautions_no_negation", "ledger_missing", "ledger_no_claim_column",
                   "ledger_id_missing",
                   "comment_status_absent", "exhibit_rights_absent", "acquisition_route_absent",
                   "revision_narration", "tile_process_term", "tile_no_timeframe",
                   "next_records_unranked", "next_record_no_custodian",
                   "failure_as_absence", "absence_no_search",
                   "prior_coverage_missing", "prior_coverage_shape", "prior_coverage_novel",
                   "mention_count_bare",
                   "front_hedge",
                   # the court-access cards: a zero from a court or registry search names its matching rule
                   "negative_claim_rule",
                   # the voice check
                   "negation_reveal", "mannered", "hedge_word", "voice_long_share", "voice_passive", "voice_joined",
                   "limit_repeated",
                   # the partner register and the control bound
                   "first_person", "reader_imperative", "desk_commitment", "newsroom_holdings", "desk_translation",
                   "control_absence",
                   # a mixed figure printed in the body without its split
                   "derived_state_split_body",
                   "front_history_repeated",
                   "ledger_promise", "count_range")
# A tile's label is the caption over a hero figure and its scope line the sentence beneath
# (tools/lt_doc_pdf.py::tile_band); past these lengths the caption outgrows the numeral.
TILE_LABEL_MAX_WORDS = 5
TILE_SCOPE_MAX_WORDS = 24
# An adds cell is a label over one sentence (tools/lt_doc_pdf.py::adds_band). The editorial cover
# band: three things the package adds, not four counts of the work done.
ADDS_MIN, ADDS_MAX = 2, 4
ADDS_LABEL_MAX_WORDS = 5     # a cell's label is the fact, not the topic, so it earns a short headline
ADDS_TEXT_MAX_WORDS = 30
ADDS_CATEGORY_MAX_WORDS = 2   # the subject word over the finding: BANKING, INTRODUCTION, U.S. FOOTPRINT


@dataclass
class Tile:
    value: str
    label: str
    scope: str
    line: int


@dataclass
class Add:
    """One cell of an adds strip: an optional category, the finding, and one sentence qualifying it.
    Subject, then new fact, then what it does not carry (the maintainer's cover mockup)."""
    label: str
    text: str
    line: int
    category: str = ""


@dataclass
class Figure:
    number: Optional[int]
    title: str
    path: str
    subtitle: Optional[str]
    data_anchor: Optional[str]
    data_url: Optional[str]
    line: int


@dataclass
class Chapter:
    number: str
    title: str
    line: int
    has_claim: bool = False


@dataclass
class Exhibit:
    number: Optional[int]
    title: str
    path: Optional[str]            # the image form
    excerpt: Optional[str]         # the quoted form
    lines: Dict[str, str]          # why it matters / establishes / does not establish / source
    line: int
    shape_ok: bool = True
    subtitle: Optional[str] = None


@dataclass
class Finding:
    number: int
    text: str
    line: int
    chapters: Set[str] = field(default_factory=set)


@dataclass
class WhatMatters:
    line: int
    items: List[Finding] = field(default_factory=list)


@dataclass
class Band:
    """A `<!-- band: dark -->` ... `<!-- /band -->` block: the dark field."""
    open_line: int
    close_line: Optional[int] = None
    position: Optional[str] = None      # cover / what_matters / closing, or None when misplaced


@dataclass
class Doc:
    meta: Dict[str, str] = field(default_factory=dict)
    meta_line: Optional[int] = None
    standard: bool = False                                     # a meta line: built to the standard
    source_lines: List[str] = field(default_factory=list)
    legend_line: Optional[int] = None
    legend_inoculated: bool = False
    chip_lines: List[int] = field(default_factory=list)       # chips outside the legend paragraph
    contents_line: Optional[int] = None
    what_matters: Optional[WhatMatters] = None
    exhibits: List[Exhibit] = field(default_factory=list)
    bands: List[Band] = field(default_factory=list)            # the dark fields, in order
    band_faults: List[Tuple[str, str]] = field(default_factory=list)
    h2_lines: List[int] = field(default_factory=list)          # every `## ` line; the first is the title
    tile_ranges: List[Tuple[int, int]] = field(default_factory=list)   # (mark line, next line) per band
    tiles: List[List[Tile]] = field(default_factory=list)      # one list per band
    tile_faults: List[Tuple[str, str]] = field(default_factory=list)
    adds_ranges: List[Tuple[int, int]] = field(default_factory=list)   # (mark line, next line) per strip
    adds: List[List[Add]] = field(default_factory=list)        # one list per strip
    adds_faults: List[Tuple[str, str]] = field(default_factory=list)
    figures: List[Figure] = field(default_factory=list)
    chapters: List[Chapter] = field(default_factory=list)
    has_methods: bool = False
    methods_text: str = ""
    body: str = ""                                             # minus meta + tile blocks
    paragraphs: List[str] = field(default_factory=list)
    dek: Optional[str] = None                                  # the italic line between the title and the meta line
    dek_line: Optional[int] = None
    verbatim: Set[int] = field(default_factory=set)            # body lines inside an owner's verbatim block
    verbatim_source: Set[int] = field(default_factory=set)     # the same, numbered as source lines


# --- shared readers (the renderer walks lines with these, so both see one grammar) ---

def strip_bold(s: str) -> str:
    return _BOLD.sub(r"\1", s).strip()


def parse_meta(spec: str) -> Dict[str, str]:
    """'label=BRIEFING; series=The Harbor Street Case; number=1' -> dict (values keep spaces)."""
    out = {}
    for part in spec.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip().lower()] = v.strip()
    return out


def parse_date(s: str) -> Optional[date]:
    s = s.strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def format_date(iso: str) -> str:
    """'2026-09-04' -> '4 September 2026' (falls back to the input when not ISO)."""
    d = parse_date(iso)
    return f"{d.day} {d.strftime('%B %Y')}" if d else iso


def read_table_rows(lines: List[str], i: int) -> Tuple[List[List[str]], int]:
    """Consecutive '|' rows from lines[i] (separator rows dropped); returns rows and
    the index of the first line past the table."""
    rows = []
    while i < len(lines) and TABLE_ROW.match(lines[i]):
        cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
        if not all(set(c) <= set("- :") for c in cells):
            rows.append(cells)
        i += 1
    return rows, i


def read_tiles_block(lines: List[str], i: int) -> Tuple[List[Tile], int, List[Tuple[str, str]]]:
    """From the `<!-- tiles -->` mark at lines[i]: the tiles, the next index, faults."""
    mark = i
    i += 1
    while i < len(lines) and not lines[i].strip():
        i += 1
    rows, j = read_table_rows(lines, i)
    faults: List[Tuple[str, str]] = []
    if not rows:
        faults.append(("tile_shape", f"L{mark + 1}: no table follows the tiles mark"))
        return [], i, faults
    if len(rows) != 3 or len({len(r) for r in rows}) != 1:
        faults.append(("tile_shape",
                       f"L{i + 1}: {len(rows)} row(s); a band is values / labels / scopes"))
        return [], j, faults
    tiles = [Tile(strip_bold(v), strip_bold(l), strip_bold(s), i + 1)
             for v, l, s in zip(*rows)]
    return tiles, j, faults


def read_adds_block(lines: List[str], i: int) -> Tuple[List[Add], int, List[Tuple[str, str]]]:
    """From the `<!-- adds -->` mark at lines[i]: the adds, the next index, faults. The strip is a
    two-row table, labels over lines: the editorial form of the cover band, which carries what the
    package adds rather than how much of it there is."""
    mark = i
    i += 1
    while i < len(lines) and not lines[i].strip():
        i += 1
    rows, j = read_table_rows(lines, i)
    faults: List[Tuple[str, str]] = []
    if not rows:
        faults.append(("adds_shape", f"L{mark + 1}: no table follows the adds mark"))
        return [], i, faults
    if len(rows) not in (2, 3) or len({len(r) for r in rows}) != 1:
        faults.append(("adds_shape",
                       f"L{i + 1}: {len(rows)} row(s); an adds strip is labels / lines, "
                       "or categories / labels / lines"))
        return [], j, faults
    if len(rows) == 3:
        adds = [Add(strip_bold(lab), strip_bold(txt), i + 1, category=strip_bold(cat))
                for cat, lab, txt in zip(*rows)]
    else:
        adds = [Add(strip_bold(lab), strip_bold(txt), i + 1) for lab, txt in zip(*rows)]
    return adds, j, faults


def read_figure_block(lines: List[str], i: int) -> Tuple[Figure, int]:
    """From the image line at lines[i]: the figure with its subtitle and data line
    (each optional, blank lines allowed between), and the next index."""
    ln = lines[i].rstrip()
    m = FIGURE_LINE.match(ln)
    if m:
        fig = Figure(int(m.group(1)), m.group(2).strip(), m.group(3).strip(),
                     None, None, None, i + 1)
    else:
        a = IMAGE_LINE.match(ln)
        fig = Figure(None, (a.group(1) if a else "").strip(), (a.group(2) if a else "").strip(),
                     None, None, None, i + 1)
    j = i + 1
    while j < len(lines) and not lines[j].strip():
        j += 1
    if j < len(lines):
        s = SUBTITLE_LINE.match(lines[j].rstrip())
        if s:
            fig.subtitle = s.group(1).strip()
            j += 1
            while j < len(lines) and not lines[j].strip():
                j += 1
    if j < len(lines):
        d = DATA_LINE.match(lines[j].rstrip())
        if d:
            fig.data_anchor, fig.data_url = d.group(1).strip(), d.group(2).strip()
            j += 1
    return fig, j


def read_exhibit_block(lines: List[str], i: int) -> Tuple[Exhibit, int]:
    """From the `<!-- exhibit -->` mark (or a bare EXHIBIT image line) at lines[i]: the exhibit
    with its artifact (an image line, or an `EXHIBIT N: title` heading over `> ` quoted lines),
    an optional italic subtitle, and the four labeled lines; returns it and the next index."""
    start = i
    j = i
    if EXHIBIT_MARK.match(lines[i].rstrip()):
        j = i + 1
        while j < len(lines) and not lines[j].strip():
            j += 1
    ex = Exhibit(None, "", None, None, {}, start + 1, shape_ok=False)
    if j < len(lines):
        ln = lines[j].rstrip()
        m = EXHIBIT_IMAGE.match(ln)
        h = EXHIBIT_HEAD.match(ln)
        if m:
            ex.number = int(m.group(1)) if m.group(1) else None
            ex.title, ex.path, ex.shape_ok = m.group(2).strip(), m.group(3).strip(), True
            j += 1
        elif h:
            ex.number = int(h.group(1)) if h.group(1) else None
            ex.title = h.group(2).strip()
            j += 1
            quoted = []
            while j < len(lines) and QUOTE_LINE.match(lines[j].rstrip()):
                quoted.append(QUOTE_LINE.match(lines[j].rstrip()).group(1).strip())
                j += 1
            ex.excerpt = " ".join(q for q in quoted if q) if quoted else None
            ex.shape_ok = bool(quoted)
    if not ex.shape_ok:
        return ex, (start + 1)
    k = j
    while k < len(lines) and not lines[k].strip():
        k += 1
    if k < len(lines):
        sub = SUBTITLE_LINE.match(lines[k].rstrip())
        if sub:
            ex.subtitle = sub.group(1).strip()
            j = k + 1
    while True:
        k = j
        while k < len(lines) and not lines[k].strip():
            k += 1
        if k >= len(lines):
            break
        lab = EXHIBIT_LABEL_LINE.match(lines[k].rstrip())
        if not lab:
            break
        ex.lines[lab.group(1).lower()] = lab.group(2).strip()
        j = k + 1
    return ex, j


def parse(text: str) -> Doc:
    lines = text.split("\n")
    doc = Doc()
    doc.source_lines = lines
    body: List[str] = []
    methods: List[str] = []
    in_methods = False
    in_legend = False
    in_what_matters = False
    current: Optional[Chapter] = None
    item: Optional[Finding] = None
    band: Optional[Band] = None

    def note_chips(a: int, b: int) -> None:
        for n in range(a, b):
            if CHIP.search(lines[n]):
                doc.chip_lines.append(n + 1)

    i = 0
    while i < len(lines):
        ln = lines[i].rstrip()
        m = META_LINE.match(ln)
        if m:
            doc.meta.update(parse_meta(m.group(1)))
            doc.meta_line = i + 1
            i += 1
            continue
        if TILES_MARK.match(ln):
            mark = i
            tiles, i, faults = read_tiles_block(lines, i)
            doc.tile_ranges.append((mark + 1, i + 1))
            doc.tile_faults.extend(faults)
            if tiles:
                doc.tiles.append(tiles)
            continue
        if ADDS_MARK.match(ln):
            mark = i
            adds, i, faults = read_adds_block(lines, i)
            doc.adds_ranges.append((mark + 1, i + 1))
            doc.adds_faults.extend(faults)
            if adds:
                doc.adds.append(adds)
            continue
        if BAND_OPEN.match(ln):
            if band is not None:
                doc.band_faults.append(("band_nested", f"L{i + 1}: a band opens inside the band at L{band.open_line}"))
            else:
                band = Band(i + 1)
                doc.bands.append(band)
            i += 1
            continue
        if BAND_CLOSE.match(ln):
            if band is None:
                doc.band_faults.append(("band_close_without_open", f"L{i + 1}: a closing mark with no band open"))
            else:
                band.close_line = i + 1
                band = None
            i += 1
            continue
        if CONTENTS_MARK.match(ln):
            if doc.contents_line is None:
                doc.contents_line = i + 1
            i += 1
            continue
        if EXHIBIT_MARK.match(ln) or EXHIBIT_IMAGE.match(ln):
            ex, j = read_exhibit_block(lines, i)
            doc.exhibits.append(ex)
            body.extend(lines[i:j])
            if in_methods:
                methods.extend(lines[i:j])
            note_chips(i, j)
            i = j
            continue
        if IMAGE_LINE.match(ln):
            fig, j = read_figure_block(lines, i)
            doc.figures.append(fig)
            body.extend(lines[i:j])
            if in_methods:
                methods.extend(lines[i:j])
            note_chips(i, j)
            i = j
            continue
        h2 = H2_LINE.match(ln)
        if h2:
            doc.h2_lines.append(i + 1)
            in_methods = "methodolog" in h2.group(1).lower()
            doc.has_methods = doc.has_methods or in_methods
            ch = CHAPTER_LINE.match(ln)
            current = Chapter(ch.group(1), ch.group(2), i + 1) if ch else None
            if current:
                doc.chapters.append(current)
            in_what_matters = bool(WHAT_MATTERS_H2.match(strip_bold(h2.group(1))))
            if in_what_matters and doc.what_matters is None:
                doc.what_matters = WhatMatters(i + 1)
            item = None
        elif H3_LINE.match(ln) and current:
            current.has_claim = True
        if not ln.strip():
            in_legend = False
            # a blank line ends a What-matters item unless the next line is an indented continuation
            # (a "Sources:" paragraph under the finding, the supplied form): the chip and
            # the chapter reference may sit on that paragraph
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            if not (item is not None and nxt.startswith((" ", "\t")) and nxt.strip()):
                item = None
        else:
            if doc.legend_line is None and not ln.startswith("#") and LEGEND_LINE.search(ln):
                doc.legend_line = i + 1
                in_legend = True
            if not in_legend and CHIP.search(ln):
                doc.chip_lines.append(i + 1)
            if in_what_matters and not h2:
                nm = NUMBERED_LINE.match(ln)
                if nm:
                    item = Finding(int(nm.group(1)), nm.group(2).strip(), i + 1)
                    doc.what_matters.items.append(item)
                elif item is not None and not ln.startswith(("#", "|", "!", "<!--", ">")):
                    item.text += " " + ln.strip()
        body.append(ln)
        if in_methods and not h2:
            methods.append(ln)
        i += 1
    if doc.what_matters is not None:
        for it in doc.what_matters.items:
            it.chapters = {m.group(1) for m in CHAPTER_REF.finditer(it.text)}
    doc.body = "\n".join(body)
    doc.verbatim = verbatim_lines(body)
    doc.verbatim_source = verbatim_lines(lines)
    doc.methods_text = "\n".join(methods)
    doc.standard = bool(doc.meta)
    if doc.meta_line is not None:        # the dek: the first italic line after the title and before the meta line
        start = doc.h2_lines[0] if doc.h2_lines and doc.h2_lines[0] < doc.meta_line else 0
        for n in range(start, doc.meta_line - 1):
            m = SUBTITLE_LINE.match(lines[n].rstrip())
            if m:
                doc.dek, doc.dek_line = m.group(1).strip(), n + 1
                break
    for b in doc.bands:
        b.position = _band_position(doc, b)
    doc.legend_inoculated = "vouch" in doc.body.lower()
    para, paras = [], []
    for ln in body:
        if ln.strip() and not ln.startswith(("#", "|", "!", "<!--")):
            para.append(ln)
        elif para:
            paras.append(" ".join(para))
            para = []
    if para:
        paras.append(" ".join(para))
    doc.paragraphs = paras
    return doc


# --- helpers ---------------------------------------------------------------

def figures_named_in(text: str) -> Set[int]:
    """Figure numbers a passage names, lists and ranges expanded."""
    out: Set[int] = set()
    for m in FIG_REF.finditer(text):
        toks = re.findall(r"\d+|through|to|and|,|-", m.group(1), re.I)
        last, ranging = None, False
        for t in toks:
            if t.isdigit():
                n = int(t)
                if ranging and last is not None and n >= last:
                    out.update(range(last, n + 1))
                else:
                    out.add(n)
                last, ranging = n, False
            else:
                ranging = t.lower() in ("to", "through", "-")
    return out


def _in_body(value: str, body: str) -> bool:
    if not value:
        return False
    pat = r"(?<![\w.,$])" + re.escape(value) + r"(?![\w])"
    return re.search(pat, body) is not None


def _matches_meta_date(value: str, meta: Dict[str, str]) -> bool:
    d = parse_date(value)
    if d is None:
        return False
    return any(parse_date(meta.get(k, "")) == d for k in ("asof", "published"))


# --- lints -----------------------------------------------------------------

def tile_structure(doc: Doc) -> List[Tuple[str, str]]:
    out = list(doc.tile_faults)
    for band in doc.tiles:
        for t in band:
            if not t.label:
                out.append(("tile_label_empty", f"L{t.line}: {t.value}"))
            if not t.scope:
                out.append(("tile_scope_empty", f"L{t.line}: {t.value} ({t.label})"))
    return out


_MONTH_BEFORE = re.compile(
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December|"
    r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\.?\s+$")


_COUNT_WORDS = {str(i): w for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen twenty".split())}


def _in_body_as_count(value: str, body: str) -> bool:
    """`_in_body`, minus the matches that are the day of a date: an annex tile of 31 does not pass
    only because the body says "December 31"."""
    if not value:
        return False
    pat = r"(?<![\w.,$])" + re.escape(value) + r"(?![\w])"
    for m in re.finditer(pat, body):
        if value.isdigit() and _MONTH_BEFORE.search(body[max(0, m.start() - 12):m.start()]):
            continue
        return True
    # a small count the body writes as a word ("six records") is the same count
    word = _COUNT_WORDS.get(value) if value.isdigit() else None
    return bool(word and re.search(r"\b" + word + r"\b", body, re.I))


def tile_in_body(doc: Doc) -> List[Tuple[str, str]]:
    out = []
    for band in doc.tiles:
        for t in band:
            if not (_in_body_as_count(t.value, doc.body) or _matches_meta_date(t.value, doc.meta)):
                out.append(("tile_value_not_in_body", f"L{t.line}: {t.value} ({t.label})"))
    return out


def tile_text_length(doc: Doc) -> List[Tuple[str, str]]:
    """A tile label over TILE_LABEL_MAX_WORDS words or a scope line over TILE_SCOPE_MAX_WORDS
    (warn class). The renderer sets the value as a hero figure, the label as its caption and
    the scope line as the sentence beneath; a caption that outgrows the numeral is the cover
    band one report showed. A short noun phrase, then one sentence."""
    out = []
    for band in doc.tiles:
        for t in band:
            n_label, n_scope = len(t.label.split()), len(t.scope.split())
            if n_label > TILE_LABEL_MAX_WORDS:
                out.append(("tile_label_long",
                            f"L{t.line}: {n_label} words in the label of {t.value} (cap {TILE_LABEL_MAX_WORDS})"))
            if n_scope > TILE_SCOPE_MAX_WORDS:
                out.append(("tile_scope_long",
                            f"L{t.line}: {n_scope} words in the scope line of {t.value} (cap {TILE_SCOPE_MAX_WORDS})"))
    return out


def adds_structure(doc: Doc) -> List[Tuple[str, str]]:
    """Fail class: an adds strip is well formed and every cell carries a label and a line."""
    out = list(doc.adds_faults)
    for strip in doc.adds:
        for a in strip:
            if not a.label:
                out.append(("adds_label_empty", f"L{a.line}: {a.text[:40]}"))
            if not a.text:
                out.append(("adds_text_empty", f"L{a.line}: {a.label}"))
    return out


def adds_text_length(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: the strip carries two to four cells, a label of at most ADDS_LABEL_MAX_WORDS
    words and a line of at most ADDS_TEXT_MAX_WORDS. The cover band is read at a glance: past
    these lengths it becomes a page of its own inside page one."""
    out = []
    for strip in doc.adds:
        n = len(strip)
        if not ADDS_MIN <= n <= ADDS_MAX:
            out.append(("adds_count_off", f"L{strip[0].line}: {n} cell(s); the strip carries "
                                          f"{ADDS_MIN} to {ADDS_MAX}"))
        for a in strip:
            n_label, n_text = len(a.label.split()), len(a.text.split())
            if n_label > ADDS_LABEL_MAX_WORDS:
                out.append(("adds_label_long",
                            f"L{a.line}: {n_label} words in the label '{a.label}' (cap {ADDS_LABEL_MAX_WORDS})"))
            if n_text > ADDS_TEXT_MAX_WORDS:
                out.append(("adds_text_long",
                            f"L{a.line}: {n_text} words in the line under '{a.label}' (cap {ADDS_TEXT_MAX_WORDS})"))
            if a.category and len(a.category.split()) > ADDS_CATEGORY_MAX_WORDS:
                out.append(("adds_category_long",
                            f"L{a.line}: {len(a.category.split())} words in the category '{a.category}' "
                            f"(cap {ADDS_CATEGORY_MAX_WORDS})"))
    return out


def figure_captions(doc: Doc, base_dir: Optional[Path] = None) -> List[Tuple[str, str]]:
    out = []
    numbers = []
    for f in doc.figures:
        if f.number is None:
            out.append(("figure_no_number", f"L{f.line}: ![{f.title[:50]}]"))
        else:
            numbers.append(f.number)
        if f.subtitle is None:
            out.append(("figure_no_subtitle", f"L{f.line}: FIGURE {f.number or '?'}"))
        if base_dir is not None and f.path and not f.path.startswith(("http://", "https://")):
            if not (Path(base_dir) / f.path).exists():
                out.append(("figure_file_missing", f"L{f.line}: {f.path}"))
    if numbers and numbers != list(range(1, len(numbers) + 1)):
        out.append(("figure_numbering", "figures run " + ", ".join(map(str, numbers))
                    + f"; expected 1..{len(numbers)} in order"))
    return out


def figure_methods(doc: Doc) -> List[Tuple[str, str]]:
    numbered = [f for f in doc.figures if f.number is not None]
    if not numbered:
        return []
    if not doc.has_methods:
        return [("methods_section_missing",
                 f"{len(numbered)} figure(s) and no '## Methodology' section")]
    named = figures_named_in(doc.methods_text)
    return [("figure_not_in_methods", f"FIGURE {f.number}: {f.title[:50]}")
            for f in numbered if f.number not in named]


def stamps(doc: Doc) -> List[Tuple[str, str]]:
    uses_new = bool(doc.tiles or doc.figures or doc.tile_faults)
    if not doc.meta:
        return [("meta_missing", "tiles or figures present and no <!-- meta: ... --> line")] if uses_new else []
    out = []
    parsed = {}
    for k in ("published", "asof"):
        v = doc.meta.get(k, "")
        if not v:
            out.append(("meta_stamp_missing", f"meta has no {k}="))
            continue
        try:
            parsed[k] = datetime.strptime(v, "%Y-%m-%d").date()
        except ValueError:
            out.append(("meta_date_format", f"{k}={v} is not YYYY-MM-DD"))
    if "published" in parsed and "asof" in parsed and parsed["asof"] > parsed["published"]:
        out.append(("meta_asof_after_published",
                    f"asof {parsed['asof']} is after published {parsed['published']}"))
    if doc.meta.get("label", "").upper() == "BRIEFING" and not doc.meta.get("number"):
        out.append(("meta_briefing_no_number", "label=BRIEFING with no number="))
    ground = doc.meta.get("ground", "").lower()
    if ground and ground not in GROUNDS:
        out.append(("meta_ground_unknown", f"ground={doc.meta['ground']} is not one of {', '.join(GROUNDS)}"))
    return out


def figure_scope_words(doc: Doc) -> List[Tuple[str, str]]:
    out = []
    for f in doc.figures:
        if f.subtitle is not None and not any(w in f.subtitle.lower() for w in SCOPE_WORDS):
            out.append(("figure_subtitle_no_scope", f"FIGURE {f.number or '?'}: {f.subtitle[:60]}"))
    return out


def figure_data_links(doc: Doc) -> List[Tuple[str, str]]:
    return [("figure_no_data_link", f"FIGURE {f.number}: {f.title[:50]}")
            for f in doc.figures if f.number is not None and not f.data_url]


def projection_conditions(doc: Doc) -> List[Tuple[str, str]]:
    out = []
    for p in doc.paragraphs:
        if FORECAST_CUE.search(p) and NUMBER.search(p) and not CONDITION_CUE.search(p):
            out.append(("projection_without_condition", p.strip()[:70]))
    return out


def chapter_claims(doc: Doc) -> List[Tuple[str, str]]:
    return [("chapter_no_claim_heading", f"L{c.line}: {c.number} {c.title[:50]}")
            for c in doc.chapters if not c.has_claim]


def _phrase_hits(doc: Doc, rx: "re.Pattern[str]", kind: str,
                 skip_verbatim: bool = False) -> List[Tuple[str, str]]:
    out = []
    for n, line in enumerate(doc.body.split("\n"), 1):
        if skip_verbatim and n in doc.verbatim:
            continue
        for m in rx.finditer(line):
            out.append((kind, f"body L{n}: '{m.group(0)}' in {line.strip()[:60]}"))
    return out


def process_narration(doc: Doc) -> List[Tuple[str, str]]:
    """Research machinery narrated in partner prose (warn class), each hit with its line."""
    return _phrase_hits(doc, PROCESS_NARRATION, "process_narration", skip_verbatim=True)


def revision_narration(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class (one report's retro): the document narrates its own revision
    history ("a partial transcript", "supplied on September 23", "the earlier version"). A delivered
    document reads in final form; a record's coverage is stated once, as coverage, in Methodology
    or the annex, never as the story of when it arrived."""
    return _phrase_hits(doc, REVISION_NARRATION, "revision_narration", skip_verbatim=True)


def tile_process_terms(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: a cover tile or adds cell speaks the lab's language (checksums,
    bytes, text captures, OCR). The cover carries what the reader uses; verification detail lives
    in the annex body, where a reader who wants it will look."""
    out = []
    for band in doc.tiles:
        for t in band:
            m = TILE_PROCESS_TERM.search(" ".join((t.label, t.scope)))
            if m:
                out.append(("tile_process_term", f"L{t.line}: {t.value} ({t.label}): '{m.group(0)}'"))
    for strip in doc.adds:
        for a in strip:
            m = TILE_PROCESS_TERM.search(" ".join((a.category, a.label, a.text)))
            if m:
                out.append(("tile_process_term", f"L{a.line}: {a.label}: '{m.group(0)}'"))
    return out


def tile_timeframe(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: a tile about a commitment (jobs, payments, a target) names when it
    applies: a year, a date, a trigger ("after the concession is signed") or "no date". A figure set against another with no timing reads as a riddle ("a thousand versus a few hundred")."""
    out = []
    for band in doc.tiles:
        for t in band:
            words = " ".join((t.label, t.scope))
            if TILE_COMMITMENT.search(words) and not TIME_ANCHOR.search(words):
                out.append(("tile_no_timeframe", f"L{t.line}: {t.value} ({t.label}) says what, not by when"))
    return out


def next_records_ranked(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class (the house style): the closing next-records chapter is a numbered
    list, ranked by how far each record would move the story, and every item names its custodian.
    A record the package already holds is never listed; where a related record is held, the item
    says exactly what is missing beyond it (the notice is held; proof of its posting is not)."""
    ch = closing_chapter(doc) if doc.standard else None
    if ch is None:
        return []
    items = []
    for ln in chapter_text(doc, ch).split("\n"):
        m = NUMBERED_LINE.match(ln.strip())
        if m:
            items.append((m.group(1), m.group(2)))
    if not items:
        return [("next_records_unranked",
                 f"L{ch.line}: {ch.number} {ch.title[:40]} lists no numbered, ranked records")]
    return [("next_record_no_custodian", f"L{ch.line}: item {n}: {strip_bold(t)[:60]}")
            for n, t in items if not CUSTODIAN_CUE.search(t)]


def negative_claims(doc: Doc) -> List[Tuple[str, str]]:
    """A negative about a named party or record (warn class): state the search (source, terms,
    date, page limit) and the near-name records read, or the zero reads as a fact about the world.

    A negative whose own sentence names a court or registry search (COURT_SEARCH_CUE) also owes the
    portal's matching rule (MATCH_RULE_CUE: exact, starts with, contains, a partial match), in that
    sentence or the one before it on the line: `negative_claim_rule`. One finding per sentence."""
    out = _phrase_hits(doc, NEGATIVE_CLAIM, "negative_claim")
    for n, line in enumerate(doc.body.split("\n"), 1):
        if not NEGATIVE_CLAIM.search(line):
            continue
        prot = _ABBREV.sub(lambda m: m.group(0).replace(".", _DOT), line)
        prot = re.sub(r"(\d)\.(\d)", lambda m: m.group(1) + _DOT + m.group(2), prot)
        bounds = [0] + [m.end() for m in _SENTENCE_END.finditer(prot)] + [len(prot) + 1]
        spans = [(bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1)]
        for k, (lo, hi) in enumerate(spans):
            sent = prot[lo:hi]
            m = NEGATIVE_CLAIM.search(sent)
            if not (m and COURT_SEARCH_CUE.search(sent)):
                continue
            window = (prot[spans[k - 1][0]:lo] if k else "") + sent
            if not MATCH_RULE_CUE.search(window):
                out.append(("negative_claim_rule",
                            f"body L{n}: '{m.group(0)}' in a court or registry search that states no matching "
                            f"rule (exact, starts with, contains, partial match): "
                            f"{sent.replace(_DOT, '.').strip()[:60]}"))
    return out


def unagreed_promises(doc: Doc) -> List[Tuple[str, str]]:
    """A commitment the partner has not agreed to (warn class); write "Recommended: ..."."""
    return _phrase_hits(doc, PROMISE_CUE, "promise_phrase")


def source_row_links(doc: Doc) -> List[Tuple[str, str]]:
    """A row of a source table (first header cell ID) with no hyperlink (warn class)."""
    out = []
    lines = doc.body.split("\n")
    i = 0
    while i < len(lines):
        if TABLE_ROW.match(lines[i]) and (i == 0 or not TABLE_ROW.match(lines[i - 1])):
            rows, j = read_table_rows(lines, i)
            if rows and strip_bold(rows[0][0]).strip().upper() == "ID":
                for k, r in enumerate(rows[1:], 1):
                    if "](http" not in "|".join(r):
                        second = r[1][:40] if len(r) > 1 else ""
                        out.append(("source_row_unlinked", f"body L{i + k + 2}: {r[0]} {second}"))
            i = j
        else:
            i += 1
    return out


# --- the deliverable architecture lints --------------------

def chapter_text(doc: Doc, ch: Chapter) -> str:
    """The source lines of a numbered chapter, from its heading to the next `## ` heading."""
    lines = doc.source_lines
    j = ch.line
    out = []
    while j < len(lines) and not H2_LINE.match(lines[j].rstrip()):
        out.append(lines[j])
        j += 1
    return "\n".join(out)


def closing_chapter(doc: Doc) -> Optional[Chapter]:
    """The last numbered chapter when its title is the open-questions / next-records chapter."""
    if doc.chapters and NEXT_RECORDS_TITLE.search(doc.chapters[-1].title):
        return doc.chapters[-1]
    return None


def _refs_named_in(text: str, rx: "re.Pattern[str]") -> Set[int]:
    out: Set[int] = set()
    for m in rx.finditer(text):
        toks = re.findall(r"\d+|through|to|and|,|-", m.group(1), re.I)
        last, ranging = None, False
        for t in toks:
            if t.isdigit():
                n = int(t)
                if ranging and last is not None and n >= last:
                    out.update(range(last, n + 1))
                else:
                    out.add(n)
                last, ranging = n, False
            else:
                ranging = t.lower() in ("to", "through", "-")
    return out


def legend(doc: Doc) -> List[Tuple[str, str]]:
    """The labels are defined before they are used (fail class): a stamped document that wears
    a chip carries a legend line (Source labels ..., How to read ..., or '[Primary] means ...')
    ahead of the first chip outside that paragraph."""
    if not doc.standard or not doc.chip_lines:
        return []
    if doc.legend_line is None:
        return [("legend_missing", f"{len(doc.chip_lines)} chip line(s) and no legend line "
                                   "(Source labels ... / How to read ... / [Primary] means ...)")]
    return []


def legend_placement(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: a chip before the legend. Defining the labels before their first use is the
    better default, but a cover that is all orientation has nowhere to put the definition without
    reintroducing the strip it was built to remove, so a document may carry the legend in the back
    matter instead and take the warning. The legend still has to exist: that stays
    fail class in `legend`."""
    if not doc.standard or not doc.chip_lines or doc.legend_line is None:
        return []
    early = [n for n in doc.chip_lines if n < doc.legend_line]
    if early:
        return [("legend_after_chips", f"L{early[0]}: a chip before the legend at L{doc.legend_line}; "
                                       "the labels are defined after their first use")]
    return []


def legend_inoculation(doc: Doc) -> List[Tuple[str, str]]:
    """The legend says the label names the source, never a vouching for truth (warn class)."""
    if not doc.standard or not doc.chip_lines or doc.legend_line is None or doc.legend_inoculated:
        return []
    return [("legend_no_inoculation",
             f"L{doc.legend_line}: the legend never says the label is not a vouching for truth")]


def what_matters(doc: Doc) -> List[Tuple[str, str]]:
    """The decision layer (fail class): a 'What matters' section sits before the first numbered
    chapter, and each numbered finding opens with a bold proposition, wears a chip, and names an
    existing chapter that carries it."""
    wm = doc.what_matters
    if wm is None:
        return []
    out = []
    first = min((c.line for c in doc.chapters), default=None)
    if first is not None and wm.line > first:
        out.append(("what_matters_after_chapters", f"L{wm.line}: the section sits after the chapter at L{first}"))
    chapters = {c.number for c in doc.chapters}
    for it in wm.items:
        if not it.text.startswith("**"):
            out.append(("finding_no_proposition", f"L{it.line}: item {it.number} does not open with a bold proposition"))
        if not CHIP.search(it.text):
            out.append(("finding_no_chip", f"L{it.line}: item {it.number} wears no source-strength chip"))
        if not it.chapters:
            out.append(("finding_no_chapter", f"L{it.line}: item {it.number} names no chapter (write 'Chapter NN')"))
        missing = sorted(it.chapters - chapters)
        if missing:
            out.append(("finding_chapter_missing",
                        f"L{it.line}: item {it.number} names chapter {', '.join(missing)}, which does not exist"))
    return out


def decision_layer(doc: Doc, assignment=None) -> List[Tuple[str, str]]:
    """Warn class: a longer stamped report with no 'What matters' section, or one with no finding
    or more than WHAT_MATTERS_MAX (the template critique: at most three, ordered by
    evidentiary significance, never by narrative sequence; the rest live in the chapters). The cap
    does not bind a partner briefing whose memo carries the assignment (`front_frame` does)."""
    if doc.what_matters is None:
        if doc.standard and len(doc.chapters) >= 4:
            return [("no_decision_layer", f"{len(doc.chapters)} numbered chapters and no 'What matters' section")]
        return []
    if assignment:
        # a partner briefing with an assignment holds one front section
        # per question that advanced, plus the no-advance lines (front_frame); the cap kept three of the questions
        # off one briefing's front while the partner had asked six questions
        return []
    n = len(doc.what_matters.items) or len([u for u in front_sections(doc) if u.kind == "section"])
    if n == 0 or n > WHAT_MATTERS_MAX:
        return [("what_matters_count", f"L{doc.what_matters.line}: {n} finding(s); at most {WHAT_MATTERS_MAX}, "
                                       "ordered by evidentiary significance")]
    return []


# --- the frame gate --------------------------------------
# One briefing's fronts v2.0 to v2.2 carried three numbered findings 
# while the partner had asked six questions; three of them were absent from page one, and
# every version passed the judge and render QA. For a partner briefing whose finding memo carries the
# assignment table (wt/checkers/finding_memo.py::assignment), every front section names the questions
# it answers with a q mark on the line under its heading (an HTML comment holding `q: Q3, Q1`, which
# the renderer drops), every question in the memo is on the front, in a section or in a line "No
# advance on Qn since Briefing N", and the first section carries a top-tier question. Order past the
# first section is the reader's pass, not code: the maintainer's own front ran in an order
# which no mechanical order rule reproduces. A mark declares coverage and nothing more;
# whether the section answers its question is the reader's record (tools/judge_receipt.py --reader)
# and the maintainer's read. A correction section answers no question and needs no mark.
QUESTION_MARK = re.compile(r"^\s*<!--\s*q[:]\s*(.*?)\s*-->\s*$", re.I)
QUESTION_ID = re.compile(r"\bQ(\d{1,2})\b")
NO_ADVANCE = re.compile(r"^\s*(?:[-*]\s+)?(?:\*\*)?No advance on (Q\d{1,2})\b", re.I)
CORRECTION_TITLE = re.compile(r"^corrections?\b", re.I)


@dataclass
class FrontSection:
    """One unit of the What matters block: a `###` section or a numbered finding."""
    line: int                       # the heading's or the item's line, 1-based
    kind: str                       # "section" or "item"
    title: str                      # the heading, or the item's bold proposition
    questions: List[str] = field(default_factory=list)
    paragraphs: List[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(self.paragraphs)

    @property
    def correction(self) -> bool:
        return self.kind == "section" and bool(CORRECTION_TITLE.match(self.title))


def _question_ids(spec: str) -> List[str]:
    return ["Q%d" % int(n) for n in QUESTION_ID.findall(spec or "")]


def front_sections(doc: Doc) -> List[FrontSection]:
    """The What matters block's units in order, each with the questions its q mark names and its
    paragraphs (comments and dark-field lines left out). A numbered finding ends at its blank line,
    as the parser reads it; a section runs to the next unit, a band mark or the next `##`. Pure."""
    wm = doc.what_matters
    if wm is None:
        return []
    stop = _next_h2_after(doc, wm.line) or (len(doc.source_lines) + 1)
    out: List[FrontSection] = []
    cur: Optional[FrontSection] = None
    open_ = False
    para: List[str] = []

    def flush():
        if cur is not None and para:
            cur.paragraphs.append(" ".join(para))
        para.clear()

    for n in range(wm.line, stop - 1):
        ln = doc.source_lines[n].rstrip()
        h3, nm, q = H3_LINE.match(ln), NUMBERED_LINE.match(ln), QUESTION_MARK.match(ln)
        if h3 or nm:
            flush()
            if h3:
                cur = FrontSection(n + 1, "section", strip_bold(h3.group(1)))
            else:
                lead = _BOLD.match(nm.group(2).strip())
                cur = FrontSection(n + 1, "item", lead.group(1).strip() if lead else nm.group(2).strip())
                para.append(nm.group(2).strip())
            out.append(cur)
            open_ = True
            continue
        if q:
            if cur is not None:
                cur.questions.extend(x for x in _question_ids(q.group(1)) if x not in cur.questions)
            continue
        if BAND_OPEN.match(ln) or BAND_CLOSE.match(ln):
            flush()
            open_ = False
            continue
        if not ln.strip():
            flush()
            if cur is not None and cur.kind == "item":
                open_ = False
            continue
        if cur is not None and open_ and not ln.startswith(("<!--", ">", "|", "!")):
            para.append(ln.strip())
    flush()
    return out


def no_advance_lines(doc: Doc) -> Dict[str, int]:
    """Question id -> the line of its 'No advance on Qn since Briefing N' entry in What matters. Pure."""
    wm = doc.what_matters
    if wm is None:
        return {}
    stop = _next_h2_after(doc, wm.line) or (len(doc.source_lines) + 1)
    out: Dict[str, int] = {}
    for n in range(wm.line, stop - 1):
        m = NO_ADVANCE.match(doc.source_lines[n])
        if m:
            out.setdefault(m.group(1).upper(), n + 1)
    return out


def question_marks(doc: Doc, line: int, reach: int = 3) -> List[str]:
    """The question ids a q mark names within `reach` lines under a heading (a chapter's, for the
    needle table). Pure."""
    ids: List[str] = []
    for n in range(line, min(line + reach, len(doc.source_lines))):
        m = QUESTION_MARK.match(doc.source_lines[n])
        if m:
            ids.extend(x for x in _question_ids(m.group(1)) if x not in ids)
    return ids


def front_frame(doc: Doc, assignment) -> List[Tuple[str, str]]:
    """Fail class for a partner briefing whose memo carries the assignment:
    every front section names a question from the memo; every question in the memo is on the front;
    the first section carries a top-tier question. `assignment` is the memo's rows
    (wt/checkers/finding_memo.py::assignment); [] or None checks nothing. Pure."""
    if not assignment:
        return []
    wm = doc.what_matters
    if wm is None:
        return [("front_missing", "a partner briefing with an assignment has no 'What matters' section to "
                                  "answer it")]
    rows = {r["id"]: r for r in assignment}
    units = [u for u in front_sections(doc) if not u.correction]
    out: List[Tuple[str, str]] = []
    if not units:
        out.append(("front_empty", f"L{wm.line}: What matters holds no section and no numbered finding"))
    for u in units:
        for q in u.questions:
            if q not in rows:
                out.append(("front_unknown_question", f"L{u.line}: {q} is not a question in the memo's assignment"))
        if not any(q in rows for q in u.questions):
            out.append(("front_untagged", f"L{u.line}: '{u.title[:70]}' names no question from the memo; put the "
                                          "q mark (an HTML comment holding 'q: Q1') on the line under it"))
    covered = {q for u in units for q in u.questions} | set(no_advance_lines(doc))
    for r in assignment:
        if r["id"] not in covered:
            out.append(("front_question_absent",
                        f"L{wm.line}: {r['id']} (tier {r['tier']}) is not on the front: "
                        f"'{str(r['question'])[:70]}'; give it a section, or a line 'No advance on {r['id']} "
                        "since Briefing N'"))
    tiers = [r["tier"] for r in assignment if r.get("tier")]
    if units and tiers:
        top, first = min(tiers), units[0]
        if not any(rows[q].get("tier") == top for q in first.questions if q in rows):
            out.append(("front_first_not_top_tier",
                        f"L{first.line}: the first front section, '{first.title[:70]}', carries no tier-{top} "
                        "question; the partner's first questions lead the front"))
    return out


# The reporting history's three parts (an outside editor's second read of one briefing). The labelled line repeated
# across six sections read as a template, and one plain sentence does the same work: "The Gazette published the award
# and Briefing 2 gave the contract; both signatures are new here." A part is found by its cue; the labels of the old
# line are cues too, so that form still passes.
HISTORY_MARK = "**Reporting history.**"
# "No matching coverage located" says the whole published part; every other cue owes words of its own.
_HISTORY_NONE_FOUND = re.compile(
    r"\bno matching coverage(?: was)? located\b|\b(?:none|nothing) (?:was )?located\b|"
    r"\bno (?:prior |published |earlier |matching )?(?:coverage|reports?) (?:was |were )?(?:located|found)\b", re.I)
HISTORY_CUES = (
    ("published", re.compile(
        _HISTORY_NONE_FOUND.pattern + r"|\blocated no\b|"
        r"\b(?:published|reported|reports?|carried|printed|broke|aired|wrote|revealed)\b", re.I)),
    ("earlier in this series", re.compile(
        r"\b(?:earlier in )?(?:this|the) series\b|\b(?:earlier|previous|prior) (?:briefings?|installments?|updates?)\b|"
        r"\bbriefings? \d+(?:\s*(?:to|and|through|-|–)\s*\d+)?\b", re.I)),
    ("new here", re.compile(
        r"\bnew here\b|\b(?:is|are) new\b|\bnew (?:in|to) this (?:briefing|installment|update)\b|"
        r"\b(?:this|the) (?:briefing|installment|update) adds\b", re.I)),
)
# Words that carry nothing of a part's own: function words and placeholders. "nothing" may fill a part (Earlier in
# this series: nothing) but cannot be the whole of the history.
_HISTORY_STOP = frozenset("a an and or but nor of in on at to by for with from as is are was were be been it its this "
                          "that these those here there also so which who what not no tbd todo tba xxx placeholder etc "
                          "outlet finding".split())
_HISTORY_EMPTY = frozenset(("nothing", "none"))
_HISTORY_PLACEHOLDER = re.compile(r"\[[^\]]*\](?!\()|<[^>]*>")       # [Outlet], <what>; a link's text is kept
_HISTORY_WORD = re.compile(r"[^\W\d_]{2,}")
_HISTORY_BREAK = re.compile(r"[;.:!?]")                              # a clause break; a comma joins


def _history_words(text: str) -> List[str]:
    return [w for w in (m.group(0).lower() for m in _HISTORY_WORD.finditer(text)) if w not in _HISTORY_STOP]


def history_fault(para: str) -> Optional[str]:
    """Why a paragraph does not keep a finding's reporting history, or None when it does. It holds a cue for each of
    the three parts (what others published, what this series already gave, what is new here), and each part has
    words of its own on one side of its cue, outside every cue. Two parts share the words between them only across a
    clause break, so "Briefing 2 gave the contract; both signatures are new here" holds two parts and "published,
    earlier in this series and new here" holds none. "No matching coverage located" is the whole published part. A
    template left empty ("Published: ... Earlier in this series: ... New here: ..."), placeholders ([Outlet],
    <what>, TBD) and "nothing" in every part fail. Pure."""
    text = _HISTORY_PLACEHOLDER.sub(" ", para.replace(HISTORY_MARK, " ").replace("**", " "))
    found_all = {name: [m.span() for m in rx.finditer(text)] for name, rx in HISTORY_CUES}
    absent = [name for name, found in found_all.items() if not found]
    if absent:
        return "no cue for " + ", ".join(absent)
    every = sorted(s for found in found_all.values() for s in found)
    spans = {name: found[:6] for name, found in found_all.items()}      # the choices; every cue is still stripped
    whole = {m.span() for m in _HISTORY_NONE_FOUND.finditer(text)}

    def pieces(a: int, b: int) -> List[List[str]]:
        """The own words between a and b, cue text removed, per clause, keeping only clauses that hold a word."""
        keep, at = [], a
        for s, e in every:
            if e <= a or s >= b:
                continue
            keep.append(text[at:max(at, s)])
            at = max(at, e)
        keep.append(text[at:b] if at < b else "")
        return [w for w in (_history_words(p) for p in _HISTORY_BREAK.split(" ".join(keep))) if w]

    from itertools import product
    for pick in product(*spans.values()):
        pick = sorted(pick)
        if any(pick[i][1] > pick[i + 1][0] for i in range(len(pick) - 1)):
            continue
        # slots: 0 before the first cue, 1 and 2 the gaps between cues, 3 after the last
        slot = [pieces(0, pick[0][0]), pieces(pick[0][1], pick[1][0]), pieces(pick[1][1], pick[2][0]),
                pieces(pick[2][1], len(text))]
        words = [w for p in slot for c in p for w in c]
        if not any(w not in _HISTORY_EMPTY for w in words):
            continue
        for sides in product((0, 1), repeat=3):                          # 0: the part's words precede its cue
            use = [0, 0, 0, 0]
            for i, side in enumerate(sides):
                if pick[i] not in whole:
                    use[i + side] += 1
            if all(use[k] <= (1 if k in (0, 3) else len(slot[k])) and (use[k] == 0 or slot[k]) for k in range(4)):
                return None
    return "the three parts carry no words of their own"


# The front's credits (passing on an outside editor's read of a briefing's page one, which said to cut
# the recurring history sentences and keep attribution beside each fact). In his words: "I do think there is value in
# pointing out what other outlets have reported, but it should be secondary, not the focus, and it should not be
# repeated." A front section credits each published fact where it states it, with a chip or a named publisher, and
# the comparison of published, earlier and new is made once, in the annex's "Previously reported" table
# (prior_coverage). The three-part sentence above is optional: a template of it left empty fails, and two or more
# of them warn (front_history_repeats). A coverage claim still owes a named search or outlet in its paragraph.
_MONTHS = frozenset("January February March April May June July August September October November December Monday "
                    "Tuesday Wednesday Thursday Friday Saturday Sunday".split())
# Capitalised words that name no one: pronouns, articles and the vague nouns a credit hides behind.
_UNNAMED = frozenset("It Its They Their This That These Those He She His Her We Our The A An In On At By From "
                     "Media Press News Reports Report Outlets Outlet Sources Source Others Some Several Local Officials "
                     "Journalists Reporters Newspapers Publications Published Reporting".split())
_NAME_JOIN = frozenset("of the de du al for and".split())
# A series or document pointer is not an outside publisher: "(Briefing 2)", "Chapter 02", "(annex, Table 3)".
_POINTER = re.compile(r"^(?:The\s+)?(?:Briefings?|Chapters?|Exhibits?|Annex|Figures?|Tables?|Q\d+)\b")
_NAME = r"[A-Z][\w'’&.-]*(?:\s+(?:(?:of|the|de|du|al|for|and)\s+)?[A-Z][\w'’&.-]*){0,4}"
_OUTLET_VERBS = (r"reported|reports|published|publishes|wrote|writes|printed|aired|broke|revealed|carried|described|"
                 r"describes|quoted|cited")
_VERB_LEAD = r"(?:(?:has|have|had|first|also|later|then|previously)\s+)?"
# "The Clarion published": an outlet's verb, for a coverage claim's support; a credit also takes "John Doe said".
_OUTLET_SUBJECT = re.compile(r"(?<![\w'’-])(" + _NAME + r")\s+" + _VERB_LEAD + r"(?i:" + _OUTLET_VERBS + r")\b")
_NAMED_SUBJECT = re.compile(r"(?<![\w'’-])(" + _NAME + r")\s+" + _VERB_LEAD + r"(?i:" + _OUTLET_VERBS + r"|said|says|told)\b")
_NAMED_AGENT = re.compile(r"\b(?i:by|according to|told)\s+(?:the\s+)?(" + _NAME + r")")   # "told the Gazette"
_NAMED_PAREN = re.compile(r"\((" + _NAME + r")[^()]*\)")                                # "the award (The Clarion)"
# "was reported in the Gazette", "published on the State Register": the publisher or custodian right after the verb.
_NAMED_PLACE = re.compile(r"(?i:reported|published|printed|aired)\s+(?:[a-z]+\s+){0,3}?(?i:in|on|at|by)\s+(?:the\s+)?("
                          + _NAME + r")")
_LINK = re.compile(r"\]\(\s*https?://")
_SECONDARY_CHIP = re.compile(r"\[Secondary\b[^\]]*\]")
# A published fact credited to no one: an agentless report ("it was reported", "the sale was reported in June") or a
# vague subject ("media reported", "reportedly", "according to reports").
_VAGUE_CREDIT = re.compile(
    r"\breportedly\b|"
    r"\b(?:it|this|that)\s+(?:is|was|has been|had been)\s+(?:\w+ly\s+)?(?:reported|said|alleged|claimed|published)\b|"
    r"\b(?:is|are|was|were|has been|have been|had been)\s+(?:\w+ly\s+)?reported\b|"
    r"\b(?:has|have|had)\s+been\s+(?:widely|previously|publicly|already)\s+published\b|"
    r"\b(?:media|press|news)\s+(?:reports?|accounts?|outlets?|coverage)\b|"
    r"\b(?:local|foreign|international|independent|several|some|other|multiple|unnamed|[a-z]+-language)\s+"
    r"(?:media|press|outlets?|newspapers?|reports?|publications?)\b|"
    r"\b(?:the media|the press|media|press|outlets|newspapers|journalists|reporters|reports)\s+(?:have\s+|had\s+)?"
    r"(?:say|said|reported|published|wrote|suggest(?:ed)?|claim(?:ed)?|indicated?)\b|"
    r"\baccording to\s+(?:the\s+)?(?:media|press|news|reports?|sources|outlets|publications|local media)\b", re.I)
# A coverage claim: that something is new, first or unreported. It owes a named search or outlet in its paragraph.
FRONT_COVERAGE_CLAIM = re.compile(
    r"\bnew here\b|"
    r"\bnew (?:in|to) (?:this|the) (?:briefing|installment|update|series|public record|reporting)\b|"
    r"\b(?:is|are|was|were) new to (?:the )?(?:public|reporting|press)\b|"
    r"\b(?:previously |hitherto |otherwise |still |so far |as yet )?unreported\b|"
    r"\b(?:has|have|had|is|are|was|were)\s+(?:not|never)\s+(?:been\s+)?(?:previously\s+|publicly\s+|yet\s+|before\s+|"
    r"elsewhere\s+)?(?:reported|made public)\b|"
    r"\bnot\s+(?:previously|before|yet|publicly)\s+(?:been\s+)?(?:reported|published|known)\b|"
    r"\b(?:previously|publicly)\s+unknown\b|"
    r"\bno\s+(?:other\s+)?(?:outlet|newsroom|publication|news organi[sz]ation|reporter|journalist)s?\s+(?:has|have|had)\s+"
    r"(?:yet\s+|previously\s+|before\s+)?(?:reported|published|named|identified|noticed|connected|linked)\b|"
    r"\bfirst to (?:report|publish|identify|document|reveal|name|show|connect|link|tie|place)\b|"
    r"\b(?:here|reported|published|identified|documented|revealed|named|shown|disclosed|connected|linked|tied|placed)"
    r"(?:\s+\w+){0,3}\s+for the first time\b", re.I)
_CLAIM_SEARCH = re.compile(_HISTORY_NONE_FOUND.pattern + r"|\bsearch(?:es|ed)?\b|\bnone located\b|"
                           r"(?:annex|table)\W+(?:\w+\W+){0,3}[\"“']?Previously reported|[\"“']Previously reported[\"”']",
                           re.I)
_FRONT_SENTENCE = re.compile(r"(?<=[.!?])[\"”’)]?\s+(?=[A-Z\"“\[(*0-9])")


def _a_name(run: str) -> bool:
    """Whether a capitalised run names someone: a word of it is not a month, a pronoun or a vague noun, and the run
    is not a pointer into the series or the document."""
    if _POINTER.match(run):
        return False
    return any(w.strip(".'’") not in _MONTHS and w not in _UNNAMED for w in run.split() if w not in _NAME_JOIN)


def _named(text: str, rx) -> bool:
    return any(_a_name(m.group(1)) for m in rx.finditer(text))


def front_credit(text: str) -> bool:
    """Whether the text credits a source: a chip, a link, a named publisher ("The Clarion published", "told the
    Gazette", "according to the Courier", "the award (The Clarion)"), or a publisher or custodian named right after
    the verb ("was reported in the Gazette", "published on the State Register"; a month names no one). Pure."""
    plain = text.replace("**", " ")
    return bool(CHIP.search(plain) or _LINK.search(plain)
                or any(_named(plain, rx) for rx in (_NAMED_SUBJECT, _NAMED_AGENT, _NAMED_PAREN, _NAMED_PLACE)))


def credit_fault(sentence: str) -> Optional[str]:
    """The vague credit in a sentence that credits no source (`front_credit`), or None: "it was reported in June",
    "media reported", "reportedly". Pure."""
    plain = sentence.replace("**", " ")
    m = _VAGUE_CREDIT.search(plain)
    if not m or front_credit(plain):
        return None
    return m.group(0)


def coverage_fault(para: str) -> Optional[str]:
    """The coverage claim in a paragraph ("new here", "unreported", "the first to identify") with no named search or
    outlet behind it, or None. Behind it means the same paragraph names a search ("in three searches", "no matching
    coverage located"), points at the annex's "Previously reported" table, or names an outside publisher (a
    [Secondary] chip, "The Clarion published", "according to the Courier"). A series pointer (Briefing 2) is not one.
    Pure."""
    plain = _HISTORY_PLACEHOLDER.sub(" ", para.replace("**", " "))
    m = FRONT_COVERAGE_CLAIM.search(plain)
    if not m:
        return None
    if (_CLAIM_SEARCH.search(plain) or _SECONDARY_CHIP.search(plain) or _LINK.search(plain)
            or any(_named(plain, rx) for rx in (_OUTLET_SUBJECT, _NAMED_AGENT, _NAMED_PAREN))):
        return None
    return m.group(0)


def history_left_empty(para: str) -> bool:
    """Whether a paragraph begins the three-part history (the marker, or a cue for every part) and gives it no words
    of its own: the labels alone, placeholders ([Outlet], <what>, TBD) or "nothing" in every part. A labelled line with
    one part filled is attribution, and passes. Pure."""
    text = _HISTORY_PLACEHOLDER.sub(" ", para.replace(HISTORY_MARK, " ").replace("**", " "))
    if HISTORY_MARK not in para and not all(rx.search(text) for _, rx in HISTORY_CUES):
        return False
    for _, rx in HISTORY_CUES:
        text = rx.sub(" ", text)
    return not any(w not in _HISTORY_EMPTY for w in _history_words(text))


def front_history(doc: Doc) -> List[Tuple[str, str]]:
    """Fail class under the partner editor's question (finding_memo.py::editor_bound), as the maintainer set it: a
    front section credits what it reports beside the fact and makes no coverage claim it cannot back.

    - `front_credit_missing`: a `###` section with no chip, link or named publisher in any paragraph. (A numbered
      finding with no chip already fails what_matters' `finding_no_chip`.)
    - `front_credit_unnamed`: a sentence that credits a published fact to no one ("it was reported", "media
      reported", "reportedly") with no chip, link or name in the sentence (`credit_fault`).
    - `front_coverage_unsupported`: a coverage claim ("new here", "unreported", "the first to identify") with no
      named search or outlet in its paragraph (`coverage_fault`).
    - `front_history_empty`: the three-part history begun and left empty: the `**Reporting history.**` marker or
      the labels with nothing of their own, placeholders, "nothing" in every part (`history_left_empty`). Run
      together with words ("Published, earlier in this series and new here: both signatures") it claims "new here"
      with no outlet, and fails as a coverage claim.

    The sentence that keeps published, earlier in this series and new here apart is optional; the comparison is kept
    once, in the annex's "Previously reported" table (prior_coverage), and front_history_repeats warns when the
    sentence recurs. Pure."""
    if doc.what_matters is None:
        return []
    out: List[Tuple[str, str]] = []
    for u in front_sections(doc):
        if u.correction:
            continue
        where = f"L{u.line}: '{u.title[:70]}'"
        if u.kind == "section" and not any(front_credit(p) for p in u.paragraphs):
            out.append(("front_credit_missing",
                        f"{where} credits no source: put the chip ([Primary, ...], [Secondary, ...]) or the publisher's "
                        "name beside each fact it reports"))
        for p in u.paragraphs:
            if history_left_empty(p):
                out.append(("front_history_empty",
                            f"{where} begins a reporting history and leaves it empty; credit each fact beside it and "
                            "keep the comparison in the annex's 'Previously reported' table, or fill the parts in words "
                            "of their own"))
                continue
            for s in _FRONT_SENTENCE.split(p):
                vague = credit_fault(s)
                if vague:
                    out.append(("front_credit_unnamed",
                                f"{where}: '{vague}' credits no one: name the publisher or record beside the fact, or "
                                f"put its chip in the sentence ('{s.strip()[:80]}')"))
            claim = coverage_fault(p)
            if claim:
                out.append(("front_coverage_unsupported",
                            f"{where}: '{claim}' is a coverage claim with no named search or outlet in its "
                            "paragraph: name the searches ('no matching coverage located in three searches on ...'), "
                            "the outlet, or the annex's 'Previously reported' table"))
    return out


def front_history_repeats(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class beside front_history (what other outlets reported "should be secondary, not the
    focus, and it should not be repeated"): the sentence that keeps published, earlier in this series and new here
    apart (`history_fault` passes it) recurs in two or more front sections. Credit each fact where it is stated and
    make the comparison once, in the annex's "Previously reported" table. One such sentence on the front is no fault.
    Pure."""
    if doc.what_matters is None:
        return []
    lines = [u.line for u in front_sections(doc)
             if not u.correction and any(history_fault(p) is None for p in u.paragraphs)]
    if len(lines) < 2:
        return []
    return [("front_history_repeated",
             f"L{', L'.join(str(n) for n in lines)}: {len(lines)} front sections each carry a published / earlier / new "
             "sentence; credit each fact beside it and keep the comparison once, in the annex's 'Previously reported' "
             "table")]


def cross_refs(doc: Doc) -> List[Tuple[str, str]]:
    """Fail class: every 'Figure N', 'Exhibit N' and 'chapter NN' the prose names exists, checked
    only where the construct exists. Chapter references count only the zero-padded house form
    (chapter 05), or any two-digit form once the document has ten chapters, so 'Chapter 11 of the
    Bankruptcy Code' in a five-chapter report is a legal term, not a dangling reference."""
    if not doc.standard:
        return []
    out = []
    fig_nums = {f.number for f in doc.figures if f.number is not None}
    if fig_nums:
        for n in sorted(figures_named_in(doc.body) - fig_nums):
            out.append(("xref_figure_missing", f"Figure {n} is named and does not exist"))
    ex_nums = {e.number for e in doc.exhibits if e.number is not None}
    if doc.exhibits:
        for n in sorted(_refs_named_in(doc.body, EXHIBIT_REF) - ex_nums):
            out.append(("xref_exhibit_missing", f"Exhibit {n} is named and does not exist"))
    ch_nums = {c.number for c in doc.chapters}
    if ch_nums:
        seen = set()
        for m in CHAPTER_REF.finditer(doc.body):
            n = m.group(1)
            if (n.startswith("0") or len(ch_nums) >= 10) and n not in ch_nums and n not in seen:
                seen.add(n)
                out.append(("xref_chapter_missing", f"chapter {n} is named and does not exist"))
    return out


def exhibits(doc: Doc, base_dir: Optional[Path] = None) -> List[Tuple[str, str]]:
    """Fail class: an exhibit carries its artifact, a number in sequence, the four lines (why it
    matters, establishes, does not establish, source), and a source that resolves to an S-id or a
    hyperlink; an image path exists when a base_dir is given."""
    out, numbers = [], []
    for e in doc.exhibits:
        if not e.shape_ok:
            out.append(("exhibit_shape", f"L{e.line}: an exhibit mark with no image line and no "
                                        "'EXHIBIT N: title' heading over a quoted excerpt"))
            continue
        if e.number is None:
            out.append(("exhibit_no_number", f"L{e.line}: EXHIBIT {e.title[:50]}"))
        else:
            numbers.append(e.number)
        for label in EXHIBIT_LABELS:
            if label not in e.lines:
                out.append(("exhibit_line_missing",
                            f"L{e.line}: EXHIBIT {e.number or '?'} has no '{label.capitalize()}:' line"))
        src = e.lines.get("source")
        if src is not None and not (SOURCE_ID.search(src) or "](http" in src):
            out.append(("exhibit_source_unresolved",
                        f"L{e.line}: EXHIBIT {e.number or '?'} source names no S-id and no link: {src[:50]}"))
        if base_dir is not None and e.path and not e.path.startswith(("http://", "https://")):
            if not (Path(base_dir) / e.path).exists():
                out.append(("exhibit_file_missing", f"L{e.line}: {e.path}"))
    if numbers and numbers != list(range(1, len(numbers) + 1)):
        out.append(("exhibit_numbering", "exhibits run " + ", ".join(map(str, numbers))
                    + f"; expected 1..{len(numbers)} in order"))
    return out


def contents(doc: Doc) -> List[Tuple[str, str]]:
    """Fail class: a `<!-- contents -->` mark precedes every numbered chapter and at least one follows."""
    if doc.contents_line is None:
        return []
    out = []
    before = [c for c in doc.chapters if c.line < doc.contents_line]
    if before:
        out.append(("contents_after_chapters",
                    f"L{doc.contents_line}: the contents mark sits after chapter {before[0].number} at L{before[0].line}"))
    follows = any(c.line > doc.contents_line for c in doc.chapters)
    if not follows and (doc.meta.get("toc_letters") or "").strip().lower() == "annex":
        # a companion of lettered annexes (meta toc_letters=annex): 'Annex A: Title' stands in for a chapter
        follows = any(ANNEX_LINE.match(l) for l in doc.source_lines[doc.contents_line:])
    if not follows:
        out.append(("contents_without_chapters", f"L{doc.contents_line}: no numbered chapter follows the contents mark"))
    return out


def parse_any_date(s: str) -> Optional[date]:
    s = strip_bold(s).strip().rstrip(".")
    d = parse_date(s)
    if d:
        return d
    for fmt in _EXTRA_DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def chronologies(doc: Doc) -> List[Tuple[int, List[Tuple[str, Optional[date]]]]]:
    """Every table whose first header cell is Date or When, as (body line, [(cell, date)])."""
    out = []
    lines = doc.body.split("\n")
    i = 0
    while i < len(lines):
        if TABLE_ROW.match(lines[i]) and (i == 0 or not TABLE_ROW.match(lines[i - 1])):
            rows, j = read_table_rows(lines, i)
            if rows and strip_bold(rows[0][0]).strip().lower() in CHRONO_HEADS:
                out.append((i + 1, [(r[0], parse_any_date(r[0])) for r in rows[1:] if r]))
            i = j
        else:
            i += 1
    return out


def chronology(doc: Doc) -> List[Tuple[str, str]]:
    """Fail class: the dated rows of a chronology table run in one direction, oldest first or
    newest first; a mixed order is a defect a reader cannot see past."""
    if not doc.standard:
        return []
    out = []
    for line, rows in chronologies(doc):
        dated = [d for _, d in rows if d is not None]
        if len(dated) < 2:
            continue
        asc = all(a <= b for a, b in zip(dated, dated[1:]))
        desc = all(a >= b for a, b in zip(dated, dated[1:]))
        if not (asc or desc):
            out.append(("chronology_out_of_order",
                        f"body L{line}: rows dated {dated[0]} to {dated[-1]} are not in one order"))
    return out


def chronology_dates(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: a chronology row whose first cell is not a date the check can read."""
    if not doc.standard:
        return []
    out = []
    for line, rows in chronologies(doc):
        for k, (raw, d) in enumerate(rows, 1):
            if d is None:
                out.append(("chronology_row_undated", f"body L{line + k + 1}: '{strip_bold(raw)[:40]}'"))
    return out


def tile_money_provenance(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: a money tile's scope line names how the figure was arrived at (declared,
    estimated, face value, of which ...), the Figure 4 caption lesson on the cover."""
    out = []
    for band in doc.tiles:
        for t in band:
            if MONEY_VALUE.match(t.value) and not any(w in t.scope.lower() for w in PROVENANCE_WORDS):
                out.append(("tile_money_no_provenance",
                            f"L{t.line}: {t.value} ({t.label}); the scope line names no provenance word"))
    return out


def chapter_questions(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: a numbered chapter's title is the question the chapter answers."""
    if not doc.standard:
        return []
    return [("chapter_title_not_question", f"L{c.line}: {c.number} {c.title[:50]}")
            for c in doc.chapters if not c.title.rstrip().endswith("?")]


def next_records(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: the last numbered chapter is the open-questions / next-records agenda."""
    if not doc.standard or not doc.chapters or closing_chapter(doc) is not None:
        return []
    c = doc.chapters[-1]
    return [("no_next_records_chapter", f"L{c.line}: the last chapter is '{c.number} {c.title[:40]}', not the next-records agenda")]


def chapter_blocks(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: each finding chapter says why its finding matters (the template critique:
    two facts set side by side imply significance, and the writer owes the reason),
    states what the record does not establish and names the next record; the closing agenda
    chapter is exempt. The exhibit's own 'Why it matters:' line is the exhibit's; the chapter's
    is the bold lead-in."""
    if not doc.standard:
        return []
    out = []
    closing = closing_chapter(doc)
    for c in doc.chapters:
        if c is closing:
            continue
        text = chapter_text(doc, c)
        if not WHY_LEADIN.search(text):
            out.append(("chapter_no_why", f"L{c.line}: {c.number} has no '**Why it matters:**' line"))
        if not QUALIFICATION_CUE.search(text):
            out.append(("chapter_no_qualification", f"L{c.line}: {c.number} has no 'Not established:' line"))
        if not NEXT_RECORD_CUE.search(text):
            out.append(("chapter_no_next_record", f"L{c.line}: {c.number} has no 'Next record:' line"))
    return out


def _next_h2_after(doc: Doc, line: int) -> Optional[int]:
    return next((n for n in doc.h2_lines if n > line), None)


def _band_position(doc: Doc, band: Band) -> Optional[str]:
    """Which of the three positions a band sits in: 'cover' (before the legend and before the
    first section after the title), 'what_matters' (inside the What-matters section) or
    'closing' (inside the closing agenda chapter); None anywhere else. An unclosed band is
    judged by where it opens."""
    close = band.close_line

    def before(limit: Optional[int]) -> bool:
        return limit is None or close is None or close < limit

    first_section = doc.h2_lines[1] if len(doc.h2_lines) > 1 else None
    if ((doc.legend_line is None or band.open_line < doc.legend_line) and before(doc.legend_line)
            and (first_section is None or band.open_line < first_section) and before(first_section)):
        return "cover"
    def within(start: int, stop: Optional[int]) -> bool:
        return start < band.open_line and (stop is None or band.open_line < stop) and before(stop)

    if doc.what_matters is not None and within(doc.what_matters.line, _next_h2_after(doc, doc.what_matters.line)):
        return "what_matters"
    closing = closing_chapter(doc)
    if closing is not None and within(closing.line, _next_h2_after(doc, closing.line)):
        return "closing"
    return None


def _band_content(doc: Doc, band: Band) -> Tuple[int, List[Tuple[str, str, int]]]:
    """The content lines a band carries and what it should not: (count, [(kind, what, line)]).
    A tiles band is the plinth's content and counts; blank lines and other comment marks do not."""
    lines = doc.source_lines
    end = (band.close_line - 1) if band.close_line else len(lines)
    count, carried = 0, []
    for n in range(band.open_line, end):
        ln = lines[n].rstrip()
        line = n + 1
        s = ln.strip()
        if not s:
            continue
        if any(a < line < b for a, b in doc.tile_ranges + doc.adds_ranges):
            count += 1
            continue
        if EXHIBIT_MARK.match(ln) or EXHIBIT_IMAGE.match(ln) or EXHIBIT_HEAD.match(ln):
            carried.append(("band_carries_evidence", "an exhibit", line))
        elif IMAGE_LINE.match(ln):
            carried.append(("band_carries_evidence", "a figure", line))
        elif TABLE_ROW.match(ln):
            carried.append(("band_carries_evidence", "a table", line))
        elif CHAPTER_LINE.match(ln):
            carried.append(("band_carries_heading", "a chapter heading", line))
        elif s.startswith("#"):
            carried.append(("band_carries_heading", "a heading", line))
        elif s.startswith("<!--"):
            continue
        count += 1
    return count, carried


def handoff_language(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: 'publish', 'publishable', 'safe to say', 'ready to run', 'cleared for' inside the
    decision layer (from the What matters heading through the end of the Reporting value section).
    The handoff is qualified: the record supports a finding, the newsroom decides what runs."""
    if not doc.standard:
        return []
    starts = [doc.what_matters.line] if doc.what_matters is not None else []
    rv = next((n for n in doc.h2_lines if REPORTING_VALUE_H2.match(strip_bold(H2_LINE.match(doc.source_lines[n - 1].rstrip()).group(1)))), None)
    if rv is not None:
        starts.append(rv)
    if not starts:
        return []
    start = min(starts)
    last = max(starts)
    stop = _next_h2_after(doc, last) or (len(doc.source_lines) + 1)
    out = []
    for n in range(start, stop - 1):
        ln = doc.source_lines[n]
        for m in HANDOFF_CUE.finditer(ln):
            out.append(("handoff_publish_word", f"L{n + 1}: '{m.group(0)}' in the decision layer; the record supports, the newsroom decides"))
    return out


def band_budget_for(n_chapters: int) -> int:
    """Two dark fields for any document (orientation, the cover plinth; synthesis, one band), a
    third from eight chapters, never more (the four-page mock showed the earlier
    one-per-four-chapters rule forbidding the closer on every short report)."""
    return BAND_MAX if n_chapters >= BAND_THIRD_AT else BAND_BASE


def bands(doc: Doc) -> List[Tuple[str, str]]:
    """Fail class: every dark field is closed, unnested, sits in one of its three positions (the
    cover plinth before the legend and every section, the What-matters closer, the closing
    chapter's opener), one field per position, and carries words or the tiles, never a heading,
    a figure, an exhibit or a table (the evidence lives on paper)."""
    if not doc.standard or not (doc.bands or doc.band_faults):
        return []
    out = list(doc.band_faults)
    seen: Dict[str, int] = {}
    for b in doc.bands:
        if b.close_line is None:
            out.append(("band_unclosed", f"L{b.open_line}: the band never closes (write <!-- /band -->)"))
        if b.position is None:
            out.append(("band_position", f"L{b.open_line}: a dark field outside its three positions (the cover "
                                         "plinth before the legend, the What-matters closer, the closing chapter's opener)"))
        elif b.position in seen:
            out.append(("band_repeat", f"L{b.open_line}: a second dark field in the {b.position} position "
                                       f"(the first opens at L{seen[b.position]})"))
        else:
            seen[b.position] = b.open_line
        count, carried = _band_content(doc, b)
        if count == 0:
            out.append(("band_empty", f"L{b.open_line}: the band carries nothing"))
        for kind, what, line in carried:
            out.append((kind, f"L{line}: the band at L{b.open_line} carries {what}; the evidence lives on paper"))
    return out


def band_budget(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: more dark fields than the budget (two for any document, three from eight chapters)."""
    if not doc.standard or not doc.bands:
        return []
    cap = band_budget_for(len(doc.chapters))
    if len(doc.bands) > cap:
        return [("band_over_budget", f"{len(doc.bands)} dark field(s) for {len(doc.chapters)} chapter(s); "
                                     f"the budget is {cap}")]
    return []


def verbatim_blocks(doc: Doc) -> List[Tuple[str, str]]:
    """Fail class: every `<!-- verbatim -->` closes before the next opens, and no close stands alone.
    An open mark that never closes would exempt the rest of the document from the voice warns."""
    out, open_line = [], None
    for n, ln in enumerate(doc.source_lines, 1):
        if VERBATIM_OPEN.match(ln):
            if open_line is not None:
                out.append(("verbatim_unclosed", f"L{open_line}: a verbatim block opens again at L{n} "
                                                 "before it closes (write <!-- /verbatim -->)"))
            open_line = n
        elif VERBATIM_CLOSE.match(ln):
            if open_line is None:
                out.append(("verbatim_unclosed", f"L{n}: a <!-- /verbatim --> with no block open"))
            open_line = None
    if open_line is not None:
        out.append(("verbatim_unclosed", f"L{open_line}: the verbatim block never closes (write <!-- /verbatim -->)"))
    return out


def tile_repeat(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: a cover tile's value repeated inside What matters. The cover's numbers are
    coordinates (scale, exposure, actors, evidence base); the findings are propositions, and a
    reader who meets the same number on the cover, the findings page and the chapter reads a
    document that repeats itself."""
    wm = doc.what_matters
    if not doc.standard or wm is None or not doc.tiles:
        return []
    stop = _next_h2_after(doc, wm.line)
    text = "\n".join(doc.source_lines[wm.line:(stop - 1) if stop else len(doc.source_lines)])
    text = re.sub(r"(?m)^\s*\d{1,2}\.\s", "", text)      # a finding's own list numeral is not a repeat
    out = []
    for band in doc.tiles:
        for t in band:
            if _in_body(t.value, text):
                out.append(("tile_value_in_findings", f"L{t.line}: {t.value} ({t.label}) repeats in What matters"))
    return out


# --- the template critique lints ------------------------

def tile_roles(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: the cover carries two to four tiles, the first is the consequence or scale
    (never the research performed), and a record-base tile (records reviewed, entities examined,
    sources cited) appears at most once. The critique: a larger number of records does not mean
    a stronger investigation, and the cover states the finding, not the volume of work."""
    tiles = [t for band in doc.tiles for t in band]
    if not tiles:
        return []
    out = []
    n = len(tiles)
    if n < TILE_MIN or n > TILE_MAX:
        out.append(("tile_count_off", f"{n} cover tile(s); two to four meaningful facts (consequence or scale, "
                                      "a key count, the record base quietly, the unresolved count)"))
    base = [t for t in tiles if RECORD_BASE.search(t.label)]
    if base and base[0] is tiles[0]:
        out.append(("tile_record_base_first", f"L{tiles[0].line}: {tiles[0].value} ({tiles[0].label}) leads the cover; "
                                              "the first slot is the consequence or scale, the record base sits later and quieter"))
    if len(base) > 1:
        out.append(("tile_record_base_many", f"{len(base)} record-base tiles ({'; '.join(t.value + ' ' + t.label for t in base)}); "
                                             "at most one, the cover states the finding, not the research performed"))
    return out


def dek_finding(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: the dek (the italic line under the title) is the one-sentence finding, not a
    teaser: it names what the record shows. An unresolved clause is allowed when the gap is itself
    the finding and never required (see FRONT_HEDGE)."""
    if not doc.standard or not doc.dek:
        return []
    if ESTABLISHED_CUE.search(doc.dek):
        return []
    return [("dek_not_a_finding", f"L{doc.dek_line}: the dek reads as a teaser; write it as the one-sentence finding "
                                  "(what the records show)")]


def finding_support(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: on the findings page the proposition dominates and the provenance is one
    short line ('Established by the registry filing and the council minutes [Primary]. Chapter
    01.'); support past FINDING_SUPPORT_MAX_WORDS is a second finding or a paragraph of the chapter."""
    wm = doc.what_matters
    if not doc.standard or wm is None:
        return []
    out = []
    for it in wm.items:
        m = _BOLD.match(it.text)
        if not m:
            continue
        n = len(it.text[m.end():].split())
        if n > FINDING_SUPPORT_MAX_WORDS:
            out.append(("finding_support_long", f"L{it.line}: item {it.number} carries {n} words after its proposition "
                                                f"(cap {FINDING_SUPPORT_MAX_WORDS}); the finding dominates, the provenance is one line"))
    return out


def closer_text(doc: Doc) -> Optional[str]:
    """The What-matters closer: the dark field in the what_matters position, else the quoted
    lines inside the section; None when the section carries neither."""
    wm = doc.what_matters
    if wm is None:
        return None
    stop = _next_h2_after(doc, wm.line) or (len(doc.source_lines) + 1)
    band = next((b for b in doc.bands if b.position == "what_matters"), None)
    if band is not None:
        end = (band.close_line - 1) if band.close_line else (stop - 1)
        lines = [doc.source_lines[n] for n in range(band.open_line, end)]
    else:
        lines = [doc.source_lines[n] for n in range(wm.line, stop - 1) if QUOTE_LINE.match(doc.source_lines[n].rstrip())]
    parts = []
    for ln in lines:
        s = ln.strip()
        if not s or s.startswith("<!--"):
            continue
        q = QUOTE_LINE.match(ln.rstrip())
        parts.append(q.group(1).strip() if q else s)
    text = " ".join(parts).strip()
    return text or None


def bottom_line(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: the findings page closes on the bottom line, one short paragraph that says
    the strongest thing the record establishes; a closer that restates the findings, or none at
    all, is the critique's finding on the black box. What remains unresolved may close it when
    the gap is the point, and is not required."""
    if not doc.standard or doc.what_matters is None:
        return []
    text = closer_text(doc)
    if text is None:
        from wt.checkers import finding_memo as fm
        if fm.partner("\n".join(doc.source_lines)):
            return []       # an outside editor's second read of one briefing: no box restating a briefing's front
        return [("bottom_line_missing", f"L{doc.what_matters.line}: What matters carries no closing line "
                                        "(the bottom line: the strongest thing the record establishes)")]
    out = []
    if not ESTABLISHED_CUE.search(text):
        out.append(("bottom_line_shape", "the closer names nothing the record establishes: " + text[:60]))
    return out


def front_hedge(doc: Doc, partner_gate: bool = False) -> List[Tuple[str, str]]:
    """Warn class ("Do not hedge anywhere upfront"):
    the dek, the What matters findings and closer, and the cover tiles carry no hedge that
    describes an absence as the desk's own shortfall ("the records do not establish", "it is
    possible to establish", "appears lawful"). State what the subject does or does not disclose
    ("Neither company publishes how many homes are unique"), or move the limit to What not to
    conclude. A chapter's Not established line is exempt, because that is where a limit binds."""
    if not doc.standard:
        return []
    out = []
    for line, text in front_spots(doc):
        if line in doc.verbatim_source:
            continue
        for m in FRONT_HEDGE.finditer(text):
            out.append(("front_hedge", f"L{line}: '{m.group(0)}' on the front page; state what the subject "
                                       "discloses or does not, or move the limit to What not to conclude"))
    if not partner_gate:          # a partner briefing under its rule date reads these as front_open_hedge, FAIL
        out.extend(_open_hedges(doc))
    return out


# front_hedge passed one briefing's
# fronts of v2.0 and v2.2, which opened their findings on the desk's shortfall: "is still outstanding",
# "is still undocumented", "no record read shows the payment", "no record read ties him". The outside
# editor graded those answers weak and partial. The forms below are read where the front opens: the
# dek, a numbered finding, a section's heading and first paragraph, the closer and the tiles. A limit
# stated at the end of a section, after the lead and its next record, is where the maintainer's own v3.1 front
# puts it, and it stays allowed.
FRONT_OPEN_HEDGE = re.compile(
    r"\bstill (?:outstanding|undocumented|unknown|unresolved|unconfirmed)\b"
    r"|\bnot yet (?:documented|known|established|found|confirmed)\b"
    r"|\bno record (?:read|reviewed|held|seen)\b", re.I)


def front_spots(doc: Doc) -> List[Tuple[int, str]]:
    """(line, text) for the places the front opens: the dek, each numbered finding, each section's
    heading and first paragraph, the closer, the cover tiles. Pure."""
    spots: List[Tuple[int, str]] = []
    if doc.dek:
        spots.append((doc.dek_line, doc.dek))
    if doc.what_matters is not None:
        for u in front_sections(doc):
            if u.kind == "item":
                spots.append((u.line, u.text))
            else:
                spots.append((u.line, u.title + ". " + (u.paragraphs[0] if u.paragraphs else "")))
        closer = closer_text(doc)
        if closer:
            spots.append((doc.what_matters.line, closer))
    for band in doc.tiles:
        spots.extend((t.line, " ".join((t.label, t.scope))) for t in band)
    return spots


def open_spots(doc: Doc) -> List[Tuple[int, str]]:
    """Where the front opens, narrower than front_spots: a numbered finding's bold proposition (the
    limit after it, as one briefing's item 4 carries one, is after the lead), a section's heading
    and first paragraph, the dek, the closer and the cover tiles. Pure."""
    spots: List[Tuple[int, str]] = []
    if doc.dek:
        spots.append((doc.dek_line, doc.dek))
    if doc.what_matters is not None:
        for u in front_sections(doc):
            spots.append((u.line, u.title if u.kind == "item"
                          else u.title + ". " + (u.paragraphs[0] if u.paragraphs else "")))
        closer = closer_text(doc)
        if closer:
            spots.append((doc.what_matters.line, closer))
    for band in doc.tiles:
        spots.extend((t.line, " ".join((t.label, t.scope))) for t in band)
    return spots


def _open_hedges(doc: Doc) -> List[Tuple[str, str]]:
    out = []
    for line, text in open_spots(doc):
        if line in doc.verbatim_source:
            continue
        for m in FRONT_OPEN_HEDGE.finditer(text):
            out.append(("front_open_hedge", f"L{line}: '{m.group(0)}' where the front opens; lead with what the "
                                            "records show and the record or person that can move it, and put "
                                            "the limit after them"))
    return out


def front_open_hedge(doc: Doc) -> List[Tuple[str, str]]:
    """Fail class for a partner briefing under its rule date: the front opens on
    no shortfall of the desk's (FRONT_OPEN_HEDGE). Other documents read the same forms in front_hedge,
    warn class."""
    if not doc.standard:
        return []
    return _open_hedges(doc)


# Previously reported (recon 2.4, one newsroom's file engine's
# existing-coverage section, and 2.9): a package with findings says what was already public about
# each and by whom, so the lead-is-not-a-finding line is visible on the page. One row per finding:
# finding, reported by (outlet, byline), date, URL, what this package adds; a finding with no prior
# coverage says so and names the searches that looked (the search record renders them).
PRIOR_H2 = re.compile(r"^previously reported$", re.I)
PRIOR_COLUMNS = ("finding", "reported by", "date", "url", "adds")
# The newsroom's one-word verdict per finding: `novel` reads
# as "no coverage found in the searches named", never as "new"; `under-reported` is covered with
# a dimension the coverage lacked (the sweet spot); `well-covered` adds nothing the coverage lacks.
COVERAGE_WORDS = ("novel", "none located", "under-reported", "well-covered")
_TABLE_SEP = re.compile(r"^\s*:?-{3,}:?\s*$")


def prior_coverage_section(doc: Doc) -> Optional[Tuple[int, str]]:
    for n in doc.h2_lines:
        name = strip_bold(H2_LINE.match(doc.source_lines[n - 1].rstrip()).group(1))
        if PRIOR_H2.match(name):
            stop = _next_h2_after(doc, n) or (len(doc.source_lines) + 1)
            return n, "\n".join(doc.source_lines[n:stop - 1])
    return None


def prior_coverage(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: a findings document carries a 'Previously reported' section, and the section is
    the table (Finding, Reported by, Date, URL, Coverage, What this package adds); the content can
    beat it (a subject nobody has reported still gets a row saying so and the searches). Since
    M10 of an earlier job each row carries a one-word coverage verdict from
    COVERAGE_WORDS; a table without the column warns `prior_coverage_no_verdict`, a row whose
    verdict is not one of the words warns `prior_coverage_shape`. From finding_memo.py::EDITOR_FROM,
    `novel` warns `prior_coverage_novel`: a search supports "none located", which holds for the searches
    named, and coverage measures attention, so what is original goes in its own words. The narrow form
    (an outside editor's second read of one briefing) folds publisher, date and link into one Reported cell,
    which then carries a link or "none located", and keeps the verdict inside "Standing of the addition"."""
    if not doc.standard or doc.what_matters is None:
        return []
    sec = prior_coverage_section(doc)
    if sec is None:
        return [("prior_coverage_missing", "a findings page and no 'Previously reported' section (one row per "
                                           "finding: reported by, date, URL, coverage, what this package adds)")]
    n, text = sec
    lines = text.split("\n")
    header, header_at = None, None
    for i, ln in enumerate(lines):
        if TABLE_ROW.match(ln):
            header = [c.strip().lower() for c in ln.strip().strip("|").split("|")]
            header_at = i
            break
    # The narrow form (an outside editor's second read of one briefing): publisher, date and link in one Reported
    # cell, and the verdict inside "Standing of the addition" in place of its own Coverage column.
    def col(test):
        return next((i for i, h in enumerate(header or []) if test(h)), None)
    ri = col(lambda h: "reported" in h)
    ui = col(lambda h: ("url" in h or "link" in h) and "reported" not in h)
    di = col(lambda h: "date" in h and "reported" not in h)
    folded = ri is not None and (ui is None or di is None)
    wanted = ("finding", "reported", "adds") if folded else PRIOR_COLUMNS
    if header is None or not all(any(c in h for h in header) for c in wanted):
        return [("prior_coverage_shape", f"L{n}: the section is not the table "
                                         "(Finding | Reported (publisher, date, link) | What this package adds | "
                                         "Standing of the addition)")]
    ci = col(lambda h: "coverage" in h and not h.startswith("standing"))
    si = col(lambda h: h.startswith("standing"))
    if ci is None and si is None:
        return [("prior_coverage_no_verdict", f"L{n + 1 + header_at}: the table has no Coverage column and no "
                                              "Standing of the addition; each finding carries a verdict, none located "
                                              "| under-reported | well-covered")]
    from wt.checkers import finding_memo as fm
    flag_novel = fm.from_editor_date("\n".join(doc.source_lines))
    out = []
    for i, ln in enumerate(lines[header_at + 1:], start=header_at + 1):
        if not TABLE_ROW.match(ln):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if all(_TABLE_SEP.match(c) for c in cells):
            continue
        cell = (lambda k: cells[k] if k is not None and k < len(cells) else "")
        if ci is not None:
            word = cell(ci).lower()
        else:
            standing = cell(si).lower()
            word = ("none located" if _HISTORY_NONE_FOUND.search(standing) else
                    next((w for w in COVERAGE_WORDS if w in standing), standing))
        if word not in COVERAGE_WORDS:
            out.append(("prior_coverage_shape", f"L{n + 1 + i}: coverage {word!r} is not one of "
                                                "none located | under-reported | well-covered"))
        elif word == "novel" and flag_novel:
            out.append(("prior_coverage_novel", f"L{n + 1 + i}: 'novel' claims more than a search shows; write "
                                                "'none located', which holds for the searches named"))
        reported = cell(ri)
        if folded and ui is None and "http" not in reported and not re.search(r"\bnone (?:located|found)\b|"
                                                                              + _HISTORY_NONE_FOUND.pattern,
                                                                              reported, re.I):
            out.append(("prior_coverage_shape", f"L{n + 1 + i}: the Reported cell carries the publisher, the date and "
                                                "the link, or 'none located' with the searches"))
    return out


def cautions_section(doc: Doc) -> Optional[Tuple[int, str]]:
    """The what-not-to-conclude section (or its earlier names), as (line, text)."""
    for n in doc.h2_lines:
        name = strip_bold(H2_LINE.match(doc.source_lines[n - 1].rstrip()).group(1))
        if CAUTIONS_H2.match(name):
            stop = _next_h2_after(doc, n) or (len(doc.source_lines) + 1)
            return n, "\n".join(doc.source_lines[n:stop - 1])
    return None


def cautions(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: a document with a findings page carries a 'What not to conclude' section, and
    at least one of its lines says what a fact does not establish (formation seven days before
    the vote does not establish favoritism); the strongest innocent reading in prose alone is
    the earlier Landmines form."""
    if not doc.standard or doc.what_matters is None:
        return []
    sec = cautions_section(doc)
    if sec is None:
        return [("cautions_missing", "a findings page and no 'What not to conclude' section (each line: X does not establish Y)")]
    n, text = sec
    if not NEGATION_CUE.search(text):
        return [("cautions_no_negation", f"L{n}: no line in the section says what a fact does not establish")]
    return []


# The two-property rule (the workshop kit's synthesis prompt):
# a coverage limit is the source's property and a run failure is this run's property. A negative
# row whose reason says the search broke (a 429, a timeout, an error, a query never re-run) and
# still reads "not found" writes the second as the first, and the reader takes it as a fact
# about the world. And a negative row that states no search at all is a claim with no basis.
NEGATIVE_TABLE = re.compile(r"negative finding", re.I)
ABSENT_STATUS = re.compile(r"^\s*(not found|none|none found|absent|no record|nothing)\s*$", re.I)
FAILURE_CUE = re.compile(
    r"\b(429|5\d\d|rate[- ]?limit\w*|throttl\w*|timed? ?out|time-out|could not be reached|unreachable|"
    r"returned an error|server error|not re-?run|did not run|never ran|was blocked|refused the request)\b", re.I)
SEARCH_CUE = re.compile(r"\b(search\w*|quer\w+|reviewed|review of|reviewed in full|returned|results?|checked|"
                        r"read in full|exact (?:phrase|match)|looked up|index(?:ed)?)\b", re.I)


def limit_vs_failure(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: over every negative-searches table (a 'Negative finding' header) and every
    table row whose status cell is an absence ('Not found'), the reason cell must state a search,
    and a reason that names a run failure must not be written as an absence."""
    out: List[Tuple[str, str]] = []
    lines = doc.body.split("\n")
    i = 0
    while i < len(lines):
        if not (TABLE_ROW.match(lines[i]) and (i == 0 or not TABLE_ROW.match(lines[i - 1]))):
            i += 1
            continue
        rows, j = read_table_rows(lines, i)
        if not rows:
            i = j
            continue
        header = [strip_bold(c).strip() for c in rows[0]]
        negative_table = bool(header) and any(NEGATIVE_TABLE.search(h) for h in header)
        for n, row in enumerate(rows[1:], 2):
            cells = [strip_bold(c).strip() for c in row]
            if negative_table:
                if len(cells) < 3:
                    continue
                finding, source, reason = cells[0], cells[1], cells[2]
            else:
                hit = next((k for k, c in enumerate(cells) if ABSENT_STATUS.match(c)), None)
                if hit is None:
                    continue
                finding, source = cells[0], (cells[1] if len(cells) > 1 else "")
                reason = " ".join(cells[hit + 1:])
            where = f"body L{i + n}: '{finding[:50]}' ({source[:40]})"
            if FAILURE_CUE.search(reason):
                out.append(("failure_as_absence", f"{where}: the reason names a run failure "
                                                  f"('{FAILURE_CUE.search(reason).group(0)}') and the row is "
                                                  "written as an absence; a search that broke is not a search "
                                                  "that found nothing"))
            elif not SEARCH_CUE.search(reason):
                out.append(("absence_no_search", f"{where}: the row states no search (source, terms, what was "
                                                 "reviewed) behind the absence"))
        i = j
    return out


def ledgers(doc: Doc) -> List[Tuple[int, List[str], List[List[str]]]]:
    """Every ID-headed table, as (body line, header cells, rows)."""
    out = []
    lines = doc.body.split("\n")
    i = 0
    while i < len(lines):
        if TABLE_ROW.match(lines[i]) and (i == 0 or not TABLE_ROW.match(lines[i - 1])):
            rows, j = read_table_rows(lines, i)
            if rows and strip_bold(rows[0][0]).strip().upper() == "ID":
                out.append((i + 1, [strip_bold(c) for c in rows[0]], rows[1:]))
            i = j
        else:
            i += 1
    return out


def ledger(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: the source ledger is evidence architecture, not a bibliography. A document whose
    exhibits cite S-ids carries a ledger; the ledger names what each source establishes (an
    'Establishes' column, the critique's 'claim supported'); and every id an exhibit cites is a
    row, so the reader is never sent away to learn where a claim came from."""
    if not doc.standard:
        return []
    cited: Set[str] = set()
    for e in doc.exhibits:
        cited.update(SOURCE_ID.findall(e.lines.get("source", "")))
    tables = ledgers(doc)
    if not tables:
        if cited:
            return [("ledger_missing", f"exhibits cite {', '.join(sorted(cited))} and the document carries no source ledger "
                                       "(an ID-headed table)")]
        return []
    out = []
    held: Set[str] = set()
    for line, header, rows in tables:
        if not any(CLAIM_COLUMN.search(h) for h in header):
            out.append(("ledger_no_claim_column", f"body L{line}: the ledger names no 'Establishes' column "
                                                  "(what claim each source supports)"))
        held.update(strip_bold(r[0]).strip() for r in rows if r)
    for sid in sorted(cited - held):
        out.append(("ledger_id_missing", f"{sid} is cited by an exhibit and absent from the source ledger"))
    return out


# what the text says each ledger
# row carries, and a count set beside the id range its chip cites.
# the promise places the records in the document's own ledger ("is in the ledger at the end with its ..."); a
# sentence about another file's columns ("the index lists every ledger ID with its ...") is not one
LEDGER_PROMISE = re.compile(r"\b(?:in|on)\s+the\s+(?:source\s+)?ledger\b[^.]{0,60}?\bwith\s+((?:its|the)\s[^.]+)", re.I)
# a promised attribute, longest first, and the header words that carry it
LEDGER_ATTRS = (("source class", r"class|type|label|tier"), ("review status", r"status"),
                ("date read", r"date|read"), ("custodian", r"custodian"), ("class", r"class|type|label|tier"),
                ("status", r"status"), ("date", r"date|read"), ("locator", r"locator|link|url|record"),
                ("link", r"link|url|locator"), ("url", r"url|link|locator"), ("hash", r"hash|sha"),
                ("access", r"access"))
LIST_SPLIT = re.compile(r",\s*(?:and\s+)?|\s+and\s+")


def ledger_promise(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: a sentence that says what each ledger row carries ("in the ledger at the end with its custodian,
    its source class ... and the date read") names only attributes some ID-headed ledger's header carries. It
    reads documents without the standard stamp too. An item the attribute table does not know is left alone, and
    a sentence about a companion file's columns is not read."""
    headers = [[h.strip().lower() for h in hdr] for _, hdr, _ in ledgers(doc)]
    if not headers:
        return []
    out = []
    for n, ln in enumerate(doc.body.split("\n"), 1):
        if TABLE_ROW.match(ln):
            continue
        for m in LEDGER_PROMISE.finditer(ln):
            for item in LIST_SPLIT.split(m.group(1)):
                item = re.sub(r"^(?:its|the)\s+", "", item.strip().lower())
                attr = next((a for a, _ in LEDGER_ATTRS if re.match(re.escape(a) + r"\b", item)), None)
                if attr is None:
                    continue
                rx = dict(LEDGER_ATTRS)[attr]
                if not any(re.search(r"\b(?:" + rx + r")", h) for hdr in headers for h in hdr):
                    out.append(("ledger_promise", f"body L{n}: the text promises each ledger row's {attr}; "
                                                  "no ledger column carries it"))
    return out


CHIP_RANGE = re.compile(r"\b([A-Z]{1,3})(\d{2,4}) to \1(\d{2,4})\b")
COUNT_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty".split())}
COUNTED = re.compile(r"(?<![\w,.\-])(" + "|".join(COUNT_WORDS) + r"|\d{1,3})\s+(?:\w+\s+)?(people|persons|profiles|"
                     r"companies|records|entries|posts|filings|accounts|names|firms|employees|men|women|"
                     r"individuals|entities|documents)\b", re.I)
SENTENCE_END = re.compile(r"[.!?;:]\s+(?=\S)")


def _chip_ids(chip: str) -> Set[str]:
    """The ids a chip cites under the prefixes of its ranges: 'P03 to P05, P08' -> {P03, P04, P05, P08}."""
    ids: Set[str] = set()
    prefixes = set()
    for m in CHIP_RANGE.finditer(chip):
        p, a, b = m.group(1), int(m.group(2)), int(m.group(3))
        prefixes.add(p)
        ids.update(f"{p}{k:0{len(m.group(2))}d}" for k in range(a, b + 1))
    rest = CHIP_RANGE.sub(" ", chip)
    for p in prefixes:
        ids.update(re.findall(r"\b" + p + r"\d{2,4}\b", rest))
    return ids


def count_range(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: a count printed in the sentence a chip closes, where the chip cites an id range ("Eleven people
    name X as their employer [Secondary, profile, P03 to P11]"), equals the number of ids the chip cites. Only a
    chip's range is read (a range in parentheses or a table's prose is not a citation), table cells are read one
    by one, and a count joined to a capitalized word before it is a name ("Beta 59 names"), not a count."""
    out = []
    for n, ln in enumerate(doc.body.split("\n"), 1):
        for cell in (ln.split("|") if TABLE_ROW.match(ln) else [ln]):
            last = 0
            for chip in CHIP.finditer(cell):
                prev, last = last, chip.end()
                if not CHIP_RANGE.search(chip.group(0)):
                    continue
                before = cell[prev:chip.start()]
                ends = list(SENTENCE_END.finditer(before))
                sentence = before[ends[-1].end():] if ends else before
                counts = []
                for m in COUNTED.finditer(sentence):
                    head = sentence[:m.start()].rstrip().split()
                    if m.group(1).isdigit() and head and head[-1][:1].isupper():
                        continue
                    w = m.group(1).lower()
                    counts.append((m.group(0), COUNT_WORDS.get(w, int(w) if w.isdigit() else -1)))
                if not counts:
                    continue
                size = len(_chip_ids(chip.group(0)))
                if all(k != size for _, k in counts):
                    rng = ", ".join(r.group(0) for r in CHIP_RANGE.finditer(chip.group(0)))
                    out.append(("count_range", f"body L{n}: '{counts[0][0]}' against {rng} ({size} ids cited)"))
    return out


def _scan_lines(doc: Doc):
    """Body lines the word-level lints read: link targets dropped; figure and exhibit heads,
    comments, the masthead and table rules skipped; section headings read without their hashes."""
    for ln in doc.body.split("\n"):
        s = ln.strip()
        if not s or s.startswith(("![", "<!--", "# ")) or s.upper().startswith("EXHIBIT"):
            continue
        if TABLE_ROW.match(ln) and all(set(c.strip()) <= set("- :") for c in s.strip("|").split("|")):
            continue
        yield re.sub(r"\]\([^)]*\)", "]", ln.lstrip("#"))


def acronyms(doc: Doc, known=()) -> List[Tuple[str, str]]:
    """Warn class: an acronym the document uses and never defines as 'Full Name (ACR)'. A run of
    capitals inside an identifier (an aircraft registration) is not an acronym, and a term the partner's
    own assignment uses (`known`, a partner's acronym) is theirs already."""
    if not doc.standard:
        return []
    used: Dict[str, int] = {}
    defined: Set[str] = set(known or ())
    for ln in _scan_lines(doc):
        defined.update(ACRONYM_DEFINED.findall(ln))
        for m in ACRONYM.finditer(ln):
            tok = m.group(0)
            if tok in ACRONYM_ALLOW or ROMAN.match(tok):
                continue
            if m.start() >= 2 and ln[m.start() - 1] == "-" and ln[m.start() - 2].isalnum():
                continue
            used[tok] = used.get(tok, 0) + 1
    return [("acronym_undefined", f"{tok} ({n}x) is never defined as 'Full Name ({tok})'")
            for tok, n in sorted(used.items()) if tok not in defined]


@lru_cache(maxsize=65536)
def _fold(s: str) -> str:
    """The shared fold (wt.sources._base.fold): the ASCII-ignore it replaced deleted the dotless i
    and every Cyrillic letter, so a Latin spelling and the Turkish one never met."""
    return _script_fold.fold(s)


def _edit1(a: str, b: str) -> bool:
    """True when a and b are one substitution, insertion or deletion apart."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    for k in range(len(long_)):
        if long_[:k] + long_[k + 1:] == short:
            return True
    return False


def _plural_pair(a: str, b: str) -> bool:
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return long_ in (short + "s", short + "es") or (short.endswith("y") and long_ == short[:-1] + "ies")


def _demonym_pair(a: str, b: str) -> bool:
    """A place and its adjective, one letter apart (America / American, Austria / Austrian): two words,
    not one name spelled two ways (one briefing's front)."""
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return short.endswith("a") and long_ == short + "n"


# A quotation on one line, straight or curly. An odd quote mark (inches, a stray) pairs wrongly;
# only name_variants reads it, to tell the source's spelling from the desk's.
QUOTED_SPAN = re.compile(r'"[^"\n]*"|\u201c[^\u201d\n]*\u201d')


def name_variants(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: one name spelled two ways (a diacritic dropped, a letter swapped), read from
    capitalized words of five letters or more that occur mid-sentence, so sentence openers are
    never compared; a word the document also uses in lowercase is a common word, not a name, and
    leaves the one-letter-apart check. One report printed two names twice, one letter apart. A spelling met only inside a quotation is the source's, not a second spelling of
    the desk's: a briefing may write Zurich and quote the German "in Zürich".
    That holds for the diacritic check only; a one-letter slip inside a quotation still counts."""
    if not doc.standard:
        return []
    mid: Dict[str, Dict[str, int]] = {}
    voiced: Dict[str, Set[str]] = {}
    for ln in _scan_lines(doc):
        quoted = [q.span() for q in QUOTED_SPAN.finditer(ln)]
        for m in NAME_TOKEN.finditer(ln):
            prev = ln[:m.start()].rstrip()
            if not prev or prev[-1] in SENTENCE_STARTERS:
                continue
            key = _fold(m.group(0))
            mid.setdefault(key, {})
            mid[key][m.group(0)] = mid[key].get(m.group(0), 0) + 1
            if not any(a <= m.start() < b for a, b in quoted):
                voiced.setdefault(key, set()).add(m.group(0))
    out = []
    for key in sorted(mid):
        raws = sorted(mid[key])
        if len(raws) > 1 and len(voiced.get(key, ())) > 1:
            out.append(("name_variant", " / ".join(raws) + " (one name, two spellings)"))
    lowered = {_fold(w) for w in set(re.findall(r"\b[a-z\u00df-\u00f6\u00f8-\u00ff\u0100-\u017f]{5,}\b", doc.body))}
    keys = [k for k in sorted(mid) if len(k) >= 6 and k not in lowered]   # a common word, not a name
    for x, y in _edit1_candidates(keys):
        a, b = keys[x], keys[y]
        if _edit1(a, b) and not _plural_pair(a, b) and not _demonym_pair(a, b):
            ra, rb = sorted(mid[a])[0], sorted(mid[b])[0]
            out.append(("name_near_variant", f"{ra} / {rb} (one letter apart)"))
    return out


def _edit1_candidates(keys: List[str]) -> List[Tuple[int, int]]:
    """Every index pair (x < y, in the order of a nested loop over `keys`) that could be one edit
    apart, so name_variants compares a few pairs and not all of them. Two
    strings one substitution apart share the string with that position deleted, and two strings
    one insertion apart share the shorter one, so a pair that shares no key of the deletion index
    is never one edit apart. The index admits some pairs that are not (a transposition), and
    _edit1 still decides each one. The keys are distinct."""
    index: Dict[str, List[int]] = {}
    for i, k in enumerate(keys):
        for sig in {k, *(k[:j] + k[j + 1:] for j in range(len(k)))}:
            index.setdefault(sig, []).append(i)
    pairs: Set[Tuple[int, int]] = set()
    for members in index.values():
        for p in range(len(members)):
            for q in range(p + 1, len(members)):
                pairs.add((members[p], members[q]))
    return sorted(pairs)


# Only what is wrong in every instance. "In this briefing" is NOT: the legend uses it to tell a
# reader how to read the labels, and a scope line uses it to say what a classification rests on.
# Layout deixis is, because the reader's copy paginates differently and it is the writer's view of
# the page; so is any comparison with a draft of our own that the reader has never seen.
SELF_REFERENCE = re.compile(
    r"\b(?:the|see|as noted)\s+(?:line|paragraph|table|section|exhibit|page)\s+(?:above|below)\b"
    r"|\b(?:above|below)[,.]?\s+(?:we|the document|this document)\b"
    r"|\b(?:earlier|previous|first|last|prior)\s+(?:version|draft|pass|cut)\b"
    r"|\bin\s+(?:an\s+)?earlier\s+(?:version|draft)\b", re.I)


def self_reference(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: the drafting view leaking into the reader's view. A partner document says what the
    records show, not where they sit on the page or how the document differs from a draft the reader
    has never seen. Methodology is exempt: a disclosure about what was worked and
    withheld is addressed to the reader on purpose.

    LIMIT, stated so nobody trusts this further than it goes: a contrast that is only meta because of
    what it silently compares against ("two accounts, NOT ONE", against our own earlier draft) reads
    as ordinary prose and no pattern finds it. That one stays an editor's catch."""
    if not doc.standard:
        return []
    out, section = [], ""
    for n, raw in enumerate(doc.source_lines, start=1):
        ln = raw.rstrip()
        m = H2_LINE.match(ln)
        if m:
            section = strip_bold(m.group(1)).strip().lower()
            continue
        if is_back_matter_name(section) or ln.startswith(("<!--", "|")):
            continue
        ln = re.sub(r"\]\([^)]*\)", "]", ln)      # a link target is not prose (a filename carries a version)
        for hit in SELF_REFERENCE.finditer(ln):
            out.append(("self_reference",
                        f"L{n}: '{hit.group(0)}' is the document talking about itself"))
    return out


# Latent Trace's founder is never named or described in a deliverable ("do not say
# Latent Trace's founder ANYWHERE, EVER"). The work is the desk's: "we", "the desk", "Latent Trace".
# Named outright ("Latent Trace's founder", "founded Latent Trace", "our founder") it fails, and so does a
# bare "the founder", whoever it means: a subject's founder is named ("Quillmere's founder", "the founder
# of Quillmere", "Ixworth's manuscript"), as the judge's referents rule asks of every "the ...". No
# heuristic reliably guesses whom a bare "the founder" means (a founder who acts, the desk's work as a
# possessed noun, a compound such as "the founder's paper review"),
# so the lint guesses nothing. "the founder of" and "the founder and" pass. Files shipped
# before the rule fail it and sit in a baseline.
FOUNDER_MENTION = re.compile(
    r"\bLatent\s?Trace(?:'s|\u2019s)?\s+(?:co-?)?founders?\b"
    r"|\b(?:co-?)?founders?\s+of\s+Latent\s?Trace\b"
    r"|\b(?:co-?)?founded\s+Latent\s?Trace\b"
    r"|\bLatent\s?Trace\s+(?:was|is)\s+(?:co-?)?founded\b"
    r"|\bLatent\s?Trace\s*[,(]\s*(?:(?:which|that)\s+was\s+)?(?:co-?)?founded\b"      # an appositive
    r"|\b(?:our|the\s+desk(?:'s|\u2019s))\s+(?:co-?)?founders?\b"
    r"|\bthe\s+founder\b(?!\s+(?:of|and)\b)", re.I)


def founder_mention(doc: Doc) -> List[Tuple[str, str]]:
    """Fail class, every line of the source including tables, methodology and the ledger: a reference to
    Latent Trace's founder, or a bare "the founder" that leaves the reader to guess whose. Link targets
    are skipped (a URL is not prose)."""
    out = []
    for n, raw in enumerate(doc.source_lines, start=1):
        ln = re.sub(r"\]\([^)]*\)", "]", raw)
        for hit in FOUNDER_MENTION.finditer(ln):
            out.append(("founder_mention",
                        f"L{n}: '{hit.group(0)}': Latent Trace's founder is never described (write 'Latent Trace' "
                        "or 'the desk'); a subject's founder is named ('Quillmere's founder', 'Ixworth')"))
    return out


# The partner-facing register (the maintainer on a briefing: "what are all these 'you's'
# based on. very unprofessional"; "DO NOT SIGN LATENT TRACE UP FOR ADDITIONAL WORK"; "we have no idea what
# the newsroom holds and shouldn't presume"). A document with a "Prepared for <organisation>" line names the
# parties: the partner, the reporter, Latent Trace. The judge counted person by hand in each of rounds 14 to
# 21, and another briefing, published the next day, went out with 53 second-person forms because the rule
# stayed inside one job. A document published before the ruling is never
# failed retroactively.
REGISTER_FROM = "2026-10-14"
PREPARED_FOR_NAME = re.compile(r"^\s*\**\s*Prepared for\s+([^·|*\n]+?)\s*(?:[·|]|\*\*|$)", re.M)
SECOND_PERSON = re.compile(r"\b(?:you|your|yours|yourself|yourselves)\b|\byou(?:'|’)(?:re|d|ll|ve)\b", re.I)
FIRST_PERSON = re.compile(r"\b(?:[Ww]e|[Oo]urs?|[Oo]urselves|us)\b")       # "US" is the country
_IMPERATIVE_VERBS = ("Read|Check|Ask|Request|Pull|Obtain|Contact|Call|Compare|Confirm|Verify|Review|Search|Order|"
                     "File|Extract|Consult|Approach|Interview|Cross-check|Match|Test|Start|Begin|Prioriti[sz]e|"
                     "Focus|Treat|Use|Send|Buy|Purchase|Query|Subpoena|Lodge")
# A verb at the head of a sentence, a cell or a bold label, followed by its object. "Read together" and
# "Read against" are participles and pass; "Read October 3" is a retrieval log's date and passes.
READER_IMPERATIVE = re.compile(
    r"(?:^|(?<=[.!?]\s)|(?<=\|\s)|(?<=\*\*\s)|(?<=\*\*))(?:\d+\.\s+)?(?:\*\*)?(?:" + _IMPERATIVE_VERBS + r")\s+"
    r"(?!(?:January|February|March|April|May|June|July|August|September|October|November|December)\b)"
    r"(?:the|a|an|this|that|these|those|each|every|any|all|her|his|its|their|both|[A-Z][\w'’-]+)\b")
# Latent Trace signed up for work: an owner column, a cell that opens on the desk, or the desk as the
# subject of an acquisition verb. "Held copies are supplied on request" is the one first-party line.
DESK_COMMITMENT = re.compile(
    r"\b(?:Latent Trace|the desk|Research desk)(?:'s|’s)?\s*(?:will|would|can|could|is to|to)\s+(?:\w+\s+){0,3}?"
    r"(?:request|obtain|order|buy|purchase|file|pull|lodge|ask|run|send|approach|contact)\w*\b"
    r"|(?:^|\|)\s*(?:\d+\.\s*)?(?:Latent Trace|Research desk|the desk)(?:\s+or\s+[\w']+)?\s*;"
    r"|\bwaits? on (?:Latent Trace|the desk)(?:'s|’s)? authori[sz]ation\b"
    r"|\|\s*Owner(?:\s+and\s+status)?\s*\|", re.I)
_HOLDINGS = (r"\b(?:the newsroom|the reporter|the partner|{p})\s+(?:holds|has in hand|already has)\b"
             r"|\b(?:the newsroom|the reporter|{p})(?:'s|’s) (?:document|copy|file|records?|loan agreement|agreement|papers?)\b"
             r"|\bheld by (?:the newsroom|the reporter|{p})\b"
             r"|\bon (?:the newsroom|the reporter|{p})(?:'s|’s) authori[sz]ation\b")
DESK_TRANSLATION = re.compile(
    r"\b(?:our|Latent Trace(?:'s|’s)|the desk(?:'s|’s))\s+(?:own\s+)?translation\b"
    r"|\btranslated by (?:us|Latent Trace|the desk)\b", re.I)
_URLISH = re.compile(r"\S+/\S+")


def partner_facing(doc: Doc) -> Optional[str]:
    """The organisation a partner-facing document is prepared for, when the register rules bind: a
    "Prepared for" line, and a publication date on or after REGISTER_FROM or none. Pure."""
    m = PREPARED_FOR_NAME.search("\n".join(doc.source_lines))
    if not m:
        return None
    pub = (doc.meta.get("published") or "").strip()
    return None if pub and pub < REGISTER_FROM else m.group(1).strip()


def _register_lines(doc: Doc):
    """(lineno, text) over every source line a reader sees, tables included: the owner's verbatim block,
    code fences, block quotes, comments, link targets, URLs and inline quotations dropped."""
    held = verbatim_lines(doc.source_lines)
    fence = False
    for n, raw in enumerate(doc.source_lines, start=1):
        s = raw.strip()
        if s.startswith(("```", "~~~")):
            fence = not fence
            continue
        if fence or n in held or s.startswith((">", "<!--")):
            continue
        s = re.sub(r"\]\([^)]*\)", "]", s)
        s = _URLISH.sub(" ", re.sub(r"`[^`\n]*`", " ", s))
        yield n, INLINE_QUOTE.sub('""', s)


def partner_person(doc: Doc) -> List[Tuple[str, str]]:
    """Fail class: a second person ("you", "your") in a partner-facing document dated from REGISTER_FROM.
    The source's own words in quotation marks and the owner's verbatim block are exempt."""
    if partner_facing(doc) is None:
        return []
    return [("second_person", f"L{n}: '{m.group(0)}': a partner-facing document names the parties "
                              "(the partner, the reporter, Latent Trace), never 'you'")
            for n, s in _register_lines(doc) for m in SECOND_PERSON.finditer(s)]


def partner_register(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class, the rest of the partner register: the first person, a sentence that opens on an
    instruction to the reader, a row or line that signs Latent Trace up for work, a line that presumes
    what the newsroom holds, and a translation credited to the desk instead of to what made it."""
    partner = partner_facing(doc)
    if partner is None:
        return []
    holdings = re.compile(_HOLDINGS.format(p=re.escape(partner)), re.I)
    checks = (("first_person", FIRST_PERSON, "the first person; name Latent Trace"),
              ("reader_imperative", READER_IMPERATIVE, "an instruction to the reader; state what the record would resolve"),
              ("desk_commitment", DESK_COMMITMENT, "signs Latent Trace up for work; name the custodian and the status"),
              ("newsroom_holdings", holdings, "presumes what the newsroom holds or how it works; name the record"),
              ("desk_translation", DESK_TRANSLATION, "a translation credit names what made it (a language model, a named reader)"))
    out = []
    for n, s in _register_lines(doc):
        for kind, rx, why in checks:
            for m in rx.finditer(s):
                out.append((kind, f"L{n}: '{m.group(0).strip()}': {why}"))
    return out


# A control shows the search ran for its query, never that the index holds nothing ("its absence
# from every court, register and news index read, each against a control" is not an Established
# finding). A sentence that pairs a control with an absence is surfaced so the zero
# gets scoped to the queries and the records read; a sentence that states the limit ("an empty search
# proves neither departure nor absence") passes.
CONTROL_CUE = re.compile(r"\bcontrols?\b", re.I)
ABSENCE_CUE = re.compile(
    r"\b(?:absence|absent|silence|silent|holds? nothing|contains? nothing|holds? no (?:records?|entr(?:y|ies)|trace)"
    r"|does not exist|no such (?:record|company|entity))\b", re.I)
PROOF_LIMIT = re.compile(
    r"\b(?:proves?|shows?|establish(?:es)?)\s+(?:neither|no|nothing|only)\b|\bnever (?:proves?|shows?|establishes)\b"
    r"|\b(?:does|do) not (?:prove|show|establish)\b|\bnot (?:proof|evidence) of\b", re.I)


def control_absence(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: a sentence that pairs a search control with an absence, read as the index holding nothing."""
    if not doc.standard:
        return []
    return [("control_absence", f"L{n}: a control shows the search ran for its query, never that the index holds "
                                f"nothing; scope the zero to the queries and records read: {s[:80]}")
            for n, s in _prose_sentences(doc)
            if CONTROL_CUE.search(s) and ABSENCE_CUE.search(s) and not PROOF_LIMIT.search(s)]


def is_back_matter_name(name: str) -> bool:
    """Methodology and the source ledger: the sections that may address the reader about the document."""
    return name in ("methodology", "source ledger", "source index", "sources", "record ledger")


def right_of_reply(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: an adverse verb with no response line anywhere in the document (the subject's
    denial, or the line that comment was sought and what came back)."""
    if not doc.standard:
        return []
    m = ADVERSE_CUE.search(doc.body)
    if m and not RESPONSE_CUE.search(doc.body):
        return [("right_of_reply_absent", f"'{m.group(0)}' appears and no response line does "
                                          "(denies, did not respond, declined to comment, ...)")]
    return []


def _back_matter(doc: Doc) -> str:
    """Where a closing obligation is discharged: the methodology section, or the whole body in a
    document that has none."""
    return doc.methods_text if doc.has_methods else doc.body


def comment_status(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class, the handoff gate: a package with a findings page states its OWN comment posture
    as its own sentence, early in the methodology. Who was approached, when, through whom, and what
    came back; or that no one was approached and the request is the newsroom's. A denial quoted in
    chapter three clears `right_of_reply` and does not clear this: the partner is deciding whether
    to publish, and whether the subjects have been put on notice is the first thing its editors and
    its counsel will ask."""
    if not doc.standard or doc.what_matters is None:
        return []
    if COMMENT_POSTURE.search(_back_matter(doc)):
        return []
    where = "the methodology" if doc.has_methods else "the document"
    return [("comment_status_absent",
             f"a findings page and no comment-status sentence in {where} (who was approached and "
             "what came back, or that comment was sought from no one and the request is the "
             "newsroom's)")]


def exhibit_rights(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class, the handoff gate: a document that reproduces anything (a figure, an exhibit)
    says who holds the rights in it and what the partner clears before republishing. A chart the
    desk built from its own ledger owes the sentence too, and it is a short one; the point is that
    the partner's picture desk learns from the package whether there is anything to clear."""
    if not doc.standard or not (doc.figures or doc.exhibits):
        return []
    if RIGHTS_CUE.search(_back_matter(doc)):
        return []
    what = []
    if doc.figures:
        what.append(f"{len(doc.figures)} figure(s)")
    if doc.exhibits:
        what.append(f"{len(doc.exhibits)} exhibit(s)")
    where = "the methodology" if doc.has_methods else "the document"
    return [("exhibit_rights_absent",
             f"{' and '.join(what)} reproduced and no rights line in {where} (who holds the rights "
             "in each, and what the partner clears before it republishes)")]


def acquisition_route(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class, the handoff gate: where the document says a record came by something other than
    an ordinary request to its public custodian (an archive copy, a platform download, a media
    capture, material a source supplied), the methodology names the route. Newsgathering conduct is
    judged on the conduct rather than on what was published, so this exposure stays with the desk
    and never transfers to the partner, and the partner cannot weigh what it cannot see."""
    if not doc.standard:
        return []
    m = CAPTURE_CUE.search(doc.body)
    if not m or ROUTE_CUE.search(_back_matter(doc)):
        return []
    where = "the methodology" if doc.has_methods else "the document"
    return [("acquisition_route_absent",
             f"'{m.group(0)}' appears and no acquisition route in {where} (from whom, by what "
             "method, on what date, and what was altered)")]


PERMISSION_BY_SILENCE = re.compile(
    r"\b(?:neither|nothing|none of (?:them|these|which)|no (?:statute|provision|record|law|rule))\b"
    r"[^.;]{0,60}?\b(?:forbids?|prohibits?|bars?|prevents?|precludes?|rules? out)\b"
    r"|\bdoes\s+not\s+(?:forbid|prohibit|bar|preclude|rule\s+out)\b", re.I)


def permission_by_silence(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: what a statute permits is not established by what it
    does not forbid. Two statutes' silence offered as permission for a use one of them rules out by its own terms is the case.
    The sentence shape is the tell: a negative about the law offered as if it
    settled what the law allows. The fix is to say what is unresolved."""
    out = []
    for i, ln in enumerate(doc.source_lines, 1):
        m = PERMISSION_BY_SILENCE.search(ln)
        if m:
            out.append(("permission_by_silence",
                        f"L{i}: '{m.group(0)}' reads silence as permission; state what the source "
                        "provides and what is unresolved, not what it fails to forbid"))
    return out


# A count of how often a name appears in a release measures appearances, not a tie (a conference
# session): the Times's Engine drew a mentioned-only link as its own class, "not
# necessarily a sender or recipient", and the AP coded news clippings and shared digests out before it
# ranked a name. A count that says what kind of record the mentions sit in, or that duplicates are out,
# is qualified; a bare one about a corpus is the tell.
MENTION_COUNT = re.compile(
    r"\b(?:mentioned|named|referenced|cited|appears?|appearing)\b[^.;]{0,40}?"
    r"(?:~\s?|about |roughly |nearly |more than |over |some )?\b\d[\d,]*\+?\s+"
    r"(?:times|documents|files|emails|pages|records)\b"
    r"|\b\d[\d,]*\+?\s+(?:mentions|references)\b", re.I)
MENTION_CORPUS_CUE = re.compile(
    r"\b(?:files|releases?|released|production|documents|emails|records|archive|corpus|trove|papers|"
    r"dataset|leak)\b", re.I)
MENTION_KIND_CUE = re.compile(
    r"\b(?:correspondence|senders?|recipients?|participants?|attended|meetings?|invit\w+|client files?|"
    r"rosters?|attendee lists?|guest lists?|clippings?|news (?:articles?|digests?|briefs?)|digests?|"
    r"newsletters?|(?:public|SEC) filings?|deduplicated|duplicates removed|unique pages?|"
    r"kinds? of records?)\b", re.I)
MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")


def mention_counts(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: a count of a name's appearances in a release says what kind
    of record they sit in. A release carries clippings, digests, rosters and third parties' files
    that mention a name without any tie to the release's subject, and an index of a release can list
    one page under several ids. Stated bare, a count like that reads as a relationship; the fix names
    the records (correspondence, a client file, a roster, a clipping, a public filing), removes the
    duplicates, and says whose count it is."""
    out = []
    for i, ln in enumerate(doc.source_lines, 1):
        text = MD_LINK.sub(r"\1", ln)
        m = MENTION_COUNT.search(text)
        if m and MENTION_CORPUS_CUE.search(text) and not MENTION_KIND_CUE.search(text):
            out.append(("mention_count_bare",
                        f"L{i}: '{m.group(0)}' counts appearances, not a tie; say what kind of record the "
                        "mentions sit in (correspondence, a client file, a roster, a clipping, a public "
                        "filing), that duplicates are out, and whose count it is"))
    return out


def prose_tells(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: prose that announces its own logic rather than stating the record and the
    consequence (one report's prose read). "The authority is one line", "Two
    things follow and a third does not", "the parties are the point", "the cheapest next step":
    each reads as composed rather than reported, and a partner newsroom reads that as authored.
    The fix is not a drier document, it is a more literal one."""
    return _phrase_hits(doc, PROSE_TELL, "prose_tell", skip_verbatim=True)


STATUTE_READ_CLAIM = re.compile(
    r"\b(?:we|I)\s+(?:have\s+)?read\b|\bwas\s+read\b|\bwere\s+read\b|\bhas\s+been\s+read\b", re.I)
STATUTE_UNREAD = re.compile(
    # "Not reviewed" is the ledger's Status word for an unread source (the Source column says
    # what kind of record it is; Status says what was done with it), and it disclaims exactly
    # as "not read" does.
    r"\bnot\s+(?:been\s+)?(?:read|reviewed)\b|\bunread\b|\bnever\s+read\b"
    # a negation can carry the reading verb intact: "No statute below was read", "none of
    # them was read". Without this the sentence that DISCLAIMS a reading reads as a claim.
    r"|\b(?:no|none|neither)\b[^.;]{0,60}?\b(?:was|were|has\s+been|have\s+been)\s+read\b", re.I)
# The verb and the date have to be on the same line, not adjacent to each other: a markdown link
# to the custodian routinely sits between them ("read [R.S. 12:345](https://...) on March 3,
# 2026"), which a proximity window kept rejecting.
RETRIEVAL_VERB = re.compile(r"\b(?:read|retrieved|reviewed|captured|accessed)\b", re.I)
RETRIEVAL_ON = re.compile(r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4}\b"
                          r"|\b\d{4}-\d{2}-\d{2}\b", re.I)


def _retrieval_stamped(line):
    """A line carries a retrieval stamp when it says a reading happened and when."""
    return bool(RETRIEVAL_VERB.search(line) and RETRIEVAL_ON.search(line))


def statutes_sourced(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class, the Tier A laundering guard.

    the source-tiering rule lets a primary record at its own official custodian be retrieved without a
    case-specific go. The risk that travels with that permission is not injection, which is held
    by never obeying embedded instructions at any tier. It is laundering: a document asserting it
    READ a statute, with nothing on the page recording where it was read or when, is
    indistinguishable from one that paraphrased a recital or a memory.

    So the claim owes its provenance. A document that says a statute was read must carry that
    citation in a ledger row with a URL and a retrieval date. A document that says the statute is
    UNREAD owes nothing: that is the honest state, and the reading-claim check already asks it to say which.

    Silent on reading entirely is that check's finding, not this one; this fires only on the claim."""
    if not doc.standard:
        return []
    body = doc.body
    cites = sorted({m.group(0).strip() for m in STATUTE_CITE.finditer(body)})
    if not cites:
        return []
    masked = STATUTE_CITE.sub("\x00", body)
    claimed = False
    for sent in re.split(r"(?<=[.;])\s+", masked):
        if STATUTE_UNREAD.search(sent):
            continue
        if STATUTE_READ_CLAIM.search(sent) and ("\x00" in sent or re.search(r"statut", sent, re.I)):
            claimed = True
            break
    if not claimed:
        return []
    # The provenance has to be on the page, not in a particular container: a ledger row in an annex,
    # a methodology sentence in a brief. What the reader needs is the citation, a URL and a date
    # read, together on one line. Citations are normalised so "La. R.S. 12:345" and "R.S. 12:345"
    # are one statute rather than two findings.
    def norm(c):
        return re.sub(r"^La\.\s*", "", c).strip()
    lines = [ln for ln in doc.body.split("\n") if ln.strip()]
    seen, unsourced = set(), []
    for c in cites:
        n = norm(c)
        if n in seen:
            continue
        seen.add(n)
        holders = [ln for ln in lines if n in ln]
        if any("http" in ln and _retrieval_stamped(ln) for ln in holders):
            continue
        # A statute the document explicitly says it did NOT read owes no provenance: that is the
        # honest state, and demanding a URL for it would push a document toward citing a page it
        # never opened. Only a claimed reading owes its receipt. Caught by the lint firing on
        # a statute one report names only because another cross-references it.
        if any(STATUTE_UNREAD.search(ln) for ln in holders):
            continue
        if not holders:
            unsourced.append("%s (not carried anywhere)" % n)
        elif not any("http" in ln for ln in holders):
            unsourced.append("%s (no line carries its URL)" % n)
        else:
            unsourced.append("%s (no line carries its URL and the date read)" % n)
    if not unsourced:
        return []
    shown = "; ".join(unsourced[:3]) + ("; ..." if len(unsourced) > 3 else "")
    return [("statute_read_unsourced",
             "a statute is claimed as read and its provenance is not in the ledger: %s" % shown)]


def statutes_read(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: a document that cites a statute says somewhere whether it read it (a statute cited and not read can close a gap the document calls open). One sentence pairing a
    reading verb with the word statute or with a citation clears it; the methodology is its home.
    Silent on both is the defect: the reader cannot tell a recital from a reading."""
    if not doc.standard:
        return []
    cites = [(i, m.group(0).strip())
             for i, ln in enumerate(doc.source_lines, 1)
             for m in STATUTE_CITE.finditer(ln)]
    if not cites:
        return []
    # Mask the citations before splitting: "La." and "R.S." carry sentence-ending periods, so a
    # naive split fractures every citation and no fragment ever holds both the cue and the cite.
    masked = STATUTE_CITE.sub("\x00", doc.body)
    for sent in re.split(r"(?<=[.;])\s+", masked):
        if STATUTE_READ_CUE.search(sent) and ("\x00" in sent or re.search(r"statut", sent, re.I)):
            return []
    seen = sorted({c for _, c in cites})
    shown = ", ".join(seen[:3]) + (", ..." if len(seen) > 3 else "")
    return [("statute_reading_unstated",
             f"L{cites[0][0]}: {len(seen)} statute(s) cited ({shown}) and no line says whether any was read")]


# --- the reader's pass (the maintainer's render reads of one briefing) ---------------
# Nineteen judge rounds and eight editorial reads went into one briefing before it shipped, and most
# of what the maintainer caught on the render was mechanical: an acronym used before it was written out, a
# sentence starting lowercase after a stripped lead-in, sixty- to hundred-word sentences. These hold
# what a desk reads first and the evidence lints never saw.

ACRONYM_ANY = re.compile(r"(?<![A-Za-z])([A-Z]{3,6})(?![A-Za-z])")     # company names included
LEADIN_TEXT = re.compile(
    r"^\s*(?:\*\*)?(Why it matters|Established|Observed|Inferred|Not established|Next record|"
    r"Establishes|Does not establish)(?:\*\*)?:(?:\*\*)?\s*(\S)")
SENTENCE_WARN_WORDS = 45          # a sentence a desk cannot read aloud in one breath
SENTENCE_FAIL_WORDS = 75          # one briefing's five-person sentence ran to 118 words
_ABBREV = re.compile(r"\b(?:Jr|Sr|Mr|Ms|Mrs|Dr|St|No|vs|Inc|Ltd|Co|Nos|pp|p|U\.S|U\.K|D\.C)\.")
_DOT = "@@DOT@@"
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"\[(0-9])|;\s+|\s*\*\*[A-Z][a-z ]+:\*\*\s*")   # a semicolon list and a bold lead-in count as breaks


def _scan_lines_numbered(doc: Doc):
    """`_scan_lines` with the body line number, for a finding that must name its line."""
    for i, ln in enumerate(doc.body.split("\n"), 1):
        s = ln.strip()
        if not s or s.startswith(("![", "<!--", "# ")) or s.upper().startswith("EXHIBIT"):
            continue
        if TABLE_ROW.match(ln) and all(set(c.strip()) <= set("- :") for c in s.strip("|").split("|")):
            continue
        yield i, re.sub(r"\]\([^)]*\)", "]", ln.lstrip("#"))


def acronym_first_use(doc: Doc) -> List[Tuple[str, str]]:
    """Fail class: an acronym the document defines as 'Full Name (ACR)' is defined at its FIRST
    appearance, company names included, and defined once. `acronyms` (warn) tests that a
    definition exists somewhere; that passed while the cover carried two uses of one body's acronym, and a company's, ahead of
    their full names ("i see two references on page 1 before written out. why?")."""
    if not doc.standard:
        return []
    first: Dict[str, Tuple[int, bool]] = {}
    definitions: Dict[str, int] = {}
    for lineno, ln in _scan_lines_numbered(doc):
        for m in ACRONYM_ANY.finditer(ln):
            tok = m.group(1)
            if tok in ACRONYM_ALLOW or ROMAN.match(tok):
                continue
            tail = ln[m.end():m.end() + 3]
            is_def = ln[max(0, m.start() - 1):m.start()] == "(" and (tail.startswith(")") or tail.startswith("'s)"))
            if is_def:
                definitions[tok] = definitions.get(tok, 0) + 1
            if tok not in first:
                first[tok] = (lineno, is_def)
    out = []
    for tok, (lineno, is_def) in sorted(first.items()):
        if tok in definitions and not is_def:
            out.append(("acronym_before_definition",
                        f"L{lineno}: {tok} appears before it is written out as 'Full Name ({tok})'"))
    for tok, n in sorted(definitions.items()):
        if n > 1:
            out.append(("acronym_redefined", f"{tok} is written out {n} times; the full name goes with the first use only"))
    return out


def leadin_case(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: the sentence after a lead-in the renderer strips ('Why it matters:',
    'Establishes:', 'Does not establish:', 'Not established:', 'Next record:') starts with a
    capital. The renderer sets the label in its own cell and the sentence beside it, so a source
    written to run on from the label rendered as a sentence starting lowercase (the maintainer:
    "dont start sentences on lowercase lol"). The paper renderer now capitalises after every
    stripped label, so the render is held by code; the source is read because the house form
    ("**Why it matters:** the ...") predates the fix and a legacy render sets the label inline."""
    if not doc.standard:
        return []
    out = []
    for lineno, ln in enumerate(doc.body.split("\n"), 1):
        m = LEADIN_TEXT.match(ln)
        if m and m.group(2).islower():
            out.append(("leadin_lowercase", f"L{lineno}: the sentence after '{m.group(1)}:' starts lowercase"))
    return out


def _prose_lines(doc: Doc, skip_verbatim: bool = False):
    """(lineno, line) over the prose lines, with chips, scope tags and link targets dropped: no
    table rows, quotations, headings, exhibit lines, source lines, the legend or comments."""
    for lineno, ln in enumerate(doc.body.split("\n"), 1):
        if skip_verbatim and lineno in doc.verbatim:
            continue
        s = ln.strip()
        if (not s or s.startswith(("#", ">", "![", "<!--", "|")) or s.upper().startswith("EXHIBIT")
                or s.lower().startswith("source:") or LEGEND_LINE.match(s)):
            continue
        s = re.sub(r"\]\([^)]*\)", "]", s)
        s = CHIP.sub("", s)
        yield lineno, re.sub(r"\[scope:[^\]]*\]", "", s)


def _prose_sentences(doc: Doc, skip_verbatim: bool = False):
    """(lineno, sentence) over the prose lines: no table rows, quotations, headings, exhibit lines,
    source lines, the legend or comments; chips and link targets dropped before the words are
    counted; abbreviations and decimals do not end a sentence. `skip_verbatim` drops the owner's
    verbatim block (the warn reads it as his, the fail still reads it)."""
    for lineno, s in _prose_lines(doc, skip_verbatim):
        s = _ABBREV.sub(lambda m: m.group(0).replace(".", _DOT), s)
        s = re.sub(r"(\d)\.(\d)", lambda m: m.group(1) + _DOT + m.group(2), s)
        for sent in _SENTENCE_END.split(s):
            sent = sent.replace(_DOT, ".").strip("*- ").strip()
            if sent:
                yield lineno, sent


def sentence_length(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: a prose sentence over SENTENCE_WARN_WORDS words. A plain-English sweep
    broke up sentences of 61 to 118 words in the briefing and the reply; none had read
    as a sentence. The judge reads each warn; `sentence_overlong` refuses the worst."""
    if not doc.standard:
        return []
    out = []
    for lineno, sent in _prose_sentences(doc, skip_verbatim=True):
        n = len(sent.split())
        if SENTENCE_WARN_WORDS < n <= SENTENCE_FAIL_WORDS:
            out.append(("sentence_long", f"L{lineno}: {n} words: '{sent[:70]}...'"))
    return out


def voice_tells(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: the negation reveal, mannered prose and the hedge
    word on a stated fact, per hit, in the desk's own sentences. Text inside quotation marks is the source's and is skipped, and so is
    the owner's verbatim block. Precise by design: one briefing carried four
    reveals ("It is not a list ... It is the record layer"); the other eleven judged
    deliverables carried at most one."""
    if not doc.standard:
        return []
    out = []
    for lineno, s in _prose_lines(doc, skip_verbatim=True):
        s = INLINE_QUOTE.sub('""', s)
        for kind, rx in (("negation_reveal", NEGATION_REVEAL), ("mannered", MANNERED),
                         ("hedge_word", HEDGE_WORD)):
            for m in rx.finditer(s):
                out.append((kind, f"L{lineno}: '{m.group(0).strip()}' in {s[:70]}"))
    return out


def voice_register(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: the register as a rate, one warn. More than a quarter
    of the prose sentences past 25 words (ASD-STE100 rule 6.3), named by the five longest. A sentence
    that earns its length keeps it; a page where a third run long is the fault the reader feels. And
    the passive past 8 per 1,000 words of chapter prose (rule 3.6), and sentences that join two
    clauses with one semicolon past 4 per 1,000 (rule 8.1), each named by its first lines. The
    passive rate leaves out Methodology, the Source ledger and Previously reported, where "Comment
    was sought" is the convention and the template's fixed wording sits, and the un- adjectives
    ("the copy is unsigned"), which the counter cannot tell from a passive."""
    if not doc.standard:
        return []
    out = []
    lens = [(ln, len(sent.split())) for ln, sent in _prose_sentences(doc, skip_verbatim=True)
            if len(sent.split()) >= 3]
    long_ = [(ln, n) for ln, n in lens if n > VOICE_LONG_WORDS]
    if len(lens) >= VOICE_MIN_SENTENCES and len(long_) > VOICE_LONG_SHARE_MAX * len(lens):
        worst = ", ".join(f"L{ln} ({n})" for ln, n in sorted(long_, key=lambda x: -x[1])[:5])
        mean = sum(n for _, n in lens) / len(lens)
        out.append(("voice_long_share",
                    f"{len(long_)} of {len(lens)} sentences ({100 * len(long_) // len(lens)}%) run past "
                    f"{VOICE_LONG_WORDS} words, mean {mean:.1f}; the longest: {worst}"))
    skip, in_skip = set(), False
    for n, ln in enumerate(doc.body.split("\n"), 1):
        if ln.startswith("## "):
            in_skip = bool(VOICE_PASSIVE_SKIP_H2.match(ln))
        if in_skip:
            skip.add(n)
    words, hits, joined = 0, [], []
    for lineno, s in _prose_lines(doc, skip_verbatim=True):
        if lineno in skip:
            continue
        s = INLINE_QUOTE.sub('""', s)
        words += len(s.split())
        hits += [lineno for m in PASSIVE.finditer(s)
                 if m.group(1).lower() not in NOT_PARTICIPLE and not m.group(1).lower().startswith("un")]
        if _LIST_LINE.match(s):
            continue
        # one semicolon between two clauses of five words or more; a list carries several
        for sent in _PROSE_SENTENCE.split(re.sub(r"\([^()]*\)", "()", s)):
            if sent.count(";") == 1:
                left, right = sent.split(";")
                if len(left.split()) >= 5 and len(right.split()) >= 5:
                    joined.append(lineno)
    if words >= VOICE_PASSIVE_MIN_WORDS and 1000 * len(hits) / words > VOICE_PASSIVE_PER_1K_MAX:
        first = ", ".join(f"L{n}" for n in sorted(set(hits))[:8])
        out.append(("voice_passive", f"{len(hits)} passives in {words} words of chapter prose "
                    f"({1000 * len(hits) / words:.1f} per 1,000); first at {first}"))
    if words >= VOICE_PASSIVE_MIN_WORDS and 1000 * len(joined) / words > VOICE_JOINED_PER_1K_MAX:
        first = ", ".join(f"L{n}" for n in sorted(set(joined))[:8])
        out.append(("voice_joined", f"{len(joined)} sentences join two clauses with a semicolon in {words} "
                    f"words ({1000 * len(joined) / words:.1f} per 1,000); first at {first}"))
    return out


# A limit stated ("No limit repeated at every level; state it once, where it binds").
LIMIT_PHRASE = re.compile(
    r"\b(?:does|do|did) not (?:establish|show|say)\b|\bnot established\b"
    r"|\bhas not been (?:verified|matched|read|established|confirmed)\b|\bnot (?:verified|confirmed)\b"
    r"|\bno (?:record|filing|held record) (?:shows|names|establishes|connects)\b|\bis not an identification\b",
    re.I)
_LIMIT_STOP = frozenset(("the a an of and or to in on at by for with that this is was are were be been it its as "
                         "from not no does do did established establish what which who whether any record "
                         "records filing shows show say names chapter line here identification").split())
LIMIT_REPEAT_MIN = 3


def _limit_sentences(doc: Doc):
    """(lineno, sentence, content words) for each prose sentence that states a limit. Splits on
    sentence ends and semicolons only, so a `**Not established:**` lead-in stays on its sentence."""
    for lineno, s in _prose_lines(doc, skip_verbatim=True):
        s = _ABBREV.sub(lambda m: m.group(0).replace(".", _DOT), s)
        s = re.sub(r"(\d)\.(\d)", lambda m: m.group(1) + _DOT + m.group(2), s)
        for sent in re.split(r"(?<=[.!?;])\s+", s):
            sent = sent.replace(_DOT, ".")
            if LIMIT_PHRASE.search(sent):
                words = {w for w in re.findall(r"[a-z][a-z'-]{2,}", sent.lower()) if w not in _LIMIT_STOP}
                yield lineno, sent, words


def limit_repeats(doc: Doc) -> List[Tuple[str, str]]:
    """Warn class: one limit stated at three places or more.
    Two limit sentences are the same limit when they share three content words and at least half
    of the shorter one's. A chapter's Not established line and its What not to conclude bullet are
    the template's structure, so two statements do not warn. One briefing as first
    delivered stated one limit three times."""
    if not doc.standard:
        return []
    groups: List[List[Tuple[int, str, Set[str]]]] = []
    for item in _limit_sentences(doc):
        for g in groups:
            if any(len(item[2] & o[2]) >= 3
                   and len(item[2] & o[2]) >= 0.5 * max(1, min(len(item[2]), len(o[2]))) for o in g):
                g.append(item)
                break
        else:
            groups.append([item])
    out = []
    for g in groups:
        lines = sorted({ln for ln, _, _ in g})
        if len(lines) >= LIMIT_REPEAT_MIN:
            out.append(("limit_repeated", f"stated {len(lines)} times, at "
                        + ", ".join(f"L{n}" for n in lines) + f": '{g[0][1][:70]}'"))
    return out


def sentence_overlong(doc: Doc) -> List[Tuple[str, str]]:
    """Fail class: a prose sentence over SENTENCE_FAIL_WORDS words does not ship."""
    if not doc.standard:
        return []
    out = []
    for lineno, sent in _prose_sentences(doc):
        n = len(sent.split())
        if n > SENTENCE_FAIL_WORDS:
            out.append(("sentence_overlong", f"L{lineno}: {n} words: '{sent[:70]}...'"))
    return out


def partner_context(text: str, md_path=None):
    """(gated, assignment) for a document: whether the partner-briefing gates bind
    (wt/checkers/finding_memo.py::gated) and the assignment rows of the memo beside it, [] when there is
    no memo or no table. Without a path nothing is read and nothing binds: the renderer lints the text
    alone, so a build for review is never refused for the memo. I/O."""
    if md_path is None:
        return False, []
    from wt.checkers import finding_memo as fm
    memo = fm.load(md_path)
    rows = fm.assignment(memo) if (memo and fm.partner(text)) else []
    return fm.gated(text), rows


def _editor_bound(text: str, md_path=None) -> bool:
    """Whether the partner editor's question binds. Without a path nothing binds, as in partner_context."""
    if md_path is None:
        return False
    from wt.checkers import finding_memo as fm
    return fm.editor_bound(text)


def lint(text: str, base_dir: Optional[Path] = None, md_path=None) -> List[LintResult]:
    """Every deliverable lint over the markdown source, fail class first. `md_path` (the document's own
    path) lets the partner-briefing lints read the memo beside it."""
    doc = parse(text)
    gated, rows = partner_context(text, md_path)
    return [
        LintResult("tile_structure", tile_structure(doc)),
        LintResult("tile_in_body", tile_in_body(doc)),
        LintResult("figure_captions", figure_captions(doc, base_dir)),
        LintResult("figure_methods", figure_methods(doc)),
        LintResult("stamps", stamps(doc)),
        LintResult("figure_scope_words", figure_scope_words(doc)),
        LintResult("figure_data_links", figure_data_links(doc)),
        LintResult("projection_conditions", projection_conditions(doc)),
        LintResult("chapter_claims", chapter_claims(doc)),
        LintResult("process_narration", process_narration(doc)),
        LintResult("negative_claims", negative_claims(doc)),
        LintResult("unagreed_promises", unagreed_promises(doc)),
        LintResult("source_row_links", source_row_links(doc)),
        LintResult("tile_text_length", tile_text_length(doc)),
        LintResult("adds_structure", adds_structure(doc)),
        LintResult("adds_text_length", adds_text_length(doc)),
        # the deliverable architecture: fail class, then warn class
        LintResult("legend", legend(doc)),
        LintResult("legend_placement", legend_placement(doc)),
        LintResult("what_matters", what_matters(doc)),
        LintResult("cross_refs", cross_refs(doc)),
        LintResult("exhibits", exhibits(doc, base_dir)),
        LintResult("contents", contents(doc)),
        LintResult("chronology", chronology(doc)),
        LintResult("bands", bands(doc)),
        LintResult("verbatim_blocks", verbatim_blocks(doc)),
        # the frame gate: fail class, partner briefings with a memo
        LintResult("front_frame", front_frame(doc, rows) if gated else []),
        # the partner editor's question: fail class, partner briefings from its date; later
        # the front credits each fact beside it, and the recurring published / earlier / new sentence warns
        LintResult("front_history", front_history(doc) if _editor_bound(text, md_path) else []),
        LintResult("front_history_repeats", front_history_repeats(doc) if _editor_bound(text, md_path) else []),
        LintResult("decision_layer", decision_layer(doc, assignment=rows)),
        LintResult("chapter_questions", chapter_questions(doc)),
        LintResult("next_records", next_records(doc)),
        LintResult("chapter_blocks", chapter_blocks(doc)),
        LintResult("tile_money_provenance", tile_money_provenance(doc)),
        LintResult("acronyms", acronyms(doc, known={t for r in rows for t in ACRONYM.findall(str(r.get("question", "")))})),
        LintResult("name_variants", name_variants(doc)),
        LintResult("right_of_reply", right_of_reply(doc)),
        LintResult("self_reference", self_reference(doc)),
        LintResult("founder_mention", founder_mention(doc)),
        # the partner register: fail on the second person, warn on the rest
        LintResult("partner_person", partner_person(doc)),
        LintResult("partner_register", partner_register(doc)),
        LintResult("control_absence", control_absence(doc)),
        LintResult("legend_inoculation", legend_inoculation(doc)),
        LintResult("chronology_dates", chronology_dates(doc)),
        LintResult("band_budget", band_budget(doc)),
        LintResult("tile_repeat", tile_repeat(doc)),
        LintResult("handoff_language", handoff_language(doc)),
        # the template critique: warn class
        LintResult("tile_roles", tile_roles(doc)),
        LintResult("dek_finding", dek_finding(doc)),
        LintResult("finding_support", finding_support(doc)),
        LintResult("bottom_line", bottom_line(doc)),
        LintResult("front_hedge", front_hedge(doc, partner_gate=gated)),
        LintResult("front_open_hedge", front_open_hedge(doc) if gated else []),
        LintResult("cautions", cautions(doc)),
        LintResult("statutes_read", statutes_read(doc)),
        LintResult("statutes_sourced", statutes_sourced(doc)),
        LintResult("prose_tells", prose_tells(doc)),
        LintResult("permission_by_silence", permission_by_silence(doc)),
        LintResult("ledger", ledger(doc)),
        # warn class, read with or without the standard stamp
        LintResult("ledger_promise", ledger_promise(doc)),
        LintResult("count_range", count_range(doc)),
        # the reader's pass
        LintResult("acronym_first_use", acronym_first_use(doc)),
        LintResult("leadin_case", leadin_case(doc)),
        LintResult("sentence_length", sentence_length(doc)),
        LintResult("sentence_overlong", sentence_overlong(doc)),
        # the voice check
        LintResult("voice_tells", voice_tells(doc)),
        LintResult("voice_register", voice_register(doc)),
        LintResult("limit_repeats", limit_repeats(doc)),
        # the handoff gate: the closing obligations a package owes the partner
        LintResult("comment_status", comment_status(doc)),
        # the conference lessons, leg B.5
        LintResult("limit_vs_failure", limit_vs_failure(doc)),
        # the conference lessons, leg A.2
        LintResult("prior_coverage", prior_coverage(doc)),
        # a conference session
        LintResult("mention_counts", mention_counts(doc)),
        LintResult("exhibit_rights", exhibit_rights(doc)),
        LintResult("acquisition_route", acquisition_route(doc)),
        # one report's retro and house style
        LintResult("revision_narration", revision_narration(doc)),
        LintResult("tile_process_terms", tile_process_terms(doc)),
        LintResult("tile_timeframe", tile_timeframe(doc)),
        LintResult("next_records_ranked", next_records_ranked(doc)),
        # derived figures recomputed from the <stem>.derived.csv sidecar
        LintResult("derived_figures", _derived.check(text, md_path)),
        LintResult("derived_unrecorded", _derived.unrecorded(text, md_path)),
        LintResult("derived_state_split_body", _derived.state_split_body(text, md_path)),
        # a count opens to the items it counted, from the <stem>.counts.csv sidecar
        LintResult("counted_figures", _counts.check(text, md_path)),
        LintResult("counts_unrecorded", _counts.unrecorded(text, md_path)),
        # and registry identifiers read against the <stem>.identifiers.csv receipt
        LintResult("identifiers", _identifiers.check(text, md_path)),
        LintResult("identifiers_unreceipted", _identifiers.unreceipted(text, md_path)),
    ]


def ok(text: str, base_dir: Optional[Path] = None, md_path=None) -> bool:
    """True iff every fail-class lint is clean (warn-class lints never block)."""
    return all(r.ok for r in lint(text, base_dir, md_path=md_path) if r.name not in WARN_LINTS)


def report(text: str, base_dir: Optional[Path] = None, md_path=None) -> str:
    results = lint(text, base_dir, md_path=md_path)
    fails = [r for r in results if r.name not in WARN_LINTS]
    warns = [r for r in results if r.name in WARN_LINTS]
    good = all(r.ok for r in fails)
    nwarn = sum(len(r.violations) for r in warns)
    lines = ["DELIVERABLE LINTS - %s (%d/%d clean, %d warning(s))"
             % ("PASS" if good else "FAIL", sum(r.ok for r in fails), len(fails), nwarn)]
    for r in fails:
        lines.append("  [%s] %s - %s" % ("PASS" if r.ok else "FAIL", r.name, r.finding()))
    for r in warns:
        lines.append("  [%s] %s - %s" % ("ok" if r.ok else "WARN", r.name, r.finding()))
    return "\n".join(lines) + "\n"


def main(argv: List[str]) -> int:
    if len(argv) != 2:
        print("usage: python3 -m wt.checkers.deliverable <document.md>")
        return 1
    src = Path(argv[1])
    with open(src, encoding="utf-8") as f:
        text = f.read()
    rep = report(text, base_dir=src.parent, md_path=src)
    sys.stdout.write(rep.encode("ascii", "replace").decode("ascii"))
    return 0 if ok(text, base_dir=src.parent, md_path=src) else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))


__all__ = ["Doc", "Tile", "Figure", "Chapter", "parse", "parse_meta", "parse_date",
           "format_date", "strip_bold", "read_table_rows", "read_tiles_block", "read_adds_block", "ADDS_MARK", "Add",
           "adds_structure", "adds_text_length", "legend_placement", "self_reference", "SELF_REFERENCE", "founder_mention", "FOUNDER_MENTION", "partner_facing", "partner_person", "partner_register", "control_absence",
           "REGISTER_FROM", "ADDS_MIN", "ADDS_MAX",
           "ADDS_LABEL_MAX_WORDS", "ADDS_TEXT_MAX_WORDS", "ADDS_CATEGORY_MAX_WORDS",
           "read_figure_block", "figures_named_in", "tile_structure", "tile_in_body",
           "figure_captions", "figure_methods", "stamps", "figure_scope_words",
           "figure_data_links", "projection_conditions", "chapter_claims",
           "process_narration", "unagreed_promises", "source_row_links", "tile_text_length",
           "TILE_LABEL_MAX_WORDS", "TILE_SCOPE_MAX_WORDS", "lint", "ok",
           "report", "main", "negative_claims", "WARN_LINTS", "WARN_LINT_KINDS", "META_LINE", "TILES_MARK",
           "FIGURE_LINE", "IMAGE_LINE", "SUBTITLE_LINE", "DATA_LINE", "CHAPTER_LINE",
           "H3_LINE", "PROCESS_NARRATION", "PROMISE_CUE",
           # the deliverable architecture
           "Exhibit", "Finding", "WhatMatters", "read_exhibit_block", "chapter_text", "closing_chapter",
           "legend", "legend_inoculation", "what_matters", "decision_layer", "cross_refs", "exhibits",
           "contents", "chronology", "chronology_dates", "chronologies", "parse_any_date",
           "tile_money_provenance", "chapter_questions", "next_records", "chapter_blocks", "acronyms",
           "name_variants", "right_of_reply", "CHIP", "LEGEND_LINE", "CONTENTS_MARK", "PAGEBREAK_MARK", "EXHIBIT_MARK",
           "EXHIBIT_IMAGE", "EXHIBIT_HEAD", "EXHIBIT_LABEL_LINE", "EXHIBIT_LABELS", "QUOTE_LINE",
           "WHAT_MATTERS_H2", "NUMBERED_LINE", "CHAPTER_REF", "NEXT_RECORDS_TITLE",
           # the dark-field register
           "Band", "bands", "band_budget", "band_budget_for", "tile_repeat", "BAND_OPEN", "BAND_CLOSE",
           "BAND_MAX", "BAND_BASE", "BAND_THIRD_AT", "BAND_POSITIONS", "GROUNDS",
           "handoff_language", "HANDOFF_CUE",
           # the template critique
           "tile_roles", "dek_finding", "finding_support", "closer_text", "bottom_line", "cautions_section",
           "cautions", "ledgers", "ledger", "ledger_promise", "count_range", "RECORD_BASE", "STATUS_LEADIN", "WHY_LEADIN", "ESTABLISHED_CUE",
           "GAP_CUE", "CAUTIONS_H2", "NEGATION_CUE", "CLAIM_COLUMN", "TILE_MIN", "TILE_MAX", "WHAT_MATTERS_MAX",
           "FINDING_SUPPORT_MAX_WORDS",
           # the reader's pass
           "acronym_first_use", "leadin_case", "sentence_length", "sentence_overlong",
           "SENTENCE_WARN_WORDS", "SENTENCE_FAIL_WORDS", "ACRONYM_ANY", "LEADIN_TEXT",
           # the handoff gate
           "comment_status", "exhibit_rights", "acquisition_route",
           "COMMENT_POSTURE", "RIGHTS_CUE", "CAPTURE_CUE", "ROUTE_CUE",
           # one report's retro and house style
           "revision_narration", "tile_process_terms", "tile_timeframe", "next_records_ranked",
           "REVISION_NARRATION", "TILE_PROCESS_TERM", "TILE_COMMITMENT", "TIME_ANCHOR", "CUSTODIAN_CUE"]
