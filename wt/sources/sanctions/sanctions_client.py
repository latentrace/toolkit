"""Sanctions-list downloads at their custodians. Catalogue rows LEGAL-04 (OFAC) and LEGAL-05
(the Consolidated Screening List).

Two custodians, one client:

* Treasury's Office of Foreign Assets Control publishes the Specially Designated Nationals list
  and the consolidated non-SDN list as flat files in a legacy comma-separated format (a primary
  file, an address file and an alternate-names file each, no header row, "-0-" for a null).
  The files are public domain and keyless.
* Commerce's International Trade Administration publishes the Consolidated Screening List, one
  CSV with a header row that folds the OFAC lists together with the BIS Entity List, Denied
  Persons, Unverified and Military End User lists, State's debarred parties and nonproliferation
  sanctions. The static file is keyless; the search API behind it takes a subscription key that
  this client does not use.

File URLs are PRIOR-KNOWLEDGE claims verified at the kickoff probe (a 404 or a moved file is a
STOP, never a silent zero). The default OFAC base is the Sanctions List Service
(sanctionslistservice.ofac.treas.gov, /api/PublicationPreview/exports/, upper-case names): at the
keyboard probe of 2026-09-30 it served all six files, while the treasury.gov legacy base served
the SDN set and returned 404 for cons_prim.csv. Pass ``ofac_base=OFAC_BASE`` for the legacy path.

What a hit means: an exact or alias match on a downloaded list is a screen result to verify at
the list entry itself, never an identity. OpenSanctions (LEGAL-03) matches more names and more
lists; this client is the primary check underneath its hits, at the custodian.
"""
import time

from wt.sources._base.rawcache import PacedClient

OFAC_BASE = "https://www.treasury.gov/ofac/downloads"
OFAC_SLS_BASE = "https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports"
CSL_URL = "https://data.trade.gov/downloadable_consolidated_screening_list/v1/consolidated.csv"

# OFAC legacy file sets: (primary, address, alternate-names) for the SDN and the consolidated
# non-SDN list. Lower-case names are the treasury.gov spelling; the SLS serves them upper-case.
OFAC_FILES = {
    "sdn": ("sdn.csv", "add.csv", "alt.csv"),
    "cons": ("cons_prim.csv", "cons_add.csv", "cons_alt.csv"),
}


class SanctionsClient(PacedClient):
    """Keyless, paced, bounded downloads. Inject ``fetch`` in tests; default is urllib."""

    def __init__(self, fetch=None, min_interval=1.0, timeout=120, tries=4, sleep=time.sleep,
                 clock=time.monotonic, ofac_base=OFAC_SLS_BASE, csl_url=CSL_URL):
        super().__init__(fetch=fetch, min_interval=min_interval, timeout=timeout, tries=tries,
                         sleep=sleep, clock=clock, headers={"Accept": "text/csv, */*"})
        self.ofac_base = ofac_base.rstrip("/")
        self.csl_url = csl_url

    def ofac_url(self, list_name, part):
        """``part`` is 0 primary, 1 addresses, 2 alternate names."""
        name = OFAC_FILES[list_name][part]
        if self.ofac_base == OFAC_SLS_BASE:
            name = name.upper()
        return "%s/%s" % (self.ofac_base, name)

    def ofac_list(self, list_name):
        """The three legacy files of one OFAC list as text: (primary, addresses, alternates)."""
        return tuple(self.get_text(self.ofac_url(list_name, i), encoding="latin-1")
                     for i in range(3))

    def csl(self):
        """The Consolidated Screening List CSV as text."""
        return self.get_text(self.csl_url, encoding="utf-8")
