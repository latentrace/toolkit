"""Build the frozen LittleSis fixture under tests/fixtures/littlesis/ (not a test).

Synthetic. The payloads are shaped to the LittleSis v2 JSON (data, attributes, included, meta):
entity search results and paged relationship lists. Every entity, person and identifier is
invented. Three seeds resolve, one finds nothing and one finds two same-named records; one
counterpart shares its name with a node of the fixture graph, which is the namesake the tests
hold apart. The node and seed tables beside the cache are written here too. Nothing here was
read from the live service.

    python3 tests/fixtures/littlesis/_build.py
"""
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p / "wt" / "sources").is_dir())
sys.path.insert(0, str(ROOT))

from wt.sources.littlesis import run_littlesis as rl  # noqa
from wt.sources.littlesis.littlesis_client import LittleSisClient  # noqa

RAW = HERE / "raw"
BUILDER, TRUST, OFFICER = "Pettibone Construction Group", "Trust for the Harbor Green", "Perpetua Quennell"

ENTITIES = {
    101: (BUILDER, "Org", ["Business"]),
    103: ("A. Jameson Pettibone", "Person", []),
    104: ("Pettibone Construction Group California", "Org", []),
    201: (TRUST, "Org", ["Organization"]),
    301: ("Corwin Thackeray", "Person", []),
    401: ("Northmarch Civic Committee", "Org", ["PoliticalFundraising"]),
    501: ("Northmarch Regional Authority", "Org", ["GovernmentBody"]),
    601: (OFFICER, "Person", []),
    701: ("Ambiguous Holdings", "Org", []),
    702: ("Ambiguous Holdings", "Org", []),
    801: ("Harbor Green Foundation", "Org", []),
    999: ("Fixture University", "Org", []),
}
# id: (category_id, entity1, entity2, description1, description2, description, amount, currency, start, current)
RELATIONSHIPS = {
    9001: (1, 301, 101, "CEO", "", "", None, None, "2018-00-00", True),
    9002: (5, 101, 401, "Donor", "", "", 15000, "USD", "2024-03-01", None),
    9003: (6, 501, 101, "Client", "Contractor", "Construction award (SYNTHETIC FIXTURE)", 250000000, "USD",
           "", None),
    9004: (5, 101, 201, "Donor", "", "", None, None, "2025-10-00", None),
    9005: (2, 301, 999, "Alumnus", "", "", None, None, "", None),
    9006: (12, 101, 101, "self", "", "", None, None, "", None),
    9101: (1, 601, 201, "President and CEO", "", "", None, None, "", True),
    9102: (11, 201, 801, "Partner", "", "", None, None, "", None),
}


def entity(ls_id):
    name, ext, types = ENTITIES[ls_id]
    return {"type": "entities", "id": ls_id, "links": {"self": "https://littlesis.org/entities/%d" % ls_id},
            "attributes": {"id": ls_id, "name": name, "blurb": "(SYNTHETIC FIXTURE)", "primary_ext": ext,
                           "types": types, "aliases": []}}


def relationship(rel_id):
    cat, e1, e2, d1, d2, desc, amount, currency, start, current = RELATIONSHIPS[rel_id]
    return {"type": "relationships", "id": rel_id,
            "links": {"self": "https://littlesis.org/relationships/%d" % rel_id},
            "attributes": {"id": rel_id, "entity1_id": e1, "entity2_id": e2, "category_id": cat,
                           "description1": d1, "description2": d2, "description": desc, "amount": amount,
                           "currency": currency, "start_date": start, "end_date": "", "is_current": current}}


def search(ids):
    return {"data": [entity(i) for i in ids], "meta": {"currentPage": 1, "pageCount": 1 if ids else 0}}


def relationships(rel_ids, included, page, pages):
    return {"data": [relationship(r) for r in rel_ids], "included": [entity(i) for i in included],
            "meta": {"currentPage": page, "pageCount": pages}}


def main():
    c = LittleSisClient
    payloads = {
        c.search_url(BUILDER): search([101, 103, 104]),
        c.search_url(TRUST): search([201]),
        c.search_url(OFFICER): search([601]),
        c.search_url("Nonexistent Widget Seed"): search([]),
        c.search_url("Ambiguous Holdings"): search([701, 702]),
        c.relationships_url(101, 1): relationships([9001, 9002], [301, 401, 101], 1, 2),
        c.relationships_url(101, 2): relationships([9003, 9004, 9005, 9006], [501, 201, 999, 301], 2, 2),
        c.relationships_url(201, 1): relationships([9101, 9004, 9102], [601, 801, 101, 201], 1, 1),
        c.relationships_url(601, 1): relationships([9101], [201, 601], 1, 1),
    }
    texts = {url: json.dumps(p, indent=1, sort_keys=True) for url, p in payloads.items()}
    client = LittleSisClient(fetch=lambda url, timeout: (200, texts[url]), min_interval=0,
                             sleep=lambda s: None)
    for url in texts:
        client._get(url)
    index, _ = rl.write_raw_cache(client, RAW)

    def write(name, body):
        (HERE / name).write_text(body, encoding="utf-8", newline="\n")

    write("nodes_fixture.csv",
          "id,name,schema,status,leiCode,taxNumber,registrationNumber,external_ids,alias,notes\n"
          "O97297,%s,Organization,active,,,,,Pettibone Construction,fixture\n"
          "O97296,%s,Organization,active,,00-0000021,,,,fixture\n"
          "P90978,%s,Person,active,,,,,,fixture\n"
          "O97293,Northmarch Parks Service,Organization,active,,,,,NMPS,fixture\n"
          "P90050,Corwin Thackeray,Person,active,,,,,,fixture namesake\n"
          "O90500,Fixture Decoy Corp,Organization,active,,,,,,fixture\n" % (BUILDER, TRUST, OFFICER))
    write("seeds_fixture.csv",
          "node_id,name,schema,query,aliases,role\n"
          "O97297,{b},Organization,{b},Pettibone Construction,contractor\n"
          "O97296,{t},Organization,{t},,donation_vehicle\n"
          "P90978,{o},Person,{o},,trust_officer\n"
          "O99001,Nonexistent Widget Seed,Organization,Nonexistent Widget Seed,,decoy\n"
          "O99002,Ambiguous Holdings,Organization,Ambiguous Holdings,,decoy\n".format(b=BUILDER, t=TRUST, o=OFFICER))
    write("bad_search.json", json.dumps({"data": [{"id": 1, "attributes": {"foo": "bar"}}]}))
    print("wrote %d cached requests to %s" % (len(index), RAW))


if __name__ == "__main__":
    main()
