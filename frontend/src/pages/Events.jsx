import React, { useEffect, useState } from "react";
import { api } from "../api";
import { eventKindZh } from "../format";

export default function Events() {
  const [list, setList] = useState([]);
  useEffect(() => { api.events().then(setList); }, []);
  return (
    <div className="page">
      <h2>事记卷</h2>
      <p className="sub">
        按时间倒序（新在上）。到窗事件类为「到窗」，人手收口/回退类为「半截」，两类条目与文案分开，急停另列「急停」，互不冒充。
      </p>
      <div className="panel">
        <table>
          <thead><tr><th>时间</th><th>类</th><th>详情</th></tr></thead>
          <tbody>
            {list.map((e) => (
              <tr key={e.id} className={e.kind === "half_timeout" ? "row-danger" : e.kind === "half" ? "row-warn" : ""}>
                <td>{e.at}</td><td>{eventKindZh(e.kind)}</td><td>{e.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
