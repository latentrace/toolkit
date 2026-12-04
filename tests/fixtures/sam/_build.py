"""Build the frozen SAM.gov raw cache under tests/fixtures/sam/raw/ (not a test).

Synthetic. The payloads are shaped to the documented responses of the SAM.gov entity-information
API (v3 entities, v4 exclusions): entityRegistration, coreData and assertions for an entity;
exclusionIdentification, exclusionDetails, exclusionActions, the primary address and the
cross-references for an exclusion. Every name, address, UEI and CAGE code is invented, and the
UEIs sit in a fixture range (DEMOUEI9nnnn). No point of contact is carried. Nothing here was read
from the live service.

    python3 tests/fixtures/sam/_build.py
"""
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p / "wt" / "sources").is_dir())
sys.path.insert(0, str(ROOT))

from wt.sources._base.rawcache import request_key, write_raw_cache  # noqa
from wt.sources.sam.sam_client import SamClient  # noqa

RAW = HERE / "raw"
SAMPLES = HERE / "samples"
UEI_ONE, UEI_TWO, UEI_EXCLUDED = "DEMOUEI90001", "DEMOUEI90002", "DEMOUEI90003"
SEARCH_TEXT = "Harrow"


def address(line, city, state, zip_code):
    return {"addressLine1": line, "addressLine2": None, "city": city, "stateOrProvinceCode": state,
            "zipCode": zip_code, "zipCodePlus4": "0001", "countryCode": "USA"}


def entity(uei, cage, name, start, url, incorporated, line, city, state, zip_code, district, naics):
    return {
        "entityRegistration": {
            "samRegistered": "Yes", "ueiSAM": uei, "entityEFTIndicator": None, "cageCode": cage,
            "dodaac": None, "legalBusinessName": name, "dbaName": None,
            "purposeOfRegistrationCode": "Z2", "purposeOfRegistrationDesc": "All Awards",
            "registrationStatus": "Active", "evsSource": None, "registrationDate": "2010-03-01",
            "lastUpdateDate": "2026-02-10", "registrationExpirationDate": "2027-02-09",
            "activationDate": "2026-02-12", "ueiStatus": "Active", "ueiExpirationDate": None,
            "ueiCreationDate": "2020-07-01", "publicDisplayFlag": "Y", "exclusionStatusFlag": "N",
            "exclusionURL": None, "dnbOpenData": None},
        "coreData": {
            "entityInformation": {"entityURL": url, "entityDivisionName": None,
                                  "entityDivisionNumber": None, "entityStartDate": start,
                                  "fiscalYearEndCloseDate": "12/31", "submissionDate": "2026-02-10"},
            "physicalAddress": address(line, city, state, zip_code),
            "mailingAddress": address(line, city, state, zip_code),
            "congressionalDistrict": district,
            "generalInformation": {
                "entityStructureCode": "2L", "entityStructureDesc": "Corporate Entity (Not Tax Exempt)",
                "entityTypeCode": "F", "entityTypeDesc": "Business or Organization",
                "profitStructureCode": "2X", "profitStructureDesc": "For Profit Organization",
                "organizationStructureCode": "LL", "organizationStructureDesc": "Limited Liability Company",
                "stateOfIncorporationCode": incorporated, "stateOfIncorporationDesc": None,
                "countryOfIncorporationCode": "USA", "countryOfIncorporationDesc": "UNITED STATES"},
            "businessTypes": {"businessTypeList": [{"businessTypeCode": "2X",
                                                    "businessTypeDesc": "For Profit Organization"}],
                              "sbaBusinessTypeList": []},
            "financialInformation": {"creditCardUsage": "N", "debtSubjectToOffset": None}},
        "assertions": {
            "goodsAndServices": {"primaryNaics": naics,
                                 "naicsList": [{"naicsCode": naics, "naicsDescription": "Fixture industry",
                                                "sbaSmallBusiness": None, "naicsException": None}],
                                 "pscList": []},
            "disasterReliefData": {"disasterRegistryFlag": "NO", "bondingFlag": None,
                                   "geographicalAreaServed": []},
            "ediInformation": {"ediInformationFlag": "N"}}}


