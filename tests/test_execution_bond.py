import copy
import json
import re
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

CONTRACT = "contracts/execution_bond.py"
GEN = 10**18

# Real answers saved on 2026-12-14 with scripts/capture_fixture.py: three Snapshot proposals,
# Routescan and Safe Transaction Service pages, and the JSON-RPC results (token metadata,
# the receipt of the CIP-78 payout, its block header, a finalized header).
FX = json.loads((Path(__file__).parent / "fixtures" / "chain.json").read_text(encoding="utf-8"))
RPCS = ("https://rpc.mevblocker.io", "https://eth.drpc.org")
SNAPSHOT = "https://hub.snapshot.org/graphql"

P78 = "0x387376aeda54596c5baadf3b8403fcbb3827c0691366a6da8166140e496ccfcb"   # CoW CIP-78, passed, end 2025-12-19
P91 = "0x0c082f3beadef6fe30f0571774f89652b8e5774e0f4496f455d9c30db763234d"   # CoW CIP-91, passed, end 2026-11-11
PARB = "0x95a85f5d3d82215793ba9771ff06610d2ba9e2eaf58cdba904d7a9cb5b8bdc94"  # Arbitrum idle USDC, passed
END78, END91 = 1766128990, 1794402764
DAY = 86400

USDC = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
COW = "0xDEf1CA1fb7FBcDC777520aa7f396b4E015F497aB"
BOND_SAFE = "0xe78d5F3aba2B31C980bF5E35E05B3A55b8365b48"
TREASURY = "0x616dE58c011F8736fa20c7Ae5352F7f6FB9F0669"
SPRINTER_USDC = "0x6BAD23112a9495babea74544400662d4EfBe23b3"
SPRINTER_COW = "0x39D787fdf7384597C7208644dBb6FDa1CcA4eBdf"
FOUNDATION = "0x04deD6C97b5109f8371FabcC9D4E84f927FdA84f"
ARDC = "0x22a017676274d67dec950391569b3a13d5199a4a"
BENEFICIARY = "0x000000000000000000000000000000000000bEEF"
PAYOUT_TX = "0x2b2730d42b7a05069676f7b3a9c2ffe15a3912cbe25f290aec36e5a7566accd2"

Q78_USDC = ("Transfer 500,000 USDC on mainnet from `0xe78d5F3aba2B31C980bF5E35E05B3A55b8365b48` "
            "to `0x6BAD23112a9495babea74544400662d4EfBe23b3`.")
Q78_COW = ("Transfer 1.5 M COW on mainnet from `0xe78d5F3aba2B31C980bF5E35E05B3A55b8365b48` "
           "to `0x39D787fdf7384597C7208644dBb6FDa1CcA4eBdf`")
Q91 = ("The CoW DAO managed treasury will transfer **quarterly 2,612,500 USDC** to the designated "
       "CoW Foundation wallet **eth:0x04deD6C97b5109f8371FabcC9D4E84f927FdA84f**")
QARB = "The ARDC V2 currently holds [1,503,604.08 USDC]"

NOW = datetime(2026, 12, 14, 2, 0, tzinfo=timezone.utc)
MANDATE = "Someone wants to post a bond promising"


def snapshot_url(pid):
    q = ("{proposal(id:\"%s\"){id space{id} title body choices type state scores_state "
         "start end quorum quorumType scores scores_total}}" % pid)
    return SNAPSHOT + "?query=" + urllib.parse.quote(q, safe="")


def proposal_json(pid):
    return json.loads(FX["web"][snapshot_url(pid)]["body"])


def with_proposal(pid, **changes):
    """A Snapshot answer for pid with some fields changed (used only for the synthetic cases)."""
    j = copy.deepcopy(proposal_json(pid))
    j["data"]["proposal"].update(changes)
    return {snapshot_url(pid): (200, json.dumps(j).encode())}


