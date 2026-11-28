from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.db import 连接
from app.modules import tip_15_subtree_busy_inherit as 忙点继承

api = APIRouter()


def 此刻() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def 行(r) -> dict:
    return dict(r) if r is not None else {}


class 名空间入(BaseModel):
    别名: str = "演示名空间"
    类型: str = "主机"
    说明: str = ""


class 挂载入(BaseModel):
    名空间键: str
    源路径: str = "/demo/src"
    目标路径: str = "/mnt/demo"
    模式: str = "bind"
    传播: str = "private"
    只读: bool = False
    父挂载号: str = Field(default="", description="可选；填写即申请为该挂的子挂（同名空间、目标须在父目标之下）")


class 传播入(BaseModel):
    传播: str = Field(description="private|shared|slave")


class 忙点入(BaseModel):
    挂载号: str
    占用说明: str = "演示占用"


class 回滚演练入(BaseModel):
    挂载号: str
    撤: bool = False


@api.get("/健康")
def 健康():
    return {"ok": True, "名": "载界"}


@api.get("/总览")
def 总览():
    with 连接() as c:
        ns = c.execute("SELECT COUNT(*) n FROM 名空间册").fetchone()["n"]
        m = c.execute("SELECT COUNT(*) n FROM 挂载账 WHERE 状态='已挂'").fetchone()["n"]
        b = c.execute("SELECT COUNT(*) n FROM 忙点闸 WHERE 状态='占用'").fetchone()["n"]
    return {"名空间数": ns, "已挂数": m, "忙点数": b}


@api.get("/名空间册")
def 名空间列表():
    with 连接() as c:
        rows = c.execute("SELECT * FROM 名空间册 ORDER BY 入册时 DESC").fetchall()
    return [行(r) for r in rows]


@api.post("/演示/入册")
def 演示入册(body: 名空间入 | None = None):
    body = body or 名空间入()
    key = "ns-" + uuid.uuid4().hex[:8]
    with 连接() as c:
        c.execute(
            "INSERT INTO 名空间册(名空间键,别名,类型,说明,入册时) VALUES (?,?,?,?,?)",
            (key, body.别名, body.类型, body.说明, 此刻()),
        )
        c.commit()
        r = c.execute("SELECT * FROM 名空间册 WHERE 名空间键=?", (key,)).fetchone()
    return 行(r)


@api.get("/挂载账")
def 挂载列表():
    with 连接() as c:
        rows = c.execute("SELECT * FROM 挂载账 ORDER BY 申请时 DESC").fetchall()
    return [行(r) for r in rows]


@api.post("/演示/申请挂载")
def 申请挂载(body: 挂载入):
    with 连接() as c:
        ns = c.execute("SELECT 1 FROM 名空间册 WHERE 名空间键=?", (body.名空间键,)).fetchone()
        if not ns:
            raise HTTPException(400, "名空间不存在")
        父号 = body.父挂载号.strip()
        父 = None
        if 父号:
            父 = c.execute("SELECT * FROM 挂载账 WHERE 挂载号=?", (父号,)).fetchone()
            if not 父:
                raise HTTPException(404, "父挂载不存在")
            if 父["状态"] != "已挂":
                raise HTTPException(400, "仅已挂父挂可加子挂")
            if 父["名空间键"] != body.名空间键:
                raise HTTPException(400, "子挂必须与父挂同名空间")
            if not (body.目标路径.rstrip("/") + "/").startswith(父["目标路径"].rstrip("/") + "/"):
                raise HTTPException(400, "子挂目标路径必须位于父挂目标路径之下")
        mid = "mnt-" + uuid.uuid4().hex[:8]
        c.execute(
            """INSERT INTO 挂载账(挂载号,名空间键,源路径,目标路径,模式,传播,状态,只读,申请时,父挂载号)
               VALUES (?,?,?,?,?,?, '已挂', ?, ?, ?)""",
            (
                mid,
                body.名空间键,
                body.源路径,
                body.目标路径,
                body.模式,
                body.传播,
                1 if body.只读 else 0,
                此刻(),
                父号,
            ),
        )
        c.commit()
        r = c.execute("SELECT * FROM 挂载账 WHERE 挂载号=?", (mid,)).fetchone()
    return 行(r)


