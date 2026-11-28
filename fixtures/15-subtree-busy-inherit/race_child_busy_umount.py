# -*- coding: utf-8 -*-
"""刀口 15 抢锁脚本：占子忙与卸父并发抢锁，验证忙点窗口内卸父恒失败闭。

跑法（仓库根目录）：
    backend/.venv/bin/python fixtures/15-subtree-busy-inherit/race_child_busy_umount.py

线程模型：真 uvicorn 进程 + http.client 并发请求（每请求独立连接）。
阶段 A：多轮「占 C1 忙点」与「卸 P」同屏障并发，只允许两种结局——
        卸父 409 BUSY_LEAK（父水位不动）或卸父 200 后占忙 400（祖先已卸）。
阶段 B：持住子忙，8 路并发卸父，必须全部 409 且计入列表恒为 [C1]。
"""
from __future__ import annotations

import http.client
import json
import os
import random
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import quote

random.seed(20261128)

后端根 = Path(__file__).resolve().parents[2] / "backend"
venv_py = 后端根 / ".venv" / "bin" / "python"
PY = str(venv_py if venv_py.exists() else sys.executable)
数据目录 = Path(tempfile.mkdtemp(prefix="mountbay-t15-race-"))


def 空闲端口() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


端口 = 空闲端口()
env = dict(os.environ, 数据目录=str(数据目录))
proc = subprocess.Popen(
    [PY, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(端口)],
    cwd=后端根, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
)


