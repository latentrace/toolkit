"""A local, append-only record of data leaving the graph.

One JSON line per event, under wt.paths.WORK: when, who ran it, which surface, the query, and the ids of the records
it carried. The FtM export and the dossier build each write one before they write their output, so nothing leaves
without its line. Standard library and wt.paths only: the record stays on the machine and makes no network call.
"""
from __future__ import annotations

import datetime
import getpass
import json
import os

from wt import paths


def log_path():
    return paths.WORK / "audit" / "export_events.jsonl"


def _actor():
    """LT_ACTOR when the caller names one, else the login."""
    try:
        return os.environ.get("LT_ACTOR") or getpass.getuser()
    except (OSError, ImportError, KeyError):
        return "unknown"


def record(surface, query, record_ids, actor=None):
    """Append one event and return it. A failure to write raises, so the output never goes out unrecorded."""
    ids = sorted(set(record_ids))
    event = {"ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
             "actor": actor or _actor(), "surface": surface, "query": query,
             "n_records": len(ids), "record_ids": ids}
    target = log_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(event, sort_keys=True) + "\n")
    return event
