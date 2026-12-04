#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PJC 矿工客户端 v3.2 — 强制绑定固定钱包 & 自动提示新建"""
import time, argparse, requests, threading, sys, json, os
from pjc import PJCAccount, MiningProof, pjc_hash, leading_zero_bits

WALLET_FILE = "wallet.json"

def load_fixed_wallet():
    """强制加载固定钱包，如果没有则询问用户是否新建"""
    if not os.path.exists(WALLET_FILE):
        print(f"⚠️ 在当前文件夹下找不到 {WALLET_FILE} 文件！")
        choice = input("👉 是否生成一个全新的钱包并绑定此目录？(y/n): ")
        
        if choice.lower() == 'y':
            acc = PJCAccount.create()
            with open(WALLET_FILE, "w", encoding="utf-8") as f:
                json.dump({"address": acc.address, "private_key": acc.export_private_key(), "nonce": 0}, f, indent=2)
            print(f"\n🆕 新钱包已生成并保存到 {WALLET_FILE}")
            print(f"🔑 你的专属地址: {acc.address}")
            print(f"⚠️ 请务必保管好这个文件，丢了币就没了！\n")
            return acc
        else:
            print("❌ 操作已取消。矿工退出。如果你想用已有的钱包，请把 wallet.json 复制到本目录。")
            sys.exit(1)
        
    try:
        with open(WALLET_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            acc = PJCAccount.from_private_key(data["private_key"])
            print(f"🔒 成功加载固定钱包地址: {acc.address}")
            return acc
    except Exception as e:
        print(f"❌ 错误: 读取 {WALLET_FILE} 失败！文件格式可能损坏。({e})")
        sys.exit(1)

def mine_worker(node: str, acc: PJCAccount, channel: str, results: list, lock: threading.Lock):
    while True:
        try:
            head = requests.get(f"{node}/last_block", timeout=5).json()
            diff = requests.get(f"{node}/difficulty/{channel}", timeout=5).json()["difficulty"]
            prev = head["last_block_hash"]
            ts = time.time()
            nonce = 0
            t0 = time.time()
            
            # 核心计算区
            while True:
                raw = f"{prev}|{channel}|{acc.address}|{ts}|{nonce}|{diff}".encode()
                if leading_zero_bits(pjc_hash(raw)) >= diff:
                    break
                nonce += 1
                
            # 提交到节点
            r = requests.post(f"{node}/submit_proof", timeout=10, json={
                "channel": channel, "miner": acc.address, "prev_hash": prev,
                "timestamp": ts, "nonce": nonce, "difficulty": diff})
                
            if r.ok:
                rec = r.json()["record"]
                with lock:
                    results[0] += 1
                print(f"  ✅ 块 #{rec['height']} [{channel.upper()}] 奖励={rec['reward']:.4f} PJC")
            else:
                print(f"  ⚠️ 提交被拒: {r.json().get('error')}")
        except KeyboardInterrupt:
            print("\n[停止] 矿工退出。")
            sys.exit(0)
        except Exception as e:
            print(f"  ⚠️ 网络中断，检查节点或Cloudflare是否开启！({e})")
            time.sleep(5)

def main(node, acc, channel, threads):
    try:
        r = requests.post(f"{node}/register", json={"pubkey_hex": acc._pub_bytes.hex()})
        if not r.ok:
            print("❌ 注册失败，请检查节点网址是否填对！")
            return
    except Exception as e:
        print(f"❌ 连接节点失败: {e}\n请确保你的 node.py 和 cloudflared 都在运行！")
        return
    
    print(f"🚀 节点连接: {node}")
    print(f"⛏️ 挖矿通道: {channel.upper()} | 线程数: {threads}")
    print(f"💡 提示: 程序将一直使用上述地址运行，按 Ctrl+C 即可停止。\n")
    
    results = [0]
    lock = threading.Lock()
    workers = [threading.Thread(target=mine_worker, args=(node, acc, channel, results, lock)) for _ in range(threads)]
    for w in workers: w.start()
    for w in workers: w.join()

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--node", default="http://127.0.0.1:8545", help="节点地址")
    ap.add_argument("--channel", choices=["cpu", "gpu", "asic"], default="cpu", help="挖矿通道")
    ap.add_argument("--threads", type=int, default=1, help="并发线程数")
    args = ap.parse_args()
    
    # 严格加载本地固定钱包（如果没有会提示 y/n 新建）
    acc = load_fixed_wallet()
    
    main(args.node, acc, args.channel, args.threads)