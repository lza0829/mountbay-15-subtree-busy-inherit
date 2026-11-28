import React, { useEffect, useState } from "react";
import { get, post } from "../api.js";

export default function 忙点闸() {
  const [busy, setBusy] = useState([]);
  const [mounts, setMounts] = useState([]);
  const [票览, set票览] = useState([]);
  const [证据, set证据] = useState(null);
  const [msg, setMsg] = useState("");
  const load = async () => {
    setBusy(await get("/忙点闸"));
    setMounts((await get("/挂载账")).filter((m) => m.状态 === "已挂"));
    set票览(await get("/busy/inherit"));
  };
  useEffect(() => { load().catch((e) => setMsg(String(e))); }, []);

  async function 占(挂载号) {
    try {
      await post("/演示/占忙点", { 挂载号, 占用说明: "页面占用" });
      setMsg("已占忙点");
      await load();
    } catch (e) {
      setMsg(String(e));
    }
  }
  async function 试卸(挂载号) {
    try {
      const r = await post(`/mnt/${挂载号}/umount`);
      setMsg(`卸载成功：闭包票 ${r.闭包票号}（世代 ${r.策略世代}，空闭包落行为证）`);
      await load();
    } catch (e) {
      // BUSY_LEAK：后端 detail 含计入列表/世代/拒文案，前端不得藏子挂
      setMsg("卸载被拒（失败闭）：" + String(e));
      await load();
    }
  }
  async function 释(忙点号) {
    await post(`/busy/${忙点号}/release`);
    await load();
  }
  async function 查证据(父挂载号) {
    set证据(await get(`/busy/inherit/${父挂载号}`));
  }

  return (
    <div className="牌">
      <h2>忙点闸 · 子树忙点继承</h2>
      <p>
        子挂忙点计入父挂子树闭包；闭包非空卸父必拒（<b>BUSY_LEAK</b>），
        卸父与闭包表物化同票。拒文案子号按挂载号稳定排序。
      </p>
      {msg && <p className="静">{msg}</p>}

      <h3>已挂（含父子层级）</h3>
      <table className="表">
        <thead><tr><th>挂载号</th><th>父挂载号</th><th>目标</th><th>操作</th></tr></thead>
        <tbody>
          {mounts.map((m) => (
            <tr key={m.挂载号}>
              <td className="path">{m.挂载号}</td>
              <td className="path">{m.父挂载号 || "—"}</td>
              <td className="path">{m.目标路径}</td>
              <td className="行">
                <button onClick={() => 占(m.挂载号)}>占忙点</button>
                <button onClick={() => 试卸(m.挂载号)}>尝试卸载</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <h3>忙点</h3>
      <table className="表">
        <thead><tr><th>忙点号</th><th>挂载号</th><th>状态</th><th>操作</th></tr></thead>
        <tbody>
          {busy.map((b) => (
            <tr key={b.忙点号}>
              <td className="path">{b.忙点号}</td>
              <td className="path">{b.挂载号}</td>
              <td>{b.状态}</td>
              <td>{b.状态 === "占用" && <button onClick={() => 释(b.忙点号)}>释放</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <h3>子树忙点闭包票（计入列表 / 世代 / 拒文案 同屏）</h3>
      <table className="表">
        <thead>
          <tr><th>世代</th><th>父挂载号</th><th>卸结果</th><th>错码</th><th>计入列表（稳定排序）</th><th>集合哈希</th><th>拒文案</th><th>闭包证据</th></tr>
        </thead>
        <tbody>
          {票览.map((t) => (
            <tr key={t.票号} className={t.卸结果 === "拒卸" ? "badrow" : "okrow"}>
              <td>{t.世代}</td>
              <td className="path">{t.父挂载号}</td>
              <td>{t.卸结果}</td>
              <td>{t.错码 || "—"}</td>
              <td className="path">{t.计入列表.length ? t.计入列表.join(", ") : "（空闭包）"}</td>
              <td className="path" title={`哈希输入：${t.哈希输入 || "（空）"}`}>
                {t.集合哈希.slice(0, 18)}…
              </td>
              <td className="path">{t.拒文案 || "—"}</td>
              <td><button onClick={() => 查证据(t.父挂载号)}>点开查闭包证据</button></td>
            </tr>
          ))}
          {!票览.length && (
            <tr><td colSpan={8} className="静">尚无卸父票；对已挂挂载点「尝试卸载」即物化闭包票。</td></tr>
          )}
        </tbody>
      </table>

      {证据 && (
        <div className="证据牌">
          <div className="行">
            <h3>闭包证据 · {证据.父挂载号}</h3>
            <button onClick={() => set证据(null)}>收起</button>
          </div>
          <p className={证据.valid ? "ok" : "bad"}>
            valid={String(证据.valid)} · 策略臂={证据.策略臂} · 策略世代={证据.策略世代} · 卸结果={证据.卸结果}
          </p>
          <p className="静">
            哈希对拍={String(证据.哈希对拍)} · 列表对拍={String(证据.列表对拍)} · 裁决对拍={String(证据.裁决对拍)}
            {" · "}哈希输入（竖线拼接）：{证据.哈希输入 || "（空）"}
          </p>
          <table className="表">
            <thead><tr><th>挂载号</th><th>忙点号</th><th>层级</th><th>占用说明</th></tr></thead>
            <tbody>
              {证据.闭包明细.map((d) => (
                <tr key={d.忙点号}>
                  <td className="path">{d.挂载号}</td>
                  <td className="path">{d.忙点号}</td>
                  <td>{d.层级}</td>
                  <td>{d.占用说明}</td>
                </tr>
              ))}
              {!证据.闭包明细.length && <tr><td colSpan={4} className="静">空闭包：子树无占用忙点，放行有据。</td></tr>}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
