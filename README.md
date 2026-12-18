# miniMir 单机实验版

这是《迷你传奇》客户端的本地单机实验版。仓库包含已经改为访问回环地址的客户端、原始资源、兼容服务和补丁脚本。

## 运行

在 Windows PowerShell 中执行：

```powershell
cd offline
.\start_offline.ps1
```

需要 Python 3。脚本会启动仅监听 `127.0.0.1:8080` 的本地服务，再启动 `game_offline.exe`。默认模式会接受本地登录、生成会话令牌、进入角色创建流程，并把角色写入 `save.json`。

## 目录

- `offline/game_offline.exe`：改写服务地址后的客户端。
- `offline/data/`：客户端本地数据和界面资源。
- `offline/local_server.py`：本地兼容服务和存档容器。
- `offline/patch_client.py`：从原始客户端生成补丁版的脚本。
- `offline/start_offline.ps1`：一键启动脚本。
- `offline/*protocol*.md`：协议探测记录和当前限制。

## 当前状态

已验证本地登录、角色创建，以及用户、技能、物品和系统初始化请求。战斗结算和完整成长接口仍在还原，本地服务会记录请求并返回兼容空数据。

原始客户端没有上传；补丁版保留在 `offline/game_offline.exe`，原始文件 SHA-256 记录在 `offline/patch_manifest.json`。

## 许可

客户端和资源文件的版权及使用权归原作者或相应权利人所有。本仓库中的脚本和说明仅用于本地研究与兼容性实验。
