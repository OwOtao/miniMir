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
