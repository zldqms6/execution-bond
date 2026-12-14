# ExecutionBond

A Snapshot vote passes: "transfer 500,000 USDC from the treasury to X". Nothing moves. Snapshot is off-chain, so the transfer happens only when the people who hold the treasury's keys decide to sign, and token holders have no recourse if they sign late, sign less, or never sign. ExecutionBond lets those signers, or anyone who vouches for them, lock GEN behind the vote: if the transfer is not on chain by the deadline, the bond goes to a beneficiary.

Code settles everything that is a fact: the final Snapshot result, whether quorum was met, which transfers exist, their amounts and block times, whether the blocks are finalized. A model is asked one narrow question, once, when the bond is posted: if this choice wins, does the proposal *require* this transfer, or does it only allow it, make it depend on something else, or describe a balance that already exists? Settling never asks a model.

**Contract (Studionet):** [`0xd3B10010Dbc0fc460B11D3433F7D9EB6cC3cd488`](https://explorer-studio.genlayer.com/address/0xd3B10010Dbc0fc460B11D3433F7D9EB6cC3cd488) · source sha256 `262023d1d8f916b345392af58f6c40dbfa0eb7795a012a33a1ead956b8189c39`, checked against the deployed code with [glcheck](https://github.com/zldqms6/glcheck) (`deployments.json`, re-checked daily by `.github/workflows/glcheck.yml`).

## Why I built this

I trade Korean stocks and crypto. On the stock side, a resolution passed at a shareholders' meeting binds the board, and there are rules about when a dividend that was voted has to be paid. On the crypto side, most of the "governance" a token gives me is a Snapshot poll, and what happens after the poll closes is up to a multisig.

That is usually fine: most multisigs execute. But "usually" is all a token holder gets, and I wanted to see what it looks like when you try to make it checkable. Going through CoW DAO's recent proposals, three things stood out:

- **Some proposals are written like transaction lists.** CIP-78 (December 2025) says, word for word, *"Transfer 500,000 USDC on mainnet from `0xe78d…5b48` to `0x6BAD…23b3`"* and the same for 1.5M COW. Those transfers exist: both legs went out in one transaction on 30 December 2025, 11 days after the vote closed. A sentence like that is close to a contract already; what it lacks is a deadline and a consequence.
- **Many are not.** CIP-91 (November 2026) says the treasury "will transfer quarterly 2,612,500 USDC" to the foundation's wallet "on or around each quarter start". CIP-89 says a BAL return happens "under guidance of" the treasury manager and is "only fully enforceable in case the corresponding BIP is approved". An Arbitrum proposal lists what a wallet "currently holds" next to the address. All three contain an amount, a token and an address; only some of them are promises.
- **The facts are all public.** Snapshot's API serves the final scores. A Transfer log in an Ethereum receipt says who paid whom how much, and the block header says when.

So the split is: code for facts, a model for the one thing that is language ("is this sentence an obligation if this choice wins"), and that reading happens once, up front, where a refusal costs nothing.

## How it works

```
post(proposal_id, choice, token, payer, recipient, amount, deadline, beneficiary, quote)
                                                     payable: the GEN sent is the bond
  ├─ fetch the proposal from Snapshot's API
  ├─ code: basic or single-choice vote, default quorum, choice exists,
  │        vote end < deadline <= vote end + 400 days, proposal <= 40,000 characters
  ├─ code: the quote is in the proposal (whitespace, quotes, `code` and **bold** marks ignored)
  ├─ code: the recipient's address is written in the proposal
  ├─ RPC:  decimals() and symbol() of the token
  ├─ code: the quote names that symbol and states exactly that amount
  │        (500,000 / 2,612,500 / 240'000 / 1.5 M / 50k are all read)
  ├─ model: "if <choice> wins, does the proposal REQUIRE this transfer?"  yes / no + one quoted sentence
  │        the sentence must be in the proposal; no → the post is refused
  └─ stored: title, space, vote end, choice label, symbol, decimals,
             and whether the payer's address is written in the proposal

settle(id)                                           anyone, any time
  ├─ Snapshot: closed, scores final
  │     bonded choice did not win, or quorum missed      → void: bond back to the poster
  ├─ candidates: Routescan (token transfers from the payer) ∪ Safe Transaction Service
  │              (transfers from the Safe to the recipient), within a day of the window
  ├─ proof, per candidate, over Ethereum JSON-RPC:
  │     receipt status 1, block <= finalized, receipt and header agree on the block hash,
  │     block time in [vote end, deadline],
  │     a Transfer log of this token with topics (payer, recipient)
  ├─ proven value >= amount                              → kept: bond back to the poster
  ├─ finalized head is past the deadline                 → broken: bond to the beneficiary
  └─ otherwise refused ("not complete and the deadline has not passed"), try again later
```

`get_bond(id)` returns everything including the proven logs; `status(id)` returns the state for other contracts.

### Why validators can agree

| | decided by |
|---|---|
| the quote, amount, symbol and recipient are really in the proposal | code |
| the transfer is an obligation of the bonded choice, not a permission, condition or balance | model, each validator asking its own; only the yes/no is compared, and the leader's supporting sentence must be in the proposal |
| who won, quorum | code, from Snapshot's final scores |
| which transfers happened, how much, when | code, from receipts and headers read over RPC |
| kept / broken / void | code |

When settling, every validator runs the whole settlement itself and agrees only if its result is identical: outcome, winner, quorum, and the list of proven logs (transaction, log index, block, time, value). Indexers only nominate candidates. A leader cannot invent a transfer (the receipt is checked), cannot pass off a late one (the header time is checked), and cannot claim "broken" while a validator sees the transfer. A validator that cannot reach an indexer or the RPC votes no rather than taking the leader's word.

## Live run on Studionet

`node scripts/live_demo.mjs 0xd3B10010Dbc0fc460B11D3433F7D9EB6cC3cd488`, 14 December 2026, real Snapshot votes and real Ethereum transfers. **The bonds are made up**: nobody at CoW DAO posted them, and nothing here says CoW DAO did anything wrong. The 7-day row is a deadline I chose to show what a stricter promise would have meant for the same transfer. Every bond is 1 GEN; the beneficiary is a demo key.

| # | bond | call | result | decided by | votes |
|---|---|---|---|---|---|
| 0 | CIP-78, "For", 500,000 USDC from the Sprinter bond Safe, deadline vote end + 30 days | `post` | armed. Model: *"The proposal explicitly states that the bonding pool is dissolved and instructs the specific transfer of 500,000 USDC."* | code + model | 3 agree |
| 0 | | `settle` | **kept**: log 885 of `0x2b2730d4…accd2`, block 24,126,873, 30 Dec 2025 17:14 UTC, 500,000 USDC (both indexers answered). Bond back to the poster | code | 3 agree |
| 1 | the same transfer, deadline vote end + 7 days | `post` | armed | code + model | 3 agree |
| 1 | | `settle` | **broken**: nothing proven inside the window (the payout came on day 11). Bond to the beneficiary | code | 3 agree |
| 2 | CIP-78, 1.5 M COW to the second address, 30 days | `post` | armed (`1.5 M` read as 1,500,000 against `decimals() = 18`) | code + model | 3 agree |
| 2 | | `settle` | **kept**: log 884 of the same transaction, 1,500,000 COW | code | 3 agree |
| 3 | CIP-91, 2,612,500 USDC from the CoW DAO treasury to the foundation wallet, deadline 31 Jan 2027 | `post` | armed, `payer_in_text: false` (the proposal names the treasury in words). Model: *"The execution section instructs the treasury signers to transfer 2,612,500 USDC to the stated Foundation address each quarter…"* | code + model | 3 agree |
| 3 | | `settle` | refused: `[EXPECTED] the transfer is not complete and the deadline has not passed` (the last payment to that wallet was 3,150,000 USDC on 6 Oct 2026, before this vote) | code | 3 agree |
| – | CIP-78 with choice 2, "Against" | `post` | refused: `[EXPECTED] the proposal does not require this transfer if "Against" wins` | model | 3 agree |
| – | Arbitrum "Consolidate Idle USDC", *"The ARDC V2 currently holds [1,503,604.08 USDC]"* to the address linked there | `post` | refused: `[EXPECTED] the proposal does not require this transfer if "For" wins`. Quote, amount, symbol and address all passed the code checks | model | 3 agree |
| – | CIP-78 quote, amount 50,000 USDC | `post` | refused: `[EXPECTED] the quote does not state 50,000 USDC` | code | 3 agree |

Transactions: bond 0 `0xa5ffc145…` / `0x78b4bc4e…`; bond 1 `0x2a2c584a…` / `0x7fc96c6f…`; bond 2 `0x5a549fe5…` / `0xfc87d9fd…`; bond 3 `0xd8f4f0c6…` / `0xd7a91b7f…`; refused `0x33263239…`, `0xf10e1fc2…`, `0x67a767a3…`. All 11 went through on the first attempt; full hashes, votes and messages are in `demo_result.json`. Studionet rotates validators, so each row shows three that voted and two idle.

Rows 0 and 1 are the contract in two lines: one real transaction, one bond kept and one broken, decided by a block timestamp read over RPC. The model was asked six times (every `post` that got past the code checks) and never during `settle`.

## API

| method | who | notes |
|---|---|---|
| `post(proposal_id, choice, token, payer, recipient, amount, deadline, beneficiary, quote)` | anyone, payable | `choice` is 1-based as on Snapshot; `amount` in token base units; `deadline` unix time; the beneficiary can't be the poster |
| `settle(id)` | anyone | pays out in every final outcome; refused while nothing is decided yet |
| `get_bond(id)` | view | everything, including the settlement with every proven log |
| `status(id)` | view | `armed`, `kept`, `broken` or `void` |
| `bonds_for(proposal_id)` | view | bond ids on a proposal |
| `get_count()` | view | |

## Tests

```
py -3.12 -m venv .venv && .venv/Scripts/pip install -r requirements-test.txt
.venv/Scripts/python -X utf8 -m pytest -q tests
```

26 tests in gltest direct mode, no network. The Snapshot proposals, Routescan and Safe pages and JSON-RPC results are real answers saved on 14 December 2026 with `scripts/capture_fixture.py`. A few cases change one field of a real answer and say so in their docstring (a lost vote, a missed quorum, a failed receipt, a log paying someone else). They cover:

- posting: the CIP-78 USDC and COW legs, CIP-91 with a payer that is not written in the text; quotes that are not in the proposal, an amount the quote does not state, the wrong token, a recipient that is not in the text, deadlines outside the window, a choice that does not exist, an unknown proposal, a non-default quorum rule, bad arguments
- the model: refusing a transfer tied to "Against", refusing a balance written next to an address (every code check passes there), a supporting sentence that is not in the proposal, a validator whose model says no, a leader that misreports the token's decimals
- settling: kept with the real payout (log 885 for USDC, 884 for COW in the same transaction), broken with a 7-day deadline, broken one hour before the payout and kept at the payout's exact second, not settled while CIP-91's deadline is open, a transfer in an unfinalized block, one indexer missing the transfer, a failed receipt, a log to someone else, void on a lost vote and on a missed quorum, a vote that is not closed or not final, false leaders (a late transfer passed off as on time, a void claimed for a passed vote), a validator whose indexer fails

Three of the tests were checked against broken versions of the contract: without the block-time check, without the second indexer, and with a validator that accepts anything, the matching test fails.

## Limits

- **Ethereum mainnet ERC-20 only.** No native ETH (CIP-70's 50 ETH can't be bonded), no L2s, no tokens with unusual `symbol()` encodings.
- **Snapshot basic and single-choice votes with the default quorum.** Weighted, approval and ranked votes have no single winning choice here.
- **Only the payer the poster names counts.** The proposal often names a treasury in words ("the CoW DAO managed treasury"); then the payer address is the poster's reading, and `payer_in_text` records that. A transfer from a different wallet does not count.
- **"Broken" relies on indexers not missing a transfer.** Proof of a transfer is on chain, but proving that none happened would need a full log scan over the window, which public RPCs refuse (ranges over 100 to 10,000 blocks). Two independent indexers are asked and their candidates combined; if both missed a real transfer, the bond would be called broken wrongly. Each indexer page is retried; an indexer that keeps failing fails the settlement as `[TRANSIENT]`, never as broken.
- **Transfers before the vote closed do not count**, even if they match. Neither do transfers split across several payers.
- **The model reads intent, and can be wrong.** It is asked once, at posting, and a "no" only refuses the post. A wrong "yes" would arm a bond on a sentence that was not a promise; the poster chose that sentence and paid for the bond.
- **Anyone can post on anyone's vote.** The bond means something only if readers know who posted it.
- **Posting after the deadline is allowed**, so history can be replayed (the live run does this). It can only cost the poster.
- Public endpoints: Snapshot hub, Routescan, the Safe Transaction Service, and two public RPCs (MEV Blocker, dRPC). Blockscout was the first choice of indexer; its legacy API allowed 10 requests per 45 minutes and its v2 token-transfer filter answered 500 to about a third of requests in December 2026, so it is not used.
- Studionet only.

## Files

```
contracts/execution_bond.py     the contract
tests/test_execution_bond.py    26 direct-mode tests
tests/fixtures/chain.json       real Snapshot, Routescan, Safe and JSON-RPC answers
scripts/capture_fixture.py      re-captures the fixtures
scripts/deploy.mjs              deploy with a local key and a fee preset
scripts/live_demo.mjs           the live run above
demo_result.json                every transaction of that run
deployments.json                address and source, re-checked by .github/workflows/glcheck.yml
examples/glcheck.yml            the same check for your own repo
```