@api.post("/mnt/{mount_id}/prop")
def 设传播(mount_id: str, body: 传播入):
    if body.传播 not in ("private", "shared", "slave"):
        raise HTTPException(400, "传播须为 private|shared|slave")
    with 连接() as c:
        r = c.execute("SELECT * FROM 挂载账 WHERE 挂载号=?", (mount_id,)).fetchone()
        if not r:
            raise HTTPException(404, "挂载不存在")
        if r["状态"] != "已挂":
            raise HTTPException(400, "仅已挂可改传播")
        c.execute("UPDATE 挂载账 SET 传播=? WHERE 挂载号=?", (body.传播, mount_id))
        c.commit()
        r = c.execute("SELECT * FROM 挂载账 WHERE 挂载号=?", (mount_id,)).fetchone()
    return 行(r)


@api.get("/忙点闸")
def 忙点列表():
    with 连接() as c:
        rows = c.execute("SELECT * FROM 忙点闸 ORDER BY 占用时 DESC").fetchall()
    return [行(r) for r in rows]


@api.post("/演示/占忙点")
def 占忙点(body: 忙点入):
    with 连接() as c:
        # 立即事务：与卸父闸在同一写锁上串行，杜绝占/卸同时读到「父已挂」
        c.execute("BEGIN IMMEDIATE")
        try:
            m = c.execute("SELECT * FROM 挂载账 WHERE 挂载号=?", (body.挂载号,)).fetchone()
            if not m:
                c.rollback()
                raise HTTPException(404, "挂载不存在")
            if m["状态"] != "已挂":
                c.rollback()
                raise HTTPException(400, "仅已挂可占忙点")
            # 祖先已卸则子挂不可再占忙（占子忙与卸父抢锁后的不变量）
            父号 = m["父挂载号"]
            链 = []
            while 父号:
                上行 = c.execute(
                    "SELECT 挂载号,状态,父挂载号 FROM 挂载账 WHERE 挂载号=?", (父号,)
                ).fetchone()
                if 上行 is None:
                    break
                链.append(上行)
                父号 = 上行["父挂载号"]
            断祖 = next((a for a in 链 if a["状态"] != "已挂"), None)
            if 断祖:
                c.rollback()
                raise HTTPException(400, f"祖先挂载 {断祖['挂载号']} 已卸，不可在其子树占忙点")
            bid = "busy-" + uuid.uuid4().hex[:8]
            c.execute(
                "INSERT INTO 忙点闸(忙点号,挂载号,占用说明,状态,占用时) VALUES (?,?,?,'占用',?)",
                (bid, body.挂载号, body.占用说明, 此刻()),
            )
            c.commit()
        except Exception:
            c.rollback()
            raise
        r = c.execute("SELECT * FROM 忙点闸 WHERE 忙点号=?", (bid,)).fetchone()
    return 行(r)


@api.post("/busy/{busy_id}/release")
def 释放忙点(busy_id: str):
    with 连接() as c:
        b = c.execute("SELECT * FROM 忙点闸 WHERE 忙点号=?", (busy_id,)).fetchone()
        if not b:
            raise HTTPException(404, "忙点不存在")
        if b["状态"] != "占用":
            raise HTTPException(400, "已释放")
        c.execute(
            "UPDATE 忙点闸 SET 状态='已释放', 释放时=? WHERE 忙点号=?",
            (此刻(), busy_id),
        )
        c.commit()
        r = c.execute("SELECT * FROM 忙点闸 WHERE 忙点号=?", (busy_id,)).fetchone()
    return 行(r)


# ---------------------------------------------------------------------------
# 刀口 15：子树忙点继承——卸父闸（闭包表落行臂）
# ---------------------------------------------------------------------------

