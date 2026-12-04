"""Parse canon's structured external-identifier fields.

Two encodings live in canon (confirmed on one subject's subgraph 2026-06-15):
  registrationNumber : ';'-separated KEY:VALUE tokens
                       e.g. "CIK:9900001;CRD:9900001;SEC#:801-000001"
                            "FEC:C99900001"  "PFID:805-0000001"  "UEI:DE...;..."
  external_ids       : ';'-separated KEY=VALUE tokens
                       e.g. "CIK=0009900002;ticker=DEMA"  "EIN=000000001"

This module turns those strings into a normalized id dict. It does NOT decide
FtM schema/props (that is model_spec + project); it only extracts the tokens.

A *bare* CIK token ("CIK") is the entity's OWN cik (-> Company). A QUALIFIED cik
("CIK_GP" / "CIK_Group" / "CIK_TechMgmt") is a RELATED entity's cik -- never the
entity's own, so it must NOT set this node's cikCode / Company (the parent/sub
trap on the way out). Qualified ciks are preserved verbatim as registrationNumber.
"""
from __future__ import annotations

import re

from wt.graph.anchor_taxonomy import WALLET_CHAINS   # chain keys -> namespace

_SEP = re.compile(r"[;,]+")
_QUALIFIED_CIK = re.compile(r"^CIK[_-]", re.IGNORECASE)

# Token keys that have a DEDICATED native FtM identifier property, so they must
# land on that 1:1 property -- NOT the registrationNumber multiplex. Every target verified type=identifier, matchable against the INSTALLED
# model (followthemoney==4.9.2). LEI is handled separately below (it merges with the
# leiCode column). project.py routes each via the schema-accepts gate, so a key the
# target FtM schema cannot carry is a recorded faithful LOSS, never an invalid prop.
_NATIVE_TOKEN_PROPS = {
    "VAT": "vatCode", "CAGE": "cageCode", "WIKIDATA": "wikidataId",
    "DUNS": "dunsCode", "ISIN": "isin", "GIIN": "giiNumber",
    "INN": "innCode", "OGRN": "ogrnCode",   # native export (2026-10-02)
}

# FtM-named BARE id COLUMNS. The migration moved each
# native identifier out of the registrationNumber/external_ids KEY:VALUE tokens into
# its own bare column, so the canon->FtM native-id projection is a pure PASS-THROUGH:
# the column WINS, the token-parse below is kept only as a fallback for pre-migration
# fixtures (and is still the source for the no-FtM-property `idents`). The column ->
# `native` dict key (FtM prop) is identity for the directly-named props; ISIN rides
# `isin` (Security) or `isinCode` (Company) and maps back to native["isin"] either way
# so project.py's existing Security-vs-Company routing reproduces the same output.
_NATIVE_COL_PROPS = ("vatCode", "cageCode", "wikidataId", "dunsCode", "giiNumber",
                     "innCode", "ogrnCode")


def parse_tokens(raw: str) -> list[tuple[str, str]]:
    """('KEY','VALUE') tokens from a registrationNumber/external_ids string.

    Accepts both ':' (registrationNumber) and '=' (external_ids) separators.
    A token with neither separator is returned as ('', token) (a bare value).
    """
    out: list[tuple[str, str]] = []
    for tok in _SEP.split(raw or ""):
        tok = tok.strip()
        if not tok:
            continue
        # split on the FIRST ':' or '=' (URLs/values may contain more)
        ci = tok.find(":")
        ei = tok.find("=")
        idx = min([i for i in (ci, ei) if i >= 0], default=-1)
        if idx < 0:
            out.append(("", tok))
        else:
            out.append((tok[:idx].strip().upper(), tok[idx + 1:].strip()))
    return out


