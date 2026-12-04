# EXAMPLE-SCOPE: scoping brief for an invented two-vehicle question, with FtM edge cells the projector does not emit

## 1. Hypotheses and kill conditions

**H0, the shared holder.** Mara Quill is owner, officer or signatory of both Harrow Vale Holdings LLC and Tessel Point
Partners LP on or after January 1, 2025. A registered agent does not satisfy H0.
*Kill:* the two register entries name no common owner, officer or signatory.

## 2. LINK KINDS

| Hypothesis | Link kind | Satisfies or rules out | Record field that carries it | Verb | FtM edge |
|---|---|---|---|---|---|
| H0 | owner | satisfies | the register's member list | OWNS | UnknownLink |
| H0 | officer | satisfies | the register's officer list | HOLDS_POSITION | Ownership |
| H0 | signatory | satisfies | the signature block of the annual report | SIGNED | UnknownLink |
| H0 | registered agent | rules out | the register's agent field | REGISTERED_AGENT | `Representation` |
| H0 | organizer | satisfies | the certificate of formation's organizer field | model gap: an organizer verb | none until the verb lands |

## 3. Atoms, records, attainable tier

| # | Atom | Record | Ceiling on a hit | FtM property |
|---|---|---|---|---|
| 1 | Harrow Vale's members and officers | the home register entry | ground_truth | Ownership:owner; Directorship:director |
