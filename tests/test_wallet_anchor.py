"""The chain-address anchor: a wallet address grades the wallet, never
its holder; each namespace carries its own check; every EVM chain is one key space.

Frozen values only. The EVM vectors are the EIP-55 test vectors; the Solana, TRON and
Bitcoin values are synthetic keys encoded in the test or the fixture README, never an address
from any held source. The pair grades live in tests/fixtures/anchor_taxonomy/ (F14 to F18)
and run through test_anchor_taxonomy.py; this file pins the validators and the encodings.
"""
import hashlib

import pytest

from wt.graph import anchor_taxonomy as at
from wt.graph import near_miss as nm

EIP55_VALID = [
    "0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed",
    "0xfB6916095ca1df60bB79Ce92cE3Ea74c37c5d359",
    "0xdbF03B407c01E7cD3CBea99509d93f8DDDC8C6FB",
    "0xD1220A0cf47c7B9Be7A2E6BA89F429762e7b9aDb",
    "0x52908400098527886E0F7030069857D2E4169EE7",   # all caps is a valid checksum form
    "0x8617E340B3D01FA5F11F306F4090FD50E238070D",
]
SOL_SYNTHETIC = "4wBqpZM9xaSheZzJSMawUKKwhdpChKbZ5eu5ky4Vigw"     # base58(bytes 1..32)
TRON_SYNTHETIC = "T9yED5xMV5ARV98BexN97aLZ1UUq7eKSxm"             # 0x41 + bytes 0..19 + checksum
BTC_SYNTHETIC = "112D2adLM3UKy4Z4giRbReR6gjWuvHUqB"               # 0x00 + bytes 0..19 + checksum


def test_keccak256_matches_the_reference_vectors():
    assert at.keccak256(b"").hex() == (
        "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470")
    assert at.keccak256(b"abc").hex() == (
        "4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45")


@pytest.mark.parametrize("addr", EIP55_VALID)
def test_eip55_vectors_pass(addr):
    assert at.valid("wallet", "EVM", addr)


def test_a_mixed_case_evm_address_with_one_letter_flipped_fails():
    assert not at.valid("wallet", "EVM", "0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAeD")


def test_a_lower_case_evm_address_passes_without_a_checksum():
    assert at.valid("wallet", "EVM", "0x5aaeb6053f3e94c9b9a09f33669435e7ef1beaed")
    assert not at.valid("wallet", "EVM", "0x5aaeb6053f3e94c9b9a09f33669435e7ef1beae")   # 39 hex


def test_solana_tron_and_bitcoin_checks():
    assert at.valid("wallet", "SOL", SOL_SYNTHETIC)
    assert not at.valid("wallet", "SOL", SOL_SYNTHETIC[:-1])            # 31 bytes
    assert at.valid("wallet", "TRON", TRON_SYNTHETIC)
    assert not at.valid("wallet", "TRON", TRON_SYNTHETIC[:-1] + "n")   # checksum breaks
    assert at.valid("wallet", "BTC", BTC_SYNTHETIC)
    assert at.valid("wallet", "BTC", "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq")
    payload = bytes([0x41]) + bytes(range(20))
    check = hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4]
    assert at._b58_decode(TRON_SYNTHETIC) == payload + check


def test_every_evm_chain_key_is_one_namespace():
    for key in ("ETH", "ETHEREUM", "ARB", "ARBITRUM", "BASE", "BSC", "POLYGON", "OPTIMISM", "EVM"):
        assert at.SCHEMES[key] == "wallet" and at.WALLET_CHAINS[key] == "EVM"
    for key, ns in (("SOL", "SOL"), ("SOLANA", "SOL"), ("BTC", "BTC"), ("TRON", "TRON"), ("TRX", "TRON")):
        assert at.SCHEMES[key] == "wallet" and at.WALLET_CHAINS[key] == ns


def test_the_encodings_of_one_evm_address_are_one_key():
    keys = {
        at.id_key("Security", "external_ids", "ETH", EIP55_VALID[0]),
        at.id_key("Security", "external_ids", "ARBITRUM", EIP55_VALID[0].lower()),
        at.id_key("Security", "publicKey", "EVM", EIP55_VALID[0]),
        at.id_key("Security", "publicKey", "", EIP55_VALID[0].lower()),   # chain inferred
    }
    assert keys == {("wallet", "EVM", EIP55_VALID[0].lower())}


def test_a_bare_address_infers_its_namespace_from_its_shape():
    assert at._infer_chain(EIP55_VALID[1]) == "EVM"
    assert at._infer_chain(SOL_SYNTHETIC) == "SOL"
    assert at._infer_chain(TRON_SYNTHETIC) == "TRON"
    assert at._infer_chain("bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq") == "BTC"
    assert at._infer_chain("not an address") == ""
    assert at.id_key("Security", "publicKey", "", "not an address") is None


def test_the_wallet_anchor_grades_the_wallet_and_the_label_is_a_lead():
    wallet = at.anchor("Security", "wallet")
    assert wallet.agree == at.DECISIVE and wallet.disagree == at.DECISIVE
    assert wallet.schema == "CryptoWallet" and wallet.prop == "publicKey"
    assert "never its holder" in wallet.scope
    label = at.anchor("Security", "exchange_label")
    assert label.agree == at.LEAD and label.disagree == at.NOTHING
    assert at.can_link("Security", "wallet") and not at.can_link("Security", "exchange_label")


def test_near_miss_indexes_a_wallet_token_on_a_security_node():
    row = {"schema": "Security", "name": "Wallet W", "external_ids": "ETH:" + EIP55_VALID[0]}
    toks = nm._node_id_tokens(row, nm._family(row["schema"]))
    assert toks == {"WALLET:EVM:" + EIP55_VALID[0].lower()}
    assert "wallet" in nm.LINKABLE


def test_one_character_off_grades_distinct_when_both_values_are_valid():
    a = [at.Obs(prop="publicKey", value=EIP55_VALID[1].lower(), scheme="EVM")]
    b = [at.Obs(prop="publicKey", value=EIP55_VALID[1].lower()[:-1] + "0", scheme="EVM")]
    g = at.grade(a, b, "Security")
    assert (g.direction, g.strength) == (at.DISTINCT, at.DECISIVE)


def test_one_character_off_a_checksummed_value_is_an_ocr_variant_not_a_second_wallet():
    a = [at.Obs(prop="name", value="Funder F"), at.Obs(prop="publicKey", value=EIP55_VALID[1], scheme="EVM")]
    b = [at.Obs(prop="name", value="Funder F"),
         at.Obs(prop="publicKey", value=EIP55_VALID[1][:-1] + "0", scheme="EVM")]
    g = at.grade(a, b, "Security")
    assert g.flags == ("ocr_variant",)
    assert (g.direction, g.strength) == (at.SAME, at.LEAD)       # the names, nothing more
