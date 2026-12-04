"""Sec-hardening #8: the first-N-record schema gate on the GLEIF (run_batch)
batch driver. If the resolver/parser contract drifts so a resolved
record loses its shape (a dict, a missing field, an unknown status), the batch
must hard-stop on the first bad record instead of silently writing thousands of
garbage rows. SystemExit is used so the gate bypasses the per-row
`except Exception` and is a true abort, not an error row.

Frozen synthetic nodes; the driver OUT is redirected to tmp; zero network."""
import pytest

from wt.sources.gleif import run_batch


def test_run_batch_schema_gate_rejects_malformed(tmp_path, monkeypatch):
    nodes = tmp_path / "nodes.csv"
    nodes.write_text("id,name,schema,status\nO1,Test Org,Organization,active\n",
                     encoding="utf-8")
    monkeypatch.setattr(run_batch, "OUT", str(tmp_path / "diff.csv"))

    class BadClient:                       # resolve returns a dict, not GleifResolution
        def resolve(self, name):
            return {"status": "matched", "lei": "X"}

    with pytest.raises(SystemExit) as ei:
        run_batch.run(BadClient(), nodes_path=str(nodes))
    assert "schema gate failed" in str(ei.value)


def test_run_batch_schema_gate_rejects_unknown_status(tmp_path, monkeypatch):
    from wt.sources.gleif.gleif_resolver import GleifResolution
    nodes = tmp_path / "nodes.csv"
    nodes.write_text("id,name,schema,status\nO1,Test Org,Organization,active\n",
                     encoding="utf-8")
    monkeypatch.setattr(run_batch, "OUT", str(tmp_path / "diff.csv"))

    class WeirdStatusClient:
        def resolve(self, name):
            return GleifResolution(status="totally_bogus")

    with pytest.raises(SystemExit) as ei:
        run_batch.run(WeirdStatusClient(), nodes_path=str(nodes))
    assert "unknown status" in str(ei.value)


