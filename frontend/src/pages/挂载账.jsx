import React, { useEffect, useState } from "react";
import { get, post } from "../api.js";

export default function 挂载账() {
  const [rows, setRows] = useState([]);
  const [ns, setNs] = useState([]);
  const [父号, set父号] = useState("");
  const [err, setErr] = useState("");
  const load = async () => {
    setNs(await get("/名空间册"));
    setRows(await get("/挂载账"));
  };
  useEffect(() => { load().catch((e) => setErr(String(e))); }, []);

  async function 申请() {
    try {
      let list = ns;
      if (!list.length) {
        const n = await post("/演示/入册", { 别名: "自动名空间" });
        list = [n];
        setNs(list);
      }
      const 父挂 = rows.find((m) => m.挂载号 === 父号 && m.状态 === "已挂");
      const body = {
        名空间键: list[0].名空间键,
        源路径: 父挂 ? "/var/demo/child" : "/var/demo",
        目标路径: 父挂 ? `${父挂.目标路径.replace(/\/$/, "")}/child-${rows.length}` : "/mnt/demo",
        传播: "private",
      };
      if (父挂) body.父挂载号 = 父挂.挂载号;
      await post("/演示/申请挂载", body);
      setErr("");
      await load();
    } catch (e) {
      setErr(String(e));
    }
  }

  return (
    <div className="牌">
      <h2>挂载账</h2>
      <p>源路径绑定到目标路径；状态为已挂 / 已卸。子挂须与父挂同名空间、目标位于父目标之下。</p>
      <div className="行">
        <label>
          父挂载（可选）：
          <select value={父号} onChange={(e) => set父号(e.target.value)}>
            <option value="">无（顶层挂）</option>
            {rows.filter((m) => m.状态 === "已挂").map((m) => (
              <option key={m.挂载号} value={m.挂载号}>{m.挂载号} · {m.目标路径}</option>
            ))}
          </select>
        </label>
        <button className="主钮" onClick={申请}>申请演示挂载</button>
      </div>
      {err && <p className="bad">{err}</p>}
      <table className="表">
        <thead><tr><th>挂载号</th><th>父挂载号</th><th>名空间</th><th>源</th><th>目标</th><th>传播</th><th>状态</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.挂载号}>
              <td className="path">{r.挂载号}</td>
              <td className="path">{r.父挂载号 || "—"}</td>
              <td className="path">{r.名空间键}</td>
              <td className="path">{r.源路径}</td>
              <td className="path">{r.目标路径}</td>
              <td>{r.传播}</td>
              <td>{r.状态}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
