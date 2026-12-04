# Governance

## Maintainer

Latent Trace, an independent nonprofit research and civic-education organization, maintains this repository
and holds its copyright. The first maintainer is JKR, its founder. Maintainers are listed in `CODEOWNERS`; a maintainer is added by the
agreement of the existing maintainers and removed by their own request or by the agreement of the others.

## How decisions are made

The maintainers decide. A change to the law (the graph invariants, the evidence standard, the tier ladder,
the rule on fetched content) is proposed in an issue, discussed in the open, and recorded in a decision
note in the tree before any code or document changes, so the reason is kept with the rule. Everything else is
a pull request reviewed by one maintainer.

Branch protection is on: a pull request lands only when the checks are green and a maintainer has approved
it, and no one pushes to the main branch directly.

## Review cadence

A pull request gets a first response within fourteen days and issues are read weekly. A security report
follows `SECURITY.md`.

## Releases

A release is tagged from the main branch when the maintainers judge the tree ready, and its notes say what
changed. The repository makes no roadmap promise: what is described as coming in `README.md` is the plan,
and the plan changes.

## The two trees

This tree is generated from a private repository by a one-way export until the toolkit becomes the upstream
of both. During that period a change merged here is carried into the private tree by a maintainer and
reproduced by the next export, so a contributor may see their change land here and then be re-exported with
no diff. When the inversion happens, this repository becomes the source of the toolkit and the private
repository pins a version of it.

## Licences and contributions

CC BY 4.0 for documents, the catalogue and the pattern library, and Apache-2.0 for everything else (`LICENSE`,
`LICENSE-docs`, mapped path by path in `REUSE.toml`), the Developer Certificate of Origin for every contribution (`CONTRIBUTING.md`), and the Contributor Covenant for conduct
(`CODE_OF_CONDUCT.md`).
