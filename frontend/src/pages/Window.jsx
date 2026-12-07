import React, { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { formatResult, hangModeZh, halfPhaseZh, cmdStatusZh } from "../format";

function fmtRemain(ms) {
  if (ms == null) return "-";
  if (ms <= 0) return "已到窗";
  return `${(ms / 1000).toFixed(1)}s`;
}

export default function Window() {
  const [policy, setPolicy] = useState(null);
  const [mode, setMode] = useState("hold");
  const [windowSec, setWindowSec] = useState(8);
  const [list, setList] = useState([]);
  const [axes, setAxes] = useState([]);
  const [axisId, setAxisId] = useState("J3");
  const [target, setTarget] = useState(120);
  const [msg, setMsg] = useState("");
  const [bad, setBad] = useState(false);
  const localBase = useRef(Date.now());

  const load = async () => {
    localBase.current = Date.now();
    const [p, hs, ax] = await Promise.all([api.hangPolicy(), api.halfList(), api.axes()]);
    setPolicy(p);
    setList(hs);
    setAxes(ax);
  };

  useEffect(() => {
    load();
    const t = setInterval(load, 1000);
    return () => clearInterval(t);
  }, []);

  const say = (r) => {
    setMsg(formatResult(r));
    setBad(String(r.结果 || "").includes("拒") || String(r.结果 || "").includes("失败"));
    load();
  };

  const active = list.find((h) => h.phase === "mid");
  const remainMs = active && active.deadline_ts != null
    ? Number(active.deadline_ts) * 1000 - (Date.now() - localBase.current)
    : null;

  const savePolicy = async () => {
    const r = await api.setHangPolicy({ timeout_mode: mode, window_seconds: Number(windowSec) });
    say(r);
  };

  const startHalf = async () => {
    say(await api.halfStart({ axis_id: axisId, target: Number(target) }));
  };

  return (
    <div className="page">
      <h2>时窗页</h2>
      <p className="sub">
        晾置规的唯一权威口：腕滚拉到中点晾置（hang-mid），到窗怎么办只听这里。
        拨到「到窗即中止」，超窗后必须呈可核中止、收口必败；拨到「到窗仍挂起」，超窗后人手仍可收口。
      </p>

      <div className="panel">
        <h3 style={{ margin: "0 0 10px" }}>晾置规口（同拍只许一种）</h3>
        <div className="row">
          <label>到窗处置</label>
          <select value={mode} onChange={(e) => setMode(e.target.value)}>
            <option value="abort">到窗即中止</option>
            <option value="hold">到窗仍挂起</option>
          </select>
          <label>窗长（秒，1–3600）</label>
          <input type="number" min={1} max={3600} step={1} value={windowSec}
                 onChange={(e) => setWindowSec(e.target.value)} style={{ minWidth: 100 }} />
          <button type="button" onClick={savePolicy}>拨规并落账</button>
        </div>
        <p className="sub" style={{ margin: "6px 0 0" }}>
          当前生效：{policy ? `${hangModeZh(policy.timeout_mode)} · 窗 ${policy.window_seconds}s` : "…"}
          （规口只对新起的半截生效，不追改在晾的账）
        </p>
      </div>

      <div className="panel">
        <h3 style={{ margin: "0 0 10px" }}>晾置主袋</h3>
        <div className="row">
          <label>轴</label>
          <select value={axisId} onChange={(e) => setAxisId(e.target.value)}>
            {axes.map((a) => <option key={a.id} value={a.id}>{a.id} {a.name}</option>)}
          </select>
          <label>收口目标角</label>
          <input type="number" value={target} onChange={(e) => setTarget(e.target.value)} style={{ minWidth: 100 }} />
          <button type="button" onClick={startHalf}>起 hang-mid（抄号与中点角）</button>
          <button type="button" className="ghost"
                  onClick={async () => say(await api.halfFinish(true))}>收口到位</button>
          <button type="button" className="danger"
                  onClick={async () => say(await api.halfFinish(false))}>回退中止</button>
        </div>
        {active && (
          <p className="sub" style={{ margin: "8px 0" }}>
            在晾：指令 <strong>#{active.command_id}</strong> · 轴 {active.axis_id} · 中点角{" "}
            <strong>{Number(active.mid_pos).toFixed(1)}°</strong> · {active.晾置规} ·{" "}
            {active.已到窗 ? "已到窗" : `剩余 ${fmtRemain(remainMs)}`} · 收口口{" "}
            {active.可收口 ? "开" : "封"}
          </p>
        )}
        <table>
          <thead>
            <tr><th>半截号</th><th>指令号</th><th>轴</th><th>中点角</th><th>规口</th><th>窗长</th><th>阶段</th><th>指令态</th><th>到窗</th><th>可收口</th><th>说明</th></tr>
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
