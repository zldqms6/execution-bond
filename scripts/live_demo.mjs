// Live run on Studionet against real Snapshot votes and real Ethereum transfers.
//   node scripts/live_demo.mjs <contractAddress> [resume]
// The bonds are made up (nobody at CoW DAO posted them); the votes, quotes and transfers are real.
//   cip78-usdc-30d   CoW CIP-78 (passed 2025-12-19): 500,000 USDC from the Sprinter bond Safe,
//                    30-day deadline. The payout went out on 2025-12-30.
//   cip78-usdc-7d    the same transfer bonded with a 7-day deadline
//   cip78-cow-30d    the COW leg of the same proposal: 1.5M COW, 30 days
//   cip91-usdc       CoW CIP-91 (passed 2026-11-11): the quarterly 2,612,500 USDC to the CoW
//                    Foundation, deadline 2027-01-31. Settling now must be refused.
//   refused-*        posts that must not arm: the losing choice, a balance written in an
//                    Arbitrum proposal, the recipient's address given as the token, and an
//                    amount the quote does not state.
// Poster and beneficiary are demo keys. Results go to demo_result.json; "resume" continues.
import { createClient, createAccount, generatePrivateKey } from "genlayer-js";
import { studionet } from "genlayer-js/chains";
import fs from "node:fs";

const [address, mode] = process.argv.slice(2);
const GEN = 10n ** 18n;
const OUT = "demo_result.json";
const PAUSE = 20_000;
const DAY = 86400;

const P78 = "0x387376aeda54596c5baadf3b8403fcbb3827c0691366a6da8166140e496ccfcb";
const P91 = "0x0c082f3beadef6fe30f0571774f89652b8e5774e0f4496f455d9c30db763234d";
const PARB = "0x95a85f5d3d82215793ba9771ff06610d2ba9e2eaf58cdba904d7a9cb5b8bdc94";
const END78 = 1766128990, END91 = 1794402764, ENDARB = 1753981200;
const USDC = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48";
const COW = "0xDEf1CA1fb7FBcDC777520aa7f396b4E015F497aB";
const BOND_SAFE = "0xe78d5F3aba2B31C980bF5E35E05B3A55b8365b48";
const TREASURY = "0x616dE58c011F8736fa20c7Ae5352F7f6FB9F0669";
const SPRINTER_USDC = "0x6BAD23112a9495babea74544400662d4EfBe23b3";
const SPRINTER_COW = "0x39D787fdf7384597C7208644dBb6FDa1CcA4eBdf";
const FOUNDATION = "0x04deD6C97b5109f8371FabcC9D4E84f927FdA84f";
const ARDC = "0x22a017676274d67dec950391569b3a13d5199a4a";

const Q78_USDC = "Transfer 500,000 USDC on mainnet from `0xe78d5F3aba2B31C980bF5E35E05B3A55b8365b48` to `0x6BAD23112a9495babea74544400662d4EfBe23b3`.";
const Q78_COW = "Transfer 1.5 M COW on mainnet from `0xe78d5F3aba2B31C980bF5E35E05B3A55b8365b48` to `0x39D787fdf7384597C7208644dBb6FDa1CcA4eBdf`";
const Q91 = "The CoW DAO managed treasury will transfer **quarterly 2,612,500 USDC** to the designated CoW Foundation wallet **eth:0x04deD6C97b5109f8371FabcC9D4E84f927FdA84f**";
const QARB = "The ARDC V2 currently holds [1,503,604.08 USDC]";

function key(name) {
  const env = fs.existsSync(".env") ? fs.readFileSync(".env", "utf8") : "";
  const m = env.match(new RegExp(`^${name}=(0x[0-9a-f]+)`, "m"));
  if (m) return m[1];
  const pk = generatePrivateKey();
  fs.appendFileSync(".env", `${name}=${pk}\n`);
  return pk;
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const now = () => Math.floor(Date.now() / 1000);

// Studionet sometimes answers with an HTML error page instead of JSON.
async function retry(label, fn, tries = 6) {
  for (let i = 1; ; i++) {
    try {
      return await fn();
    } catch (e) {
      if (i >= tries) throw e;
      console.log(`  ${label} failed (${(e.shortMessage ?? e.message).slice(0, 120)}), retry ${i}`);
      await sleep(15_000 * i);
    }
  }
}
async function fund(addr) {
  await retry("fund", async () => {
    const res = await fetch(studionet.rpcUrls.default.http[0], {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "sim_fundAccount", params: [addr, Number(100n * GEN)] }),
    });
    const body = JSON.parse(await res.text());
    if (body.error) throw new Error(JSON.stringify(body.error));
  });
}

const poster = createAccount(key("DEMO_POSTER_PK"));
const settler = createAccount(key("DEMO_SETTLER_PK"));
const beneficiary = createAccount(key("DEMO_BENEFICIARY_PK"));
const gl = createClient({ chain: studionet });

const plain = (v) => JSON.parse(JSON.stringify(v, (_, x) => (typeof x === "bigint" ? x.toString() : x instanceof Map ? Object.fromEntries(x) : x)));
const read = (functionName, args) =>
  retry(`read ${functionName}`, async () =>
    plain(await gl.readContract({ address, functionName, args, transactionHashVariant: "latest-nonfinal" })));

