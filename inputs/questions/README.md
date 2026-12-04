# Question files

One file per investigation, `<investigation>.csv`, holds the investigation's hypotheses as questions. Each question is
bound to the query that answers it, and the runner gives each a verdict.

```
python3 tools/questions.py run --investigation <investigation>              (Windows: py -3.13)
python3 tools/questions.py run --investigation <investigation> --format md  (a table for a stanza)
```

The runner reads canon and writes nothing. `--canon DIR` points it at another graph, and `--vocab`, `--catalogue` and
`--questions-dir` do the same for their files.

## Columns

| column | meaning |
|---|---|
| `id` | the hypothesis id from the scoping brief (`H0`, `H3a`) |
| `question` | the hypothesis as one falsifiable sentence |
| `source` | the brief's path and section the question comes from |
| `query` | the name of the function that answers it: in `wt/questions/<investigation>.py` (hyphens become underscores), or a generic query in `wt/questions/__init__.py` (`shared_holder`, `shared_organization`) |
| `needs` | what the answer rests on, as `kind:value[=label]` items separated by semicolons (below) |
| `status` | `active` or `retired`. A retired row is kept, is not run, and its `notes` give the reason |
| `notes` | boundaries, traps and review notes. A person's call that a verdict answers wrongly is written here |

## Needs

| item | met when | otherwise |
|---|---|---|
| `schema:<Schema>` | the schema is one of canon's five (Organization, Security, Person, Position, Event) | `missing type` |
| `verb:<VERB>` | the verb is an `active` row of `inputs/vocab/relationship_canonical.csv`; a deprecated verb is not met | `missing verb` |
| `property:<column>` | the column is a header of a canon file the runner reads (nodes, edges core, edges leaf, documents, deals) | `missing property` |
| `catalogue:<ID>` | the id is a row of `docs/sources/data_catalogue.csv` whose status is not `dropped` or `closed` | `missing source` |
| `catalogue:?<slug>` | never: no catalogue row exists for the source yet | `missing source` |

`=label` gives the link kind or the source in words, and the verdict prints it: `missing verb (organizer)`. A labelled
verb is also the kind the question turns on. When no canon edge carries it, the verdict is `not yet hydrated`. A
labelled property is likewise the column the question turns on. When no canon row holds a value in it, the verdict is
`not yet hydrated`.

A column name follows FtM where FtM names the property (`birthDate`, not `date_of_birth`; North Star Lock 6 in `docs/adr/Architecture_Decisions.md`, with the names from
`docs/ftm_model_reference.md`). The need is the runner's form of a scoping brief's `property: <column>` LINK KINDS cell
(`skills/lt-investigation-scoping/SKILL.md`, step 2a). A cell that says what does not answer a question
("rules out") is no need, and the file does not list it.

The runner checks every type first, then every verb, then every property, then every source, then the labelled verbs,
then the labelled properties, and reports the first gap. With every need met it runs the query.

## Verdicts

- `answers: n rows`: the query ran. The rows follow. Zero rows is a result, and its strength is the query's.
- `cannot answer: missing type (...)`, `missing verb (...)`, `missing property (...)`, `missing source (...)`: the model
  or the catalogue cannot hold the answer yet. Each is a model or catalogue gap to put to the investigation's next scoping pass.
- `cannot answer: not yet hydrated (...)`: the model can hold the answer and canon does not hold it yet. This is a
  pointer for the investigation's next job, which fills it.
- `retired`: not run.

"Answers wrongly" is a person's call after review. It is written in `notes`, and code never sets it.

## Sets

`<investigation>-sets.csv` (columns `set,node_id,name,status,notes`) lists the vehicle sets a cross-set question
reads, such as `shared_holder`. A vehicle canon holds is `held` with its node id. A vehicle canon lacks is listed by
name, `not held`, with no id. A `held` row whose id is not in canon counts as not held, and the verdict names it.
A vehicle canon holds whose tie to the set's named company is weaker than an ownership, control, management or
formation link in held records is a `lead` member, with its node id and the weak tie in `notes`. Any other status is
a file error.
`shared_holder` returns each person who holds two vehicles in different sets, by any verb the question needs, as the
edge's source. It answers only when at least two sets hold a `held` vehicle. A lead member counts for nothing: a person
who reaches a second set only through one is not returned, and the verdict's detail names that hit apart, with its
edges, as not counted.
`shared_organization` is the same query with an organization as the holder. Two nodes that share a name are two
holders, so a name match alone returns nothing.
In both queries a verb whose label is the name of a set counts only into that set: `verb:DONATED_TO=campaign` reads a
gift into the set `campaign` and no gift into any other. Use it when a question needs one tie into one set and another
tie into a second.

## A new investigation

Write the file from the scoping brief's hypotheses, one row each, with a split hypothesis as one row per part. Write
the query functions in `wt/questions/<investigation>.py`. Run it once before the first fetch and paste the table into
the brief: a `missing ...` verdict is a model gap to settle first, and a `not yet hydrated` verdict is the job list.
