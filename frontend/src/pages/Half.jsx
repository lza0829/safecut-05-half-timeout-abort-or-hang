import React, { useEffect, useState } from "react";
import { api } from "../api";
import { formatResult, hangModeZh, halfPhaseZh, cmdStatusZh } from "../format";

export default function Half() {
  const [axes, setAxes] = useState([]);
  const [axisId, setAxisId] = useState("J3");
  const [target, setTarget] = useState(100);
  const [list, setList] = useState([]);
  const [policy, setPolicy] = useState(null);
  const [msg, setMsg] = useState("");
  const [bad, setBad] = useState(false);
  const load = () => { api.halfList().then(setList); api.hangPolicy().then(setPolicy); };
  useEffect(() => {
    api.axes().then((a) => setAxes(a));
    load();
    const t = setInterval(load, 1500);
    return () => clearInterval(t);
  }, []);
  const say = (r) => {
    setMsg(formatResult(r));
    setBad(String(r.结果 || "").includes("拒") || String(r.结果 || "").includes("失败"));
    load();
  };
  return (
    <div className="page">
      <h2>半截令</h2>
      <p className="sub">
        运动走到中点挂起。收口继续到位，或回退中止，轴角与指令状态一起变。
        到窗怎么处置只听时窗页的晾置规口；此页旁读，不改规。
      </p>
      <div className="panel">
        <p className="sub" style={{ margin: "0 0 8px" }}>
          当前晾置规（只读，去时窗页拨）：{policy ? `${hangModeZh(policy.timeout_mode)} · 窗 ${policy.window_seconds}s` : "…"}
        </p>
        <div className="row">
          <label>轴</label>
          <select value={axisId} onChange={(e) => setAxisId(e.target.value)}>
            {axes.map((a) => <option key={a.id} value={a.id}>{a.id}</option>)}
          </select>
          <label>目标</label>
          <input value={target} onChange={(e) => setTarget(e.target.value)} />
          <button type="button" onClick={async () => say(await api.halfStart({ axis_id: axisId, target: Number(target) }))}>起半截</button>
          <button type="button" className="ghost" onClick={async () => say(await api.halfFinish(true))}>收口</button>
          <button type="button" className="danger" onClick={async () => say(await api.halfFinish(false))}>回退</button>
        </div>
        <table>
          <thead>
            <tr><th>号</th><th>指令</th><th>轴</th><th>中点角</th><th>规口</th><th>窗长</th><th>阶段</th><th>指令态</th><th>到窗</th><th>可收口</th><th>说明</th></tr>
          </thead>
          <tbody>
            {list.map((h) => (
              <tr key={h.id} className={h.phase === "timeout" ? "row-danger" : h.已到窗 ? "row-warn" : ""}>
                <td>{h.id}</td>
                <td>#{h.command_id}</td>
                <td>{h.axis_id || "-"}</td>
                <td>{h.mid_pos != null ? Number(h.mid_pos).toFixed(1) : "-"}</td>
                <td>{hangModeZh(h.timeout_mode)}</td>
                <td>{h.window_seconds != null ? `${h.window_seconds}s` : "-"}</td>
                <td>{halfPhaseZh(h.phase)}</td>
                <td>{cmdStatusZh(h.指令状态)}</td>
                <td>{h.已到窗 ? "已到窗" : "未到窗"}</td>
                <td>{h.phase === "mid" ? (h.可收口 ? "可" : "封") : "-"}</td>
                <td>{h.note}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {msg && <div className={"flash" + (bad ? " bad" : "")}>{msg}</div>}
      </div>
    </div>
  );
}
