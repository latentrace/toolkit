"""FAA aircraft registry download at its custodian. Catalogue row ASSET-01.

The FAA publishes the releasable aircraft registration database as one ZIP, refreshed daily,
holding MASTER.txt (one row per registered aircraft: N-number, serial, manufacturer and model
code, registrant type and name, address, dates, status, Mode S code) and ACFTREF.txt (the
manufacturer and model reference the code points at), among other files. The registered owner
is often an LLC, a trustee bank or a management company; the record is where the resolution of
that owner through the state registries starts, and it is Tier A at its custodian.

The URL and the file layout are PRIOR-KNOWLEDGE claims verified at the kickoff probe. The ZIP
is large (tens of megabytes compressed); the client holds it as bytes and the parser reads the
member files from the archive without extracting it to disk.
"""
import time

from wt.sources._base.rawcache import PacedClient

REGISTRY_ZIP = "https://registry.faa.gov/database/ReleasableAircraft.zip"
MEMBERS = {"master": "MASTER.txt", "aircraft_ref": "ACFTREF.txt", "engine_ref": "ENGINE.txt",
           "dealers": "DEALER.txt", "deregistered": "DEREG.txt"}


class FAAClient(PacedClient):
    """Keyless, paced, bounded download. Inject ``fetch`` in tests; default is urllib."""

    def __init__(self, fetch=None, min_interval=2.0, timeout=600, tries=3, sleep=time.sleep,
                 clock=time.monotonic, url=REGISTRY_ZIP):
        super().__init__(fetch=fetch, min_interval=min_interval, timeout=timeout, tries=tries,
                         sleep=sleep, clock=clock, headers={"Accept": "application/zip, */*"})
        self.url = url

    def registry_zip(self):
        """The whole releasable database as ZIP bytes."""
        return self.get_bytes(self.url)
