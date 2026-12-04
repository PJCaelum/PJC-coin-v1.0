#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PJC 模拟硬件钱包 (未来可烧录至 ESP32)"""
import json, os
from pjc import PJCAccount

HW_WALLET_FILE = "hw_wallet.json"

def init_hardware():
    if not os.path.exists(HW_WALLET_FILE):
        acc = PJCAccount.create()
        with open(HW_WALLET_FILE, "w") as f:
            json.dump({"address": acc.address, "private_key": acc.export_private_key()}, f, indent=2)
        print(f"🔒 [硬件钱包初始化] 芯片地址: {acc.address}")
        return acc.address
    else:
        with open(HW_WALLET_FILE, "r") as f:
            return json.load(f)["address"]

def sign_transaction(sender, recipient, amount, nonce, timestamp):
    """模拟硬件钱包的签名请求（物理按键确认）"""
    with open(HW_WALLET_FILE, "r") as f:
        data = json.load(f)
    
    if data["address"] != sender:
        return {"error": "发送方地址与硬件钱包不匹配！"}
    
    acc = PJCAccount.from_private_key(data["private_key"])
    
    # 模拟物理屏幕显示与按键确认
    print("\n" + "="*45)
    print("🔌 [硬件钱包屏幕亮起]")
    print(f" 请确认转账：\n 收款方: {recipient}\n 金额: {amount} PJC\n 手续费: {amount * 0.1} PJC")
    print(" ⌨️  用户按下硬件物理确认键 (模拟)...")
    print("="*45 + "\n")
    
    # 构造和 pjc.py 一模一样的 Payload
    tx_type = "small" if amount <= 100 else "large"
    payload = f"{sender}|{recipient}|{amount}|{nonce}|{timestamp}|{tx_type}".encode()
    
    # 内部签名，私钥不离开硬件
    signature = acc.sign(payload).hex()
    
    return {"signature": signature}

if __name__ == "__main__":
    print("这是一个硬件钱包驱动库，请通过 hw_transfer.py 调用它。")
    init_hardware()