// A write can come back ACCEPTED while the leader errored (validators agreed on the error),
// so keep the leader's execution result and the votes, not just the status. Rate limits and
// transient errors are retried; every attempt is kept in the result file.
async function write(account, functionName, args, value = 0n) {
  const attempts = [];
  for (let attempt = 1; attempt <= 5; attempt++) {
    await sleep(PAUSE);
    const est = await retry("estimate fees", () => gl.estimateTransactionFees());
    const fees = { distribution: est.distribution, feeValue: est.feeValue };
    const hash = await retry(`send ${functionName}`, () => gl.writeContract({ account, address, functionName, args, value, fees }));
    const r = await retry(`receipt ${hash}`, () =>
      gl.waitForTransactionReceipt({ hash, waitUntil: "decided", retries: 150, interval: 8000 }));
    const leader = r?.consensus_data?.leader_receipt?.[0];
    const exec = leader?.execution_result;
    const err = leader?.genvm_result?.error_code;
    const votes = r?.last_round?.validator_votes_name ?? null;
    const payload = leader?.result?.payload;
    const msg = typeof payload === "string" ? payload : JSON.stringify(plain(payload ?? ""));
    console.log(`${functionName}(${args.map(String).map((a) => a.slice(0, 18)).join(", ")}) -> ${hash} ${r?.status_name ?? ""} ${exec ?? ""} ${err ?? ""} ${votes ? votes.join(",") : ""} ${String(msg).slice(0, 220)}`);
    const one = { hash, status: r?.status_name, exec, error: err ?? null, votes, message: String(msg).slice(0, 800) };
    attempts.push(one);
    const again = r?.status_name === "UNDETERMINED" || (exec === "ERROR" && (err === "LLM_RATE_LIMITED" || /TRANSIENT|LLM_ERROR/.test(msg)));
    if (!again) return { ...one, attempts };
    await sleep(60_000 * attempt);
  }
  return { ...attempts.at(-1), attempts, gave_up: true };
}

// proposal, choice, token, payer, recipient, amount (base units), deadline, quote; settle afterwards?
const PLAN = [
  { label: "cip78-usdc-30d", args: [P78, 1, USDC, BOND_SAFE, SPRINTER_USDC, 500_000n * 10n ** 6n, END78 + 30 * DAY, Q78_USDC], settle: true },
  { label: "cip78-usdc-7d", args: [P78, 1, USDC, BOND_SAFE, SPRINTER_USDC, 500_000n * 10n ** 6n, END78 + 7 * DAY, Q78_USDC], settle: true },
  { label: "cip78-cow-30d", args: [P78, 1, COW, BOND_SAFE, SPRINTER_COW, 1_500_000n * 10n ** 18n, END78 + 30 * DAY, Q78_COW], settle: true },
  { label: "cip91-usdc", args: [P91, 1, USDC, TREASURY, FOUNDATION, 2_612_500n * 10n ** 6n, END91 + 81 * DAY, Q91], settle: true },
  { label: "refused-against", args: [P78, 2, USDC, BOND_SAFE, SPRINTER_USDC, 500_000n * 10n ** 6n, END78 + 30 * DAY, Q78_USDC] },
  { label: "refused-arb-balance", args: [PARB, 1, USDC, BOND_SAFE, ARDC, 1_503_604_080_000n, ENDARB + 30 * DAY, QARB] },
  { label: "refused-recipient-as-token", args: [P91, 1, FOUNDATION, TREASURY, FOUNDATION, 2_612_500n * 10n ** 6n, END91 + 81 * DAY, Q91] },
  { label: "refused-amount", args: [P78, 1, USDC, BOND_SAFE, SPRINTER_USDC, 50_000n * 10n ** 6n, END78 + 30 * DAY, Q78_USDC] },
];

const out = mode === "resume" ? JSON.parse(fs.readFileSync(OUT, "utf8"))
  : { contract: address, network: "studionet", created: now(), beneficiary: beneficiary.address, bonds: [] };
const save = () => fs.writeFileSync(OUT, JSON.stringify(out, null, 2));
if (mode !== "resume") for (const a of [poster, settler]) await fund(a.address);

for (const p of PLAN) {
  let b = out.bonds.find((x) => x.label === p.label);
  if (!b) {
    const [pid, choice, token, payer, recipient, amount, deadline, quote] = p.args;
    const before = Number(await read("get_count", []));
    const post = await write(poster, "post", [pid, choice, token, payer, recipient, amount, deadline, beneficiary.address, quote], GEN);
    const after = Number(await read("get_count", []));
    b = { label: p.label, args: plain(p.args), id: after > before ? after - 1 : -1, post };
    out.bonds.push(b);
    save();
  }
  if (b.id < 0 || !p.settle || b.settle) continue;
  b.settle = await write(settler, "settle", [b.id]);
  b.final = await read("get_bond", [b.id]);
  console.log(`   ${p.label}: ${b.final.state} ${JSON.stringify(b.final.result ?? {}).slice(0, 200)}`);
  save();
}
out.finished = now();
save();