def 请求(method: str, path: str, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", 端口, timeout=10)
    data = json.dumps(body) if body is not None else None
    ascii_path = "/".join(quote(seg) for seg in path.split("/"))
    conn.request(method, ascii_path, data, {"Content-Type": "application/json"})
    r = conn.getresponse()
    raw = r.read().decode()
    conn.close()
    try:
        return r.status, json.loads(raw)
    except json.JSONDecodeError:
        return r.status, {"raw": raw}


try:
    # 等启动
    for _ in range(100):
        try:
            s, _ = 请求("GET", "/健康")
            if s == 200:
                break
        except OSError:
            time.sleep(0.1)
    else:
        raise RuntimeError("uvicorn 未就绪\n" + (proc.stdout.read() or ""))
    print(f"uvicorn up on {端口}, 数据目录 {数据目录}")

    ns = 请求("POST", "/演示/入册", {"别名": "race"})[1]
    P = 请求("POST", "/演示/申请挂载", {
        "名空间键": ns["名空间键"], "源路径": "/s/p", "目标路径": "/mnt/p",
    })[1]["挂载号"]
    C1 = 请求("POST", "/演示/申请挂载", {
        "名空间键": ns["名空间键"], "源路径": "/s/c1", "目标路径": "/mnt/p/c1",
        "父挂载号": P,
    })[1]["挂载号"]

    统计 = {"拒": 0, "成": 0, "占忙400": 0, "其他": 0}
    锁 = threading.Lock()

    def 建父子对(序号: int):
        p = 请求("POST", "/演示/申请挂载", {
            "名空间键": ns["名空间键"], "源路径": f"/s/p{序号}", "目标路径": f"/mnt/p{序号}",
        })[1]["挂载号"]
        cid = 请求("POST", "/演示/申请挂载", {
            "名空间键": ns["名空间键"], "源路径": f"/s/c{序号}", "目标路径": f"/mnt/p{序号}/c",
            "父挂载号": p,
        })[1]["挂载号"]
        return p, cid

    P, C1 = 建父子对(0)

    print("== 阶段 A：占子忙 vs 卸父 抢锁窗口 ×12 轮（每轮独立父子对）==")
    for 轮 in range(12):
        屏障 = threading.Barrier(2)
        盒 = {}

        def 占忙():
            屏障.wait()
            time.sleep(random.random() * 0.02)
            盒["占"] = 请求("POST", "/演示/占忙点", {"挂载号": C1, "占用说明": f"race-{轮}"})

        def 卸父():
            屏障.wait()
            time.sleep(random.random() * 0.02)
            盒["卸"] = 请求("POST", f"/mnt/{P}/umount")

        t1, t2 = threading.Thread(target=占忙), threading.Thread(target=卸父)
        t1.start(); t2.start(); t1.join(); t2.join()
        占码, 占体 = 盒["占"]
        卸码, 卸体 = 盒["卸"]

        if 卸码 == 409:
            assert 卸体["detail"]["错码"] == "BUSY_LEAK", 卸体
            assert 卸体["detail"]["计入列表"] == [C1], 卸体
            # 父水位必须不动
            assert 请求("GET", f"/busy/inherit/{P}")[1]["卸结果"] == "拒卸"
            with 锁:
                统计["拒"] += 1
            # 若占忙成功则释放，恢复窗口；占忙失败的边缘态也合法
            if 占码 == 200:
                请求("POST", f"/busy/{占体['忙点号']}/release")
            else:
                with 锁:
                    统计["占忙400"] += 1
        elif 卸码 == 200:
            # 卸父抢先：父已卸，占忙必须因祖先已卸被拒
            assert 占码 == 400, f"卸父成功后占忙应被拒，实得 {占码} {占体}"
            assert 卸体["状态"] == "已卸"
            with 锁:
                统计["成"] += 1
        else:
            统计["其他"] += 1
            raise AssertionError(f"第{轮}轮非法结局 占={占码} 卸={卸码} {卸体}")

        # 下一轮换全新父子对，避免历史票/状态串扰
        P, C1 = 建父子对(轮 + 1)

    assert 统计["拒"] >= 3, f"BUSY_LEAK 拒卸样本不足：{统计}"
    assert 统计["成"] >= 1, f"卸父抢先结局未观察到：{统计}"
    print(f"  阶段A 统计：{统计}")

    print("== 阶段 B：持住子忙，8 路并发卸父必须全拒 ==")
    父行 = next(m for m in 请求("GET", "/挂载账")[1] if m["挂载号"] == P)
    if 父行["状态"] != "已挂":
        # 阶段 A 卸父抢先成功：另建一对父子挂做持窗并发
        P = 请求("POST", "/演示/申请挂载", {
            "名空间键": ns["名空间键"], "源路径": "/s/pb", "目标路径": "/mnt/pb",
        })[1]["挂载号"]
        C1 = 请求("POST", "/演示/申请挂载", {
            "名空间键": ns["名空间键"], "源路径": "/s/cb", "目标路径": "/mnt/pb/cb",
            "父挂载号": P,
        })[1]["挂载号"]
    s, 忙 = 请求("POST", "/演示/占忙点", {"挂载号": C1, "占用说明": "持窗"})
    assert s == 200, (s, 忙)
    结局 = []

    def 并发卸():
        结局.append(请求("POST", f"/mnt/{P}/umount"))

    ts = [threading.Thread(target=并发卸) for _ in range(8)]
    for t in ts: t.start()
    for t in ts: t.join()
    assert len(结局) == 8
    for code, body in 结局:
        assert code == 409, (code, body)
        d = body["detail"]
        assert d["错码"] == "BUSY_LEAK"
        assert d["计入列表"] == [C1]
    print(f"  8/8 并发卸父全 BUSY_LEAK，计入列表恒为 [{C1}]")

    父行 = next(m for m in 请求("GET", "/挂载账")[1] if m["挂载号"] == P)
    assert 父行["状态"] == "已挂", "持窗结束父挂仍为已挂"
    请求("POST", f"/busy/{忙['忙点号']}/release")

    # 释放子忙后正例闭环
    code, body = 请求("POST", f"/mnt/{P}/umount")
    assert code == 200 and body["状态"] == "已卸", (code, body)
    print("  释放子忙后卸父 200（正例闭环）")

    v = 请求("GET", "/载界验")[1]
    assert v["valid"] is True, v
    print(f"  载界验 valid=true，闭包票数={v['忙点继承']['闭包票数']}")

finally:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
    shutil.rmtree(数据目录, ignore_errors=True)

print(f"RACE CHILD BUSY UMOUNT OK · {统计} · 数据目录已清")
