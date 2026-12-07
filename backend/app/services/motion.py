from __future__ import annotations
import math
import time

from app.db import db, rows, one, log

# 晾置规两档。同拍只许一种，由 hang_policy 单例钉死。
HANG_ABORT = "abort"   # 到窗即中止：到窗后呈可核中止，收口必败
HANG_HOLD = "hold"     # 到窗仍挂起：到窗后保持挂起，人手仍可收口
HANG_MODES = {HANG_ABORT, HANG_HOLD}
MODE_ZH = {HANG_ABORT: "到窗即中止", HANG_HOLD: "到窗仍挂起"}
MIN_WINDOW = 1.0
MAX_WINDOW = 3600.0


def _now() -> float:
    return time.time()


def _policy(con):
    return one(con, "SELECT * FROM policy WHERE id=1")


def _hang_policy(con):
    return one(con, "SELECT * FROM hang_policy WHERE id=1")


def _estop(con):
    return one(con, "SELECT * FROM estop WHERE id=1")


def _interlocks_ok(con) -> bool:
    p = _policy(con)
    if not p or not p["require_interlock"]:
        return True
    open_ones = rows(con, "SELECT * FROM interlocks WHERE closed=0")
    return len(open_ones) == 0


def _expire_hangs(con):
    """到窗判定的唯一权威入口。

    惰性执行：任何读半截、读指令、读轴、收口或合缝动作进来都先过一遍。
    到窗事实落库后，刷新页面、冷加载重进都改不了。
    急停冻结/切断的在途令不进时窗袋——到窗与急停必须分袋验收。
    """
    now = _now()
    due = []
    for h in rows(con, "SELECT * FROM half_cut WHERE phase='mid'"):
        cmd = one(con, "SELECT * FROM commands WHERE id=?", (h["command_id"],))
        if cmd and cmd["status"] in ("held", "cut"):
            continue
        # hold 档到窗后行仍留 mid：已钉过 expired_hold 的不得重复落事记
        if h["timeout_state"] == "expired_hold":
            continue
        if h["deadline_ts"] is not None and now >= float(h["deadline_ts"]):
            due.append((h, cmd))
    for h, cmd in due:
        window = float(h["window_seconds"] or 0)
        if h["timeout_mode"] == HANG_ABORT:
            ax_id = h["axis_id"] or (cmd["axis_id"] if cmd else "")
            if ax_id:
                con.execute("UPDATE axes SET state='idle' WHERE id=?", (ax_id,))
            if cmd:
                con.execute(
                    "UPDATE commands SET status='aborted', note='到窗自动中止' WHERE id=?",
                    (cmd["id"],),
                )
            con.execute(
                "UPDATE half_cut SET phase='timeout', timeout_state='aborted', note=? WHERE id=?",
                (f"晾置超窗 {window:g}s，到窗自动中止，收口口已封", h["id"]),
            )
            log(
                con,
                "half_timeout",
                f"半截 #{h['command_id']} 晾置到窗自动中止（窗 {window:g}s），再点收口必败",
            )
        else:
            # 到窗仍挂起：phase 保持 mid，只钉到窗态，等人手
            con.execute(
                "UPDATE half_cut SET timeout_state='expired_hold', note=? WHERE id=?",
                (f"晾置超窗 {window:g}s，规口为仍挂起，等人手收口或回退", h["id"]),
            )
            log(
                con,
                "half_timeout",
                f"半截 #{h['command_id']} 晾置到窗仍挂起（窗 {window:g}s），等人手处置",
            )
    return due


def _hung_axis_ids(con) -> set[str]:
    """此刻仍晾在中点的轴。旁轴不在此集合内，不得被误伤。"""
    return {h["axis_id"] for h in rows(con, "SELECT DISTINCT axis_id FROM half_cut WHERE phase='mid'") if h["axis_id"]}


def list_axes():
    with db() as con:
        _expire_hangs(con)
        return rows(con, "SELECT * FROM axes ORDER BY id")


def list_commands():
    with db() as con:
        _expire_hangs(con)
        return rows(con, "SELECT * FROM commands ORDER BY id DESC LIMIT 80")


def list_segments():
    with db() as con:
        return rows(con, "SELECT * FROM segments ORDER BY id DESC LIMIT 40")