def serve(vm, *llm, web=None, rpc=None, at=NOW):
    """Every saved page at its exact URL; every JSON-RPC POST answers with all saved results
    (the contract picks the ids it asked for). web/rpc override single entries."""
    vm.clear_mocks()
    vm.warp(at.isoformat())
    pages = {u: (a["status"], a["body"].encode("utf-8")) for u, a in FX["web"].items()}
    pages.update(web or {})
    for url, (status, body) in pages.items():
        vm.mock_web("^" + re.escape(url) + "$",
                    {"method": "GET", "response": {"status": status, "headers": {}, "body": body}})
    results = dict(FX["rpc"])
    results.update(rpc or {})
    batch = json.dumps([{"jsonrpc": "2.0", "id": k, "result": v} for k, v in results.items()]).encode()
    for url in RPCS:
        vm.mock_web("^" + re.escape(url) + "$",
                    {"method": "POST", "response": {"status": 200, "headers": {}, "body": batch}})
    for pattern, reply in llm:
        vm.mock_llm(pattern, reply)


def says(required, why="", quote=""):
    return (MANDATE, json.dumps({"required": required, "why": why, "quote": quote}))


YES78 = says(True, "The proposal lists this transfer as an action to execute.", Q78_USDC)
YES78_COW = says(True, "The proposal lists this transfer as an action to execute.", Q78_COW)
YES91 = says(True, "The proposal states the treasury will transfer this every quarter.", Q91)


def post(vm, c, who, pid, choice, token, payer, recipient, amount, deadline, quote, *llm,
         web=None, rpc=None, stake=GEN):
    serve(vm, *llm, web=web, rpc=rpc)
    vm.sender, vm.value = who, stake
    r = c.post(pid, choice, token, payer, recipient, amount, deadline, BENEFICIARY, quote)
    vm.value = 0
    return r


def post78(vm, c, who, deadline=END78 + 30 * DAY):
    return post(vm, c, who, P78, 1, USDC, BOND_SAFE, SPRINTER_USDC, 500_000 * 10**6, deadline, Q78_USDC, YES78)["id"]


def settle(vm, c, who, bid, web=None, rpc=None, at=NOW):
    serve(vm, web=web, rpc=rpc, at=at)
    vm.sender, vm.value = who, 0
    return c.settle(bid)


# ---------- posting ----------

def test_post_arms_a_bond_on_a_required_transfer(direct_vm, direct_deploy, direct_alice):
    c = direct_deploy(CONTRACT)
    r = post(direct_vm, c, direct_alice, P78, 1, USDC, BOND_SAFE, SPRINTER_USDC, 500_000 * 10**6,
             END78 + 30 * DAY, Q78_USDC, YES78)
    assert direct_vm.run_validator() is True
    assert (r["id"], r["choice"], r["transfer"], r["payer_in_text"]) == (0, "For", "500,000 USDC", True)
    b = c.get_bond(0)
    assert (b["space"], b["title"], b["choice_label"], b["vote_end"]) == (
        "cow.eth", "CIP-78: Dissolve Sprinter Bonding Pool", "For", END78)
    assert (b["symbol"], b["decimals"], b["payer"], b["recipient"]) == (
        "USDC", 6, BOND_SAFE.lower(), SPRINTER_USDC.lower())
    assert (b["state"], b["stake"], b["result"]) == ("armed", GEN, None)
    assert c.bonds_for(P78) == [0] and c.bonds_for(P91) == []


def test_post_reads_one_and_a_half_million_cow(direct_vm, direct_deploy, direct_alice):
    c = direct_deploy(CONTRACT)
    r = post(direct_vm, c, direct_alice, P78, 1, COW, BOND_SAFE, SPRINTER_COW, 1_500_000 * 10**18,
             END78 + 30 * DAY, Q78_COW, YES78_COW)
    assert r["transfer"] == "1,500,000 COW"
    assert c.get_bond(0)["decimals"] == 18


def test_payer_does_not_have_to_be_written_in_the_proposal(direct_vm, direct_deploy, direct_alice):
    """CIP-91 says "the CoW DAO managed treasury" without its address: the bond records that
    the payer is the poster's reading, not the proposal's."""
    c = direct_deploy(CONTRACT)
    r = post(direct_vm, c, direct_alice, P91, 1, USDC, TREASURY, FOUNDATION, 2_612_500 * 10**6,
             END91 + 81 * DAY, Q91, YES91)
    assert r["payer_in_text"] is False and r["transfer"] == "2,612,500 USDC"


