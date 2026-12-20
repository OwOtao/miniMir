# 协议探针记录

## 已确认

- 客户端向 `POST /game/do.php` 发送表单登录请求：`m=account&a=login&username=...&password=...&val=...&var=...&t=...&server=5`。
- 线上 `http://mir.uuuyx.com/mir/game/do.php` 对无效登录返回 JSON：`{"b":-1,"t":"账号或密码错误"}`；`m=login&a=goarea&server=5` 返回 `{"b":-1}`。
- 官网注册脚本使用 `data.b==1` 判断成功；注册接口成功返回 `{"b":1,"t":"注册成功"}`。
- 客户端内置后续请求字符串包括：`m=login&a=goarea`、`m=user&a=load&val=...&ku=...`、`m=item&a=loaditem&type=...`、`m=skill&a=skill`。
- 可见状态字段包括 `username`、`userid`、`area`、`areaname`、`ver`、`gameurl`、`exp`、`gamelvl`、`map`、`guajitime` 等。

## 未确认

- 线上有效账号的登录成功响应无法取得；测试注册账号在游戏登录接口返回“此账户无效”。
- 本地返回 `b=0`、`b=1`，以及增加 `t/url/gameurl/area/areaname/userid/username/val/ku` 等字段，客户端均未发出下一条请求，说明还缺少令牌、Cookie 或完整字段校验。

## 对单机实现的建议

保留协议记录服务作为调试工具；真正单机版需要在服务端生成完整的本地账号/角色状态，或在客户端登录成功分支绕过远程响应校验后直接初始化角色数据。

## 登录前服务器目录

客户端在登录请求前会 GET /mir.phpffffvffff 获取服务器列表。本地服务对此路径返回单机一区（server/area=5）及回环 API 地址。此前通用存档 JSON 不符合目录响应，导致客户端提示“获取服务器信息出错”。

## 原生登录流程（实测响应）

“获取服务器信息出错，请稍后再试！”这条提示实际由两步登录的响应校验弹出，和服务器目录 GET 无关：

1. `m=account&a=login` 的响应必须带 `md5` 和一个非空的 `area` 数组：
   `{"md5":"70544.m...","area":[{"server":1,"area":2,"name":"永久区","class":"分区","date":"2015-07-25 12:00:00"}],"b":1,"t":"登录成功"}`。
   客户端从 `area` 里取区服；`area` 缺失或为空时直接弹“获取服务器信息出错，请稍后再试！”。
2. 客户端随后发送 `m=login&a=login&area=2&md5=<上一步 md5>`。没有角色的账号应返回
   `{"md5":"70544.m...","b":1,"t":"请创建角色"}`；已有角色的账号返回
   `{"md5":"74520.m...","b":1,"t":"登录成功","data":{"upurl":"...","updata":0}}`。
3. `m=login&a=reg&md5=...&name=...&job=...&sex=...` 返回 `{"b":1}` 后客户端进入主界面。

另外：`m=account&a=register` 的成功响应是 `{"b":1,"t":"注册成功"}`；`server` 参数只有 1 是有效线路，`pz.ini` 里的 `server=5` 会让线上返回“此账户无效”。

## 角色名校验（修复运行时错误 4）

创建角色时客户端本身不拦截空名字，会直接发送 `m=login&a=reg&...&name=&job=...&sex=...`。本地服务此前对空名字也回 `{"b":1}` 并写入存档，客户端随后初始化主界面时读取空名字数组越界，弹出“运行时出错！错误代码：4 错误信息：数组成员引用下标必须大于等于1”，且坏存档会导致之后每次登录都再次报错。

现在 `m=login&a=reg` 会先按线上规则校验角色名：2–6 个字符，仅允许中文、字母和数字。不合法时返回 `{"b":-1,"t":"角色名不合法，长度在2-6之间不能有特殊字符。"}`，客户端会弹出该提示并停留在创建角色窗口，不再写入存档。`normalize_save` 也会把旧存档中名字为空的坏角色标记为未创建，让用户可以重新创建。

## 挂机协议（修复开始挂机后没有反应）

实测线上 `m=fight&a=guaji&id=<地图id>` 的成功响应带有一个 `user` 对象：

```json
{"user":{"guajimap":1,"guaji":1,"guajitime":"2026-12-20 13:42:49"},"b":1,"t":"挂机成功,关闭游戏也在挂机,你是普通用户最长挂机24小时"}
```

客户端在聊天框显示 `t` 后，还会用响应里的 `user` 对象刷新 `guaji` / `guajimap` / `guajitime` 并按 `guaji` 设置挂机面板状态（0 空闲、1 挂机）。本地服务之前只返回 `b/t/d/hh/guaji/map`，没有 `user`，所以只显示聊天消息“ok！”，界面状态和按钮仍是空闲。

现在 `fight&a=guaji` 与 `fight&a=guajioff` 都返回完整 `user`（含 `guaji`、`guajimap`、`guajitime`），`guajitime` 使用原版格式的文本时间 `YYYY-MM-DD HH:MM:SS`，服务端内部累计秒数另存 `guajiseconds`。停止挂机时把 `guaji` 设为 0，并结算经验、金币与掉落。
