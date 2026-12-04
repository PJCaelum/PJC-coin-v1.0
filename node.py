#!/usr/bin/env python3
"""PJC 节点服务 v2.2 — Flask + 限流 + 内置区块浏览器"""
import os, time, threading
from collections import defaultdict, deque
from flask import Flask, request, jsonify, Response
from pjc import PJCLedger, MiningProof, PJCTransaction, PJCAccount

DATA_DIR = os.environ.get("PJC_DATA", "./data")
LEDGER_FILE = os.path.join(DATA_DIR, "ledger.json")
OPERATOR_FILE = os.path.join(DATA_DIR, "operator.key")
RATE_LIMIT_PER_MIN = int(os.environ.get("PJC_RATE_LIMIT", "120"))

os.makedirs(DATA_DIR, exist_ok=True)
ledger = PJCLedger.load(LEDGER_FILE)
print(f"[节点] 高度={ledger.height} 已发行={ledger.total_issued():.4f}")

# 运营者账户
if os.path.exists(OPERATOR_FILE):
    with open(OPERATOR_FILE) as f:
        operator = PJCAccount.from_private_key(f.read().strip())
else:
    operator = PJCAccount.create()
    with open(OPERATOR_FILE, "w") as f:
        f.write(operator.export_private_key())
    os.chmod(OPERATOR_FILE, 0o600)
    print(f"[节点] 生成运营者 {operator.address}")
    print(f"[节点] 私钥已保存 {OPERATOR_FILE}，立即备份！")
ledger.register_account(operator)
ledger.save(LEDGER_FILE)

# 简单内存限流（按 IP，每分钟请求数）
_rate_buckets: dict = defaultdict(deque)
_rate_lock = threading.Lock()


def check_rate(ip: str) -> bool:
    now = time.time()
    with _rate_lock:
        q = _rate_buckets[ip]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= RATE_LIMIT_PER_MIN:
            return False
        q.append(now)
        return True


app = Flask(__name__)


@app.before_request
def limit():
    if not check_rate(request.remote_addr or "unknown"):
        return jsonify({"error": "rate limit exceeded"}), 429


@app.after_request
def cors(resp):
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Methods"] = "GET,POST,OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return resp


# ---------- 基础接口 ----------
@app.route("/health")
def health():
    return jsonify({"ok": True, "height": ledger.height, "ts": time.time()})


@app.route("/stats")
def stats():
    return jsonify(ledger.stats())


@app.route("/last_block")
def last_block():
    return jsonify({"last_block_hash": ledger.last_block_hash, "height": ledger.height})


@app.route("/difficulty/<channel>")
def difficulty(channel):
    return jsonify({"channel": channel, "difficulty": ledger.difficulties.get(channel, 0)})


@app.route("/balance/<addr>")
def balance(addr):
    return jsonify({"address": addr, "balance": ledger.balance_of(addr)})


@app.route("/pov/<addr>")
def pov(addr):
    return jsonify({"address": addr, "score": ledger.pov.score(addr, time.time())})


@app.route("/chain")
def chain():
    limit = int(request.args.get("limit", 50))
    return jsonify(ledger.chain[-limit:])


@app.route("/distribution_log")
def distribution_log():
    return jsonify(ledger.distribution_log[-50:])


@app.route("/small_tx")
def small_tx():
    return jsonify(ledger.small_tx_log[-100:])


@app.route("/large_tx")
def large_tx():
    return jsonify(ledger.large_tx_log[-100:])


# ---------- 写接口 ----------
@app.route("/register", methods=["POST"])
def register():
    try:
        pb = bytes.fromhex(request.json["pubkey_hex"])
        addr = ledger.register_pubkey(pb)
        ledger.save(LEDGER_FILE)
        return jsonify({"ok": True, "address": addr})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400


@app.route("/submit_proof", methods=["POST"])
def submit_proof():
    try:
        d = request.json
        p = MiningProof(d["channel"], d["miner"], d["prev_hash"],
                        d["timestamp"], d["nonce"], d["difficulty"])
        rec = ledger.submit_proof(p)
        ledger.save(LEDGER_FILE)
        return jsonify({"ok": True, "record": rec})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400