def test_code_refuses_quotes_that_do_not_hold(direct_vm, direct_deploy, direct_alice):
    c = direct_deploy(CONTRACT)
    args = (P78, 1, USDC, BOND_SAFE, SPRINTER_USDC)
    with direct_vm.expect_revert("the quote is not in the proposal"):
        post(direct_vm, c, direct_alice, *args, 500_000 * 10**6, END78 + 30 * DAY,
             "Transfer 500,000 USDC on mainnet to the Sprinter team right away.", YES78)
    with direct_vm.expect_revert("the quote does not state 50,000 USDC"):
        post(direct_vm, c, direct_alice, *args, 50_000 * 10**6, END78 + 30 * DAY, Q78_USDC, YES78)
    with direct_vm.expect_revert("the quote does not name COW"):
        post(direct_vm, c, direct_alice, P78, 1, COW, BOND_SAFE, SPRINTER_USDC, 500_000 * 10**18,
             END78 + 30 * DAY, Q78_USDC, YES78)
    with direct_vm.expect_revert("the recipient's address is not written in the proposal"):
        post(direct_vm, c, direct_alice, P78, 1, USDC, BOND_SAFE, FOUNDATION, 500_000 * 10**6,
             END78 + 30 * DAY, Q78_USDC, YES78)


def test_code_refuses_bad_terms_before_the_model_is_asked(direct_vm, direct_deploy, direct_alice):
    c = direct_deploy(CONTRACT)
    args = (P78, 1, USDC, BOND_SAFE, SPRINTER_USDC, 500_000 * 10**6)
    with direct_vm.expect_revert("the deadline must be after the vote ends"):
        post(direct_vm, c, direct_alice, *args, END78 - 1, Q78_USDC, YES78)
    with direct_vm.expect_revert("the deadline must be after the vote ends"):
        post(direct_vm, c, direct_alice, *args, END78 + 401 * DAY, Q78_USDC, YES78)
    with direct_vm.expect_revert("the proposal has 3 choices"):
        post(direct_vm, c, direct_alice, P78, 4, USDC, BOND_SAFE, SPRINTER_USDC, 500_000 * 10**6,
             END78 + DAY, Q78_USDC, YES78)
    with direct_vm.expect_revert("Snapshot has no proposal"):
        gone = {snapshot_url("0x" + "ab" * 32): (200, b'{"data":{"proposal":null}}')}
        post(direct_vm, c, direct_alice, "0x" + "ab" * 32, 1, USDC, BOND_SAFE, SPRINTER_USDC,
             500_000 * 10**6, END78 + DAY, Q78_USDC, YES78, web=gone)
    with direct_vm.expect_revert("only the default quorum rule"):
        post(direct_vm, c, direct_alice, *args, END78 + DAY, Q78_USDC, YES78,
             web=with_proposal(P78, quorumType="rejection"))


def test_post_checks_its_arguments(direct_vm, direct_deploy, direct_alice):
    c = direct_deploy(CONTRACT)
    serve(direct_vm)
    direct_vm.sender, direct_vm.value = direct_alice, GEN
    with direct_vm.expect_revert("0x and 64 hex digits"):
        c.post("CIP-78", 1, USDC, BOND_SAFE, SPRINTER_USDC, 1, END78 + DAY, BENEFICIARY, Q78_USDC)
    with direct_vm.expect_revert("token must be a 0x address"):
        c.post(P78, 1, "USDC", BOND_SAFE, SPRINTER_USDC, 1, END78 + DAY, BENEFICIARY, Q78_USDC)
    with direct_vm.expect_revert("payer and recipient are the same address"):
        c.post(P78, 1, USDC, BOND_SAFE, BOND_SAFE, 1, END78 + DAY, BENEFICIARY, Q78_USDC)
    with direct_vm.expect_revert("must be positive"):
        c.post(P78, 1, USDC, BOND_SAFE, SPRINTER_USDC, 0, END78 + DAY, BENEFICIARY, Q78_USDC)
    with direct_vm.expect_revert("the quote must be"):
        c.post(P78, 1, USDC, BOND_SAFE, SPRINTER_USDC, 1, END78 + DAY, BENEFICIARY, "Transfer")
    direct_vm.value = 0
    with direct_vm.expect_revert("send the bond with the call"):
        c.post(P78, 1, USDC, BOND_SAFE, SPRINTER_USDC, 1, END78 + DAY, BENEFICIARY, Q78_USDC)


