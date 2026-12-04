"""The fidelity gate - the projection analogue of the structural write gate.

Eight technical, automatable checks; ANY failure refuses the build (hard-red).
The gate enforces faithful carry-over of fact + tier from canon - it does not
re-judge the graph (that trust is upstream).

An earlier job folds two runtime constraints into check #4 (no new
Check object - the gate stays 8): C1 the recency clamp and C2 evidence-required, the
deterministic half of the lt-editorial-judge recency / evidence rule (KO-008).
The logic lives in wt/dossier/recency.py; the SKILL keeps the prose rule as the human
backstop.

Scope / trust boundary (read this before trusting a green gate):
  * A CANON claim line is a chip-opened body paragraph ("[[chip]] statement");
    the gate fully traces these - chip<->tier (#1/#3), maps-to-sheet (#2),
    figures + counts (#4), and the name-only flag (#8).
  * STRUCTURAL text - the title, frontmatter, methodology lead-in, section
    headers, count lines - carries no subject-claim and is exempt.
  * SYNTHESIS PROSE from the sidecar is an accepted IN-SESSION
    INPUT, not a canon derivation: the Executive-Summary region (BLUF narrative +
    > black box + Key-confirmed-findings), the per-section lead-ins, the "So what"
    lines, and the '- ' conduct / overlay bullets. The job spec mandates this
    ("synthesis prose stays an in-session input ... do not invent it"), so these
    are EXEMPT from claim-tracing (#1-#5/#7) - the trust shifts to: a human
    authored the sidecar honestly, the committed sidecar is pinned by its
    byte-golden (a silent edit fails the suite), and check #4 verifies every link
    the sidecar DECLARES actually resolves (no silently-dropped citation). Framing
    (#6) still scans the whole document, synthesis included. A NEW subject with no
    byte-golden has NO automated coverage of its prose - validate the sidecar by
    hand.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from wt.dossier import claims, classify, counts, recency
from wt.dossier.loader import Subgraph

_DIGIT = re.compile(r"\d")
_QUOTED = re.compile(r'"([^"]+)"')
_BANNED_FRAMING = (
    "vote for", "vote against", "you should", "we must", "call your",
    "call on ", "demand that", "sign the petition", "join us", "take action",
    "is guilty", "must be held accountable", "should resign", "should be removed",
    "elect ", "defeat ",
)
_CODENAME = "\x00"  # naming law: this tree has no codename to keep out, so the slot matches nothing; see check #6
_ABSENCE = re.compile(
    r"\b(has|have|had) no\b|\bno record of\b|\bnone (on record|found|identified)\b"
    r"|\bthere (is|are) no\b|\bno known\b|\bnot found\b|\bzero\b",
    re.IGNORECASE,
)


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


@dataclass
class FidelityReport:
    checks: list

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)

    def text(self) -> str:
        lines = [f"FIDELITY GATE - {'PASS' if self.ok else 'FAIL'} "
                 f"({sum(c.ok for c in self.checks)}/{len(self.checks)} green)"]
        for c in self.checks:
            tag = "PASS" if c.ok else "FAIL"
            lines.append(f"  [{tag}] {c.name}" + (f" - {c.detail}" if c.detail else ""))
        return "\n".join(lines) + "\n"


def run_fidelity(rows, content_md: str, sg: Subgraph, syn=None) -> FidelityReport:
    row_statements = {r["statement"] for r in rows}
    # statement -> set of chips / set of source_ids-present, for duplicate-safe lookup
    by_stmt_chips: dict = {}
    by_stmt_hassrc: dict = {}
    for r in rows:
        by_stmt_chips.setdefault(r["statement"], set()).add(r["chip"])
        by_stmt_hassrc.setdefault(r["statement"], set()).add(bool(r["source_ids"]))
    rendered = claims.rendered_statements(content_md)
    pairs = claims.rendered_chip_pairs(content_md)

    # --- folded sub-checks (NO new Check objects: the gate stays 8).
    # The count / so-what / footprint / cluster lines are section metadata that
    # never start '[[' or '> ', so the rendered-claim extraction above does not see
    # them; they are validated here by recompute-and-compare against the SAME shared
    # counts functions render uses. Each fold STRENGTHENS an existing check (more
    # conjuncts / a wider valid-source set for real canon edges); none is weakened.
    ov_ids = counts.overseas_node_ids(sg)
    present = counts.present_claim_types(rows)
    sc_by_ct = {ct: counts.section_count(
                    rows, sg, ct, ov_ids if ct == classify.HOLDING else None)
                for ct in present}
    fp = counts.overseas_footprint(rows, sg, ov_ids) if classify.HOLDING in present else None
    # the footprint so-what may be overridden by the sidecar (the offshore + SWF
    # lead-in); recompute with the SAME override render used.
    overseas_sw = (syn.section(classify.HOLDING).get("overseas_so_what", "") if syn else "")
    fp_lines = counts.format_footprint_lines(fp, overseas_sw) if fp is not None else []

    # (i -> fold #4) counts == sheet: each count line + footprint count line present.
    count_missing = [ct for ct in present
                     if counts.format_count_line(sc_by_ct[ct]) not in content_md]
    if fp_lines and fp_lines[1] not in content_md:
        count_missing.append("HOLDING/footprint")

    # (ii -> fold #3) every so-what line present AND [[Inferred]]-labeled. The
    # synthesis sidecar may override a section's so-what prose, so the gate recomputes
    # with the SAME override the renderer used (one source of truth, no drift).
    def _sowhat_override(ct):
        return (syn.section(ct).get("so_what", "") if syn else "")
    sowhat_missing = [ct for ct in present
                      if counts.format_sowhat_line(sc_by_ct[ct], _sowhat_override(ct)) not in content_md
                      or "[[Inferred]]" not in counts.format_sowhat_line(sc_by_ct[ct], _sowhat_override(ct))]
    if fp_lines and (fp_lines[2] not in content_md or "[[Inferred]]" not in fp_lines[2]):
        sowhat_missing.append("HOLDING/footprint")

    # (iii -> fold #2) every cluster / litigation overlay line is a sourced canon
    # edge. Both the mission spine (feature d) and the litigation overlay (feature f)
    # render as chip-FIRST '- [[chip]] {stmt} (src: ...)' bullets; a
    # valid line maps to a spine edge OR a litigation party->Event case AND carries a
    # non-NONE source. Synthesis bullets ('- [[chip]] prose', no '(src:') are NOT
    # overlay lines and are exempt - they carry no '(src:' tag, so they never match.
    spine_stmts = {r["statement"] for r in claims.spine_claim_rows(sg)}
    lit_stmts = {r["case"] for r in claims.litigation_rows(sg)}
    personal_stmts = {r["case"] for r in claims.personal_litigation_rows(sg)}
    valid_overlay = spine_stmts | lit_stmts | personal_stmts
    cluster_bad = []
    for line in content_md.splitlines():
        if line.startswith("- ") and "(src:" in line:
            body = line[2:].split(" (src:", 1)[0]
            # drop the leading chip ('[[...]] ') then any render decoration
            if body.startswith("[["):
                body = body[body.index("]]") + 2:].lstrip()
            stmt = claims.strip_render_decoration(body)
            sourced = "(src: NONE" not in line
            if stmt not in valid_overlay or not sourced:
                cluster_bad.append(stmt[:40])

    # (iv -> fold #2) source-coverage summary: the reframed
    # Coverage-and-gaps box + its so-what are recomputed from the matrix
    # and asserted present verbatim (the found / proven-zero verdict split traces to
    # the matrix). The full per-source matrix is now an internal QA artifact, not
    # rendered, so the fold checks the SUMMARY the dossier shows, not the dropped rows.
    cov_lines = counts.format_coverage_summary(sg.coverage_rows)
    cov_missing = [l for l in cov_lines if l not in content_md]
    if sg.coverage_rows and counts.format_coverage_sowhat(sg.coverage_rows) not in content_md:
        cov_missing.append("coverage_sowhat")

    # (v -> fold #4) OGE primary-disclosure counts trace to the OGE source_ids: the
    # rendered line equals the recompute over OGE-citing HOLDINGS rows.
    oge = counts.oge_disclosure(rows, sg, ov_ids)
    oge_lines = counts.format_oge_lines(oge) if oge.holdings else []
    oge_missing = [l for l in oge_lines if l.startswith("_") and l not in content_md]

    # (vi -> fold #4) the donation total rendered equals sum(sourced+tagged amounts).
    dtotal_ok = True
    dtable_ok = True
    if classify.DONATION in present:
        dtot, dsourced, _ = counts.donation_amounts(sg)
        sc_don = sc_by_ct[classify.DONATION]
        dtotal_ok = (sc_don.donation_total == dtot
                     and sc_don.donation_sourced == dsourced)
        # the rendered donations TABLE: every $ cell traces (the builder admits only
        # sourced+tagged edges) and the cells sum to the donation total.
        notes = syn.donation_notes if syn else {}
        tbl = counts.donation_table(sg, notes)
        cell_amts = re.findall(r"\|\s*\$([0-9,]+)\s*\|", content_md)
        table_sum = sum(int(a.replace(",", "")) for a in cell_amts)
        dtable_ok = bool(tbl) and len(cell_amts) == len(tbl) and table_sum == dtot

    # (vii -> fold #4) sidecar source hygiene: every synthesis block that DECLARES a
    # link (a source_id or url) must resolve to a reachable URL - so a sidecar can
    # never silently drop an intended citation (a class of bug met once). Blocks
    # with no declared source are link-free by design and not checked.
    sidecar_unresolved = []
    if syn:
        all_docs = sg.all_documents()
        blocks = list(syn.key_findings)
        for s in syn.sections.values():
            if isinstance(s.get("lead_in"), dict):
                blocks.append(s["lead_in"])
            blocks += [b for b in s.get("bullets", []) if isinstance(b, dict)]
        for b in blocks:
            if (b.get("source_id") or b.get("url")) and not classify.block_url(b, all_docs):
                sidecar_unresolved.append(b.get("anchor") or b.get("source_id") or "?")

    # (viii / ix -> fold #4) the runtime constraints of an earlier job (KO-008 in code,
    # 2026-06-25). The recency / evidence prose rule of lt-editorial-judge is
    # moved into two deterministic checks on the rendered claim surface (the helper is
    # wt/dossier/recency.py; the SKILL keeps the prose rule as the human backstop).
    #   C1 stale_recency: a present-tense status/role claim whose only record predates
    #     a known subject status-changing event, with no current confirming record.
    #   C2 evidence_required: a present-tense / above-lead rendered claim citing no
    #     record. Both STRENGTHEN check #4 (everything a claim asserts traces to an
    #     adequate, current-enough source); neither adds a Check object (the gate
    #     stays 8). A miss is a hard-red, never a loosened assertion.
    stale_recency = recency.recency_violations(rows, content_md, sg)
    evidence_required = recency.evidence_required_violations(rows, content_md, sg)

    checks = []

    # 1. The [[Primary]] chip requires a primary-typed source_id (the
    #    chip is the reader-facing source-type view; the attribution rule at the display layer). A
    #    Primary chip without a primary source would be a relabel bug.
    bad = [r["claim_id"] for r in rows if r["chip"] == "[[Primary]]"
           and r["has_primary_source"] != "True"]
    checks.append(Check("no_primary_without_primary_source", not bad,
                        "" if not bad else f"offenders={bad[:5]}"))

    # 2. No invented facts - every rendered claim maps to a sheet row; every cluster
    #    line maps to a sourced canon spine edge.
    orphan = sorted(rendered - row_statements)
    d2 = ([f"unmapped={orphan[:3]}"] if orphan else []) + \
         ([f"cluster={cluster_bad[:3]}"] if cluster_bad else []) + \
         ([f"coverage={cov_missing[:2]}"] if cov_missing else [])
    checks.append(Check("no_invented_facts",
                        not orphan and not cluster_bad and not cov_missing,
                        " ".join(d2)))

    # 3. No label upgrade - rendered chip matches a row carrying that statement;
    #    every section so-what is [[Inferred]]-labeled.
    up = [s for (c, s) in pairs if c not in by_stmt_chips.get(s, set())]
    d3 = ([f"mismatched={up[:3]}"] if up else []) + \
         ([f"sowhat={sowhat_missing[:3]}"] if sowhat_missing else [])
    checks.append(Check("no_label_upgrade", not up and not sowhat_missing, " ".join(d3)))

    # 4. Every rendered-claim figure traces to a source_id; every section count line
    #    equals the sheet recompute (counts == sheet); every present-tense / above-lead
    #    claim cites a record (C2) and is not carried by a stale record alone (C1).
    nofig = [s for s in rendered if _DIGIT.search(s) and True not in by_stmt_hassrc.get(s, {False})]
    d4 = ([f"untraced={nofig[:3]}"] if nofig else []) + \
         ([f"counts={count_missing[:3]}"] if count_missing else []) + \
         ([f"oge={oge_missing[:1]}"] if oge_missing else []) + \
         ([] if dtotal_ok else ["donation_total_mismatch"]) + \
         ([] if dtable_ok else ["donation_table_untraced"]) + \
         ([f"sidecar_link_unresolved={sidecar_unresolved[:3]}"] if sidecar_unresolved else []) + \
         ([f"evidence_required={[v.statement[:40] for v in evidence_required][:3]}"]
          if evidence_required else []) + \
         ([f"stale_recency={[v.statement[:40] for v in stale_recency][:3]}"]
          if stale_recency else [])
    checks.append(Check("figures_trace_to_source",
                        not nofig and not count_missing and not oge_missing
                        and dtotal_ok and dtable_ok and not sidecar_unresolved
                        and not evidence_required and not stale_recency,
                        " ".join(d4)))

    # 5. Paraphrase - no quoted span >15 words from one source.
    longq = [q for s in rendered for q in _QUOTED.findall(s) if len(q.split()) > 15]
    checks.append(Check("paraphrase_no_long_quote", not longq,
                        "" if not longq else f"spans={len(longq)}"))

    # 6. Framing - no call-to-action / voting guidance / verdict phrasing; and the
    #    naming-law clamp: the internal
    #    codename never reaches a rendered package.
    #    Scans the whole document like the rest of #6 (so a future renderer change
    #    that leaks an internal provenance note also trips it); folds here per the
    #    the precedent of an earlier job - no new Check object, the gate stays 8.
    low = content_md.lower()
    hits = [p for p in _BANNED_FRAMING if p in low]
    codename_hits = low.count(_CODENAME)
    d6 = ([f"phrases={hits}"] if hits else []) + \
         ([f"codename_hits={codename_hits}"] if codename_hits else [])
    checks.append(Check("framing_neutral", not hits and not codename_hits,
                        " ".join(d6)))

    # 7. Verify-any-zero - v1 emits no absence claims.
    absent = [s for s in rendered if _ABSENCE.search(s)]
    checks.append(Check("no_absence_claims", not absent,
                        "" if not absent else f"absence={absent[:3]}"))

    # 8. Resolved-ID entities only on power-map edges - a name-only neighbour is never
    #    silently ID-matched. User-friendly name-only treatment drops
    #    the "(unresolved ...)" marker from the rendered statement, so the guarantee
    #    rides on the claim row's [UNRESOLVED_ID] flag instead: every RELATIONSHIP row
    #    must carry the flag IFF its neighbour is unresolved (flag <-> not-resolved).
    inconsistent = []
    for r in rows:
        if r["claim_type"] != classify.RELATIONSHIP:
            continue
        a, _, b = r["node_ids"].partition(";")
        neigh = b if a == sg.anchor else a
        flagged = "[UNRESOLVED_ID]" in r["evidence_note"]
        if flagged != (not sg.is_resolved(neigh)):
            inconsistent.append(r["claim_id"])
    checks.append(Check("powermap_resolved_id_only", not inconsistent,
                        "" if not inconsistent else f"inconsistent={inconsistent[:5]}"))

    return FidelityReport(checks=checks)
