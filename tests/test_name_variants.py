"""wt/sources/_base/name_variants.py (NAME-VARIANTS, 2026-10-21).

The module widens a sweep with spellings of a person's name. These tests hold it to the
spellings a register or portal is known to index, to keeping a suffix on every variant, and to
having no way to say that two names are one person.

Frozen strings only.
"""
import ast
import io
import pathlib
import re
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from wt.graph.near_miss import FORM_TOKENS
from wt.sources._base import name_variants as nv
from wt.sources._base import names, searchlog


def texts(name):
    return [v.text for v in nv.variants(name)]


def test_the_name_as_written_comes_first_with_whitespace_collapsed():
    got = nv.variants("  John   Q.  Smythe ")
    assert got[0] == nv.Variant("John Q. Smythe", "as_written")


def test_surname_first_and_initial_forms_of_a_western_name():
    got = texts("John Q. Smythe")
    for want in ("Smythe, John Q.", "Smythe John Q.", "John Smythe", "J. Smythe", "J Smythe",
                 "John Q Smythe", "J. Q. Smythe", "J Q Smythe"):
        assert want in got, want


def test_a_surname_first_input_also_yields_the_given_name_first_order():
    got = texts("Smythe, John")
    assert got[0] == "Smythe, John"
    assert "John Smythe" in got and "J. Smythe" in got


def test_a_diacritic_name_yields_the_marked_the_folded_and_the_german_spelling():
    got = texts("José Müller")
    assert got[0] == "José Müller"
    assert "jose muller" in got
    assert "jose mueller" in got
    assert "Müller, José" in got and "muller, jose" in got


def test_a_cyrillic_name_yields_its_latin_readings_and_their_structural_forms():
    v = nv.variants("Иван Петров")
    got = [x.text for x in v]
    assert got[0] == "Иван Петров"
    assert "ivan petrov" in got and "petrov, ivan" in got and "i. petrov" in got
    assert {x.kind for x in v} >= {"fold", "reading"}


def test_a_family_name_particle_stays_with_the_family_name():
    got = texts("Ludwig van Beethoven")
    assert "van Beethoven, Ludwig" in got and "L. van Beethoven" in got
    assert "Ludwig Beethoven" not in got and "L. Beethoven" not in got


def test_a_suffix_is_on_every_variant_and_never_dropped():
    got = texts("John Smythe Jr.")
    assert got and all(t.endswith("Jr.") for t in got), got
    assert "John Smythe" not in got


def test_hyphens_and_apostrophes_get_their_register_spellings():
    got = texts("Anne-Marie O'Dowd")
    for want in ("Anne Marie O'Dowd", "Anne-Marie ODowd", "Anne-Marie O Dowd"):
        assert want in got, want


def test_a_single_token_and_an_empty_name():
    assert texts("Madonna") == ["Madonna"]
    assert nv.variants("") == [] and nv.variants(None) == [] and nv.variants("  ") == []


def test_an_ascii_name_gets_no_script_forms():
    assert not {v.kind for v in nv.variants("John Q. Smythe")} & {"fold", "reading"}


def test_no_duplicates_without_regard_to_case_and_a_hard_cap():
    for name in ("John Q. Smythe", "Smythe, John", "Анна-Мария О'Брайен Петрова", "J. Smythe"):
        got = texts(name)
        assert len({t.casefold() for t in got}) == len(got), name
        assert len(got) <= nv.MAX_VARIANTS


def test_the_output_is_deterministic():
    assert nv.variants("José Q. Müller-Ortiz") == nv.variants("José Q. Müller-Ortiz")


# --------------------------------------------------------------------------- #
# Variants are spellings to search. They never say two names are one person.
# --------------------------------------------------------------------------- #
def test_every_variant_is_tagged_search_only():
    assert nv.USE == "search"
    assert all(v.use == "search" for v in nv.variants("José Q. Müller"))


def test_the_module_has_no_function_that_compares_two_names():
    public = [n for n in dir(nv) if not n.startswith("_") and callable(getattr(nv, n))]
    assert not [n for n in public if re.search(r"match|merge|same|equal|compare|resolve", n, re.I)]
    src = Path(nv.__file__).read_text(encoding="utf-8")
    assert not re.search(r"^\s*(import|from)\s+wt\.(graph|checkers)", src, re.M)


