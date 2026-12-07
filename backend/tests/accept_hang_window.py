"""safecut 晾置时窗验收脚本（独立、自建临时库、走真实 HTTP）。

覆盖：
- 两档同构对照（到窗即中止 / 到窗仍挂起），立刻收口两档都成功
- 拨档反转：同一笔晾置在两档下结果必须反过来
- 到窗中止后收口必败；仍挂起下收口必成
- 刷新（重读）与冷加载（进程退出重进）都销不掉挂起号与规口
- 急停分袋：急停不冒充到窗中止
- 旁轴不误伤；在晾轴被挡、旁轴照走
- 事记区分超时中止 / 人手收口；合缝无运动中假态
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]          # /workspace
BACKEND = ROOT / "backend"
VENV_PY = ROOT / ".venv" / "bin" / "python"
PY = str(VENV_PY if VENV_PY.exists() else sys.executable)
TMP = Path("/tmp/safecut-accept")
TMP.mkdir(parents=True, exist_ok=True)
DB = TMP / "accept.db"
if DB.exists():
    DB.unlink()


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


PORT = free_port()
BASE = f"http://127.0.0.1:{PORT}/api"
proc: subprocess.Popen | None = None


def start_server():
    global proc
    env = dict(os.environ, SAFECUT_DB=str(DB), PYTHONPATH=str(BACKEND))
    proc = subprocess.Popen(
        [PY, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(PORT)],
        cwd=str(BACKEND), env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    deadline = time.time() + 20
    while time.time() < deadline:
        try:
            r = httpx.get(f"{BASE}/健康", timeout=2)
            if r.status_code == 200:
                return
        except Exception:
            time.sleep(0.3)
    raise RuntimeError("服务起不来")


def stop_server():
    if proc and proc.poll() is None:
        proc.terminate()
        proc.wait(timeout=10)


def api(method: str, path: str, body=None):
    r = httpx.request(method, f"{BASE}{path}", json=body if body is not None else {}, timeout=10)
    r.raise_for_status()
    return r.json()


def get(path):
    return api("GET", path)


def post(path, body=None):
    return api("POST", path, body if body is not None else {})


PASS, FAIL = 0, 0


def check(name: str, cond: bool, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        print(f"  ✗ {name} {extra}")


def set_mode(mode: str, window: float):
    r = post("/晾置规", {"timeout_mode": mode, "window_seconds": window})
    assert "已存" in r["结果"], r
    p = get("/晾置规")
    assert p["timeout_mode"] == mode and float(p["window_seconds"]) == window, p
    return p


def latest_half():
    return get("/半截令")[0]


def cmd_of(cid: int):
    return next(c for c in get("/指令槽") if c["id"] == cid)


def axis_of(aid: str):
    return next(a for a in get("/轴册") if a["id"] == aid)


def wait_until(predicate, seconds: float, label: str):
    end = time.time() + seconds
    while time.time() < end:
        if predicate():
            return True
        time.sleep(0.2)
    raise AssertionError(f"等不到：{label}")


def case(title):
    print(f"\n【{title}】")


# ---------------------------------------------------------------- 1
case("1. 规口默认值与拒存")
start_server()
p = get("/晾置规")
check("规口始终可读（进得去）", p["timeout_mode"] in ("abort", "hold"))
r = post("/晾置规", {"timeout_mode": "bogus", "window_seconds": 8})
check("非法档拒存", "拒" in r["结果"], str(r))
r = post("/晾置规", {"timeout_mode": "hold", "window_seconds": 0.5})
check("窗长低于 1s 拒存（不可无超时档）", "拒" in r["结果"], str(r))
r = post("/晾置规", {"timeout_mode": "hold", "window_seconds": "inf"})
check("无限窗长拒存", "拒" in r["结果"], str(r))

# ---------------------------------------------------------------- 2
case("2. 起 hang-mid 抄号与中点角（两档立刻收口都成功）")
for mode in ("abort", "hold"):
    set_mode(mode, 5)
    a0 = axis_of("J3")
    target = a0["pos"] + 40
    r = post("/半截令/起", {"axis_id": "J3", "target": target})
    check(f"[{mode}] 起半截返回指令号与中点", "指令号" in r and "中点" in r, str(r))
    cid, mid = r["指令号"], r["中点"]
    check(f"[{mode}] 中点角=(起+目标)/2", abs(mid - (a0["pos"] + target) / 2) < 1e-9)
    h = latest_half()
    check(f"[{mode}] 半截账抄到同指令号", h["command_id"] == cid)
    check(f"[{mode}] 未到窗可收口", h["可收口"] is True and h["已到窗"] is False)
    check(f"[{mode}] 轴态灯为冻结（无运动中假态）", axis_of("J3")["state"] == "held")
    check(f"[{mode}] 轴角=中点角", abs(axis_of("J3")["pos"] - mid) < 1e-9)
    r = post("/半截令/收", {"commit": True})
    check(f"[{mode}] 立刻收口成功", "收口" in r["结果"] and "拒" not in r["结果"], str(r))
    check(f"[{mode}] 指令落 done 且到位", cmd_of(cid)["status"] == "done" and abs(axis_of("J3")["pos"] - target) < 1e-9)

# ---------------------------------------------------------------- 3
case("3. 到窗即中止档：到窗后呈可核中止，再点收口必败")
set_mode("abort", 1)
r = post("/半截令/起", {"axis_id": "J3", "target": axis_of("J3")["pos"] + 30})
cid, mid = r["指令号"], r["中点"]
wait_until(lambda: latest_half()["phase"] == "timeout", 6, "到窗中止")
h = latest_half()
check("半截 phase=timeout/aborted", h["phase"] == "timeout" and h["timeout_state"] == "aborted")
check("到窗态可核", h["已到窗"] is True and h["可收口"] is False)
check("指令落 aborted 且备注到窗", cmd_of(cid)["status"] == "aborted" and "到窗" in cmd_of(cid)["note"])
check("轴回空闲、角留中点", axis_of("J3")["state"] == "idle" and abs(axis_of("J3")["pos"] - mid) < 1e-9)
r = post("/半截令/收", {"commit": True})
check("到窗后收口必败（不到位）", "拒" in r["结果"], str(r))
check("失败后轴角仍是中点", abs(axis_of("J3")["pos"] - mid) < 1e-9)
check("失败后指令仍 aborted", cmd_of(cid)["status"] == "aborted")
v = get("/安切合缝")
check("合缝且无假运动中", v["对齐"] is True and v["到窗中止"] >= 1, str(v))

# ---------------------------------------------------------------- 4
case("4. 到窗仍挂起档：到窗后保持挂起，人手收口成功，刷新销不掉")
set_mode("hold", 1)
start_pos = axis_of("J3")["pos"]
r = post("/半截令/起", {"axis_id": "J3", "target": start_pos + 30})
cid, mid, target = r["指令号"], r["中点"], start_pos + 30
wait_until(lambda: latest_half()["已到窗"] is True, 6, "hold 到窗")
h = latest_half()
check("仍在 mid 挂起", h["phase"] == "mid" and h["timeout_state"] == "expired_hold")
check("轴仍冻结、角仍中点", axis_of("J3")["state"] == "held" and abs(axis_of("J3")["pos"] - mid) < 1e-9)
check("指令仍在途 running", cmd_of(cid)["status"] == "running")
# 模拟刷新：重新读
h2 = latest_half()
check("刷新后挂起号仍在", h2["command_id"] == cid and h2["phase"] == "mid")
r = post("/半截令/收", {"commit": True})
check("到窗后人手收口成功", "收口" in r["结果"] and "拒" not in r["结果"], str(r))
check("收口到位", cmd_of(cid)["status"] == "done" and abs(axis_of("J3")["pos"] - target) < 1e-9)

# ---------------------------------------------------------------- 5
case("5. 拨档反转：同构一笔，两档结果必须反过来")
results = {}
for mode in ("abort", "hold"):
    set_mode(mode, 1)
    post("/半截令/起", {"axis_id": "J3", "target": axis_of("J3")["pos"] + 20})
    wait_until(lambda: latest_half()["已到窗"] is True, 6, f"{mode} 到窗")
    r = post("/半截令/收", {"commit": True})
    results[mode] = ("拒" in r["结果"], latest_half()["phase"], cmd_of(latest_half()["command_id"])["status"])
check("abort 到窗收口被拒、落 aborted", results["abort"] == (True, "timeout", "aborted"), str(results))
check("hold 到窗收口成功、落 done", results["hold"][0] is False and results["hold"][1] == "committed", str(results))
check("两档结果完全相反", results["abort"][0] != results["hold"][0])

# ---------------------------------------------------------------- 6
case("6. 规口不追改在晾账（拨了已晾的不变，只对新笔生效）")
set_mode("hold", 5)
r = post("/半截令/起", {"axis_id": "J3", "target": axis_of("J3")["pos"] + 20})
cid = r["指令号"]
set_mode("abort", 5)  # 拨对面
h = latest_half()
check("在晾半截仍记起笔时的 hold 规", h["timeout_mode"] == "hold", str(h))
post("/半截令/收", {"commit": True})  # 清场
r = post("/半截令/起", {"axis_id": "J3", "target": axis_of("J3")["pos"] + 20})
check("新起的半截跟新规 abort", latest_half()["timeout_mode"] == "abort")
post("/半截令/收", {"commit": True})

# ---------------------------------------------------------------- 7
case("7. 连续两晾：第一刀中止，第二刀不许偷偷改挂起（规口稳定）")
set_mode("abort", 1)
for i in range(2):
    post("/半截令/起", {"axis_id": "J3", "target": axis_of("J3")["pos"] + 15})
    wait_until(lambda: latest_half()["phase"] == "timeout", 6, f"第{i+1}刀到窗")
    h = latest_half()
    check(f"第{i+1}刀都按 abort 中止", h["timeout_mode"] == "abort" and h["phase"] == "timeout")
    r = post("/半截令/收", {"commit": True})
    check(f"第{i+1}刀收口都被拒", "拒" in r["结果"])
check("规口两刀后仍是 abort", get("/晾置规")["timeout_mode"] == "abort")

# ---------------------------------------------------------------- 8
case("8. 急停分袋：急停不冒充到窗中止，松开后晾置账还在")
# 限幅钉拨为「急停冻结在途」，保证半截令不被清队，松开后账能续
post("/限幅钉", {"soft_limit": "clamp", "speed_cap": "cap",
                "estop_clears_queue": False, "require_interlock": True})
set_mode("hold", 5)
r = post("/半截令/起", {"axis_id": "J3", "target": axis_of("J3")["pos"] + 25})
cid, mid = r["指令号"], r["中点"]
post("/急停柱/按下", {"reason": "验收急停"})
check("急停中轴态 estop", axis_of("J3")["state"] == "estop")
h = latest_half()
check("半截仍是 mid，没被急停改成到窗中止", h["phase"] == "mid" and h["timeout_state"] != "aborted")
check("急停冻结指令为 held（不是到窗 aborted）", cmd_of(cid)["status"] == "held")
r = post("/半截令/收", {"commit": True})
check("急停中收口被拒", "拒" in r["结果"], str(r))
post("/恢复钥")
check("急停松开后半截号仍在、中点仍在",
      latest_half()["command_id"] == cid and abs(axis_of("J3")["pos"] - mid) < 1e-9)
r = post("/半截令/收", {"commit": True})
check("松开后人手收口成功", "拒" not in r["结果"], str(r))
# 恢复清队档，还原限幅钉
post("/限幅钉", {"soft_limit": "clamp", "speed_cap": "cap",
                "estop_clears_queue": True, "require_interlock": True})
# 急停冻结的在途令不进时窗袋：到窗事件不得因急停产生
ev = get("/事记卷")
check("无把急停当到窗的事件", not any(e["kind"] == "half_timeout" and "急停" in e["detail"] for e in ev))

# ---------------------------------------------------------------- 9
case("9. 旁轴不误伤：J3 在晾，J1 照走；在晾轴被挡")
set_mode("hold", 5)
post("/半截令/起", {"axis_id": "J3", "target": axis_of("J3")["pos"] + 20})
j1_before = axis_of("J1")["pos"]
r = post("/点动手", {"axis_id": "J1", "delta": 7, "speed": None})
check("旁轴 J1 点动成功", "拒" not in r["结果"], str(r))
check("旁轴角确实变了", abs(axis_of("J1")["pos"] - (j1_before + 7)) < 1e-9)
r = post("/点动手", {"axis_id": "J3", "delta": 5, "speed": None})
check("在晾轴 J3 点动被挡", "拒" in r["结果"], str(r))
r = post("/到位令", {"axis_id": "J3", "target": axis_of("J3")["pos"] + 10})
check("在晾轴 J3 到位被挡", "拒" in r["结果"], str(r))
check("J3 中点角没被动过", abs(axis_of("J3")["pos"] - latest_half()["mid_pos"]) < 1e-9)
post("/半截令/收", {"commit": False})

# ---------------------------------------------------------------- 10
case("10. 回退路径：hold 档到窗后仍可人手回退，角留中点")
set_mode("hold", 1)
start_pos = axis_of("J3")["pos"]
r = post("/半截令/起", {"axis_id": "J3", "target": start_pos + 18})
cid, mid = r["指令号"], r["中点"]
wait_until(lambda: latest_half()["已到窗"] is True, 6, "hold 到窗")
r = post("/半截令/收", {"commit": False})
check("超窗后人手回退成功", "回退" in r["结果"], str(r))
check("指令 aborted、轴留中点", cmd_of(cid)["status"] == "aborted" and abs(axis_of("J3")["pos"] - mid) < 1e-9)

# ---------------------------------------------------------------- 11
case("11. 事记按时间序区分超时中止与人手收口")
set_mode("abort", 1)
r = post("/半截令/起", {"axis_id": "J3", "target": axis_of("J3")["pos"] + 12})
cid = r["指令号"]
wait_until(lambda: latest_half()["phase"] == "timeout", 6, "到窗")
set_mode("hold", 5)
r = post("/半截令/起", {"axis_id": "J3", "target": axis_of("J3")["pos"] + 12})
cid2 = r["指令号"]
post("/半截令/收", {"commit": True})
ev = get("/事记卷")
to_events = [e for e in ev if e["kind"] == "half_timeout"]
manual = [e for e in ev if e["kind"] == "half" and "收口" in e["detail"]]
check("有独立的到窗事件类", len(to_events) >= 1)
check("有独立的人手收口事件类", len(manual) >= 1)
check("两类文案不混用", all("自动中止" in e["detail"] or "仍挂起" in e["detail"] for e in to_events))
ids = [e["id"] for e in ev]
check("事记按 id（时间）倒序", ids == sorted(ids, reverse=True))

# ---------------------------------------------------------------- 12
case("12. 合缝五处同窗对账 + 半晾置退出再进可读（冷加载）")
set_mode("hold", 3)
r = post("/半截令/起", {"axis_id": "J3", "target": axis_of("J3")["pos"] + 16})
cid, mid = r["指令号"], r["中点"]
mode_before = get("/晾置规")["timeout_mode"]
# 半晾置退出：服务停掉再起，同库
stop_server()
start_server()
p = get("/晾置规")
check("冷加载后规口还在", p["timeout_mode"] == mode_before and float(p["window_seconds"]) == 3)
h = latest_half()
check("冷加载后挂起号与档仍可读", h["command_id"] == cid and h["phase"] == "mid" and h["timeout_mode"] == "hold")
check("冷加载后中点角仍在", abs(float(h["mid_pos"]) - mid) < 1e-9)
check("轴态仍冻结", axis_of("J3")["state"] == "held")
# 五处对账：时窗口/指令号/到窗态/收口成败/事记
wait_until(lambda: latest_half()["已到窗"] is True, 6, "冷加载后到窗")
h = latest_half()
c = cmd_of(cid)
ev = get("/事记卷")
v = get("/安切合缝")
check("时窗口记到窗", h["已到窗"] is True and h["timeout_state"] == "expired_hold")
check("指令槽仍是同一在途令", c["status"] == "running" and c["id"] == cid)
r = post("/半截令/收", {"commit": True})
check("hold 档冷加载+到窗后收口仍成功", "拒" not in r["结果"], str(r))
check("事记有到窗且有人手收口两条",
      any(e["kind"] == "half_timeout" for e in ev) and any(e["kind"] == "half" and "收口" in e["detail"] for e in get("/事记卷")))
check("合缝通过", v["对齐"] is True, str(v))

# ---------------------------------------------------------------- 13
case("13. abort 档冷加载后到窗中止依然成立（刷新销不掉）")
set_mode("abort", 1)
r = post("/半截令/起", {"axis_id": "J3", "target": axis_of("J3")["pos"] + 14})
cid = r["指令号"]
stop_server()
start_server()
wait_until(lambda: latest_half()["phase"] == "timeout", 6, "冷加载后到窗中止")
h = latest_half()
check("冷加载后仍判到窗中止", h["phase"] == "timeout" and cmd_of(cid)["status"] == "aborted")
r = post("/半截令/收", {"commit": True})
check("冷加载后收口依旧必败", "拒" in r["结果"], str(r))

# ---------------------------------------------------------------- 14
case("14. 同拍只许一种晾置：在晾时拒起新半截")
set_mode("hold", 5)
post("/半截令/起", {"axis_id": "J3", "target": axis_of("J3")["pos"] + 10})
r = post("/半截令/起", {"axis_id": "J1", "target": axis_of("J1")["pos"] + 10})
check("已有晾置时拒起第二笔", "拒" in r["结果"], str(r))
post("/半截令/收", {"commit": True})

# ---------------------------------------------------------------- 15
case("15. hold 到窗只落一条到窗事记，轮询/刷新不重复")
set_mode("hold", 1)
r = post("/半截令/起", {"axis_id": "J3", "target": axis_of("J3")["pos"] + 10})
cid = r["指令号"]
wait_until(lambda: latest_half()["已到窗"] is True, 6, "到窗")
for _ in range(4):
    get("/半截令"); get("/指令槽"); get("/安切合缝"); time.sleep(0.3)
ev = get("/事记卷")
n_to = sum(1 for e in ev if e["kind"] == "half_timeout" and f"#{cid}" in e["detail"])
check("该笔到窗事记恰一条", n_to == 1, f"实得 {n_to} 条")
post("/半截令/收", {"commit": True})

# ---------------------------------------------------------------- 16
case("16. 乙侧轴角看过再回甲，甲的 hang-mid 账还在（翻页/旁读不改账）")
set_mode("hold", 5)
r = post("/半截令/起", {"axis_id": "J3", "target": axis_of("J3")["pos"] + 11})
cid, mid = r["指令号"], r["中点"]
_ = axis_of("J2"); _ = axis_of("J1")  # 去乙侧看一圈
_ = get("/半截令"); _ = get("/指令槽"); _ = get("/事记卷")  # 各页旁读
h = latest_half()
check("回到甲：挂起号不变", h["command_id"] == cid and h["phase"] == "mid")
check("回到甲：中点角不变", abs(float(h["mid_pos"]) - mid) < 1e-9)
check("回到甲：轴仍冻结在中点", abs(axis_of("J3")["pos"] - mid) < 1e-9 and axis_of("J3")["state"] == "held")
post("/半截令/收", {"commit": True})

stop_server()
print(f"\n==== 结果：{PASS} 通过 / {FAIL} 失败 ====")
sys.exit(1 if FAIL else 0)
