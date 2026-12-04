#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PJC v2.2 — Pure Jurisdiction Coin
双轨发行：挖矿(6个月衰减) + PoV流通证明(3年释放) | 100万硬顶
"""
import hashlib, time, json, base64, os, threading
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple, Set
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives import serialization

# ==================== 参数 ====================
VERSION           = "2.2.0"
TOTAL_SUPPLY      = 1_000_000.0
MINING_POOL       =   500_000.0
FLOW_POOL         =   450_000.0
STABLE_FUND       =    50_000.0

BASE_REWARD       = 0.5
DECAY_MINING_DAYS = 180
DECAY_FLOW_DAYS   = 365 * 3
CHANNEL_WEIGHTS   = {"cpu": 1.0, "gpu": 0.8, "asic": 0.5}
CHANNEL_QUOTA     = {"cpu": 0.40, "gpu": 0.35, "asic": 0.25}
CHANNEL_NAMES     = {"cpu": "CPU", "gpu": "GPU", "asic": "ASIC"}
INIT_DIFFICULTY   = {"cpu": 14, "gpu": 14, "asic": 14}
TARGET_BLOCK_TIME = 120.0
DIFFICULTY_WINDOW = 10
MIN_DIFFICULTY    = 8
TS_TOLERANCE      = 300

FEE_RATE          = 0.10
FEE_TO_FLOW       = 0.75
FEE_TO_BURN       = 0.25
SMALL_THRESH      = 100.0
COOLDOWN_SEC      = 60

POV_EVENT_TTL     = 30 * 86400
SETTLE_INTERVAL   = 3600
SETTLE_BLOCK_GAP  = 100
MIN_DISTRIBUTION  = 0.0001


# ==================== PJC-Hash v1 ====================
def pjc_hash(data: bytes) -> bytes:
    h1 = hashlib.sha3_512(data).digest()
    h2 = hashlib.blake2b(data, digest_size=64).digest()
    h3 = hashlib.sha256(data).digest()
    out = bytearray(64)
    for i in range(64):
        out[i] = h1[i] ^ h2[(i + 17) % 64] ^ h3[i % 32] ^ ((i * 31 + 7) & 0xFF)
    return bytes(out)


def pjc_hex(data: bytes) -> str:
    return pjc_hash(data).hex()


def derive_pjc_address(pub_bytes: bytes) -> str:
    h = pjc_hash(pub_bytes)
    b32 = base64.b32encode(h[:10]).decode().rstrip("=")
    s = b32[:15]
    return f"PJC-{s[0:5]}-{s[5:10]}-{s[10:15]}"


def leading_zero_bits(b: bytes) -> int:
    n = 0
    for byte in b:
        if byte == 0:
            n += 8
        else:
            n += 8 - byte.bit_length()
            break
    return n


# ==================== 账户 ====================
@dataclass
class PJCAccount:
    private_key: ed25519.Ed25519PrivateKey
    public_key: ed25519.Ed25519PublicKey
    address: str
    _pub_bytes: bytes = b""

    @classmethod
    def create(cls):
        priv = ed25519.Ed25519PrivateKey.generate()
        pub = priv.public_key()
        pb = pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        a = cls(priv, pub, derive_pjc_address(pb))
        a._pub_bytes = pb
        return a

    @classmethod
    def from_private_key(cls, b64: str):
        raw = base64.b64decode(b64)
        priv = ed25519.Ed25519PrivateKey.from_private_bytes(raw)
        pub = priv.public_key()
        pb = pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        a = cls(priv, pub, derive_pjc_address(pb))
        a._pub_bytes = pb
        return a

    def sign(self, d: bytes) -> bytes:
        return self.private_key.sign(d)

    def export_private_key(self) -> str:
        return base64.b64encode(self.private_key.private_bytes(
            serialization.Encoding.Raw,
            serialization.PrivateFormat.Raw,
            serialization.NoEncryption())).decode()


# ==================== 交易 ====================
@dataclass
class PJCTransaction:
    sender: str
    recipient: str
    amount: float
    nonce: int
    timestamp: float
    signature: Optional[bytes] = None
    tx_hash: Optional[str] = None
    tx_type: str = "regular"

    def __post_init__(self):
        self.tx_type = "small" if self.amount <= SMALL_THRESH else "large"
        if self.tx_hash is None:
            self.tx_hash = pjc_hex(
                f"{self.sender}|{self.recipient}|{self.amount}|{self.nonce}|{self.timestamp}|{self.tx_type}".encode())

    def _payload(self) -> bytes:
        return f"{self.sender}|{self.recipient}|{self.amount}|{self.nonce}|{self.timestamp}|{self.tx_type}".encode()

    def sign_tx(self, acc):
        self.signature = acc.sign(self._payload())

    def verify(self, pub) -> bool:
        if self.signature is None:
            return False
        try:
            pub.verify(self.signature, self._payload())
            return True
        except Exception:
            return False
# ==================== 挖矿证明 ====================
@dataclass
class MiningProof:
    channel: str
    miner: str
    prev_hash: str
    timestamp: float
    nonce: int
    difficulty: int

    def compute_hash(self) -> bytes:
        return pjc_hash(
            f"{self.prev_hash}|{self.channel}|{self.miner}|{self.timestamp}|{self.nonce}|{self.difficulty}".encode())


# ==================== PoV 流通证明 ====================
@dataclass
class FlowEvent:
    timestamp: float
    amount: float
    counterparty: str
    is_new: bool


class FlowScoreTracker:
    def __init__(self):
        self.events: Dict[str, List[FlowEvent]] = {}
        self.pairs: Set[Tuple[str, str]] = set()

    def record(self, a: str, b: str, amount: float, ts: float):
        pair = tuple(sorted([a, b]))
        is_new = pair not in self.pairs
        self.pairs.add(pair)
        for addr, other in [(a, b), (b, a)]:
            self.events.setdefault(addr, []).append(FlowEvent(ts, amount, other, is_new))

    def _wt(self, age: float) -> float:
        if age <= 86400: return 1.0
        if age <= 7 * 86400: return 0.6
        if age <= POV_EVENT_TTL: return 0.3
        return 0.0

    def _wa(self, amt: float) -> float:
        if amt < SMALL_THRESH: return 1.0
        if amt < 1000: return 0.8
        if amt < 10000: return 0.5
        return 0.2

    def score(self, addr: str, now: float) -> float:
        s = 0.0
        kept = []
        for ev in self.events.get(addr, []):
            wt = self._wt(now - ev.timestamp)
            if wt <= 0:
                continue
            kept.append(ev)
            s += wt * self._wa(ev.amount) * (1.5 if ev.is_new else 1.0)
        self.events[addr] = kept
        return s

    def all(self, now: float) -> Dict[str, float]:
        r = {}
        for a in list(self.events):
            s = self.score(a, now)
            if s > 0:
                r[a] = s
        return r


# ==================== 硬件钱包协议 ====================
class HardwareWalletProtocol:
    """
    PJC 硬件钱包串口协议
    帧: | CMD(1B) | LEN(2B) | PAYLOAD | CRC16(2B) |
    命令: 0x01 PING | 0x02 GET_PUBKEY | 0x03 SIGN | 0x04 GET_ADDRESS
    """
    CMD_PING = 0x01
    CMD_GET_PUBKEY = 0x02
    CMD_SIGN = 0x03
    CMD_GET_ADDRESS = 0x04

    def __init__(self, device: str = "/dev/pjc_hw"):
        self.device = device
        self.connected = False

    @staticmethod
    def crc16(data: bytes) -> int:
        crc = 0xFFFF
        for b in data:
            crc ^= b << 8
            for _ in range(8):
                crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
                crc &= 0xFFFF
        return crc

    def build_frame(self, cmd: int, payload: bytes = b"") -> bytes:
        body = bytes([cmd]) + len(payload).to_bytes(2, "big") + payload
        return body + self.crc16(body).to_bytes(2, "big")

    def parse_frame(self, frame: bytes) -> Tuple[int, bytes]:
        if len(frame) < 5:
            raise ValueError("帧太短")
        body, crc = frame[:-2], int.from_bytes(frame[-2:], "big")
        if self.crc16(body) != crc:
            raise ValueError("CRC 校验失败")
        cmd = body[0]
        length = int.from_bytes(body[1:3], "big")
        return cmd, body[3:3 + length]


# ==================== 核心账本 ====================
class PJCLedger:
    def __init__(self):
        self.balances: Dict[str, float] = {}
        self.public_keys: Dict[str, bytes] = {}
        self.nonces: Dict[str, int] = {}
        self.last_small: Dict[str, float] = {}
        self.burned = 0.0
        self.height = 0
        self.issued_mining = 0.0
        self.issued_flow = 0.0
        self.small_tx_log: List[dict] = []
        self.large_tx_log: List[dict] = []
        self.channel_issued = {c: 0.0 for c in CHANNEL_WEIGHTS}
        self.last_block_hash = "0" * 64
        self.chain: List[dict] = []
        self.difficulties = dict(INIT_DIFFICULTY)
        self.block_times = {c: [] for c in CHANNEL_WEIGHTS}
        self.genesis_time: Optional[float] = None
        self.pov = FlowScoreTracker()
        self.pending_fee = 0.0
        self.flow_distributed = 0.0
        self.last_settle_time = 0.0
        self.last_settle_height = 0
        self.distribution_log: List[dict] = []
        self._lock = threading.RLock()

    # ---- 注册 ----
    def register_account(self, acc: PJCAccount):
        self.register_pubkey(acc._pub_bytes)

    def register_pubkey(self, pb: bytes) -> str:
        addr = derive_pjc_address(pb)
        with self._lock:
            if addr not in self.public_keys:
                self.public_keys[addr] = pb
                self.nonces[addr] = 0
                self.balances[addr] = 0.0
        return addr

    # ---- 挖矿发行 ----
    def submit_proof(self, proof: MiningProof, now: Optional[float] = None) -> dict:
        now = now or time.time()
        with self._lock:
            ch = proof.channel
            if ch not in CHANNEL_WEIGHTS:
                raise ValueError("非法通道")
            if proof.miner not in self.public_keys:
                raise ValueError("矿工未注册")
            if leading_zero_bits(proof.compute_hash()) < proof.difficulty:
                raise ValueError("工作量证明无效")
            if proof.prev_hash != self.last_block_hash:
                raise ValueError("链头已变更")
            if proof.difficulty != self.difficulties[ch]:
                raise ValueError(f"难度不符，当前 {self.difficulties[ch]}")
            if abs(now - proof.timestamp) > TS_TOLERANCE:
                raise ValueError("时间戳超出容差")

            if self.genesis_time is None:
                self.genesis_time = proof.timestamp

            elapsed = max(0.0, now - self.genesis_time)
            decay_m = max(0.0, 1.0 - elapsed / (DECAY_MINING_DAYS * 86400))
            if decay_m <= 0:
                raise ValueError("挖矿衰减期已结束（6 个月已满）")

            quota = MINING_POOL * CHANNEL_QUOTA[ch]
            left_ch = quota - self.channel_issued[ch]
            if left_ch <= 0:
                raise ValueError(f"{CHANNEL_NAMES[ch]} 配额已满")
            left_mining = MINING_POOL - self.issued_mining
            if left_mining <= 0:
                raise ValueError("挖矿池已满")

            reward = round(max(0.0, min(
                BASE_REWARD * CHANNEL_WEIGHTS[ch] * decay_m, left_ch, left_mining)), 8)
            if reward <= 0:
                raise ValueError("奖励为 0")

            self.balances[proof.miner] += reward
            self.issued_mining += reward
            self.channel_issued[ch] += reward
            self.height += 1
            self.last_block_hash = proof.compute_hash().hex()

            rec = {"kind": "mining", "height": self.height, "channel": ch,
                   "miner": proof.miner, "reward": reward,
                   "decay_m": round(decay_m, 6), "timestamp": proof.timestamp}
            self.chain.append(rec)
            self.block_times[ch].append(proof.timestamp)
            self._adjust_diff(ch)
            self._maybe_settle(now)
            return rec

    def _adjust_diff(self, ch):
        t = self.block_times[ch]
        if len(t) < DIFFICULTY_WINDOW:
            return
        avg = (t[-1] - t[0]) / (len(t) - 1) if t[-1] > t[0] else 0
        if avg <= 0:
            return
        if avg < TARGET_BLOCK_TIME / 2:
            self.difficulties[ch] += 1
        elif avg > TARGET_BLOCK_TIME * 2:
            self.difficulties[ch] = max(MIN_DIFFICULTY, self.difficulties[ch] - 1)
        self.block_times[ch] = t[-(DIFFICULTY_WINDOW - 1):]
# ---- 转账 ----
    def transfer(self, tx: PJCTransaction, now: Optional[float] = None) -> dict:
        now = now or time.time()
        with self._lock:
            if tx.sender not in self.public_keys:
                raise ValueError("发送方未注册")
            pub = ed25519.Ed25519PublicKey.from_public_bytes(self.public_keys[tx.sender])
            if not tx.verify(pub):
                raise ValueError("签名无效")
            if tx.nonce != self.nonces.get(tx.sender, 0):
                raise ValueError(f"Nonce 错误，期望 {self.nonces.get(tx.sender, 0)}")

            is_small = tx.amount <= SMALL_THRESH
            if is_small:
                last = self.last_small.get(tx.sender, 0)
                if now - last < COOLDOWN_SEC:
                    raise ValueError(f"小额冷却中，{COOLDOWN_SEC - (now - last):.0f} 秒后重试")

            fee = tx.amount * FEE_RATE
            if self.balances.get(tx.sender, 0.0) < tx.amount + fee:
                raise ValueError("余额不足（含 10% 手续费）")

            self.balances[tx.sender] -= tx.amount + fee
            self.balances[tx.recipient] = self.balances.get(tx.recipient, 0.0) + tx.amount
            to_pool = fee * FEE_TO_FLOW
            to_burn = fee * FEE_TO_BURN
            self.pending_fee += to_pool
            self.burned += to_burn
            self.nonces[tx.sender] += 1
            self.height += 1
            self.pov.record(tx.sender, tx.recipient, tx.amount, now)

            rec = {"kind": "transfer", "tx_hash": tx.tx_hash,
                   "sender": tx.sender, "recipient": tx.recipient,
                   "amount": tx.amount, "fee": round(fee, 8),
                   "fee_to_pool": round(to_pool, 8), "fee_burned": round(to_burn, 8),
                   "type": "small" if is_small else "large",
                   "timestamp": tx.timestamp, "height": self.height}
            if is_small:
                self.small_tx_log.append(rec)
                self.last_small[tx.sender] = now
            else:
                self.large_tx_log.append(rec)
            self._maybe_settle(now)
            return rec

    # ---- PoV 结算 ----
    def _maybe_settle(self, now):
        if self.genesis_time is None:
            return
        if self.last_settle_time == 0:
            self.last_settle_time = now
            self.last_settle_height = self.height
            return
        if (now - self.last_settle_time >= SETTLE_INTERVAL
                or self.height - self.last_settle_height >= SETTLE_BLOCK_GAP):
            try:
                self.settle_distribution(now)
            except Exception as e:
                print(f"[结算跳过] {e}")

    def settle_distribution(self, now: Optional[float] = None) -> Optional[dict]:
        now = now or time.time()
        with self._lock:
            if self.genesis_time is None:
                return None
            elapsed = now - self.genesis_time
            if elapsed <= 0:
                return None

            target = FLOW_POOL * min(1.0, elapsed / (DECAY_FLOW_DAYS * 86400))
            scheduled = max(0.0, target - self.flow_distributed)
            to_dist = scheduled + self.pending_fee
            if to_dist < MIN_DISTRIBUTION:
                return None

            scores = self.pov.all(now)
            total = sum(scores.values())
            if total <= 0:
                return None

            rewards = {a: round(to_dist * (s / total), 8)
                       for a, s in scores.items()
                       if to_dist * (s / total) >= MIN_DISTRIBUTION}
            if not rewards:
                return None

            for a, r in rewards.items():
                self.balances[a] = self.balances.get(a, 0.0) + r
            self.issued_flow += min(scheduled, sum(rewards.values()))
            self.flow_distributed += sum(rewards.values())
            self.pending_fee = 0.0
            self.last_settle_time = now
            self.last_settle_height = self.height

            rec = {"kind": "distribution", "timestamp": now, "height": self.height,
                   "total": round(sum(rewards.values()), 8),
                   "to": rewards,
                   "flow_decay": round(min(1.0, elapsed / (DECAY_FLOW_DAYS * 86400)), 6)}
            self.distribution_log.append(rec)
            return rec

    # ---- 查询 ----
    def balance_of(self, addr: str) -> float:
        return self.balances.get(addr, 0.0)

    def total_issued(self) -> float:
        return self.issued_mining + self.issued_flow

    def stats(self, now: Optional[float] = None) -> dict:
        now = now or time.time()
        if self.genesis_time is None:
            decay_m, days, flow_decay = 1.0, 0.0, 0.0
        else:
            e = max(0.0, now - self.genesis_time)
            decay_m = max(0.0, 1.0 - e / (DECAY_MINING_DAYS * 86400))
            days = e / 86400
            flow_decay = min(1.0, e / (DECAY_FLOW_DAYS * 86400))
        return {
            "version": VERSION, "height": self.height,
            "mining_issued": round(self.issued_mining, 6),
            "flow_issued": round(self.issued_flow, 6),
            "total_issued": round(self.total_issued(), 6),
            "burned": round(self.burned, 6),
            "circulating": round(self.total_issued() - self.burned, 6),
            "remaining": round(TOTAL_SUPPLY - self.total_issued(), 6),
            "mining_decay": round(decay_m, 6),
            "flow_decay": round(flow_decay, 6),
            "days": round(days, 3),
            "current_reward": {c: round(BASE_REWARD * w * decay_m, 6)
                               for c, w in CHANNEL_WEIGHTS.items()},
            "flow_pending_fee": round(self.pending_fee, 6),
            "flow_distributed": round(self.flow_distributed, 6),
            "active_flow_addresses": len(self.pov.all(now)),
            "small_tx_count": len(self.small_tx_log),
            "large_tx_count": len(self.large_tx_log),
        }

    # ---- 持久化 ----
    def save(self, path: str):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        d = {
            "balances": self.balances,
            "public_keys": {k: v.hex() for k, v in self.public_keys.items()},
            "nonces": self.nonces, "burned": self.burned, "height": self.height,
            "issued_mining": self.issued_mining, "issued_flow": self.issued_flow,
            "last_block_hash": self.last_block_hash,
            "difficulties": self.difficulties,
            "channel_issued": self.channel_issued,
            "chain": self.chain,
            "small_tx_log": self.small_tx_log,
            "large_tx_log": self.large_tx_log,
            "genesis_time": self.genesis_time,
            "pending_fee": self.pending_fee,
            "flow_distributed": self.flow_distributed,
            "last_settle_time": self.last_settle_time,
            "last_settle_height": self.last_settle_height,
            "distribution_log": self.distribution_log,
            "pov_events": {k: [[e.timestamp, e.amount, e.counterparty, e.is_new] for e in v]
                           for k, v in self.pov.events.items()},
            "pov_pairs": [list(p) for p in self.pov.pairs],
        }
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(tmp, path)

    @classmethod
    def load(cls, path: str):
        L = cls()
        if not os.path.exists(path):
            return L
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        L.balances = d.get("balances", {})
        L.public_keys = {k: bytes.fromhex(v) for k, v in d.get("public_keys", {}).items()}
        L.nonces = d.get("nonces", {})
        L.burned = d.get("burned", 0.0)
        L.height = d.get("height", 0)
        L.issued_mining = d.get("issued_mining", 0.0)
        L.issued_flow = d.get("issued_flow", 0.0)
        L.last_block_hash = d.get("last_block_hash", "0" * 64)
        L.difficulties = d.get("difficulties", dict(INIT_DIFFICULTY))
        L.channel_issued = d.get("channel_issued", {c: 0.0 for c in CHANNEL_WEIGHTS})
        L.chain = d.get("chain", [])
        L.small_tx_log = d.get("small_tx_log", [])
        L.large_tx_log = d.get("large_tx_log", [])
        L.genesis_time = d.get("genesis_time")
        L.pending_fee = d.get("pending_fee", 0.0)
        L.flow_distributed = d.get("flow_distributed", 0.0)
        L.last_settle_time = d.get("last_settle_time", 0.0)
        L.last_settle_height = d.get("last_settle_height", 0)
        L.distribution_log = d.get("distribution_log", [])
        for a, evs in d.get("pov_events", {}).items():
            L.pov.events[a] = [FlowEvent(*e) for e in evs]
        L.pov.pairs = {tuple(p) for p in d.get("pov_pairs", [])}
        return L


# ==================== 本地挖矿 ====================
def mine_local(ledger: PJCLedger, acc: PJCAccount, channel: str) -> dict:
    prev = ledger.last_block_hash
    diff = ledger.difficulties[channel]
    ts = time.time()
    nonce = 0
    while True:
        raw = f"{prev}|{channel}|{acc.address}|{ts}|{nonce}|{diff}".encode()
        if leading_zero_bits(pjc_hash(raw)) >= diff:
            return ledger.submit_proof(MiningProof(channel, acc.address, prev, ts, nonce, diff))
        nonce += 1


if __name__ == "__main__":
    print(f"PJC v{VERSION} 自检")
    L = PJCLedger()
    m = PJCAccount.create()
    L.register_account(m)
    print(f"矿工: {m.address}")
    for i in range(6):
        ch = ["cpu", "gpu", "asic"][i % 3]
        r = mine_local(L, m, ch)
        print(f"  块 #{r['height']} {CHANNEL_NAMES[ch]} 奖励 {r['reward']:.4f} PJC decay={r['decay_m']}")
    print(json.dumps(L.stats(), indent=2, ensure_ascii=False))