def test_model_refuses_a_transfer_tied_to_the_losing_choice(direct_vm, direct_deploy, direct_alice):
    """Code can't tell what "Against" means for a transfer; the model reads that it means no transfer."""
    c = direct_deploy(CONTRACT)
    no = says(False, "The transfer is what the For choice executes; Against does not require it.")
    with direct_vm.expect_revert('the proposal does not require this transfer if "Against" wins'):
        post(direct_vm, c, direct_alice, P78, 2, USDC, BOND_SAFE, SPRINTER_USDC, 500_000 * 10**6,
             END78 + 30 * DAY, Q78_USDC, no)
    assert c.get_count() == 0


def test_balance_on_another_chain_is_refused_before_the_model(direct_vm, direct_deploy, direct_alice):
    """The Arbitrum proposal states what a wallet holds. It writes several contract addresses
    and none of them is Ethereum USDC, so code refuses the token before the model is asked."""
    c = direct_deploy(CONTRACT)
    no = says(False, "The sentence describes an existing balance, not a transfer to that address.")
    with direct_vm.expect_revert("the proposal writes contract addresses"):
        post(direct_vm, c, direct_alice, PARB, 1, USDC, BOND_SAFE, ARDC, 1_503_604_080_000,
             1753981200 + 30 * DAY, QARB, no)
    assert c.get_count() == 0


# ---------- which token the proposal means (fix after review, 2026-12-17) ----------

FAKE_USDC = "0x1111111111111111111111111111111111111111"
OTHER_TOKEN = "0x2222222222222222222222222222222222222222"


def erc20(addr, symbol, decimals):
    """eth_call answers for decimals() and symbol() of a look-alike token."""
    sym = symbol.encode()
    word = lambda n: n.to_bytes(32, "big").hex()
    abi = "0x" + word(32) + word(len(sym)) + sym.hex().ljust(64, "0")
    return {"dec:" + addr.lower(): "0x" + word(decimals), "sym:" + addr.lower(): abi}


def test_look_alike_token_with_same_symbol_and_amount_is_refused(direct_vm, direct_deploy, direct_alice):
    """The review's case: CIP-78 writes the USDC contract (0xa0b8...). A bond on another ERC-20
    that also calls itself USDC, same 6 decimals, same quote and amount, must never arm, so no
    transfer of it can ever mark a bond kept."""
    c = direct_deploy(CONTRACT)
    with direct_vm.expect_revert(f"the proposal writes contract addresses"):
        post(direct_vm, c, direct_alice, P78, 1, FAKE_USDC, BOND_SAFE, SPRINTER_USDC, 500_000 * 10**6,
             END78 + 30 * DAY, Q78_USDC, YES78, rpc=erc20(FAKE_USDC, "USDC", 6))
    assert c.get_count() == 0 and c.bonds_for(P78) == []
    with direct_vm.expect_revert("unknown bond"):
        settle(direct_vm, c, direct_alice, 0)


def test_look_alike_is_refused_when_the_proposal_names_only_the_symbol(direct_vm, direct_deploy, direct_alice):
    """CIP-91 says "2,612,500 USDC" and writes no token address: only canonical USDC can be bonded."""
    c = direct_deploy(CONTRACT)
    with direct_vm.expect_revert("is not the canonical Ethereum USDC contract"):
        post(direct_vm, c, direct_alice, P91, 1, FAKE_USDC, TREASURY, FOUNDATION, 2_612_500 * 10**6,
             END91 + 81 * DAY, Q91, YES91, rpc=erc20(FAKE_USDC, "USDC", 6))
    assert c.get_count() == 0


