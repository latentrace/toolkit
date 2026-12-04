# counterfactual fixtures

Synthetic pages for `tests/test_counterfactual.py`, `tests/test_quote_check.py` and
`tests/test_leg_report.py`. The names and figures are invented and
stand for no real record.

- `annual_report_p2.txt` is a two-page capture of a public filing in the house's `[page N]` form. The
  dividend figure on page 2 (4,750,000 euros) plays the real-world value a leg could carry from
  memory. The tests alter it to 3,180,000 under `tmp_path`, never in this folder: an altered copy
  lives only under `work/<job>/cf/`, and the tests build theirs under a temporary root's `work/`.
