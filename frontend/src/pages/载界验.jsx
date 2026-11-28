import React, { useEffect, useState } from "react";
import { get } from "../api.js";

export default function 载界验() {
  const [v, setV] = useState(null);
  const [err, setErr] = useState("");
  const load = () => get("/载界验").then(setV).catch((e) => setErr(String(e)));
  useEffect(() => { load(); }, []);
  return (
    <div className="牌">
      <h2>载界验</h2>
      <p>核对名空间、挂载、忙点账与子树忙点闭包票是否自洽。</p>
      <div className="行"><button onClick={load}>重新核对</button></div>
      {err && <p className="bad">{err}</p>}
      {v && (
        <>
          <p className={v.valid ? "ok" : "bad"}>{v.valid ? "通过" : "未过"} · {v.说明}</p>
          <div className="格网">
            <div className="格"><span className="静">名空间</span><b>{v.名空间数}</b></div>
            <div className="格"><span className="静">已挂</span><b>{v.已挂数}</b></div>
            <div className="格"><span className="静">忙点</span><b>{v.忙点数}</b></div>
          </div>
          {v.忙点继承 && (
            <div className="证据牌">
              <h3>忙点继承对拍（刀口 15）</h3>
              <p className={v.忙点继承.valid ? "ok" : "bad"}>
                策略臂={v.忙点继承.策略臂} · 策略世代={v.忙点继承.策略世代} ·
                闭包票数={v.忙点继承.闭包票数} · valid={String(v.忙点继承.valid)}
              </p>
              {v.忙点继承.issues.length > 0 && (
                <ul className="bad">{v.忙点继承.issues.map((x, i) => <li key={i}>{x}</li>)}</ul>
              )}
            </div>
          )}
          {v.issues.length > 0 && (
            <ul className="bad">{v.issues.map((x, i) => <li key={i}>{x}</li>)}</ul>
          )}
        </>
      )}
    </div>
  );
}