def test_canonical_token_is_refused_when_the_proposal_names_a_different_contract(
        direct_vm, direct_deploy, direct_alice):
    """The reverse case: the proposal pins its token to a contract address, so even canonical
    USDC can't stand in for it."""
    c = direct_deploy(CONTRACT)
    body = proposal_json(P91)["data"]["proposal"]["body"] + f"\n\nToken: USDC at {OTHER_TOKEN}."
    with direct_vm.expect_revert("but not 0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"):
        post(direct_vm, c, direct_alice, P91, 1, USDC, TREASURY, FOUNDATION, 2_612_500 * 10**6,
             END91 + 81 * DAY, Q91, YES91, web=with_proposal(P91, body=body))
    assert c.get_count() == 0


def test_recipient_that_is_a_same_symbol_erc20_is_never_the_token(direct_vm, direct_deploy, direct_alice):
    """The second review's case: CIP-91 names USDC only by symbol and writes the recipient's
    address. If the recipient is itself an ERC-20 calling itself USDC with 6 decimals, bonding
    it as the token must not arm: its own Transfer logs could otherwise return the bond with no
    canonical USDC paid. The same holds for the payer, and on CIP-78, which writes the token."""
    c = direct_deploy(CONTRACT)
    with direct_vm.expect_revert("the token can't be the payer's or the recipient's address"):
        post(direct_vm, c, direct_alice, P91, 1, FOUNDATION, TREASURY, FOUNDATION, 2_612_500 * 10**6,
             END91 + 81 * DAY, Q91, YES91, rpc=erc20(FOUNDATION, "USDC", 6))
    with direct_vm.expect_revert("the token can't be the payer's or the recipient's address"):
        post(direct_vm, c, direct_alice, P91, 1, TREASURY, TREASURY, FOUNDATION, 2_612_500 * 10**6,
             END91 + 81 * DAY, Q91, YES91, rpc=erc20(TREASURY, "USDC", 6))
    with direct_vm.expect_revert("the token can't be the payer's or the recipient's address"):
        post(direct_vm, c, direct_alice, P78, 1, SPRINTER_USDC, BOND_SAFE, SPRINTER_USDC, 500_000 * 10**6,
             END78 + 30 * DAY, Q78_USDC, YES78, rpc=erc20(SPRINTER_USDC, "USDC", 6))
    assert c.get_count() == 0


def test_payer_and_recipient_do_not_count_as_written_token_addresses(direct_vm, direct_deploy, direct_alice):
    """CIP-91 writes only payer-side and recipient addresses, so no token address is written and
    canonical USDC is the only token. Excluding those two addresses must not turn the canonical
    fallback off."""
    c = direct_deploy(CONTRACT)
    r = post(direct_vm, c, direct_alice, P91, 1, USDC, TREASURY, FOUNDATION, 2_612_500 * 10**6,
             END91 + 81 * DAY, Q91, YES91)
    assert r["token_basis"] == "canonical" and direct_vm.run_validator() is True


def test_a_token_address_written_in_the_proposal_can_be_bonded(direct_vm, direct_deploy, direct_alice):
    """When the proposal writes the token's contract address itself, that address is the token,
    even if it is not the canonical one for its symbol."""
    c = direct_deploy(CONTRACT)
    body = proposal_json(P91)["data"]["proposal"]["body"] + f"\n\nToken: USDC at {OTHER_TOKEN}."
    r = post(direct_vm, c, direct_alice, P91, 1, OTHER_TOKEN, TREASURY, FOUNDATION, 2_612_500 * 10**6,
             END91 + 81 * DAY, Q91, YES91, web=with_proposal(P91, body=body), rpc=erc20(OTHER_TOKEN, "USDC", 6))
    assert r["token_basis"] == "written" and c.get_count() == 1


def test_token_basis_is_recorded_and_checked_by_validators(direct_vm, direct_deploy, direct_alice):
    c = direct_deploy(CONTRACT)
    r = post(direct_vm, c, direct_alice, P78, 1, USDC, BOND_SAFE, SPRINTER_USDC, 500_000 * 10**6,
             END78 + 30 * DAY, Q78_USDC, YES78)
    assert r["token_basis"] == "written" and direct_vm.run_validator() is True
    r = post(direct_vm, c, direct_alice, P91, 1, USDC, TREASURY, FOUNDATION, 2_612_500 * 10**6,
             END91 + 81 * DAY, Q91, YES91)
    assert r["token_basis"] == "canonical" and direct_vm.run_validator() is True


