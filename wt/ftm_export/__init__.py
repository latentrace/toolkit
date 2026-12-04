"""wt.ftm_export -- one-way canon -> followthemoney (FtM) projection (BB-5.8).

A READ-ONLY projection layer, like the Neo4j layer: canon is the
single source of truth; this module never writes canon. It reads the exact-id
subgraph of a subject anchor (reusing wt.dossier.loader -- no name-matching on
export, so the parent/subsidiary trap is not re-imported) and emits FtM entities
per the SIGNED schema map (docs/FtM_Schema_Map_2026-06-15.md).

Layout:
  model_spec.py  -- the signed schema map as data (schemas, identity props, the
                    security tri-split, the office-holding classifier, the
                    verb->edge map + polarity). PURE DATA -- no followthemoney
                    import, so the projector runs on plain `py -3.13`.
  idfields.py    -- parse canon's structured registrationNumber / external_ids
                    token fields (CIK:/UEI:/FEC:/PFID:/EIN= ...).
  project.py     -- the projector: Subgraph -> list[FtM entity dict].
  validate.py    -- (a) validate every emitted Schema:property against the
                    INSTALLED followthemoney model; (b) parity report
                    canon <-> FtM <-> Neo4j.
  live_gate.py   -- the installed-model identifier gate (run before export).
  __main__.py    -- CLI: export an anchor, stage to work/ftm_export/.

The projector emits plain dicts; followthemoney is only needed to VALIDATE.
"""
