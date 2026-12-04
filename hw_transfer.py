#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PJC 电脑端广播工具 — 配合硬件钱包使用"""
import time, requests, argparse
import hardware_wallet

def main():
    ap = argparse.ArgumentParser(description="PJC 硬件钱包转账")
    ap.add_argument("--node", default="http://127.0.0.1:8545", help="节点地址")
    ap.add_argument("--to", required=True, help="接收人地址 (PJC-xxx)")
    ap.add_argument("--amount", type=float, required=True, help="转账金额")
    ap.add_argument("--nonce", type=int, default=0, help="当前交易序号，默认 0")
    args = ap.parse_args()

    # 1. 唤醒硬件钱包获取地址
    hw_address = hardware_wallet.init_hardware()
    print(f"🔑 硬件钱包地址: {hw_address}")

    # 2. 构造未签名的交易参数
    timestamp = time.time()
    
    # 3. 发送给硬件钱包请求签名（硬件私钥不联网）
    print(f"📡 正在呼叫硬件钱包进行签名...")
    sign_result = hardware_wallet.sign_transaction(
        sender=hw_address,
        recipient=args.to,
        amount=args.amount,
        nonce=args.nonce,
        timestamp=timestamp
    )
    
    if "error" in sign_result:
        print(f"❌ 签名失败: {sign_result['error']}")
        return
        
    signature_hex = sign_result["signature"]
    
    # 4. 电脑拿到签名后，发给节点广播
    print("🌐 签名成功！正在广播到 PJC 网络...")
    r = requests.post(f"{args.node}/submit_tx", json={
        "sender": hw_address,
        "recipient": args.to,
        "amount": args.amount,
        "nonce": args.nonce,
        "timestamp": timestamp,
        "signature": signature_hex
    })
    
    if r.ok:
        res = r.json()
        print(f"✅ 转账成功上链！")
        print(f"   区块高度: {res['record']['height']}")
        print(f"   消耗手续费: {res['record']['fee']:.4f} PJC")
        print(f"⚠️ 下次转账请使用 --nonce {args.nonce + 1}")
    else:
        print(f"❌ 节点拒绝: {r.json().get('error')}")

if __name__ == "__main__":
    main()