#!/usr/bin/env python3
"""
embed_fonts.py — embed Chakra Petch into a .docx so the dossier renders the same
on a machine that has never seen the font.

Word embeds fonts as "obfuscated" TrueType parts (.odttf): the file is the raw
TTF with its first 32 bytes XOR-scrambled against the font's GUID key. This is
not encryption — it is a licensing speed-bump defined by ECMA-376 Part 2 — but
Word will only load embedded fonts written exactly this way, so we follow it.

What this does, all surgical:
  - obfuscate the regular + bold TTFs, write them to word/fonts/
  - populate the (empty) word/fontTable.xml with a <w:font> declaring the embeds
  - add the two relationships to word/_rels/fontTable.xml.rels
  - turn on <w:embedTrueTypeFonts/> in word/settings.xml
The odttf content-type default is already present in docx-js output; we add it
only if missing, so the script is safe to run on any .docx.

Usage:
  python embed_fonts.py --in dossier.docx --out dossier.docx \
      --fonts ../fonts --family "Chakra Petch"
"""
import argparse
import io
import os
import re
import sys
import uuid
import zipfile

NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL_FONT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/font"
ODTTF_CT = "application/vnd.openxmlformats-officedocument.obfuscatedFont"


def obfuscate(ttf: bytes, guid: str) -> bytes:
    """XOR the first 32 bytes of the font with the GUID key in reverse byte order.

    guid: bare hex GUID string, e.g. 'ECA20B7A1FBF4DDFAC8B2B5D4F6B9A1C' (no braces
    or hyphens). The same operation deobfuscates, since XOR is its own inverse.
    """
    key = bytes.fromhex(guid)          # 16 bytes, in string order
    xor = key[::-1]                    # spec applies them reversed
    data = bytearray(ttf)
    for i in range(32):
        data[i] ^= xor[i % 16]
    return bytes(data)


def new_guid():
    """Return (braced_upper, bare_hex) for a fresh GUID."""
    g = uuid.uuid4()
    bare = g.hex.upper()
    braced = "{%s}" % str(g).upper()
    return braced, bare


def font_xml(family, reg_rid, reg_key, bold_rid, bold_key):
    return (
        f'<w:font w:name="{family}">'
        f'<w:embedRegular r:id="{reg_rid}" w:fontKey="{reg_key}" w:subsetted="0"/>'
        f'<w:embedBold r:id="{bold_rid}" w:fontKey="{bold_key}" w:subsetted="0"/>'
        f'</w:font>'
    )


def patch_fonttable(xml: str, font_el: str) -> str:
    # remove any prior declaration of this family (idempotent re-runs)
    xml = re.sub(r'<w:font w:name="[^"]*">.*?</w:font>', '', xml, flags=re.S)
    if re.search(r'<w:fonts\b[^>]*/>', xml):
        # self-closing root -> open it and insert
        return re.sub(r'(<w:fonts\b[^>]*)/>', r'\1>' + font_el + '</w:fonts>', xml, count=1)
    return xml.replace('</w:fonts>', font_el + '</w:fonts>', 1)


def patch_rels(xml: str, rels: list) -> str:
    adds = ''.join(
        f'<Relationship Id="{rid}" Type="{REL_FONT}" Target="{tgt}"/>'
        for rid, tgt in rels
    )
    if re.search(r'<Relationships\b[^>]*/>', xml):
        return re.sub(r'(<Relationships\b[^>]*)/>', r'\1>' + adds + '</Relationships>', xml, count=1)
    return xml.replace('</Relationships>', adds + '</Relationships>', 1)


def patch_settings(xml: str) -> str:
    if 'w:embedTrueTypeFonts' in xml:
        return xml
    tag = '<w:embedTrueTypeFonts/>'
    # CT_Settings is an ordered sequence. embedTrueTypeFonts sits just after the
    # display/print group and before evenAndOddHeaders/compat. Anchor to whichever
    # of those docx-js emitted so we land in a schema-valid slot.
    if '<w:displayBackgroundShape/>' in xml:
        return xml.replace('<w:displayBackgroundShape/>',
                           '<w:displayBackgroundShape/>' + tag, 1)
    for anchor in ('<w:evenAndOddHeaders', '<w:compat'):
        if anchor in xml:
            return xml.replace(anchor, tag + anchor, 1)
    return re.sub(r'(<w:settings\b[^>]*>)', r'\1' + tag, xml, count=1)


def patch_content_types(xml: str) -> str:
    if 'Extension="odttf"' in xml:
        return xml
    add = f'<Default ContentType="{ODTTF_CT}" Extension="odttf"/>'
    return xml.replace('</Types>', add + '</Types>', 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", dest="out", required=True)
    ap.add_argument("--fonts", default="fonts")
    ap.add_argument("--regular", default="ChakraPetch-Regular.ttf")
    ap.add_argument("--bold", default="ChakraPetch-Bold.ttf")
    ap.add_argument("--family", default="Chakra Petch")
    a = ap.parse_args()

    reg_path = os.path.join(a.fonts, a.regular)
    bold_path = os.path.join(a.fonts, a.bold)
    for p in (reg_path, bold_path):
        if not os.path.exists(p):
            sys.exit(f"missing font: {p}")

    reg_braced, reg_bare = new_guid()
    bold_braced, bold_bare = new_guid()
    reg_odttf = obfuscate(open(reg_path, "rb").read(), reg_bare)
    bold_odttf = obfuscate(open(bold_path, "rb").read(), bold_bare)

    reg_rid, bold_rid = "rIdFontReg", "rIdFontBold"

    zin = zipfile.ZipFile(a.inp, "r")
    names = zin.namelist()
    members = {n: zin.read(n) for n in names}
    zin.close()

    # required parts must exist (docx-js emits all of these)
    for req in ("word/fontTable.xml", "word/_rels/fontTable.xml.rels",
                "word/settings.xml", "[Content_Types].xml"):
        if req not in members:
            sys.exit(f"unexpected: {req} not in docx; build with build_docx.js first")

    ft = members["word/fontTable.xml"].decode("utf-8")
    members["word/fontTable.xml"] = patch_fonttable(
        ft, font_xml(a.family, reg_rid, reg_braced, bold_rid, bold_braced)
    ).encode("utf-8")

    rels = members["word/_rels/fontTable.xml.rels"].decode("utf-8")
    members["word/_rels/fontTable.xml.rels"] = patch_rels(
        rels, [(reg_rid, "fonts/font_regular.odttf"),
               (bold_rid, "fonts/font_bold.odttf")]
    ).encode("utf-8")

    members["word/settings.xml"] = patch_settings(
        members["word/settings.xml"].decode("utf-8")).encode("utf-8")
    members["[Content_Types].xml"] = patch_content_types(
        members["[Content_Types].xml"].decode("utf-8")).encode("utf-8")

    members["word/fonts/font_regular.odttf"] = reg_odttf
    members["word/fonts/font_bold.odttf"] = bold_odttf

    # write a fresh zip; keep original member order, then append new parts
    order = names + [n for n in members if n not in names]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n in order:
            z.writestr(n, members[n])
    with open(a.out, "wb") as f:
        f.write(buf.getvalue())

    print(f"embedded {a.family} (regular+bold) -> {a.out}")
    print(f"  regular key {reg_braced}")
    print(f"  bold    key {bold_braced}")


if __name__ == "__main__":
    main()