def get_policy():
    with db() as con:
        return _policy(con)


def set_policy(soft_limit: str, speed_cap: str, estop_clears_queue: bool, require_interlock: bool):
    with db() as con:
        con.execute(
            "UPDATE policy SET soft_limit=?, speed_cap=?, estop_clears_queue=?, require_interlock=? WHERE id=1",
            (soft_limit, speed_cap, 1 if estop_clears_queue else 0, 1 if require_interlock else 0),
        )
        log(con, "policy", f"限幅钉 soft={soft_limit} speed={speed_cap} 清队={estop_clears_queue} 互锁={require_interlock}")
        return {"结果": "已保存", "说明": "限幅钉已更新"}


def get_hang_policy():
    with db() as con:
        _expire_hangs(con)
        p = _hang_policy(con)
        return {
            "timeout_mode": p["timeout_mode"],
            "window_seconds": p["window_seconds"],
            "晾置规": MODE_ZH[p["timeout_mode"]],
            "窗长秒": p["window_seconds"],
        }


def set_hang_policy(timeout_mode: str, window_seconds):
    if timeout_mode not in HANG_MODES:
        return {"结果": "拒存", "说明": "晾置规只认到窗即中止或到窗仍挂起"}
    try:
        window = float(window_seconds)
    except (TypeError, ValueError):
        return {"结果": "拒存", "说明": "窗长必须是秒数"}
    if not math.isfinite(window) or window < MIN_WINDOW or window > MAX_WINDOW:
        return {"结果": "拒存", "说明": f"窗长须在 {MIN_WINDOW:g}s 到 {MAX_WINDOW:g}s 之间，且必须是有限值"}
    with db() as con:
        con.execute(
            "UPDATE hang_policy SET timeout_mode=?, window_seconds=? WHERE id=1",
            (timeout_mode, window),
        )
        log(con, "policy_hang", f"晾置规拨为 {MODE_ZH[timeout_mode]}，窗长 {window:g}s（只对新起的半截生效）")
        return {"结果": "晾置规已存", "说明": f"{MODE_ZH[timeout_mode]} · 窗 {window:g}s"}


def list_interlocks():
    with db() as con:
        return rows(con, "SELECT * FROM interlocks ORDER BY id")


def set_interlock(iid: str, closed: bool):
    with db() as con:
        con.execute("UPDATE interlocks SET closed=? WHERE id=?", (1 if closed else 0, iid))
        log(con, "interlock", f"{iid} → {'合' if closed else '开'}")
        return {"结果": "互锁已改", "说明": f"{iid} 现为{'闭合' if closed else '断开'}"}


def get_estop():
    with db() as con:
        return _estop(con)


def engage_estop(reason: str = "手动急停"):
    with db() as con:
        p = _policy(con)
        con.execute("UPDATE estop SET engaged=1, reason=? WHERE id=1", (reason,))
        con.execute("UPDATE axes SET state='estop'")
        cut = 0
        if p and p["estop_clears_queue"]:
            cur = con.execute(
                "UPDATE commands SET status='cut', note='急停切断' WHERE status IN ('queued','running')"
            )
            cut = cur.rowcount
        else:
            con.execute(
                "UPDATE commands SET status='held', note='急停冻结' WHERE status IN ('queued','running')"
            )
        log(con, "estop", f"急停按下 · {reason} · 影响指令 {cut if p and p['estop_clears_queue'] else '冻结在途'}")
        return {"结果": "急停已按下", "说明": reason}


def clear_estop():
    with db() as con:
        e = _estop(con)
        if not e or not e["engaged"]:
            return {"结果": "无需恢复", "说明": "急停柱本来就松开"}
        if not _interlocks_ok(con):
            return {"结果": "拒恢复", "说明": "互锁环未全部闭合，恢复钥打不开"}
        con.execute("UPDATE estop SET engaged=0, reason='' WHERE id=1")
        con.execute("UPDATE axes SET state='idle' WHERE state='estop'")
        # 解冻急停冻结的在途令：半截令回到在途晾置，排队令回到排队；
        # 被急停切断（cut）的不复活。半截在晾的轴重新挂回冻结灯。
        con.execute("UPDATE commands SET status='running', note='半截在途晾置' WHERE status='held' AND kind='half'")
        con.execute("UPDATE commands SET status='queued', note='' WHERE status='held'")
        hung = rows(con, "SELECT DISTINCT axis_id FROM half_cut WHERE phase='mid'")
        for h in hung:
            if h["axis_id"]:
                con.execute("UPDATE axes SET state='held' WHERE id=?", (h["axis_id"],))
        log(con, "recover", "急停松开，轴回空闲，冻结在途令已解冻")
        return {"结果": "已恢复", "说明": "急停柱松开，冻结在途令已解冻，半截晾置可续收口"}