def test_two_namesakes_share_variants_and_the_overlap_is_not_identity():
    a, b = set(texts("John A. Smythe")), set(texts("John B. Smythe"))
    shared = a & b
    assert {"John Smythe", "J. Smythe"} <= shared
    assert "John A. Smythe" not in b and "John B. Smythe" not in a


def test_the_command_line_prints_kind_tab_text(capsys):
    assert nv.main(["Smythe, John"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "as_written\tSmythe, John"
    assert "order\tJohn Smythe" in lines


def test_the_command_line_refuses_a_missing_name():
    buf = io.StringIO()
    with redirect_stdout(buf):
        assert nv.main([]) == 2
        assert nv.main(["  "]) == 2
    assert buf.getvalue() == ""


# names.spelling_variants, the spellings an exact-match portal might hold for a
# firm. After an empty result, auto-ontology's literal_check tests case, spacing and spelling variants against the real
# values (retrieval/text_to_sql/db_probe/literal_check.py). The red case is an earlier job, 2026-10-01:
# South Dakota eCourts gave nothing for "Harbor Street Homes" and the case for "Harbor Street Homes Inc". name_variants above is a person's name; this is a firm's legal form. No driver calls it yet.
def _v(name, **kw):
    return names.spelling_variants(name, form_tokens=FORM_TOKENS, **kw)


def test_a4_the_spelling_the_portal_held_is_among_the_variants():
    assert "Harbor Street Homes Inc" in _v("Harbor Street Homes")


def test_a4_a_name_with_no_form_gains_the_common_forms_in_order():
    assert _v("Harbor Street Homes") == ["Harbor Street Homes Inc", "Harbor Street Homes LLC",
                                            "Harbor Street Homes Corp"]


@pytest.mark.parametrize("name,bare", [
    ("Harbor Street Homes Inc", "Harbor Street Homes"),
    ("Harbor Street Homes, Inc.", "Harbor Street Homes"),
    ("Acme Holdings L.L.C.", "Acme Holdings"),
    ("Acme Trading Co Ltd", "Acme Trading"),
])
def test_a4_a_name_with_a_form_drops_it_and_gains_no_other(name, bare):
    got = _v(name)
    assert bare in got
    other_forms = tuple(" " + f for f in names.PORTAL_FORMS if f.lower() not in names.tokenize(name))
    assert not any(v.endswith(other_forms) for v in got)              # "L.L.C." may lose its dots; it gains no other form


def test_a4_the_ampersand_and_the_word_swap_both_ways():
    assert "Smythe and Wesson" in _v("Smythe & Wesson")
    assert "Smythe & Wesson" in _v("Smythe and Wesson")
    assert "Smythe and Wesson" in _v("Smythe&Wesson")


def test_a4_punctuation_drops_and_whitespace_collapses():
    assert "ABC Homes Inc" in _v("A.B.C. Homes, Inc.")
    assert "Acme Homes" in _v("Acme   Homes")


def test_a4_the_caller_can_override_the_added_forms():
    assert _v("Acme Homes", forms=("Ltd",)) == ["Acme Homes Ltd"]


def test_a4_the_order_is_deterministic_the_original_excluded_and_duplicates_removed():
    got = _v("A.B.C. Homes, Inc.")
    assert got == _v("A.B.C. Homes, Inc.")
    assert "A.B.C. Homes, Inc." not in got and len(got) == len(set(got))
    assert "Smythe & Wesson" not in _v("Smythe & Wesson")


def test_a4_the_count_is_capped():
    assert _v("Smythe & Wesson", limit=2) == ["Smythe & Wesson Inc", "Smythe & Wesson LLC"]
    assert len(_v("Smythe & Wesson", forms=tuple("F%d" % i for i in range(30)))) <= names.VARIANT_LIMIT


@pytest.mark.parametrize("name", ["", "   ", None, "Inc"])
def test_a4_a_name_with_nothing_to_vary_returns_no_blank_spelling(name):
    assert "" not in _v(name)


def test_a4_a_name_in_another_script_keeps_its_letters():
    assert "Kılıç Holding Inc" in _v("Kılıç Holding")


def test_a4_the_form_list_keeps_its_one_home_and_the_log_stays_stdlib():
    """names takes the list as a parameter, and searchlog imports neither pandas nor wt.graph."""
    for module in (names, searchlog):
        tree = ast.parse(pathlib.Path(module.__file__).read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
        assert not {i for i in imported if i.split(".")[0] == "pandas" or i.startswith("wt.graph")}
    assert hasattr(names, "spelling_variants")
