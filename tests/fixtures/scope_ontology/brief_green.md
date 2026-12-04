# EXAMPLE-SCOPE: scoping brief for an invented two-vehicle question

## 1. Hypotheses and kill conditions

**H0, the shared holder.** Mara Quill is owner, officer or signatory of both Harrow Vale Holdings LLC and Tessel Point
Partners LP on or after January 1, 2025. A registered agent or a shared address does not satisfy H0.
*Kill:* the two register entries name no common owner, officer or signatory.

## 2. LINK KINDS

| Hypothesis | Link kind | Satisfies or rules out | Record field that carries it | Verb | FtM edge |
|---|---|---|---|---|---|
| H0 | owner | satisfies | the register's member list | `OWNS` | Ownership |
| H0 | officer | satisfies | the register's officer list | HOLDS_POSITION | Directorship |
| H0 | signatory | satisfies | the signature block of the annual report | SIGNED | UnknownLink |
| H0 | organizer | satisfies | the certificate of formation's organizer field | model gap: an organizer verb, decided by the vocabulary job | none until the verb lands |
| H0 | registered agent | rules out | the register's agent field | REGISTERED_AGENT | Representation |
| H0 | address | rules out | the register's principal office | property: address_normalized | none (a node property) |

## 3. Atoms, records, attainable tier

| # | Atom | Record | Ceiling on a hit | FtM property |
|---|---|---|---|---|
| 1 | Harrow Vale's members and officers | the home register entry | ground_truth | Ownership:owner; Directorship:director |
| 2 | Tessel Point's general partner | the partnership filing | ground_truth | Ownership:owner |
