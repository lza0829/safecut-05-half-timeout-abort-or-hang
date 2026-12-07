/** 接口结果收人话，禁止页面直接吐原始 JSON。 */
export function formatResult(x) {
  if (x == null) return "";
  if (typeof x === "string") return x;
  if (typeof x !== "object") return String(x);
  if (Array.isArray(x)) return `共 ${x.length} 条`;
  const parts = [];
  if (x.结果) parts.push(String(x.结果));
  if (x.说明) parts.push(String(x.说明));
  if (x.指令号 != null) parts.push(`指令 ${x.指令号}`);
  if (x.中点 != null) parts.push(`中点 ${x.中点}`);
  if (x.窗长秒 != null) parts.push(`窗 ${x.窗长秒}s`);
  if (x.对齐 != null) parts.push(x.对齐 ? "合缝" : "撕裂");
  if (x.轴数 != null) parts.push(`轴 ${x.轴数}`);
  if (x.未完指令 != null) parts.push(`未完令 ${x.未完指令}`);
  if (x.晾置中 != null) parts.push(`晾置中 ${x.晾置中}`);
  if (x.到窗中止 != null) parts.push(`到窗中止 ${x.到窗中止}`);
  if (x.急停 != null) parts.push(x.急停 ? "急停中" : "急停松开");
  if (x.soft_limit) parts.push(`软限 ${x.soft_limit}`);
  if (x.speed_cap) parts.push(`限速 ${x.speed_cap}`);
  if (x.engaged != null) parts.push(x.engaged ? `急停·${x.reason || ""}` : "急停松开");
  if (parts.length) return parts.join(" · ");
  return Object.keys(x)
    .map((k) => `${k} ${x[k]}`)
    .join(" · ");
}

export function axisLabel(a) {
  if (!a) return "";
  return `${a.id} ${a.name} · 角 ${Number(a.pos).toFixed(1)} · 软限[${a.soft_min},${a.soft_max}] · 限速 ${a.vel_limit} · ${stateZh(a.state)}`;
}

export function stateZh(s) {
  return ({ idle: "空闲", moving: "运动中", held: "冻结", estop: "急停切断" }[s] || s);
}

export function cmdStatusZh(s) {
  return ({
    queued: "排队", running: "在途", held: "冻结", cut: "急停切断", done: "已完成", aborted: "已中止",
  }[s] || s);
}

export function hangModeZh(m) {
  return ({ abort: "到窗即中止", hold: "到窗仍挂起" }[m] || m || "-");
}

export function halfPhaseZh(p) {
  return ({ mid: "中点晾置", committed: "已收口", aborted: "已回退", timeout: "到窗中止" }[p] || p);
}

export function eventKindZh(k) {
  return ({
    seed: "种子", policy: "限幅钉", policy_hang: "晾置规", interlock: "互锁",
    estop: "急停", recover: "恢复", reject: "拒发", jog: "点动", goto: "到位",
    half: "半截", half_timeout: "到窗", segment: "轨迹段",
  }[k] || k);
}

export function cmdLabel(c) {
  if (!c) return "";
  return `#${c.id} ${c.axis_id} ${c.kind} → ${c.target ?? "-"} @${c.speed ?? "-"} · ${cmdStatusZh(c.status)}${c.note ? " · " + c.note : ""}`;
}
