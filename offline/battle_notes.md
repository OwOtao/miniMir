# 战斗与结算接口分析

## 已确认的客户端协议

从 `game_offline.exe` 字符串表确认以下 action：

- `m=fight&a=boss&id=<id>`：读取目标 BOSS 详情。
- `m=fight&a=fight&way=1&id=<id>`：单次战斗请求。客户端同时解析响应键 `fight`、`process`、`result`。
- `m=fight&a=guaji&id=<map_id>`：开始地图挂机。
- `m=fight&a=guajioff`：停止挂机。
- `m=fight&a=bosssd&id=<id>`：BOSS 伤害/结算相关请求。
- 相关模式：`m=pk&a=load/dayup/pk&id=...`、`m=hj&a=fight/auto&id=...`、`m=mj&a=fight/auto&id=...`、`m=city&a=pk&id=...`。

角色数据键包含 `gamelvl`、`guajitime`、`guajimap`、`guaji`、`mapboss`、`pknum`、`pkwar`、`pkdate`、`vipguaji`、`hj_exp`、`cbexp`、`wxexp`、`exptwo`。战斗属性键为 `zhp/zmp`、`za1/za2`、`zb1/zb2`、`zc1/zc2`、`zd1/zd2`、`ze1/ze2`、`zf1`、`speed`。结算字段包括 `exp`、`money`、`qian`、`gold`、`goldlog`、`tggold`。

## 本地资源

`_offline/data/data - 副本.dll` 实际是 UTF-8 JSON，顶层包含：`item` 732 条、`map` 35 条、`monster` 42 条、`skill` 41 条、`boss` 28 条。

地图条目字段：`id,name,picture,present,lvl,boss/met,exp,money,item`。例如地图 1 的基础奖励为 20 经验、20 金币，地图 35 为 1500 经验、800 金币。`boss` 或 `met` 用于关联 BOSS/区域类型。

怪物和 BOSS 条目字段：`id,name,picture,job,lvl,zhp,zmp,za1..zf2`，部分条目带 `ztx`；`item` 保存掉落表。普通怪共 42 条，BOSS 共 28 条。

掉落字符串格式为 `itemId|minQty|maxQty|weight/`，例如 `234|1|1|10/`。

## 可实现的本地战斗方案

1. 读取角色攻击、防御、生命、速度字段；读取地图对应 `boss` 或怪物条目。
2. `fight` 请求按速度轮流计算伤害，使用攻击区间 `za1..za2`，防御区间 `zd1..zd2`，最低伤害为 1；胜利后返回 `fight/process/result`，并携带 `exp`、`money`、`drop`、更新后的角色字段。
3. `guaji` 请求记录 `guajimap`、开始时间和累计时长；停止或下一次请求时按经过时间折算战斗次数，奖励使用地图 `exp/money`，掉落从地图 `item` 按权重抽取。
4. 经验累计后按 `next_exp` 升级，金币写入 `gold`/`qian`，背包写入 `items.bag`；全部状态保存到 `_offline/save.json`。

## 当前限制

现有请求日志只覆盖登录和初始化，尚未捕获真实 `fight` 响应样本。因此 `fight/process/result` 的精确字段层级仍是推测，建议本地接口同时返回扁平字段和嵌套 `d`，保证旧客户端兼容。