def enqueue_jog(axis_id: str, delta: float, speed: float | None = None):
    with db() as con:
        _expire_hangs(con)
        ax = one(con, "SELECT * FROM axes WHERE id=?", (axis_id,))
        if not ax:
            return {"结果": "失败", "说明": "轴不存在"}
        if axis_id in _hung_axis_ids(con):
            return {"结果": "拒动", "说明": f"{axis_id} 有半截晾在中点，先收口或回退，旁轴照走"}
        e = _estop(con)
        if e and e["engaged"]:
            return {"结果": "拒动", "说明": "急停柱按下，点动手失效"}
        if not _interlocks_ok(con):
            return {"结果": "拒动", "说明": "互锁环未合，禁止点动"}
        p = _policy(con)
        target = ax["pos"] + delta
        note = ""
        if p["soft_limit"] == "reject" and (target < ax["soft_min"] or target > ax["soft_max"]):
            log(con, "reject", f"{axis_id} 点动越软限拒发")
            return {"结果": "拒发", "说明": f"目标 {target:.1f} 越出软限 [{ax['soft_min']},{ax['soft_max']}]"}
        if p["soft_limit"] == "clamp":
            clamped = min(max(target, ax["soft_min"]), ax["soft_max"])
            if clamped != target:
                note = f"软限夹到 {clamped:.1f}"
                target = clamped
        spd = speed if speed is not None else ax["vel_limit"]
        if p["speed_cap"] == "cap" and spd > ax["vel_limit"]:
            spd = ax["vel_limit"]
            note = (note + " · " if note else "") + f"限速帽 {spd}"
        if p["speed_cap"] == "reject" and speed is not None and speed > ax["vel_limit"]:
            return {"结果": "拒发", "说明": f"速度 {speed} 超过轴限速 {ax['vel_limit']}"}
        cur = con.execute(
            "INSERT INTO commands(axis_id, kind, target, speed, status, note) VALUES (?,?,?,?, 'running', ?)",
            (axis_id, "jog", target, spd, note),
        )
        cid = cur.lastrowid
        con.execute("UPDATE axes SET pos=?, state='moving' WHERE id=?", (target, axis_id))
        con.execute("UPDATE commands SET status='done' WHERE id=?", (cid,))
        con.execute("UPDATE axes SET state='idle' WHERE id=?", (axis_id,))
        log(con, "jog", f"{axis_id} → {target:.1f} @ {spd}")
        return {"结果": "点动完成", "说明": f"{axis_id} 到 {target:.1f}" + (f"（{note}）" if note else ""), "指令号": cid}


def enqueue_goto(axis_id: str, target: float, speed: float | None = None):
    with db() as con:
        _expire_hangs(con)
        ax = one(con, "SELECT * FROM axes WHERE id=?", (axis_id,))
        if not ax:
            return {"结果": "失败", "说明": "轴不存在"}
        if axis_id in _hung_axis_ids(con):
            return {"结果": "拒动", "说明": f"{axis_id} 有半截晾在中点，先收口或回退，旁轴照走"}
        e = _estop(con)
        if e and e["engaged"]:
            return {"结果": "拒动", "说明": "急停柱按下"}
        if not _interlocks_ok(con):
            return {"结果": "拒动", "说明": "互锁环未合"}
        p = _policy(con)
        note = ""
        t = target
        if p["soft_limit"] == "reject" and (t < ax["soft_min"] or t > ax["soft_max"]):
            return {"结果": "拒发", "说明": "到位目标越软限"}
        if p["soft_limit"] == "clamp":
            t = min(max(t, ax["soft_min"]), ax["soft_max"])
            if t != target:
                note = f"软限夹到 {t:.1f}"
        spd = speed if speed is not None else ax["vel_limit"]
        if p["speed_cap"] == "cap" and spd > ax["vel_limit"]:
            spd = ax["vel_limit"]
            note = (note + " · " if note else "") + f"限速帽 {spd}"
        if p["speed_cap"] == "reject" and speed is not None and speed > ax["vel_limit"]:
            return {"结果": "拒发", "说明": "速度超轴限"}
        cur = con.execute(
            "INSERT INTO commands(axis_id, kind, target, speed, status, note) VALUES (?,?,?,?, 'done', ?)",
            (axis_id, "goto", t, spd, note),
        )
        con.execute("UPDATE axes SET pos=?, state='idle' WHERE id=?", (t, axis_id))
        log(con, "goto", f"{axis_id} goto {t:.1f}")
        return {"结果": "到位完成", "说明": f"{axis_id} → {t:.1f}", "指令号": cur.lastrowid}