@api.post("/mnt/{mount_id}/umount")
def 卸载(mount_id: str):
    票号 = "tk-" + uuid.uuid4().hex[:12]
    with 连接() as c:
        try:
            r = 忙点继承.卸父闸(c, mount_id, 票号, 此刻())
        except 忙点继承.忙点泄漏拒卸 as e:
            # BUSY_LEAK：闭包票已同票物化并提交，拒绝文案含稳定排序的计入子号
            raise HTTPException(status_code=409, detail=e.证据)
        except 忙点继承.回滚演练中断 as e:
            # 半截卸父：事务已回滚，父挂水位保持已挂
            raise HTTPException(status_code=500, detail={
                "错码": "HALF_UMOUNT_ROLLED_BACK",
                "挂载号": mount_id,
                "说明": str(e),
            })
        except LookupError:
            raise HTTPException(404, "挂载不存在")
        except ValueError as e:
            raise HTTPException(400, str(e))
        out = c.execute("SELECT * FROM 挂载账 WHERE 挂载号=?", (mount_id,)).fetchone()
        票 = c.execute("SELECT * FROM 子树忙点闭包票 WHERE 票号=?", (票号,)).fetchone()
    账 = 行(out)
    账["闭包票号"] = r.票号
    账["策略臂"] = 忙点继承.策略臂
    账["策略世代"] = r.世代
    账["集合哈希"] = r.集合哈希
    账["计入列表"] = r.计入列表
    账["卸结果"] = r.卸结果
    账["票"] = 行(票)
    return 账


@api.get("/busy/inherit/{mount_id}")
def 忙点继承核证(mount_id: str):
    """核证 GET：策略世代、计入列表、卸结果、valid，闭包明细与实时闭包可对拍。"""
    with 连接() as c:
        if not c.execute("SELECT 1 FROM 挂载账 WHERE 挂载号=?", (mount_id,)).fetchone():
            raise HTTPException(404, "挂载不存在")
        return 忙点继承.核证(c, mount_id)


@api.get("/busy/inherit")
def 闭包票一览():
    """忙点页表格：每票的计入列表/世代/拒文案，按世代稳定排序。"""
    with 连接() as c:
        票 = 忙点继承.闭包票列表(c)
        for t in 票:
            t["计入列表"] = t["计入列表"].split("|") if t["计入列表"] else []
    return 票


@api.post("/演练/回滚注入")
def 回滚演练(body: 回滚演练入):
    """半截卸父演练钩子：注入后该挂载在闭包物化、水位改后、提交前中断。"""
    with 连接() as c:
        m = c.execute("SELECT 1 FROM 挂载账 WHERE 挂载号=?", (body.挂载号,)).fetchone()
        if not m:
            raise HTTPException(404, "挂载不存在")
    if body.撤:
        忙点继承.清回滚演练(body.挂载号)
    else:
        忙点继承.置回滚演练(body.挂载号)
    return {"挂载号": body.挂载号, "回滚演练": not body.撤}


@api.get("/载界验")
def 载界验():
    with 连接() as c:
        mounts = [行(r) for r in c.execute("SELECT * FROM 挂载账").fetchall()]
        busy = [行(r) for r in c.execute("SELECT * FROM 忙点闸 WHERE 状态='占用'").fetchall()]
        ns = [行(r) for r in c.execute("SELECT * FROM 名空间册").fetchall()]
        继承 = 忙点继承.载界验增补(c)
    active = [m for m in mounts if m["状态"] == "已挂"]
    issues = []
    for m in active:
        if m["传播"] not in ("private", "shared", "slave"):
            issues.append(f"{m['挂载号']} 传播非法")
    issues.extend(继承["issues"])
    ok = len(ns) >= 1 and len(mounts) >= 1 and not issues
    return {
        "valid": ok,
        "名空间数": len(ns),
        "已挂数": len(active),
        "忙点数": len(busy),
        "忙点继承": 继承,
        "说明": (
            "名空间、挂载与忙点账可对上；子树忙点闭包票与集合哈希对拍一致，"
            "闭包非空卸父必拒（BUSY_LEAK）。"
            if ok else "缺演示链路、传播非法或闭包证据对拍不上"
        ),
        "issues": issues,
    }
