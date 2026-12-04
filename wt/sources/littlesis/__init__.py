"""wt.sources.littlesis - LittleSis power-mapping API driver (lead-tier discovery).

Register row (docs/sources/Access_Register.md, 2026-09-01): community-sourced,
cheap broad power mapping, shallow; lead-tier discovery and corroboration ONLY,
never sole evidence for a canon claim. The driver STAGES and stops: no canon
write, no merge, no tier promotion (the autonomy boundary autonomy ladder).

Modules:
  littlesis_client.py  stdlib-urllib transport (proxy-aware, paced, bounded);
                       EgressBlocked on a policy 403/407 -> recorded STOP.
  littlesis_parse.py   pure: payload normalizers (schema-mismatch STOPs), seed
                       matching, category -> canon vocabulary, stage builders.
  run_littlesis.py     the driver (probe / fetch-only / from-raw / resolve-demo).
Operator guide: docs/sources/LITTLESIS_README.md.
"""