def test_validator_refuses_a_leader_that_armed_a_look_alike(direct_vm, direct_deploy, direct_alice):
    """A validator does not take the leader's word on the token: it reruns the check, and on
    CIP-78 with a look-alike token its own run refuses, so it votes no."""
    c = direct_deploy(CONTRACT)
    post(direct_vm, c, direct_alice, P78, 1, USDC, BOND_SAFE, SPRINTER_USDC, 500_000 * 10**6,
         END78 + 30 * DAY, Q78_USDC, YES78)
    serve(direct_vm, YES78, web=with_proposal(
        P78, body=proposal_json(P78)["data"]["proposal"]["body"].replace(
            "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48", FAKE_USDC)))
    assert direct_vm.run_validator() is False


def test_model_quote_must_be_in_the_proposal(direct_vm, direct_deploy, direct_alice):
    c = direct_deploy(CONTRACT)
    made_up = says(True, "It is required.", "The treasury shall pay 500,000 USDC within one week.")
    with direct_vm.expect_revert("the model's quote is not in the proposal"):
        post(direct_vm, c, direct_alice, P78, 1, USDC, BOND_SAFE, SPRINTER_USDC, 500_000 * 10**6,
             END78 + 30 * DAY, Q78_USDC, made_up)


def test_validator_whose_model_disagrees_votes_no(direct_vm, direct_deploy, direct_alice):
    c = direct_deploy(CONTRACT)
    post(direct_vm, c, direct_alice, P78, 1, USDC, BOND_SAFE, SPRINTER_USDC, 500_000 * 10**6,
         END78 + 30 * DAY, Q78_USDC, YES78)
    serve(direct_vm, says(False, "Not required."))
    assert direct_vm.run_validator() is False


def test_validator_rejects_a_leader_that_misreports_the_token(direct_vm, direct_deploy, direct_alice):
    c = direct_deploy(CONTRACT)
    post(direct_vm, c, direct_alice, P78, 1, USDC, BOND_SAFE, SPRINTER_USDC, 500_000 * 10**6,
         END78 + 30 * DAY, Q78_USDC, YES78)
    serve(direct_vm, YES78)
    fake = {"proposal": P78, "space": "cow.eth", "title": "CIP-78: Dissolve Sprinter Bonding Pool",
            "end": END78, "choice_label": "For", "symbol": "USDC", "decimals": 18, "payer_in_text": True,
            "why": "", "support": Q78_USDC}
    assert direct_vm.run_validator(leader_result=fake) is False


# ---------- settling ----------