def start_half(axis_id: str, target: float):
    with db() as con:
        _expire_hangs(con)
        ax = one(con, "SELECT * FROM axes WHERE id=?", (axis_id,))
        if not ax:
            return {"结果": "失败", "说明": "轴不存在"}
        e = _estop(con)
        if e and e["engaged"]:
            return {"结果": "拒动", "说明": "急停中"}
        if not _interlocks_ok(con):
            return {"结果": "拒动", "说明": "互锁未合"}
        # 同拍只许一种晾置：已有半截晾在中点，先收口/回退再起新的
        if rows(con, "SELECT 1 AS x FROM half_cut WHERE phase='mid' LIMIT 1"):
            return {"结果": "拒起", "说明": "已有半截晾在中点，先收口或回退再起新的"}
        hp = _hang_policy(con)
        mode = hp["timeout_mode"]
        window = float(hp["window_seconds"])
        mid = (ax["pos"] + target) / 2.0
        deadline = _now() + window
        cur = con.execute(
            "INSERT INTO commands(axis_id, kind, target, speed, status, note) VALUES (?,?,?,?, 'running', '半截在途晾置')",
            (axis_id, "half", target, ax["vel_limit"]),
        )
        cid = cur.lastrowid
        # 晾置是挂起不是运动：轴态灯进冻结，杜绝长期运动中假态
        con.execute("UPDATE axes SET pos=?, state='held' WHERE id=?", (mid, axis_id))
        con.execute(
            """INSERT INTO half_cut(command_id, phase, note, axis_id, mid_pos, window_seconds,
                                     deadline_ts, timeout_mode, timeout_state)
               VALUES (?,?,?,?,?,?,?,?,'')""",
            (cid, "mid", f"已到中点 {mid:.1f}，晾置规：{MODE_ZH[mode]}，窗 {window:g}s",
             axis_id, mid, window, deadline, mode),
        )
        log(con, "half", f"{axis_id} 半截令 #{cid} 起晾中点 {mid:.1f}（窗 {window:g}s · {MODE_ZH[mode]}）")
        return {
            "结果": "半截挂起",
            "说明": f"指令 {cid} 在中点 {mid:.1f} · {MODE_ZH[mode]} · 窗 {window:g}s",
            "指令号": cid,
            "中点": mid,
            "窗长秒": window,
            "到窗时刻": deadline,
            "晾置规": MODE_ZH[mode],
        }