def parse_node_ids(node: dict) -> dict:
    """Extract a normalized id view of one canon node.

    Returns a dict with keys:
      cik          -- the entity's OWN cik digits (bare CIK token), or None
      uei          -- UEI / uniqueEntityId, or None
      ein          -- EIN (from taxNumber field or EIN token), or None
      ticker       -- a stock ticker (ticker= / NASDAQ: / NYSE:), or None
      lei          -- leiCode field passthrough, or None
      native       -- dict {ftm_prop: value} for token keys that have a dedicated
                      native FtM identifier property (vatCode/cageCode/wikidataId/
                      dunsCode/isin/giiNumber) -- routed 1:1
      idents       -- list of {"scheme": KEY|"", "value": BARE_VALUE} for every
                      authority-issued id WITH NO dedicated FtM property (CRD, SEC#,
                      FEC, PFID, FARA, jurisdictional SoS reg numbers, bare values).
                      The value is BARE (no KEY: prefix) so it matches a counterparty's
                      clean data; project.py puts it on LegalEntity:registrationNumber
                      AND emits a native FtM `Identification` entity carrying the scheme
                      (decision #5, 2026-06-20). A QUALIFIED cik
                      (CIK_GP/CIK_Group -- a *related* entity's id) is NOT in `idents`:
                      it is flagged only, never emitted as this entity's identifier
                      (emitting the bare value would FALSE-MATCH this node to the parent
                      -- the parent/subsidiary trap on the way out).
      wallets      -- list of {"chain": EVM|SOL|BTC|TRON, "address": value} for every
                      wallet-address token (ETH:/ARBITRUM:/SOL:/BTC:/TRON: ...; every EVM
                      chain canonicalizes to EVM). project.py puts it on CryptoWallet:publicKey
                      with the namespace on blockchain, or, on any other schema, on
                      registrationNumber plus an Identification naming the chain.
      flags        -- list of provenance flags (e.g. QUALIFIED_CIK_NOT_OWN)
    """
    cik = uei = ein = ticker = None
    native: dict[str, str] = {}
    idents: list = []
    wallets: list = []
    flags: list[str] = []

    # the first-class `cikCode` column is the authoritative OWN cik
    # (the migration backfills it from the bare `CIK:` token in registrationNumber
    # then notes; qualified CIK_GP/CIK_Group tokens never populate it, so the
    # parent/subsidiary trap is not re-imported on export). When present it wins;
    # when absent (pre-migration fixtures) we fall back to the token parse below.
    cik_col = (node.get("cikCode") or "").strip()
    if cik_col:
        cik = _digits(cik_col)

    lei = (node.get("leiCode") or "").strip() or None
    ein_field = _clean_ein(node.get("taxNumber") or "")
    if ein_field:
        ein = ein_field

    # the bare FtM-named id columns are authoritative
    # (the migration moved the native-id values here); each WINS over the token parse,
    # which now only fires for pre-migration fixtures + the no-FtM-property `idents`.
    uei = (node.get("uniqueEntityId") or "").strip() or None
    ticker = (node.get("ticker") or "").strip() or None
    for col in _NATIVE_COL_PROPS:
        cv = (node.get(col) or "").strip()
        if cv:
            native.setdefault(col, cv)
    # ISIN lives in `isin` (Security) or `isinCode` (Company); both map back to the
    # `isin` native key so project.py reproduces the Security/Company routing 1:1.
    isin_col = (node.get("isin") or "").strip() or (node.get("isinCode") or "").strip()
    if isin_col:
        native.setdefault("isin", isin_col)

    for field in ("registrationNumber", "external_ids"):
        for key, val in parse_tokens(node.get(field, "")):
            if not val:
                continue
            k = key.upper()
            if k == "CIK":
                cik = cik or _digits(val)
            elif _QUALIFIED_CIK.match(k):
                # a RELATED entity's cik (CIK_GP/CIK_Group/CIK_TechMgmt): NEVER this
                # node's identifier. Flag only -- do NOT emit (a bare value here would
                # false-match this node to the parent). The parent/subsidiary trap.
                flags.append("QUALIFIED_CIK_NOT_OWN")
            elif k == "UEI":
                uei = uei or val
            elif k == "EIN":
                ein = ein or _clean_ein(val)
            elif k in ("TICKER", "NASDAQ", "NYSE", "NYSE_AMERICAN", "AMEX"):
                ticker = ticker or val           # project.py decides ticker vs regNum
            elif k == "LEI":
                lei = lei or val                 # token-form LEI -> the leiCode prop
            elif k in _NATIVE_TOKEN_PROPS:
                native.setdefault(_NATIVE_TOKEN_PROPS[k], val)   # 1:1 native prop
            elif k in WALLET_CHAINS:
                wallets.append({"chain": WALLET_CHAINS[k], "address": val})
            else:
                # authority-issued id with no dedicated FtM property -> BARE value on
                # registrationNumber + an Identification entity carrying the scheme.
                idents.append({"scheme": k, "value": val})

    # a person's national ID number. Canon holds it as
    # SCHEME:value (the issuing state; one person can hold numbers from two). The export puts
    # the BARE number on the native FtM idNumber property and an Identification entity
    # carrying the scheme (project.py), never on registrationNumber. A value with no scheme
    # is flagged and not exported: a bare national ID cannot say which state issued it.
    id_numbers: list = []
    for key, val in parse_tokens(node.get("idNumber", "")):
        if not val:
            continue
        if key:
            id_numbers.append({"scheme": key.upper(), "value": val})
        else:
            flags.append("IDNUMBER_WITHOUT_SCHEME")

    return {"cik": cik, "uei": uei, "ein": ein, "ticker": ticker, "lei": lei,
            "native": native, "idents": idents, "id_numbers": id_numbers,
            "wallets": wallets, "flags": sorted(set(flags))}


def _digits(s: str) -> str:
    """CIK as bare digits (canon stores '0009900002' or '9900001')."""
    d = re.sub(r"\D", "", s)
    return str(int(d)) if d else s


def _clean_ein(s: str) -> str:
    """Strip a leading 'EIN' label (canon stores taxNumber as 'EIN:000000001')."""
    s = (s or "").strip()
    return re.sub(r"^EIN[:=\s]*", "", s, flags=re.IGNORECASE).strip()
