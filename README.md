# PJC — Pure Jurisdiction Coin v3.0

原创加密货币 | PJC-Hash v1 三流混合算法 | 挖矿（6个月衰减）+ PoV 流通证明双轨发行 | 100 万硬顶 | 原生支持硬件钱包冷签名

## ⚠️ 官方公网测试节点地址
**（所有矿工请连接此地址进行挖矿与转账）：**
` https://international-tobago-department-arrangement.trycloudflare.com`

---

## 📊 v3.0 全新经济模型与机制
- **总供应**：1,000,000 PJC
- **挖矿池**：500,000（180 天线性归零）
- **流通池**：450,000（3 年按 PoV 释放）
- **稳定基金**：50,000（永久锁仓）
- **出块时间**：120 秒 / 块（极致稀缺）
- **基础奖励**：0.5 PJC / 块（根据通道权重分配）
- **手续费**：10%（75% 回流流通者 / 25% 永久销毁）
- **小额冷却**：≤100 PJC，60 秒
- **硬件冷钱包**：私钥永不触网，纯 Python 模拟 MicroPython 固件协议

---

## ⛏️ 如何开始挖矿

1. 安装依赖：
   ```bash
   pip install -r requirements.txt
‌
2. 运行挖矿命令（三通道任选其一）：
CPU 通道 (权重 1.0)：
python miner.py --node  https://international-tobago-department-arrangement.trycloudflare.com --channel cpu
GPU 通道 (权重 0.8)：
python miner.py --node  https://international-tobago-department-arrangement.trycloudflare.com --channel gpu
ASIC 矿机通道 (权重 0.5)：
python miner.py --node  https://international-tobago-department-arrangement.trycloudflare.com --channel asic
‌💡 钱包生成与更换说明：
第一次运行 miner.py 时，如果检测不到 wallet.json，程序会询问你是否生成新钱包（输入 y 即可）。程序会自动生成并保存 wallet.json。这个文件就是你的私钥，请务必备份！
以后每次运行，它都会强制使用这个固定地址。如果你想换地址，请手动把新的 wallet.json 覆盖到本目录。 
 
🔐 硬件钱包（冷热分离）测试指南
 
本网络支持“冷热分离”安全转账。私钥保存在硬件端（hw_wallet.json），联网电脑端只负责广播。
1. 初始化硬件钱包并获取地址：
python hw_transfer.py --to PJC-任意地址 --amount 1
2. 向你的硬件钱包地址打款（通过普通钱包）。
3. 从硬件钱包发起转账（需模拟物理按键确认）：
python hw_transfer.py --to 朋友的地址 --amount 10
 
 
💸 普通热钱包转账测试
python transfer.py --node https://international-tobago-department-arrangement.trycloudflare.com --to 接收方地址 --amount 500
 
 
🛡️ 安全声明
 
本仓库仅包含代码协议与客户端，绝不含任何私钥与账本数据。所有 *.json 钱包文件均受 .gitignore 保护。