@app.route("/submit_tx", methods=["POST"])
def submit_tx():
    try:
        d = request.json
        tx = PJCTransaction(d["sender"], d["recipient"], d["amount"],
                            d["nonce"], d["timestamp"])
        tx.signature = bytes.fromhex(d["signature"])
        rec = ledger.transfer(tx)
        ledger.save(LEDGER_FILE)
        return jsonify({"ok": True, "record": rec})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400


# ---------- 内置区块浏览器 ----------
@app.route("/")
def browser():
    html = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>PJC Explorer</title>
<style>
body{font-family:system-ui;background:#0b0b16;color:#e5e7eb;padding:20px;max-width:1100px;margin:auto}
h1{color:#7dd3fc}h2{color:#a78bfa;border-bottom:1px solid #333;padding-bottom:5px}
.card{background:#1e1e2e;padding:15px;border-radius:8px;margin:10px 0}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
.k{color:#94a3b8;font-size:13px}.v{font-size:20px;color:#fff;font-weight:bold}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{padding:6px;text-align:left;border-bottom:1px solid #333}
th{color:#7dd3fc}td{color:#cbd5e1}
</style></head><body>
<h1>🪙 PJC Explorer</h1>
<div class="card"><div class="grid" id="stats"></div></div>
<h2>⚙️ 挖矿通道</h2><div class="card"><div class="grid" id="channels"></div></div>
<h2>📜 最近区块</h2><div class="card"><table id="chain"></table></div>
<h2>💸 小额转账</h2><div class="card"><table id="small"></table></div>
<h2>💰 大额转账</h2><div class="card"><table id="large"></table></div>
<script>
async function j(u){return (await fetch(u)).json()}
async function refresh(){
  const s=await j('/stats');
  document.getElementById('stats').innerHTML=`
    <div><div class="k">总发行</div><div class="v">${s.total_issued.toFixed(2)}</div></div>
    <div><div class="k">流通</div><div class="v">${s.circulating.toFixed(2)}</div></div>
    <div><div class="k">销毁</div><div class="v">${s.burned.toFixed(2)}</div></div>
    <div><div class="k">区块高度</div><div class="v">${s.height}</div></div>
    <div><div class="k">挖矿衰减</div><div class="v">${(s.mining_decay*100).toFixed(1)}%</div></div>
    <div><div class="k">流通池释放</div><div class="v">${(s.flow_decay*100).toFixed(1)}%</div></div>`;
  document.getElementById('channels').innerHTML=Object.entries(s.current_reward).map(([k,v])=>
    `<div><div class="k">${k.toUpperCase()} 每块奖励</div><div class="v">${v.toFixed(4)}</div></div>`).join('');
  const c=await j('/chain?limit=10');
  document.getElementById('chain').innerHTML='<tr><th>高度</th><th>通道</th><th>矿工</th><th>奖励</th></tr>'+
    c.slice().reverse().map(b=>`<tr><td>${b.height}</td><td>${b.channel}</td><td>${b.miner.slice(0,16)}...</td><td>${b.reward.toFixed(4)}</td></tr>`).join('');
  const sm=await j('/small_tx');const lg=await j('/large_tx');
  const row=r=>`<tr><td>${r.amount.toFixed(2)}</td><td>${r.sender.slice(0,14)}...</td><td>${r.recipient.slice(0,14)}...</td><td>${r.fee.toFixed(4)}</td></tr>`;
  const head='<tr><th>金额</th><th>发送</th><th>接收</th><th>手续费</th></tr>';
  document.getElementById('small').innerHTML=head+sm.slice(-10).reverse().map(row).join('');
  document.getElementById('large').innerHTML=head+lg.slice(-10).reverse().map(row).join('');
}
refresh();setInterval(refresh,5000);
</script></body></html>"""
    return Response(html, mimetype="text/html")


if __name__ == "__main__":
    print("PJC 节点: http://0.0.0.0:8545  (区块浏览器: /)")
    app.run(host="0.0.0.0", port=8545, threaded=True)