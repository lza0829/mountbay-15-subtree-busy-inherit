# 刀口 15 · 子树忙点继承（忙点继承）夹具

子挂仍被忙点占用时卸父，必须**失败闭**。本刀口钉死唯一物化臂：
**闭包表落行臂（closure_tab）**——卸父前同票物化子树忙点闭包表，
闭包非空整拒（`BUSY_LEAK`，拒文案子号齐全且稳定排序）；缺闭包表行不得卸父。

## 目录

| 路径 | 内容 |
| --- | --- |
| `臂规约.json` | 铁律与两臂可区分点总规约 |
| `closure_tab/` | 钉死臂：实体、读闸、仅子忙/抹闭包期望 |
| `set_hash/` | 对照臂（世代哈希臂）差异说明，**不提供放行路径** |
| `parent_child/` | 父子拓扑与忙点继承计入规则 |
| `unload_ok/` | 无子忙正例期望（空闭包票为放行证据） |
| `assert_child_busy_blocked.py` | TestClient 全场景断言（34 项） |
| `race_child_busy_umount.py` | 真 uvicorn 抢锁：占子忙与卸父并发 + 8 路并发卸父 |

## 跑法（仓库根目录）

```bash
backend/.venv/bin/python fixtures/15-subtree-busy-inherit/assert_child_busy_blocked.py
backend/.venv/bin/python fixtures/15-subtree-busy-inherit/race_child_busy_umount.py
```

两脚本均自建临时数据目录并清理，不碰 `backend/data-*`。

## 两臂必须可区分的三问

1. **仅子忙时父能否卸成**：两臂都必拒；closure_tab 凭明细行拒，set_hash 凭世代哈希不匹配拒。
2. **集合证据形态**：闭包表＝票头+逐忙点明细行（可点开）；世代哈希＝仅世代号与哈希，无明细。
3. **抹闭包或世代后再卸**：闭包臂下次卸父重新递归 CTE 物化、仍拒；哈希臂无升世代即读闸失败。

## 关键格式约定

- 集合哈希输入：`"|".join(sorted(set(计入子号)))`，`sha256:` 前缀。
- 闭包明细落行排序：`ORDER BY 挂载号, 忙点号`；拒文案子号顺序与之相同，可断言。
- 拒文案含英文稳定错码 `BUSY_LEAK` 与中文说明，差异键含 `计入列表`。
