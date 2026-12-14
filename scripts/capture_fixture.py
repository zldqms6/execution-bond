"""Save the real answers the tests replay: Snapshot proposals, Routescan and Safe
Transaction Service pages, and the JSON-RPC results the contract asks for.

    python scripts/capture_fixture.py

URLs are built exactly the way the contract builds them (same query encoding, same
checksummed Safe addresses), so the tests can serve each saved body at its exact URL.
"""
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "contracts" / "execution_bond.py").read_text(encoding="utf-8")
ns = {}
exec(SRC[SRC.index("_RC = ["): SRC.index("# ---------- web ----------")], ns)
checksum = ns["checksum"]

SNAPSHOT = "https://hub.snapshot.org/graphql"
ROUTESCAN = "https://api.routescan.io/v2/network/mainnet/evm/1/etherscan/api"
SAFE = "https://api.safe.global/tx-service/eth/api/v1"
RPC = "https://rpc.mevblocker.io"
UA = "ExecutionBond-fixtures/1.0 (+https://github.com/zldqms6/execution-bond)"
SLACK = 86400

P78 = "0x387376aeda54596c5baadf3b8403fcbb3827c0691366a6da8166140e496ccfcb"   # CoW CIP-78
P91 = "0x0c082f3beadef6fe30f0571774f89652b8e5774e0f4496f455d9c30db763234d"   # CoW CIP-91
PARB = "0x95a85f5d3d82215793ba9771ff06610d2ba9e2eaf58cdba904d7a9cb5b8bdc94"  # Arbitrum idle USDC
USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
COW = "0xdef1ca1fb7fbcdc777520aa7f396b4e015f497ab"
BOND_SAFE = "0xe78d5f3aba2b31c980bf5e35e05b3a55b8365b48"     # Sprinter bonding pool Safe
TREASURY = "0x616de58c011f8736fa20c7ae5352f7f6fb9f0669"      # CoW DAO treasury Safe
SPRINTER_USDC = "0x6bad23112a9495babea74544400662d4efbe23b3"
SPRINTER_COW = "0x39d787fdf7384597c7208644dbb6fda1cca4ebdf"
FOUNDATION = "0x04ded6c97b5109f8371fabcc9d4e84f927fda84f"

out = {"web": {}, "rpc": {}}


def get(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            body = r.read().decode("utf-8")
            status = r.status
    except urllib.error.HTTPError as e:
        body, status = e.read().decode("utf-8", "replace"), e.code
    out["web"][url] = {"status": status, "body": body}
    time.sleep(1.0)
    return status, body


def rpc(calls: list):
    req = urllib.request.Request(RPC, data=json.dumps(calls).encode(), method="POST",
                                 headers={"content-type": "application/json", "user-agent": UA})
    with urllib.request.urlopen(req, timeout=40) as r:
        items = json.loads(r.read())
    for it in items:
        out["rpc"][it["id"]] = it["result"]
    time.sleep(1.0)
    return {it["id"]: it["result"] for it in items}


def snapshot_url(pid: str) -> str:
    q = ("{proposal(id:\"%s\"){id space{id} title body choices type state scores_state "
         "start end quorum quorumType scores scores_total}}" % pid)
    return SNAPSHOT + "?query=" + urllib.parse.quote(q, safe="")


def routescan_url(payer, token, page):
    return (f"{ROUTESCAN}?module=account&action=tokentx&address={payer}&contractaddress={token}"
            f"&sort=desc&page={page}&offset=100")


def safe_url(payer, token, recipient, offset):
    return (f"{SAFE}/safes/{checksum(payer)}/transfers/?limit=100&offset={offset}"
            f"&erc20=true&to={checksum(recipient)}&token_address={checksum(token)}")


def ts(s):
    return int(time.mktime(time.strptime(s[:19], "%Y-%m-%dT%H:%M:%S"))) - time.timezone


def scan(payer, token, lo):
    """Routescan pages until the oldest transfer is older than lo - SLACK (as the contract)."""
    for page in range(1, 11):
        for _ in range(6):
            status, body = get(routescan_url(payer, token, page))
            if status == 200:
                break
            time.sleep(12)
        rows = json.loads(body).get("result") or []
        if len(rows) < 100 or min(int(r["timeStamp"]) for r in rows) < lo - SLACK:
            return


props = {}
for pid in (P78, P91, PARB):
    status, body = get(snapshot_url(pid))
    props[pid] = json.loads(body)["data"]["proposal"]

for token in (USDC, COW):
    rpc([{"jsonrpc": "2.0", "id": "dec", "method": "eth_call", "params": [{"to": token, "data": "0x313ce567"}, "finalized"]},
         {"jsonrpc": "2.0", "id": "sym", "method": "eth_call", "params": [{"to": token, "data": "0x95d89b41"}, "finalized"]}])
    out["rpc"]["dec:" + token] = out["rpc"].pop("dec")
    out["rpc"]["sym:" + token] = out["rpc"].pop("sym")

end78, end91 = props[P78]["end"], props[P91]["end"]
scan(BOND_SAFE, USDC, end78)
scan(BOND_SAFE, COW, end78)
get(safe_url(BOND_SAFE, USDC, SPRINTER_USDC, 0))
get(safe_url(BOND_SAFE, COW, SPRINTER_COW, 0))
scan(TREASURY, USDC, end91)
get(safe_url(TREASURY, USDC, FOUNDATION, 0))

txs = sorted({h for u, a in out["web"].items() if "/transfers/" in u or "token-transfers" in u
              for h in re.findall(r'"(?:hash|transactionHash)":\s*"(0x[0-9a-fA-F]{64})"', a["body"])})
want = ["0x2b2730d42b7a05069676f7b3a9c2ffe15a3912cbe25f290aec36e5a7566accd2"]
r = rpc([{"jsonrpc": "2.0", "id": "r:" + h, "method": "eth_getTransactionReceipt", "params": [h]} for h in want])
blocks = sorted({int(x["blockNumber"], 16) for x in r.values()})
rpc([{"jsonrpc": "2.0", "id": "fin", "method": "eth_getBlockByNumber", "params": ["finalized", False]}] +
    [{"jsonrpc": "2.0", "id": f"b:{n}", "method": "eth_getBlockByNumber", "params": [hex(n), False]} for n in blocks])

# the contract reads only these three fields of a header
for k in list(out["rpc"]):
    if k == "fin" or k.startswith("b:"):
        out["rpc"][k] = {x: out["rpc"][k][x] for x in ("number", "hash", "timestamp")}
out["saved_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
(ROOT / "tests" / "fixtures" / "chain.json").write_text(json.dumps(out, indent=1), encoding="utf-8", newline="\n")
print(len(out["web"]), "pages,", len(out["rpc"]), "rpc results, candidate txs seen:", len(txs))
