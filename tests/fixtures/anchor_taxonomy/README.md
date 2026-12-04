# Identity-anchor taxonomy fixture

Frozen pairs for `tests/test_anchor_taxonomy.py`, the verifier of `wt/graph/anchor_taxonomy.py`. Every row models a committed record and carries its
proposed grade; the verifier asserts the exact grade per row, after two hard reds that run ahead of
any aggregate: a row labelled anything but same at decisive that grades so (the false merge), and
F1 or F4 grading distinct (the false split). No live canonical read; the golden set
`tests/fixtures/eval_golden_pairs.csv` is read by the test as row F8. In this tree that file is a synthetic set in the demo id range.

Names are role labels, never the real names. Every number is synthetic and passes the scheme's
own check digit (Turkish national ID, LEI ISO 7064, INN, OGRN), except the one row that models a
failing OCR variant. No number from any held key table appears here.

## Files

- `pairs.csv`: one row per pair. `direction` and `strength` are the expected grade; `flags` the
  expected flag set (`|`-joined, sorted); `models` what the pair reproduces; `source` the
  committed record it models.
- `observations.csv`: the observations on each side (`A`, `B`) of a pair. `prop` is the FtM
  property name (or `external_ids` for an id with no FtM property, with the scheme in `scheme`);
  `tie` is one of the ratified tie vocabulary (blank = `canon_column`); `as_of` an ISO date;
  `meta` is `key=value` pairs joined by `|` (address `class`, LEI `category`, a UEI `parent`).
- `encodings.csv`: groups of observations that must normalize to one key (row F10).

## Rules this fixture pins

A change to a row's expected grade is a change to identity policy, so it is the maintainer's call, never a
test's convenience. Gold rows are never deleted to make a change pass (the regression ratchet).