def finish_half(commit: bool):
    with db() as con:
        _expire_hangs(con)
        h = one(con, "SELECT * FROM half_cut ORDER BY id DESC LIMIT 1")
        if not h:
            return {"结果": "无半截", "说明": "没有半截令"}
        if h["phase"] == "timeout" and h["timeout_state"] == "aborted":
            # 到窗即中止档：收口口封死，再点必须失败，不得成功到位
            return {"结果": "拒收口", "说明": f"指令 {h['command_id']} 已到窗自动中止，收口口已封"}
        if h["phase"] != "mid":
            return {"结果": "无半截", "说明": "没有待收口的半截令"}
        cmd = one(con, "SELECT * FROM commands WHERE id=?", (h["command_id"],))
        if not cmd:
            return {"结果": "失败", "说明": "指令丢失"}
        if cmd["status"] == "held":
            return {"结果": "拒动", "说明": "急停冻结在途，先松开急停柱再收口"}
        if cmd["status"] == "cut":
            return {"结果": "拒收口", "说明": "指令已被急停切断，不能收口，急停袋与到窗袋分开"}
        e = _estop(con)
        if e and e["engaged"]:
            return {"结果": "拒动", "说明": "急停柱按下，收口失效"}
        if not _interlocks_ok(con):
            return {"结果": "拒动", "说明": "互锁环未合，禁止收口"}
        expired_hold = h["timeout_state"] == "expired_hold"
        if commit:
            con.execute("UPDATE axes SET pos=?, state='idle' WHERE id=?", (cmd["target"], cmd["axis_id"]))
            con.execute("UPDATE commands SET status='done', note='半截收口到位' WHERE id=?", (cmd["id"],))
            con.execute(
                "UPDATE half_cut SET phase='committed', timeout_state='resolved' WHERE id=?", (h["id"],)
            )
            tail = "超窗后人手收口" if expired_hold else "人手收口"
            log(con, "half", f"半截 #{cmd['id']} {tail}到位 {cmd['target']}")
            return {"结果": "半截收口", "说明": f"{cmd['axis_id']} 到 {cmd['target']}（{tail}）", "指令号": cmd["id"]}
        # 人手回退：轴保持中点角，不产生运动
        con.execute("UPDATE axes SET state='idle' WHERE id=?", (cmd["axis_id"],))
        con.execute("UPDATE commands SET status='aborted', note='半截回退' WHERE id=?", (cmd["id"],))
        con.execute(
            "UPDATE half_cut SET phase='aborted', timeout_state='resolved' WHERE id=?", (h["id"],)
        )
        tail = "超窗后人手回退" if expired_hold else "人手回退"
        log(con, "half", f"半截 #{cmd['id']} {tail}，轴保持中点角 {h['mid_pos']}")
        return {"结果": "半截回退", "说明": f"指令 {cmd['id']} 已中止，轴保持当前角（{tail}）"}


def add_segment(name: str, axis_id: str, waypoints: str):
    with db() as con:
        con.execute(
            "INSERT INTO segments(name, axis_id, waypoints, status) VALUES (?,?,?, 'draft')",
            (name, axis_id, waypoints),
        )
        log(con, "segment", f"轨迹段 {name} 草稿")
        return {"结果": "已登记", "说明": f"轨迹段 {name}"}


def run_segment(sid: int):
    with db() as con:
        _expire_hangs(con)
        seg = one(con, "SELECT * FROM segments WHERE id=?", (sid,))
        if not seg:
            return {"结果": "失败", "说明": "无此轨迹段"}
        e = _estop(con)
        if e and e["engaged"]:
            return {"结果": "拒跑", "说明": "急停中"}
        if not _interlocks_ok(con):
            return {"结果": "拒跑", "说明": "互锁未合"}
        if seg["axis_id"] in _hung_axis_ids(con):
            return {"结果": "拒跑", "说明": f"{seg['axis_id']} 有半截晾在中点，先收口或回退，旁轴照走"}
        pts = [float(x.strip()) for x in seg["waypoints"].split(",") if x.strip()]
        if not pts:
            return {"结果": "失败", "说明": "路点空"}
        ax = one(con, "SELECT * FROM axes WHERE id=?", (seg["axis_id"],))
        p = _policy(con)
        last = pts[-1]
        if p["soft_limit"] == "reject" and ax and (last < ax["soft_min"] or last > ax["soft_max"]):
            con.execute("UPDATE segments SET status='rejected' WHERE id=?", (sid,))
            return {"结果": "拒跑", "说明": "末点越软限"}
        if p["soft_limit"] == "clamp" and ax:
            last = min(max(last, ax["soft_min"]), ax["soft_max"])
        con.execute("UPDATE axes SET pos=?, state='idle' WHERE id=?", (last, seg["axis_id"]))
        con.execute("UPDATE segments SET status='done' WHERE id=?", (sid,))
        con.execute(
            "INSERT INTO commands(axis_id, kind, target, speed, status, note) VALUES (?,?,?,?, 'done', ?)",
            (seg["axis_id"], "segment", last, ax["vel_limit"] if ax else 0, seg["name"]),
        )
        log(con, "segment", f"轨迹段 {seg['name']} 跑完 → {last}")
        return {"结果": "轨迹完成", "说明": f"{seg['name']} 末点 {last}"}


