"""The lead ledger: every surfaced lead, what became of it, and who decided.

The ledger is `inputs/leads/lead_ledger.csv`, an append-only event log read and written by
`wt.leads.ledger`. It holds the editor's taste as data (why a lead was passed on) and the
measurement the autonomy boundary asks for before any class moves up the autonomy ladder (how often an
agent's provisional action is overturned). The API and the CLI live in `wt.leads.ledger`.
"""
