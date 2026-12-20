# miniMir 单机实验版

这是《迷你传奇》客户端的本地单机实验版。仓库包含已经改为访问回环地址的客户端、原始资源、兼容服务和补丁脚本。

## 运行

在 Windows PowerShell 中执行：

```powershell
cd offline
.\start_offline.ps1
```

需要 Python 3。脚本会启动仅监听回环地址的本地服务（优先 `127.0.0.1:9480`，被占用时自动顺延到 9481、9482……），再启动 `game_offline.exe`。默认模式会接受本地登录、生成会话令牌、进入角色创建流程，并把角色写入 `save.json`。

## 目录

- `offline/game_offline.exe`：改写服务地址后的客户端。
- `offline/data/`：客户端本地数据和界面资源。
- `offline/local_server.py`：本地兼容服务和存档容器。
- `offline/patch_client.py`：从原始客户端生成补丁版的脚本。
- `offline/start_offline.ps1`：一键启动脚本。
- `offline/*protocol*.md`：协议探测记录和当前限制。

## 当前状态

已验证本地登录、角色创建、主界面初始化、战斗与挂机结算。客户端使用原版两步登录流程：账号登录的响应需返回 `md5` 和非空 `area` 区服列表，选定区服后再返回“请创建角色”或“登录成功”。本地服务默认模式已按该协议返回，登录不再卡在“获取服务器信息出错，请稍后再试！”。

`offline/pz.ini` 使用 GBK 编码并设置 `server=1`；`offline/save.json` 的 `has_character` 记录是否已经创建过角色。完整的登录响应格式见 `offline/protocol_notes.md` 与 `offline/单机试验说明.md`。

角色名在服务端写入存档前校验：2–6 个中文、字母或数字。名字为空或不合法时会提示“角色名不合法，长度在2-6之间不能有特殊字符。”并停留在创建角色界面，不会再因空名字写入坏存档而触发“运行时出错（错误代码 4）”。

挂机开始/结束接口（`m=fight&a=guaji`、`m=fight&a=guajioff`）现在返回原版客户端会读取的 `user` 对象（含 `guaji`、`guajimap`、`guajitime`），面板会切换为“结束挂机”、状态显示挂机计时，停止后恢复“状态：空闲中”并结算经验、金币和掉落。只返回聊天文字 `t` 会导致界面无变化。挂机掉落已按线上协议返回：`guajioff` 的 `t` 是带物品名称和数量的收益结算摘要，`item` 是本次新掉落的物品数组；背包物品行的 `seat` 必须是容器编号 `101`（不能当格子序号填 1..N，否则客户端忽略或数组越界）。`item&a=loaditem&type=1` 的已有背包行也同样补上 `seat:101`，掉落物品便会在背包中显示并随结算更新。

“使用(A)”装备和技能书也已接入 `m=item&a=yong`：按线上响应返回内联的 `item` 变化（背包 `seat:101` 数量减一、装备按其槽位 `seat` 1..13 放入或替换）、更新后的 `user` 属性，以及“穿装备成功”等 `t` 消息；`item&a=loaditem` 的 `type=1/2/3` 分别对应背包、仓库、已穿戴装备（旧版把 2/3 映射反了）。使用技能书会消耗一个对应技能书并提升 `skills` 中该技能等级，返回刷新后的 `skill` 列表，技能面板会显示“强化攻击 … Lv.N”。技能面板的“升级”按钮（`m=skill&a=lvup&id=<skillid>&num=1`）也已接入：已学技能等级增加并回传更新后的 `skill`/`user`，未学技能返回“无此技能”。装备/技能书具体协议见 `offline/protocol_notes.md`。

原始客户端没有上传；补丁版保留在 `offline/game_offline.exe`，原始文件 SHA-256 记录在 `offline/patch_manifest.json`。

## 许可

客户端和资源文件的版权及使用权归原作者或相应权利人所有。本仓库中的脚本和说明仅用于本地研究与兼容性实验。
