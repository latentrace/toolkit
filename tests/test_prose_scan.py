"""Canaries for tools/prose_scan.py: each category counts the
construction it names, quoted and fenced text does not count against the writer, and labels,
times and statute cites are not colon reveals. Inline strings only; no live data."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _ps():
    spec = importlib.util.spec_from_file_location("prose_scan", ROOT / "tools" / "prose_scan.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _counts(text):
    return _ps().scan_text(text)["counts"]


def test_the_desk_shortfall_hedge_and_the_modal_hedge_both_count():
    c = _counts("The records reviewed do not establish that he spoke. The site appears to be his. "
                "We could not confirm the date. It is possible that the pastor wrote it.\n")
    assert c["hedge"] == 4


def test_a_plain_statement_of_what_the_record_shows_counts_nothing():
    c = _counts("The mailer names Dr. Roland Wexler as the speaker. Roland Wexler has been lead pastor of "
                "the church that hosts the seminar since 2009.\n")
    assert sum(c.values()) == 0


def test_negation_reveals_count_in_all_three_shapes():
    c = _counts("This isn't a feature, it's a philosophy.\nIt is not just a tool but a partner.\n"
                "That is a result, not a failure.\n")
    assert c["contrast"] == 3


def test_a_dramatic_colon_counts_and_a_label_a_time_a_cite_and_a_list_lead_in_do_not():
    assert _counts("The fix does one thing: it removes the hedge.\n")["colon"] == 1
    assert _counts("**Why it matters:** the vote was 5-2.\n")["colon"] == 0
    assert _counts("Next record: the posting certificate.\n")["colon"] == 0
    assert _counts("The meeting ran at 6:30 under R.S. 12:345 and closed.\n")["colon"] == 0
    assert _counts("The records the package holds are these:\n")["colon"] == 0
    assert _counts("# Heading: with a subtitle\n")["colon"] == 0


def test_mannered_prose_and_the_deliverable_logic_tells_count():
    c = _counts("The chip earns its place. Two things follow and a third does not.\n")
    assert c["mannered"] == 1
    assert c["logic"] == 2  # "two things follow" and "and a third does not" are separate tells


def test_quoted_fenced_and_front_matter_text_is_skipped():
    text = ("---\nname: skill: with colon\n---\n"
            "> The records do not show it, the source said.\n"
            "```\nthe records do not establish anything here\n```\n"
            "Plain sentence with `appears to` in code.\n")
    assert sum(_counts(text).values()) == 0


def test_pressure_words_count_only_in_capitals():
    c = _counts("You MUST do it. You must not skip it. NEVER again, never twice.\n")
    assert c["pressure"] == 2


def test_the_cli_prints_a_row_per_file_and_a_total(tmp_path, capsys):
    a = tmp_path / "a.md"
    b = tmp_path / "b.md"
    a.write_text("It appears to be lawful.\n", encoding="utf-8")
    b.write_text("The deed states the price.\n", encoding="utf-8")
    assert _ps().main([str(a), str(b)]) == 0
    out = capsys.readouterr().out
    assert "TOTAL" in out and "per 1,000 words" in out


def test_inline_quotations_and_an_owner_verbatim_block_are_not_the_writers():
    """A source's words sit in quotation marks (the editorial-judge house rule), so a quoted
    "appears to" is the source's hedge, not the desk's; inline quotations are skipped as
    block quotes are. A block the maintainer supplied between verbatim markers is his text, not the writer's."""
    c = _counts('The report said the firm "appears to have" moved the funds, “possibly twice”.\n')
    assert c["hedge"] == 0
    text = ("<!-- verbatim -->\nIt appears to be his, and it may have been moved.\n<!-- /verbatim -->\n"
            "The filing appears to show a transfer.\n")
    assert _counts(text)["hedge"] == 1
    # a colon reveal after a closing quotation mark still counts
    assert _counts('He called it "settled": the board had not voted.\n')["colon"] == 1


def test_a_quoted_span_that_strips_to_nothing_does_not_crash_the_scan():
    """When an empty bytes literal sits one space before a quoted string, its second mark pairs
    with the next opening mark, so the span between them is one space and strips to nothing. The
    stub has no last character to keep, and the counter does not index the empty string."""
    with_empty = _counts('The site appears to be his. b"" "x said """ \n')
    assert with_empty == _counts('The site appears to be his. "x said """ \n')
    assert with_empty["hedge"] == 1
    assert sum(_counts('x = " "\n').values()) == 0
    assert sum(_counts("He wrote “ ” here.\n").values()) == 0


def test_the_passive_counts_with_or_without_an_agent_and_through_an_adverb():
    """ASD-STE100 asks for the active voice, and the voice rule's complaint list
    names passive voice. A be-verb before a past participle counts, regular or irregular, with an
    adverb between them or not; the counter cannot tell a stative adjective from a passive, so rates
    are compared before and after a pass rather than chased to zero."""
    c = _counts("The transfer was approved by the board. The deed was quietly filed. The shares were sold "
                "in 2019. The funds had been paid twice.\n")
    assert c["passive"] == 4


def test_a_negated_passive_and_an_irregular_participle_outside_the_old_list_count():
    """A passive can carry a negation between the be-verb and the participle ("is not filed", "were not
    read", "was never opened") or an irregular participle ("was read", "is sought"). The counter
    takes an optional not/never/also/still/then before the adverb slot and carries the common
    irregular participles."""
    c = _counts("The attendance list is not filed. The transfer documents were not read. The tab was never "
                "opened. The accounts were read in a copy. Comment is sought from no one. The zeros are "
                "relied on. The reports were also captured.\n")
    assert c["passive"] == 7
    assert _counts("The list is not long. The desk was not there. He is still chairman.\n")["passive"] == 0


def test_a_record_doing_what_a_person_does_counts_and_its_contents_or_a_company_do_not():
    """A thing is an actor only when the verb states its condition or contents, so
    "the cost identifies" and "the invitation settles" are agentless passives in disguise; "the deed
    records" and "the page prints" are not, and a company or organisation is a person and acts."""
    c = _counts("The exact cost identifies B000000. The invitation settles the date. The records do not "
                "establish it. The camp's own records would settle it.\n")
    assert c["thing"] == 4
    c = _counts("The deed records the price. The page prints no number. The accounts list Pier Holdings. "
                "Harbor Times reported the repayment. The desk read the file. Pier Holdings appointed him.\n")
    assert c["thing"] == 0


def test_the_active_voice_and_be_verbs_before_other_words_count_no_passive():
    c = _counts("The board approved the transfer. Roland Wexler has been lead pastor since 2009. The "
                "filing is indeed late. The firm was a hundred miles away. The price is red.\n")
    assert c["passive"] == 0


def test_a_semicolon_counts_and_one_inside_code_or_an_entity_does_not():
    assert _counts("The board met; the vote was 5-2.\n")["semicolon"] == 1
    assert _counts("Run `a; b` here, then read &amp; done.\n")["semicolon"] == 0


def test_the_sentence_statistics_count_the_ste_length_caps():
    """STE caps a procedural sentence at 20 words and a descriptive one at 25. The scan reports how
    many sentences pass each cap beside the existing over-35 count."""
    long = "Word " + " ".join(["word"] * 25) + "."
    mid = "Word " + " ".join(["word"] * 21) + "."
    short = "The deed states the price."
    s = _ps().scan_text(f"{long} {mid} {short}\n")["sentences"]
    assert (s["over_20"], s["over_25"], s["over_35"]) == (2, 1, 0)
