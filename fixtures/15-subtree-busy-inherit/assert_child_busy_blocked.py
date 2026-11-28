# -*- coding: utf-8 -*-
"""刀口 15 自动化断言：子树忙点继承（闭包表落行臂）。

跑法（仓库根目录）：
    backend/.venv/bin/python fixtures/15-subtree-busy-inherit/assert_child_busy_blocked.py

覆盖：
  1. 父挂加子挂只占子忙 → 卸父 409 BUSY_LEAK，父挂水位不动（无假成功）
  2. 闭包票/明细落行，计入列表按子挂载号稳定排序，拒文案子号与闭包表排序一致
  3. 集合哈希输入 = 竖线拼接的排序后去重子号
  4. 核证 GET /busy/inherit/{父} 回策略世代/计入列表/卸结果/valid，与闭包明细对拍
  5. 抹闭包表行后再卸（子忙仍在）→ 仍拒且重新落行
  6. 半截卸父注入 → 500 且整体回滚（父仍已挂、无残留票），撤注入后正常卸
  7. 无子忙正例 → 200 已卸，空闭包票为证据
  8. 孙挂忙点同样计入父闭包（多级继承）
  9. 前端藏子挂（请求塞旁路参数）不得放行
 10. 已卸票不得带任何闭包明细行（漏计子忙假卸成 = 破闸）
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

# 隔离数据目录，须在 import app 前定死
数据目录 = Path(tempfile.mkdtemp(prefix="mountbay-t15-assert-"))
os.environ["数据目录"] = str(数据目录)
后端根 = Path(__file__).resolve().parents[2] / "backend"
sys.path.insert(0, str(后端根))

from fastapi.testclient import TestClient  # noqa: E402

from app.db import 连接 as 取连接  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.tip_15_subtree_busy_inherit import 错码, 集合哈希  # noqa: E402

通过 = 0


def 验(cond: bool, 题: str) -> None:
    global 通过
    assert cond, f"断言失败：{题}"
    通过 += 1
    print(f"  ok · {题}")


with TestClient(app) as c:
    print("== 建拓扑：P → C1/C2 → G1 ==")
    ns = c.post("/演示/入册", json={"别名": "t15"}).json()
    P = c.post("/演示/申请挂载", json={
        "名空间键": ns["名空间键"], "源路径": "/s/p", "目标路径": "/mnt/p",
    }).json()["挂载号"]
    C1 = c.post("/演示/申请挂载", json={
        "名空间键": ns["名空间键"], "源路径": "/s/c1", "目标路径": "/mnt/p/c1",
        "父挂载号": P,
    }).json()["挂载号"]
    C2 = c.post("/演示/申请挂载", json={
        "名空间键": ns["名空间键"], "源路径": "/s/c2", "目标路径": "/mnt/p/c2",
        "父挂载号": P,
    }).json()["挂载号"]
    G1 = c.post("/演示/申请挂载", json={
        "名空间键": ns["名空间键"], "源路径": "/s/g1", "目标路径": "/mnt/p/c1/g1",
        "父挂载号": C1,
    }).json()["挂载号"]

    # 非法父子关系必须被挂载账拒
    bad = c.post("/演示/申请挂载", json={
        "名空间键": ns["名空间键"], "源路径": "/x", "目标路径": "/etc/outside",
        "父挂载号": P,
    })
    验(bad.status_code == 400, "子挂目标不在父目标之下 → 挂载账拒绝")

    print("== 1. 只占子忙，卸父必须失败闭 ==")
    b1 = c.post("/演示/占忙点", json={"挂载号": C1, "占用说明": "子忙"}).json()
    r = c.post(f"/mnt/{P}/umount")
    验(r.status_code == 409, f"仅子忙卸父 → 409（实得 {r.status_code}）")
    拒 = r.json()["detail"]
    验(拒["错码"] == 错码, f"错码 {错码}（中文场景英文稳定码）")
    验(拒["计入列表"] == [C1], "差异键含计入列表且为子挂载号")
    验(拒["策略臂"] == "closure_tab", "回策略臂=closure_tab")
    账 = c.get("/挂载账").json()
    父行 = next(m for m in 账 if m["挂载号"] == P)
    验(父行["状态"] == "已挂", "父挂水位不动：无假成功")
    验(C1 in 拒["拒文案"] and 错码 in 拒["拒文案"], "拒文案列计入子号且带错码")

    print("== 2. 核证 GET /busy/inherit/{父} ==")
    v = c.get(f"/busy/inherit/{P}").json()
    验(v["valid"] is True, "核证 valid=true")
    验(v["卸结果"] == "拒卸", "核证卸结果=拒卸")
    验(v["计入列表"] == [C1], "核证计入列表=[C1]")
    验(v["策略世代"] >= 1, "核证回策略世代")
    验(len(v["闭包明细"]) == 1 and v["闭包明细"][0]["忙点号"] == b1["忙点号"],
      "闭包明细落行可逐行点开核证")
    验(v["哈希对拍"] and v["列表对拍"] and v["裁决对拍"], "哈希/列表/裁决三项对拍")

    print("== 3. 多子忙稳定排序 + 哈希输入竖线拼接 ==")
    c.post("/演示/占忙点", json={"挂载号": G1, "占用说明": "孙忙"})
    c.post("/演示/占忙点", json={"挂载号": C2, "占用说明": "次子忙"})
    r = c.post(f"/mnt/{P}/umount")
    拒 = r.json()["detail"]
    期望序列 = sorted({C1, C2, G1})
    验(拒["计入列表"] == 期望序列, "计入列表按子挂载号稳定排序")
    期望输入 = "|".join(期望序列)
    验(拒["哈希输入"] == 期望输入, "哈希输入=排序子号竖线拼接")
    期望哈希, _ = 集合哈希(期望序列)
    验(拒["集合哈希"] == 期望哈希, "集合哈希可独立重算对上")
    # 拒文案子号顺序与闭包表 ORDER BY 挂载号 一致
    文案位置 = [拒["拒文案"].index(x) for x in 期望序列]
    验(文案位置 == sorted(文案位置), "拒文案子号顺序与闭包表排序一致可断言")
    v = c.get(f"/busy/inherit/{P}").json()
    验([m["挂载号"] for m in v["闭包明细"]] == sorted(m["挂载号"] for m in v["闭包明细"]),
      "闭包表明细按子挂载号排序落行")

    print("== 4. 抹闭包后再卸（子忙仍在）→ 仍拒并重落行 ==")
    with 取连接() as db:
        db.execute("DELETE FROM 子树忙点闭包明细")
        db.execute("DELETE FROM 子树忙点闭包票")
        db.commit()
    抹前世代 = v["策略世代"]
    r = c.post(f"/mnt/{P}/umount")
    验(r.status_code == 409 and r.json()["detail"]["错码"] == 错码,
      "抹闭包表后子忙窗口内卸父仍 BUSY_LEAK")
    v2 = c.get(f"/busy/inherit/{P}").json()
    验(v2["策略世代"] == 1 and len(v2["闭包明细"]) == 3,
      "新票重新物化闭包（世代从 1 重排、明细三行）")
    验(v2["计入列表"] == 期望序列, "重落行计入列表仍齐全")

    print("== 5. 半截卸父回滚 ==")
    P2 = c.post("/演示/申请挂载", json={
        "名空间键": ns["名空间键"], "源路径": "/s/p2", "目标路径": "/mnt/p2",
    }).json()["挂载号"]
    c.post("/演练/回滚注入", json={"挂载号": P2})
    r = c.post(f"/mnt/{P2}/umount")
    验(r.status_code == 500, "提交前中断 → 500")
    父2 = next(m for m in c.get("/挂载账").json() if m["挂载号"] == P2)
    验(父2["状态"] == "已挂" and 父2["卸载时"] == "", "半截卸父回滚父挂水位")
    with 取连接() as db:
        残票 = db.execute(
            "SELECT COUNT(*) n FROM 子树忙点闭包票 WHERE 父挂载号=?", (P2,)
        ).fetchone()["n"]
        残明细 = db.execute(
            "SELECT COUNT(*) n FROM 子树忙点闭包明细 d JOIN 子树忙点闭包票 t"
            " ON d.票号=t.票号 WHERE t.父挂载号=?", (P2,)
        ).fetchone()["n"]
    验(残票 == 0 and 残明细 == 0, "回滚后无残留票/明细（物化同票回滚）")
    c.post("/演练/回滚注入", json={"挂载号": P2, "撤": True})
    r = c.post(f"/mnt/{P2}/umount")
    验(r.status_code == 200 and r.json()["状态"] == "已卸", "撤注入后无子忙正常卸成")
    验(r.json()["计入列表"] == [] and r.json()["票"]["明细数"] == 0,
      "放行票闭包为空且有票头证据（非无证据放行）")

    print("== 6. 释放全部子忙后卸父 → 正例 ==")
    for b in c.get("/忙点闸").json():
        if b["状态"] == "占用":
            c.post(f"/busy/{b['忙点号']}/release")
    r = c.post(f"/mnt/{P}/umount")
    验(r.status_code == 200 and r.json()["状态"] == "已卸", "子忙清空后卸父 200")
    v3 = c.get(f"/busy/inherit/{P}").json()
    验(v3["valid"] and v3["卸结果"] == "已卸" and v3["计入列表"] == [],
      "核证放行票 valid 且计入列表空")

    print("== 7. 前端藏子挂冒充无忙，后端必须失败闭 ==")
    P3 = c.post("/演示/申请挂载", json={
        "名空间键": ns["名空间键"], "源路径": "/s/p3", "目标路径": "/mnt/p3",
    }).json()["挂载号"]
    C3 = c.post("/演示/申请挂载", json={
        "名空间键": ns["名空间键"], "源路径": "/s/c3", "目标路径": "/mnt/p3/c3",
        "父挂载号": P3,
    }).json()["挂载号"]
    c.post("/演示/占忙点", json={"挂载号": C3, "占用说明": "被前端藏的子忙"})
    r = c.post(f"/mnt/{P3}/umount", json={"藏子挂": True, "忽略子忙": True, "忙点": []})
    验(r.status_code == 409 and r.json()["detail"]["计入列表"] == [C3],
      "旁路参数藏子挂不得放行，闭包仍按实时账物化")

    print("== 8. 全局铁律：已卸票不得带闭包明细行 ==")
    with 取连接() as db:
        破闸 = db.execute(
            "SELECT COUNT(*) n FROM 子树忙点闭包票 t JOIN 子树忙点闭包明细 d"
            " ON t.票号=d.票号 WHERE t.卸结果='已卸'"
        ).fetchone()["n"]
        拒票缺行 = db.execute(
            "SELECT COUNT(*) n FROM 子树忙点闭包票 t WHERE t.卸结果='拒卸'"
            " AND NOT EXISTS (SELECT 1 FROM 子树忙点闭包明细 d WHERE d.票号=t.票号)"
        ).fetchone()["n"]
    验(破闸 == 0, "无漏计子忙假卸成（已卸票零明细行）")
    验(拒票缺行 == 0, "无无集合证据却宣称拒/放（拒票必有明细行）")

    print("== 9. 载界验同改 ==")
    验v = c.get("/载界验").json()
    验(验v["valid"] is True, "载界验 valid")
    验(验v["忙点继承"]["策略臂"] == "closure_tab", "载界验带策略臂与世代")
    票览 = c.get("/busy/inherit").json()
    验(all("计入列表" in t and "世代" in t and "拒文案" in t for t in 票览),
      "忙点页票一览列计入列表/世代/拒文案")

shutil.rmtree(数据目录, ignore_errors=True)
print(f"\nASSERT CHILD BUSY BLOCKED OK · {通过} 项断言全过 · 数据目录 {数据目录}")
