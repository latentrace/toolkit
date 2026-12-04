"""An id's prefix must match the canon file it sits in.

Why: a document row minted under a node's O-id instead of an S-id collides with node ids,
and edges can then cite it. gate.py's referential check asks only that an id exists
somewhere, so it does not tell the two apart. This is the pure detector; state.py prints
what it finds as a WARN line, never the gate, because a row already in canon under the
wrong prefix is corrected by its own adjudicated remint.
"""

EXPECTED_PREFIXES = {
    "nodes_v2.csv": ("O", "P"),
    "edges_v2.csv": ("E",),
    "edges_v2_leaf.csv": ("E",),
    "deals_v2.csv": ("D",),
    "documents_v2.csv": ("S",),
}


def mismatches(ids_by_file):
    """[(file, id)] for every non-blank id whose prefix is not one the file owns, files
    in sorted order, ids in the order given; files the map does not know are ignored.
    Pure."""
    out = []
    for name in sorted(ids_by_file):
        prefixes = EXPECTED_PREFIXES.get(name)
        if not prefixes:
            continue
        for i in ids_by_file[name]:
            i = (i or "").strip()
            if i and not i.startswith(prefixes):
                out.append((name, i))
    return out
