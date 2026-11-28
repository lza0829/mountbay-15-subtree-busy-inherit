# -*- coding: utf-8 -*-
"""刀口 15 · 子树忙点继承（忙点继承）。

定死的正确性
------------
子挂仍被忙点占用时卸父，必须失败闭：
  * 卸父前在**同一票事务**内物化「子树忙点闭包表」；
  * 闭包非空 → 整拒，错码 BUSY_LEAK，拒文案列出全部计入忙点的挂载号（稳定排序）；
  * 闭包为空才允许放行卸父，且放行决定必须能从已落行的闭包表**读回核证**
    （缺闭包表行不得卸父，禁止无集合证据却宣称按策略放行）；
  * 半截卸父（提交前中断）整体回滚，父挂水位保持「已挂」。

物化臂选型（只钉一种）
----------------------
本实现钉死 **闭包表落行臂 closure_tab**：
卸父闸只咬「子树忙点闭包表」的落行。票头里的 世代/集合哈希 是由闭表明细
**派生**的审计字段（哈希输入＝排序后去重子号以竖线拼接），读闸绝不反向咬哈希。
另一臂 set_hash（同票升世代写哈希、读闸咬世代哈希）仅在 fixtures 中留差异说明，
不提供可放行路径。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from app.db import 连接

# 本刀口钉死的物化臂。set_hash 臂仅作文档化差异，不在此实现放行。
策略臂 = "closure_tab"
错码 = "BUSY_LEAK"

# 回滚演练用：命中的挂载号在「闭包已物化、父挂水位已改、提交前」抛错，
# 用以验证半截卸父必须整体回滚。
_回滚演练挂载集: set[str] = set()


def 置回滚演练(挂载号: str) -> None:
    _回滚演练挂载集.add(挂载号)


def 清回滚演练(挂载号: str | None = None) -> None:
    if 挂载号 is None:
        _回滚演练挂载集.clear()
    else:
        _回滚演练挂载集.discard(挂载号)


class 忙点泄漏拒卸(Exception):
    """BUSY_LEAK：闭包非空，卸父失败闭（票已同事务物化并提交）。"""

    def __init__(self, 证据: dict):
        super().__init__(证据["拒文案"])
        self.证据 = 证据


class 回滚演练中断(RuntimeError):
    """半截卸父演练：闭包已物化、水位已改、提交前中断（事务已回滚）。"""


# ---------------------------------------------------------------------------
# 建表 / 迁移
# ---------------------------------------------------------------------------

建表 = """
CREATE TABLE IF NOT EXISTS 子树忙点闭包票 (
  票号 TEXT PRIMARY KEY,
  父挂载号 TEXT NOT NULL,
  世代 INTEGER NOT NULL,
  集合哈希 TEXT NOT NULL,
  哈希输入 TEXT NOT NULL DEFAULT '',
  明细数 INTEGER NOT NULL DEFAULT 0,
  卸结果 TEXT NOT NULL,
  错码 TEXT NOT NULL DEFAULT '',
  拒文案 TEXT NOT NULL DEFAULT '',
  计入列表 TEXT NOT NULL DEFAULT '',
  出票时 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 子树忙点闭包明细 (
  票号 TEXT NOT NULL,
  挂载号 TEXT NOT NULL,
  忙点号 TEXT NOT NULL,
  层级 INTEGER NOT NULL,
  占用说明 TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (票号, 忙点号)
);
CREATE INDEX IF NOT EXISTS idx_闭包明细_票 ON 子树忙点闭包明细(票号);
CREATE INDEX IF NOT EXISTS idx_闭包票_父 ON 子树忙点闭包票(父挂载号);
"""


def 迁移(c) -> None:
    c.executescript(建表)
    cols = {r[1] for r in c.execute("PRAGMA table_info(挂载账)").fetchall()}
    if "父挂载号" not in cols:
        c.execute("ALTER TABLE 挂载账 ADD COLUMN 父挂载号 TEXT NOT NULL DEFAULT ''")


def 初始化刀口() -> None:
    with 连接() as c:
        迁移(c)
        # 本刀口已落地：摘掉空桩登记（旧库可能已 INSERT OR IGNORE 过该行）
        c.execute("DELETE FROM 空桩 WHERE 名='忙点继承'")
        c.commit()


# ---------------------------------------------------------------------------
# 纯函数：闭包 / 哈希
# ---------------------------------------------------------------------------

def 集合哈希(计入列表: list[str]) -> tuple[str, str]:
    """哈希输入＝排序后去重的子号列表，竖线拼接。"""
    有序 = sorted(set(计入列表))
    串 = "|".join(有序)
    return "sha256:" + hashlib.sha256(串.encode("utf-8")).hexdigest(), 串


def 实时子树闭包(c, 父挂载号: str) -> list[dict]:
    """递归 CTE 求子树（含父自身）上全部「占用」忙点，按挂载号、忙点号稳定排序。"""
    rows = c.execute(
        """
        WITH RECURSIVE 子树(挂载号, 层级) AS (
            SELECT 挂载号, 0 FROM 挂载账 WHERE 挂载号 = ?
            UNION ALL
            SELECT k.挂载号, s.层级 + 1
            FROM 挂载账 k JOIN 子树 s ON k.父挂载号 = s.挂载号
        )
        SELECT b.忙点号, b.挂载号, s.层级, b.占用说明
        FROM 忙点闸 b JOIN 子树 s ON b.挂载号 = s.挂载号
        WHERE b.状态 = '占用'
        ORDER BY b.挂载号, b.忙点号
        """,
        (父挂载号,),
    ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# 卸父闸：物化与卸父同票（同一立即事务）
# ---------------------------------------------------------------------------

@dataclass
class 卸父结果:
    票号: str
    父挂载号: str
    世代: int
    计入列表: list[str]
    集合哈希: str
    哈希输入: str
    卸结果: str
    拒文案: str


def 卸父闸(c, 父挂载号: str, 票号: str, 此刻: str) -> 卸父结果:
    """在连接 c 上以 BEGIN IMMEDIATE 跑完「物化闭包 → 读回核证 → 裁决」同票流程。

    成功返回 卸父结果（卸结果='已卸'）；闭包非空提交证据票后抛 忙点泄漏拒卸。
    任何中途异常都回滚，父挂水位不变。
    """
    c.execute("BEGIN IMMEDIATE")
    try:
        m = c.execute(
            "SELECT * FROM 挂载账 WHERE 挂载号=?", (父挂载号,)
        ).fetchone()
        if m is None:
            c.rollback()
            raise LookupError("挂载不存在")
        if m["状态"] != "已挂":
            c.rollback()
            raise ValueError("已非已挂")

        # 1) 求实时子树忙点闭包并物化明细行（按子挂载号稳定排序）。
        闭包 = 实时子树闭包(c, 父挂载号)
        c.executemany(
            "INSERT INTO 子树忙点闭包明细(票号,挂载号,忙点号,层级,占用说明)"
            " VALUES (?,?,?,?,?)",
            [
                (票号, r["挂载号"], r["忙点号"], r["层级"], r["占用说明"])
                for r in 闭包
            ],
        )

        # 2) 读回核证：裁决只认闭包表落行，不认内存计数（缺行不得卸父）。
        读回 = c.execute(
            "SELECT 挂载号 FROM 子树忙点闭包明细 WHERE 票号=? ORDER BY 挂载号, 忙点号",
            (票号,),
        ).fetchall()
        计入列表 = sorted({r["挂载号"] for r in 读回})
        哈希, 哈希输入 = 集合哈希(计入列表)
        世代 = (
            c.execute("SELECT COALESCE(MAX(世代), 0) + 1 g FROM 子树忙点闭包票").fetchone()["g"]
        )

        if 计入列表:
            # 3a) 闭包非空 → 整拒。文案子号与闭包表排序一致，可断言。
            文案 = (
                f"{错码}：父挂载 {父挂载号} 的子树忙点闭包非空，"
                f"计入忙点挂载号 [{', '.join(计入列表)}]，禁止卸载（失败闭）"
            )
            c.execute(
                "INSERT INTO 子树忙点闭包票"
                "(票号,父挂载号,世代,集合哈希,哈希输入,明细数,卸结果,错码,拒文案,计入列表,出票时)"
                " VALUES (?,?,?,?,?,?, '拒卸', ?, ?, ?, ?)",
                (
                    票号, 父挂载号, 世代, 哈希, 哈希输入, len(读回),
                    错码, 文案, "|".join(计入列表), 此刻,
                ),
            )
            证据 = {
                "票号": 票号,
                "父挂载号": 父挂载号,
                "策略臂": 策略臂,
                "策略世代": 世代,
                "计入列表": 计入列表,
                "集合哈希": 哈希,
                "哈希输入": 哈希输入,
                "卸结果": "拒卸",
                "错码": 错码,
                "拒文案": 文案,
            }
            c.commit()
            raise 忙点泄漏拒卸(证据)

        # 3b) 闭包为空（闭包票头即「空闭包已物化」证据）→ 放行卸父。
        c.execute(
            "INSERT INTO 子树忙点闭包票"
            "(票号,父挂载号,世代,集合哈希,哈希输入,明细数,卸结果,错码,拒文案,计入列表,出票时)"
            " VALUES (?,?,?,?,?,0, '已卸', '', '', '', ?)",
            (票号, 父挂载号, 世代, 哈希, 哈希输入, 此刻),
        )
        c.execute(
            "UPDATE 挂载账 SET 状态='已卸', 卸载时=? WHERE 挂载号=?",
            (此刻, 父挂载号),
        )
        if 父挂载号 in _回滚演练挂载集:
            # 半截卸父演练：水位已改但未提交，必须回滚到「已挂」。
            raise 回滚演练中断(f"回滚演练注入：{父挂载号} 提交前中断")
        c.commit()
        return 卸父结果(
            票号=票号, 父挂载号=父挂载号, 世代=世代,
            计入列表=[], 集合哈希=哈希, 哈希输入=哈希输入,
            卸结果="已卸", 拒文案="",
        )
    except 忙点泄漏拒卸:
        raise
    except (LookupError, ValueError):
        raise
    except Exception:
        c.rollback()
        raise


# ---------------------------------------------------------------------------
# 读侧：核证 / 列表 / 载界验对拍
# ---------------------------------------------------------------------------

def 核证(c, 父挂载号: str) -> dict:
    """GET /busy/inherit/{父挂载号}：策略世代、计入列表、卸结果、valid 与实时对拍。"""
    m = c.execute("SELECT * FROM 挂载账 WHERE 挂载号=?", (父挂载号,)).fetchone()
    票 = c.execute(
        "SELECT * FROM 子树忙点闭包票 WHERE 父挂载号=? ORDER BY 世代 DESC LIMIT 1",
        (父挂载号,),
    ).fetchone()
    实时 = 实时子树闭包(c, 父挂载号)
    实时计入 = sorted({r["挂载号"] for r in 实时})
    实时哈希, 实时输入 = 集合哈希(实时计入)

    if 票 is None:
        return {
            "父挂载号": 父挂载号,
            "挂载存在": m is not None,
            "策略臂": 策略臂,
            "策略世代": 0,
            "票号": "",
            "计入列表": [],
            "闭包明细": [],
            "集合哈希": 实时哈希,
            "哈希输入": 实时输入,
            "实时闭包": 实时,
            "卸结果": "未试卸",
            "错码": "",
            "拒文案": "",
            "哈希对拍": True,
            "valid": m is not None,
        }

    明细 = [
        dict(r)
        for r in c.execute(
            "SELECT 挂载号,忙点号,层级,占用说明 FROM 子树忙点闭包明细"
            " WHERE 票号=? ORDER BY 挂载号, 忙点号",
            (票["票号"],),
        ).fetchall()
    ]
    票计入 = sorted({r["挂载号"] for r in 明细})
    重算哈希, 重算输入 = 集合哈希(票计入)
    哈希对拍 = 重算哈希 == 票["集合哈希"] and 重算输入 == 票["哈希输入"]
    列表对拍 = 票计入 == (票["计入列表"].split("|") if 票["计入列表"] else [])
    # 闭包臂铁律：拒票必有明细行，放行票必无明细行。
    裁决对拍 = (
        (票["卸结果"] == "拒卸" and len(明细) > 0 and 票["错码"] == 错码)
        or (票["卸结果"] == "已卸" and len(明细) == 0)
    )
    return {
        "父挂载号": 父挂载号,
        "挂载存在": m is not None,
        "策略臂": 策略臂,
        "策略世代": 票["世代"],
        "票号": 票["票号"],
        "计入列表": 票计入,
        "闭包明细": 明细,
        "集合哈希": 票["集合哈希"],
        "哈希输入": 票["哈希输入"],
        "实时闭包": 实时,
        "实时计入": 实时计入,
        "实时集合哈希": 实时哈希,
        "卸结果": 票["卸结果"],
        "错码": 票["错码"],
        "拒文案": 票["拒文案"],
        "哈希对拍": 哈希对拍,
        "列表对拍": 列表对拍,
        "裁决对拍": 裁决对拍,
        "valid": bool(哈希对拍 and 列表对拍 and 裁决对拍),
    }


def 闭包票列表(c) -> list[dict]:
    return [
        dict(r)
        for r in c.execute(
            "SELECT * FROM 子树忙点闭包票 ORDER BY 世代 DESC"
        ).fetchall()
    ]


def 载界验增补(c) -> dict:
    """载界验：闭包票与哈希/裁决全局对拍，抓漏计子忙假卸成。"""
    票 = c.execute("SELECT * FROM 子树忙点闭包票").fetchall()
    issues: list[str] = []
    for t in 票:
        明细 = c.execute(
            "SELECT DISTINCT 挂载号 FROM 子树忙点闭包明细 WHERE 票号=?",
            (t["票号"],),
        ).fetchall()
        计入 = sorted(r["挂载号"] for r in 明细)
        重算哈希, 重算输入 = 集合哈希(计入)
        if 重算哈希 != t["集合哈希"]:
            issues.append(f"{t['票号']} 集合哈希与闭包明细对拍不上")
        if t["卸结果"] == "拒卸" and not 计入:
            issues.append(f"{t['票号']} 拒卸票缺闭包明细行（无集合证据）")
        if t["卸结果"] == "已卸" and 计入:
            issues.append(f"{t['票号']} 漏计子忙却放行卸父（BUSY_LEAK 破闸）")
        if t["卸结果"] == "拒卸" and t["错码"] != 错码:
            issues.append(f"{t['票号']} 拒票错码非 {错码}")
    # 当前态：已卸父挂不得仍挂着占用忙点的后代。
    for t in c.execute("SELECT 挂载号 FROM 挂载账 WHERE 状态='已卸'").fetchall():
        if 实时子树闭包(c, t["挂载号"]):
            issues.append(f"{t['挂载号']} 已卸但子树仍有占用忙点")
    最新 = c.execute(
        "SELECT COALESCE(MAX(世代),0) g, COUNT(*) n FROM 子树忙点闭包票"
    ).fetchone()
    return {
        "策略臂": 策略臂,
        "策略世代": 最新["g"],
        "闭包票数": 最新["n"],
        "issues": issues,
        "valid": not issues,
    }