def exclusion(uei, name, agency_code, agency_name, city, state, references, comments):
    return {
        "exclusionDetails": {"classificationType": "Firm", "exclusionType": "Ineligible (Proceedings Completed)",
                             "exclusionProgram": "Reciprocal", "excludingAgencyCode": agency_code,
                             "excludingAgencyName": agency_name},
        "exclusionIdentification": {"ueiSAM": uei, "cageCode": None, "npi": None, "prefix": None,
                                    "firstName": None, "middleName": None, "lastName": None,
                                    "suffix": None, "entityName": name, "dnbOpenData": None},
        "exclusionActions": {"listOfActions": [{
            "createDate": "01-15-2025", "updateDate": "01-15-2025", "activateDate": "01-10-2025",
            "terminationDate": "01-09-2028", "terminationType": "Definite", "recordStatus": "Active"}]},
        "exclusionPrimaryAddress": {"addressLine1": "300 Example Quay", "addressLine2": None,
                                    "city": city, "stateOrProvinceCode": state, "zipCode": "00003",
                                    "zipCodePlus4": None, "countryCode": "USA"},
        "exclusionSecondaryAddress": [],
        "exclusionOtherInformation": {
            "additionalComments": comments, "ctCode": None, "evsInvestigationStatus": "No",
            "isFASCSAOrder": "No", "references": {"referencesList": [
                {"exclusionName": r, "type": "Cross-Reference"} for r in references]},
            "moreLocations": []},
        "vesselDetails": {"callSign": None, "type": None, "tonnage": None, "grt": None, "flag": None,
                          "owner": None}}


HARROW = entity(UEI_ONE, "9DEM1", "HARROW SYSTEMS LLC", "1990-01-01", "WWW.EXAMPLE.NET", "DE",
                "100 EXAMPLE ST", "Portland", "VA", "00001", "01", "541512")
QUILL = entity(UEI_TWO, "9DEM2", "QUILL SYSTEMS CORPORATION", "1990-01-02", "http://www.example.com",
               "DE", "200 Example Rd Ste 1", "Bangor", "VA", "00002", "02", "541519")
LEASING = exclusion(UEI_EXCLUDED, "Harrow Leasing Co.", "DLA", "DEFENSE LOGISTICS AGENCY", "Portland",
                    "ME", ["Fixture Affiliate One LLC", "Fixture Affiliate Two LLC",
                           "Fixture Affiliate Three LLC"], "Fixture record.")
FREIGHT = exclusion("DEMOUEI90004", "Harrow Freight Partners", "GSA", "GENERAL SERVICES ADMINISTRATION",
                    "Bangor", "ME", [], "Fixture record.")


def text(records, list_key, url):
    return (json.dumps({"totalRecords": len(records), list_key: records, "links": {"selfLink": url}},
                       indent=1, sort_keys=True) + "\n").encode("utf-8")


def main():
    c = SamClient(api_key="fixture")
    requests = {
        "entity_one.json": (c.entity_url(ueis=[UEI_ONE]), [HARROW], "entityData"),
        "entity_two.json": (c.entity_url(ueis=[UEI_ONE, UEI_TWO]), [HARROW, QUILL], "entityData"),
        "exclusions_uei.json": (c.exclusions_url(uei=UEI_EXCLUDED), [LEASING], "excludedEntity"),
        "exclusions_q.json": (c.exclusions_url(q=SEARCH_TEXT), [LEASING, FREIGHT], "excludedEntity"),
    }
    SAMPLES.mkdir(parents=True, exist_ok=True)
    raw = {}
    for name, (url, records, list_key) in requests.items():
        data = text(records, list_key, url)
        (SAMPLES / name).write_bytes(data)
        raw[request_key(url)] = data
    index, _ = write_raw_cache(raw, RAW)
    (HERE / "bad_entities.json").write_text(json.dumps({"records": []}), encoding="utf-8",
                                            newline="\n")
    print("wrote %d cached requests to %s" % (len(index), RAW))


if __name__ == "__main__":
    main()