def list_events():
    with db() as con:
        return rows(con, "SELECT * FROM events ORDER BY id DESC LIMIT 100")


def list_half():
    with db() as con:
        _expire_hangs(con)
        now = _now()
        e = _estop(con)
        estop_on = bool(e and e["engaged"])
        out = []
        for h in rows(con, "SELECT * FROM half_cut ORDER BY id DESC LIMIT 20"):
            cmd = one(con, "SELECT * FROM commands WHERE id=?", (h["command_id"],))
            due = h["deadline_ts"] is not None and now >= float(h["deadline_ts"])
            closable = (
                h["phase"] == "mid"
                and not estop_on
                and (not cmd or cmd["status"] not in ("held", "cut"))
            )
            out.append({
                **h,
                "已到窗": due,
                "可收口": closable,
                "晾置规": MODE_ZH.get(h["timeout_mode"], h["timeout_mode"] or "-"),
                "指令状态": cmd["status"] if cmd else "-",
            })
        return out


def verify():
    with db() as con:
        _expire_hangs(con)
        axes = rows(con, "SELECT * FROM axes")
        open_cmds = rows(con, "SELECT * FROM commands WHERE status IN ('queued','running','held')")
        e = _estop(con)
        bad = []
        for ax in axes:
            if e and e["engaged"] and ax["state"] != "estop":
                bad.append(f"{ax['id']} 急停中却非 estop 态")
            if (not e or not e["engaged"]) and ax["state"] == "estop":
                bad.append(f"{ax['id']} 急停已松仍为 estop")
        for c in open_cmds:
            if e and e["engaged"] and c["status"] == "running":
                bad.append(f"指令 {c['id']} 急停下仍 running")
        # 晾置账合缝：中点角、轴态、指令态、到窗态必须四处对得上
        hanging = rows(con, "SELECT * FROM half_cut WHERE phase='mid'")
        timed_out = rows(con, "SELECT * FROM half_cut WHERE phase='timeout'")
        axis_by_id = {a["id"]: a for a in axes}
        cmd_by_id = {c["id"]: c for c in rows(con, "SELECT * FROM commands")}
        for h in hanging:
            ax = axis_by_id.get(h["axis_id"])
            cmd = cmd_by_id.get(h["command_id"])
            if ax and ax["state"] == "moving":
                bad.append(f"{h['axis_id']} 半截晾置却呈运动中假态")
            if ax and h["mid_pos"] is not None and abs(float(ax["pos"]) - float(h["mid_pos"])) > 1e-9:
                bad.append(f"{h['axis_id']} 中点角漂移：轴 {ax['pos']} ≠ 账 {h['mid_pos']}")
            if cmd and cmd["status"] not in ("running", "held"):
                bad.append(f"指令 {cmd['id']} 晾置中却为 {cmd['status']}")
            if h["timeout_state"] == "aborted":
                bad.append(f"半截 {h['id']} 到窗中止却仍挂在 mid 账上")
        for h in timed_out:
            cmd = cmd_by_id.get(h["command_id"])
            ax = axis_by_id.get(h["axis_id"])
            if h["timeout_state"] == "aborted":
                if cmd and cmd["status"] != "aborted":
                    bad.append(f"指令 {h['command_id']} 到窗中止却未落 aborted")
                if ax and ax["state"] == "moving":
                    bad.append(f"{h['axis_id']} 到窗中止后仍呈运动中假态")
        # 通用假运动中：轴灯 moving 必须有 running 令撑腰
        running_axes = {c["axis_id"] for c in open_cmds if c["status"] == "running"}
        for ax in axes:
            if ax["state"] == "moving" and ax["id"] not in running_axes:
                bad.append(f"{ax['id']} 轴灯运动中却无在途令，假态")
        ok = len(bad) == 0
        return {
            "结果": "合缝" if ok else "撕裂",
            "说明": "指令册与轴态一致" if ok else "；".join(bad),
            "对齐": ok,
            "轴数": len(axes),
            "未完指令": len(open_cmds),
            "急停": bool(e and e["engaged"]),
            "晾置中": len(hanging),
            "到窗中止": len(timed_out),
        }