def test_kept_when_the_transfer_is_proven_on_chain(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    bid = post78(direct_vm, c, direct_alice)
    r = settle(direct_vm, c, direct_bob, bid)
    assert direct_vm.run_validator() is True
    assert (r["outcome"], r["winner"], r["quorum_met"]) == ("kept", 1, True)
    assert (r["proven"], r["owed"], r["transfers"]) == ("500,000", "500,000", [PAYOUT_TX])
    assert r["paid_to"].lower() == ("0x" + direct_alice.hex()).lower() and r["paid"] == GEN
    res = c.get_bond(bid)["result"]
    assert res["indexers"] == ["routescan", "safe"]
    assert res["logs"] == [{"tx": PAYOUT_TX, "log": 885, "block": 24126873, "ts": 1767114887, "value": 500_000 * 10**6}]
    assert c.status(bid) == "kept"
    with direct_vm.expect_revert("bond is kept"):
        settle(direct_vm, c, direct_bob, bid)


def test_the_cow_leg_of_the_same_transaction_is_proven_separately(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    post(direct_vm, c, direct_alice, P78, 1, COW, BOND_SAFE, SPRINTER_COW, 1_500_000 * 10**18,
         END78 + 30 * DAY, Q78_COW, YES78_COW)
    r = settle(direct_vm, c, direct_bob, 0)
    assert (r["outcome"], r["proven"]) == ("kept", "1,500,000")
    assert c.get_bond(0)["result"]["logs"][0]["log"] == 884


def test_broken_when_the_same_transfer_lands_after_a_seven_day_deadline(direct_vm, direct_deploy, direct_alice, direct_bob):
    """The real payout came 11 days after the vote. A bond that promised 7 days is broken."""
    c = direct_deploy(CONTRACT)
    bid = post78(direct_vm, c, direct_alice, deadline=END78 + 7 * DAY)
    r = settle(direct_vm, c, direct_bob, bid)
    assert direct_vm.run_validator() is True
    assert (r["outcome"], r["proven"], r["transfers"]) == ("broken", "0", [])
    assert r["paid_to"].lower() == BENEFICIARY.lower()


def test_not_settled_while_the_deadline_is_open(direct_vm, direct_deploy, direct_alice, direct_bob):
    """CIP-91: passed on 2026-11-11, the first 2,612,500 USDC quarterly payment has not been sent."""
    c = direct_deploy(CONTRACT)
    post(direct_vm, c, direct_alice, P91, 1, USDC, TREASURY, FOUNDATION, 2_612_500 * 10**6,
         END91 + 81 * DAY, Q91, YES91)
    with direct_vm.expect_revert("the transfer is not complete and the deadline has not passed"):
        settle(direct_vm, c, direct_bob, 0)
    assert c.status(0) == "armed"


def test_a_transfer_in_an_unfinalized_block_does_not_count(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    bid = post78(direct_vm, c, direct_alice)
    early = {"fin": {"number": hex(24126800), "hash": "0x" + "11" * 32, "timestamp": hex(1767114000)}}
    with direct_vm.expect_revert("the transfer is not complete and the deadline has not passed"):
        settle(direct_vm, c, direct_bob, bid, rpc=early)


def test_one_indexer_missing_the_transfer_is_covered_by_the_other(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    bid = post78(direct_vm, c, direct_alice)
    page = next(u for u in FX["web"] if "tokentx" in u and "0xe78d" in u and "0xa0b8" in u)
    empty = {page: (200, json.dumps({"status": "0", "message": "No transactions found", "result": []}).encode())}
    r = settle(direct_vm, c, direct_bob, bid, web=empty)
    assert (r["outcome"], r["transfers"]) == ("kept", [PAYOUT_TX])


def test_receipts_decide_not_indexers(direct_vm, direct_deploy, direct_alice, direct_bob):
    """Synthetic: the indexer's transaction failed on chain (status 0). Nothing is proven."""
    c = direct_deploy(CONTRACT)
    bid = post78(direct_vm, c, direct_alice)
    failed = copy.deepcopy(FX["rpc"]["r:" + PAYOUT_TX])
    failed["status"] = "0x0"
    r = settle(direct_vm, c, direct_bob, bid, rpc={"r:" + PAYOUT_TX: failed})
    assert (r["outcome"], r["proven"]) == ("broken", "0")


def test_a_log_to_someone_else_does_not_count(direct_vm, direct_deploy, direct_alice, direct_bob):
    """Synthetic: same receipt, but the USDC log pays a different address."""
    c = direct_deploy(CONTRACT)
    bid = post78(direct_vm, c, direct_alice)
    other = copy.deepcopy(FX["rpc"]["r:" + PAYOUT_TX])
    for lg in other["logs"]:
        if lg["address"].lower() == USDC.lower():
            lg["topics"][2] = "0x" + "00" * 12 + "beef" * 10
    r = settle(direct_vm, c, direct_bob, bid, rpc={"r:" + PAYOUT_TX: other})
    assert r["outcome"] == "broken"


def test_void_when_the_bonded_choice_lost(direct_vm, direct_deploy, direct_alice, direct_bob):
    """Synthetic scores: Against wins. Nothing was owed, the poster gets the bond back."""
    c = direct_deploy(CONTRACT)
    bid = post78(direct_vm, c, direct_alice)
    lost = with_proposal(P78, scores=[1_000_000.0, 39_000_000.0, 0.0], scores_total=40_000_000.0)
    r = settle(direct_vm, c, direct_bob, bid, web=lost)
    assert direct_vm.run_validator() is True
    assert (r["outcome"], r["winner"], r["quorum_met"]) == ("void", 2, True)
    assert r["paid_to"].lower() == ("0x" + direct_alice.hex()).lower()


def test_void_when_quorum_was_missed(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    bid = post78(direct_vm, c, direct_alice)
    thin = with_proposal(P78, scores=[30_000_000.0, 0.0, 0.0], scores_total=30_000_000.0)
    r = settle(direct_vm, c, direct_bob, bid, web=thin)
    assert (r["outcome"], r["winner"], r["quorum_met"]) == ("void", 1, False)


def test_not_settled_before_the_vote_is_final(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    bid = post78(direct_vm, c, direct_alice)
    with direct_vm.expect_revert("the vote has not closed"):
        settle(direct_vm, c, direct_bob, bid, web=with_proposal(P78, state="active"))
    with direct_vm.expect_revert("has not finalized the scores"):
        settle(direct_vm, c, direct_bob, bid, web=with_proposal(P78, scores_state="pending"))


def test_validators_reject_false_leaders(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    bid = post78(direct_vm, c, direct_alice, deadline=END78 + 7 * DAY)
    settle(direct_vm, c, direct_bob, bid)
    honest = {"winner": 1, "quorum_met": True, "outcome": "broken", "logs": [], "total": 0,
              "indexers": ["routescan", "safe"]}
    assert direct_vm.run_validator(leader_result=honest) is True
    kept = dict(honest, outcome="kept", total=500_000 * 10**6,
                logs=[{"tx": PAYOUT_TX, "log": 885, "block": 24126873, "ts": 1767114887, "value": 500_000 * 10**6}])
    assert direct_vm.run_validator(leader_result=kept) is False          # a late transfer passed off as on time
    assert direct_vm.run_validator(leader_result=dict(honest, outcome="void", winner=2)) is False


def test_validator_with_a_failing_indexer_does_not_vouch(direct_vm, direct_deploy, direct_alice, direct_bob):
    c = direct_deploy(CONTRACT)
    bid = post78(direct_vm, c, direct_alice)
    settle(direct_vm, c, direct_bob, bid)
    safe = next(u for u in FX["web"] if "/transfers/" in u and "0x6BAD" in u)
    serve(direct_vm, web={safe: (502, b"bad gateway")})
    assert direct_vm.run_validator() is False


def test_a_rate_limited_safe_service_is_transient_never_broken(direct_vm, direct_deploy, direct_alice, direct_bob):
    """The Safe service answering 429 on every retry must refuse the settle as [TRANSIENT], not call
    the 7-day bond broken or kept without it."""
    c = direct_deploy(CONTRACT)
    bid = post(direct_vm, c, direct_alice, P78, 1, USDC, BOND_SAFE, SPRINTER_USDC, 500_000 * 10**6,
               END78 + 7 * DAY, Q78_USDC, YES78)["id"]
    safe = next(u for u in FX["web"] if "/transfers/" in u and "0x6BAD" in u)
    with direct_vm.expect_revert("Safe Transaction Service failed 6 times (HTTP 429)"):
        settle(direct_vm, c, direct_bob, bid, web={safe: (429, b"rate limited")})
    assert c.status(bid) == "armed"


def test_unknown_bond(direct_vm, direct_deploy, direct_bob):
    c = direct_deploy(CONTRACT)
    with direct_vm.expect_revert("unknown bond"):
        settle(direct_vm, c, direct_bob, 0)


def test_one_hour_late_is_late(direct_vm, direct_deploy, direct_alice, direct_bob):
    """The indexers still list the payout as a candidate (it is within a day of the deadline);
    the block timestamp read over RPC is what puts it an hour late."""
    c = direct_deploy(CONTRACT)
    bid = post78(direct_vm, c, direct_alice, deadline=1767114887 - 3600)
    r = settle(direct_vm, c, direct_bob, bid)
    assert direct_vm.run_validator() is True
    assert (r["outcome"], r["proven"]) == ("broken", "0")
    bid = post78(direct_vm, c, direct_alice, deadline=1767114887)
    assert settle(direct_vm, c, direct_bob, bid)["outcome"] == "kept"      # the deadline second itself counts
