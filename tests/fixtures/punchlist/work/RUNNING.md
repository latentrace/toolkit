# RUNNING — frozen demo fixture for the punchlist golden.
#
# parse_running() reads `| job | ... |` / `| status | ... |` rows: a status containing
# "awaiting" is yellow (waits on you), "blocked" is red, anything else is not surfaced.
# These three demo jobs exercise all three branches; expected.md / expected.json pin the
# rendered output. Comment lines (no leading `|`) are ignored by the parser.

| job | DEMO-AWAITING |
| status | DONE -- staged, awaiting the maintainer apply |

| job | DEMO-BLOCKED |
| status | BLOCKED -- needs a the maintainer adjudication on the merge |

| job | DEMO-RUNNING |
| status | RUNNING -- in progress, nothing to decide |
