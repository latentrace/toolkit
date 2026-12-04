# EXAMPLE-SCOPE: scoping brief whose atoms carry no schema

## 1. Hypotheses and kill conditions

**H0, the shared holder.** Mara Quill is owner of both Harrow Vale Holdings LLC and Tessel Point Partners LP.

## 2. LINK KINDS

| Hypothesis | Link kind | Satisfies or rules out | Record field that carries it | Verb | FtM edge |
|---|---|---|---|---|---|
| H0 | owner | satisfies | the register's member list | OWNS | Ownership |

## 3. Atoms, records, attainable tier

| # | Atom | Record | Ceiling on a hit | Tests |
|---|---|---|---|---|
| 1 | Harrow Vale's members | the home register entry | ground_truth | H0 (kill) |
| 2 | Tessel Point's general partner | the partnership filing | ground_truth | H0 (kill) |
| 3 | Mara Quill's birth date | the officer record | ground_truth | H0 (identity) |

## 4. Atoms to FtM

| # | Atom | FtM property |
|---|---|---|
| 1 | Harrow Vale's members | Ownership:owner |
| 2 | Tessel Point's general partner | Ownership:owner |
