#!/usr/bin/env python3
"""Fetch DCE LH (生猪) futures from Sina and write quotes.json for GitHub Pages."""
from __future__ import annotations

import json
import re
import urllib.request
from datetime import datetime
from pathlib import Path
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "quotes.json"
TZ = ZoneInfo("Asia/Shanghai")

# Active listed months around now + continuous
MONTHS = ["2611", "2701", "2703", "2705", "2707", "2709"]
CODES = [f"nf_LH{m}" for m in MONTHS] + ["nf_LH0"]

# 页面持仓以 index.html 的 POSITIONS 常量为准；这里写入 quotes.json 供备份/兼容。
# 勿在例程里改成本；2026-11-24 已将当日买开的 LH2705 1 手 @10770 按 10800 卖平。
# 2026-11-25 已将 LH2703（含当日 @9450 与原 @9170）全部卖平；2026-11-26 09:08:20 再买开 1 手 @9450，已于当日 14:50:01 按 9480 卖平。
# 2026-11-27 09:27:06 再买开 LH2703 1 手 @9350，已于当日 14:03:41 按 9520 卖平。
# 2026-11-30 09:10:14 再买开 LH2703 1 手 @9510，已于 2026-12-04 10:02:03 按 9245 卖平。
# 2026-12-01 11:05:14 再买开 LH2705 1 手 @10510（与 11-20 @10270 那手并存，不加总改成本），已于 2026-12-04 11:07:43 按 10420 卖平。
# 2026-12-04 14:59:16 再买开 LH2703 1 手 @9210。
# 2026-12-07 再买开 LH2703 2 手：1 手 @9145、1 手 @9105（时间未提供，不记；两手各记成本，不加总平均）。
# 2026-12-08 日内两笔来回（平的是当日新开的仓）：LH2703 09:14:34 买开 @9000 → 11:12:36 卖平 @9130（+¥2,080）；LH2705 09:14:44 买开 @10120 → 11:12:20 卖平 @10200（+¥1,280）。
# 2026-12-09 09:21:50 卖平 LH2703 1 手 @9135，平的是 12-07 买开 @9105 那手（+¥480）。
# 2026-12-09 再买开 LH2703 2 手：10:36:04 1 手 @8955、14:48:10 1 手 @8900（两手各记成本，不加总平均）。
# 2026-12-10 卖平 LH2703 1 手 @8990，平的是 12-09 10:36:04 买开 @8955 那手（+¥560；平仓时间未提供，不记）。
# 2026-12-10 起持仓改为每个合约一行、按合约均价记（用户要求）。加仓：新均价=(旧均价×n+成交价×m)/(n+m)；平仓：(平仓价−均价)×手数×16，均价不变。不要写回单手分列。
# 剩余：LH2705 多 1 手 @10270（11-20）；LH2703 多 3 手 均价 @9085（=(9210+9145+8900)/3）。
# 2026-12-10 收盘前（时间未提供）再买开 LH2703 1 手 @8980；现余 LH2705 多 1 手 @10270；LH2703 多 4 手 均价 @9058.75（=(9085×3+8980)/4）。不要写回已平的 10510、9510、9350 或 9450 成本。
# 2026-12-11 卖平 LH2703 1 手 @9070，按合约均价 9058.75 平仓（+¥180；平仓时间未提供）。现余 LH2705 多 1 手 @10270；LH2703 多 3 手 均价 @9058.75。
# 2026-12-14 09:34:33 买开 LH2703 1 手 @8990，14:03:12 再买开 LH2703 1 手 @8965；现余 LH2705 多 1 手 @10270；LH2703 多 5 手 均价 @9026.25（=(9058.75×3+8990+8965)/5）。
# 2026-12-17 09:11:02 买开 LH2703 1 手 @8820；LH2703 变为多 6 手 均价 @8991.875（=(9026.25×5+8820)/6）。
# 2026-12-21 今早（时间未提供，不记）LH2703 日内T：8610 买开 1 手、8650 卖平 1 手，用户指定按这笔 T 配对单独记 +¥640，不按均价重算，持仓均价与手数不变。剩余仍为 LH2705 多 1 手均价 9990、LH2703 多 6 手均价 8842.851937。
# 2026-12-23 10:05:53 卖平 LH2703 1 手 @8850，按合约均价 8842.851937 平仓，(8850−8842.851937)×16≈+¥114.37，剩 5 手，均价不变。剩余：LH2705 多 1 手 均价 @9990；LH2703 多 5 手 均价 @8842.851937。
POSITIONS = [
    {"symbol": "LH2705", "side": "long", "lots": 1, "cost": 9990, "multiplier": 16, "date": "2026-11-20", "note": "均价，含12-18 09:13:19买开@9710；09:24:53卖平@9725后均价不变"},
    {"symbol": "LH2703", "side": "long", "lots": 5, "cost": 8842.851937, "multiplier": 16, "note": "均价，12-23 10:05:53卖平@8850后均价不变"},
]


def position_summary(symbol: str) -> dict:
    fills = [p for p in POSITIONS if p["symbol"] == symbol]
    lots = sum(p["lots"] for p in fills)
    return {
        "symbol": symbol,
        "side": fills[0]["side"],
        "lots": lots,
        "cost": sum(p["cost"] * p["lots"] for p in fills) / lots,
        "multiplier": fills[0]["multiplier"],
    }


def fetch(lst: str) -> str:
    req = urllib.request.Request(
        "http://hq.sinajs.cn/list=" + lst,
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn"},
    )
    with urllib.request.urlopen(req, timeout=12) as r:
        return r.read().decode("gbk", errors="replace")


def parse_map(raw: str) -> dict[str, str]:
    return {
        m.group(1): m.group(2)
        for m in re.finditer(r'hq_str_([^=]+)="([^"]*)"', raw)
        if m.group(2)
    }


def fnum(x: str) -> float:
    try:
        return float(x or 0)
    except ValueError:
        return 0.0


def parse_lh(code: str, s: str) -> dict | None:
    """Sina commodity futures (nf_LH*): name,time,open,high,low,last,bid,ask,...,settle,prev?,bvol,svol,vol,oi,..."""
    p = s.split(",")
    if len(p) < 15:
        return None
    # p[5]=收盘 (0 during session), p[8]=最新价
    last = fnum(p[5]) or (fnum(p[8]) if len(p) > 8 else 0.0)
    open_ = fnum(p[2])
    high = fnum(p[3])
    low = fnum(p[4])
    bid = fnum(p[6])
    ask = fnum(p[7])
    settle = fnum(p[9]) if len(p) > 9 else 0.0
    prev = fnum(p[10]) if len(p) > 10 else 0.0
    # 涨跌相对昨结(prev)；p[13]=持仓 oi，p[14]=成交 volume（与新浪商品期货字段一致）
    base = prev or settle or open_ or last
    change = last - base if base else 0.0
    change_pct = (change / base * 100.0) if base else 0.0
    oi = fnum(p[13]) if len(p) > 13 else 0.0
    volume = fnum(p[14]) if len(p) > 14 else 0.0
    date = (p[17] if len(p) > 17 else "").strip()
    traw = (p[1] if len(p) > 1 else "").strip().zfill(6)
    time_s = f"{traw[0:2]}:{traw[2:4]}:{traw[4:6]}" if len(traw) >= 6 else traw
    symbol = code.replace("nf_", "")
    return {
        "symbol": symbol,
        "name": (p[0] or symbol).strip(),
        "last": last,
        "open": open_,
        "high": high,
        "low": low,
        "settle": settle,
        "prev": prev,
        "change": round(change, 2),
        "changePct": round(change_pct, 2),
        "volume": int(volume),
        "oi": int(oi),
        "bid": bid,
        "ask": ask,
        "time": f"{date} {time_s}".strip(),
        "isMain": False,
        "isPosition": False,
    }


# ---- 累计盈亏历史（pnl_history.json）：每个交易日收盘后追加一个点 ----
# 点 = 截至当日累计已实现（index.html 的 CLOSED）+ 当日收盘持仓浮动盈亏（index.html 的 POSITIONS，按收盘价）。
# 同一天重复运行不重复追加；已有的点不会被改写。
HIST = ROOT / "pnl_history.json"
PAGE = ROOT / "index.html"


def _js_objects(block: str) -> list[dict]:
    out = []
    for m in re.finditer(r"\{([^{}]*)\}", block):
        body = m.group(1)
        o: dict = {}
        for k, v in re.findall(r"(\w+)\s*:\s*('(?:[^'\\]|\\.)*'|\"[^\"]*\"|-?[\d.]+)", body):
            if v[0] in "'\"":
                o[k] = v[1:-1]
            else:
                o[k] = float(v) if "." in v else int(v)
        if o:
            out.append(o)
    return out


def _const_block(src: str, name: str) -> str | None:
    m = re.search(r"const\s+" + name + r"\s*=\s*\[(.*?)\];", src, re.S)
    return m.group(1) if m else None


def _realized_of(t: dict) -> int:
    m = t.get("multiplier") or 16
    sign = 1 if t.get("side", "long") == "long" else -1
    return int(Decimal(str(sign * (t["exit"] - t["cost"]) * t["lots"] * m)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def update_pnl_history(contracts: list[dict]) -> str:
    now = datetime.now(TZ)
    today = now.strftime("%Y-%m-%d")
    if now.weekday() >= 5:
        return "pnl: weekend, skip"
    if now.hour * 60 + now.minute < 15 * 60 + 5:
        return "pnl: before 15:05 Beijing, not a close, skip"
    try:
        src = PAGE.read_text(encoding="utf-8")
        pos_block = _const_block(src, "POSITIONS")
        closed_block = _const_block(src, "CLOSED")
        if pos_block is None or closed_block is None:
            return "pnl: cannot find POSITIONS/CLOSED in index.html, skip"
        positions = [p for p in _js_objects(pos_block) if p.get("lots")]
        closed = [t for t in _js_objects(closed_block) if "exit" in t and "cost" in t]
    except Exception as e:  # noqa: BLE001
        return f"pnl: read index.html failed ({e}), skip"
    by = {c["symbol"]: c for c in contracts}
    # 交易日 = 持仓合约行情的日期；必须是今天，且各持仓合约行情时间不早于 15:00
    dates = set()
    floating = 0.0
    held = []
    for p in positions:
        c = by.get(p["symbol"])
        if c is None or not c.get("last"):
            return f"pnl: no quote for held {p['symbol']} (e.g. option not in feed), skip"
        t = (c.get("time") or "").split()
        if len(t) != 2 or t[1] < "15:00:00":
            return f"pnl: {p['symbol']} quote time {c.get('time')} before 15:00, skip"
        dates.add(t[0])
        m = p.get("multiplier") or 16
        sign = 1 if p.get("side", "long") == "long" else -1
        floating += sign * (c["last"] - p["cost"]) * m * p["lots"]
        held.append({"symbol": p["symbol"], "side": p.get("side", "long"), "lots": p["lots"], "cost": p["cost"], "close": c["last"]})
    if positions:
        if dates != {today}:
            return f"pnl: quote date {sorted(dates)} != today {today}, skip"
    else:
        ds = {(c.get("time") or "").split()[0] for c in contracts if c.get("time")}
        if today not in ds:
            return f"pnl: no contract traded today {today}, skip"
    realized = sum(_realized_of(t) for t in closed if t.get("date", "") <= today)
    floating = round(floating, 2)
    if HIST.exists():
        hist = json.loads(HIST.read_text(encoding="utf-8"))
    else:
        hist = {"note": "生猪累计盈亏（按交易日收盘）", "points": []}
    pts = hist.setdefault("points", [])
    if any(x.get("date") == today for x in pts):
        return f"pnl: {today} already recorded, skip"
    if pts and today < max(x["date"] for x in pts):
        return f"pnl: {today} older than last point, skip"
    pts.append({"date": today, "realized": realized, "floating": floating, "total": round(realized + floating, 2), "positions": held})
    pts.sort(key=lambda x: x["date"])
    HIST.write_text(json.dumps(hist, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return f"pnl: appended {today} realized={realized} floating={floating} total={round(realized + floating, 2)}"


def main() -> None:
    raw = fetch(",".join(CODES))
    mm = parse_map(raw)
    contracts: list[dict] = []
    for code in CODES:
        if code not in mm:
            continue
        row = parse_lh(code, mm[code])
        if row and (row["last"] or row["oi"] or row["volume"]):
            contracts.append(row)

    # Main = largest OI among dated months (exclude LH0 continuous)
    dated = [c for c in contracts if c["symbol"] != "LH0"]
    if dated:
        main = max(dated, key=lambda c: (c["oi"], c["volume"]))
        # 主力 = 持仓量最大的月份（12-10 起不再强制标 LH2701；当前 LH2703 持仓约为 2701 的 5 倍）
        for c in contracts:
            c["isMain"] = c["symbol"] == main["symbol"]

    for c in contracts:
        c["isPosition"] = c["symbol"] in {p["symbol"] for p in POSITIONS}

    now = datetime.now(TZ)
    payload = {
        "updatedAt": now.strftime("%Y-%m-%d %H:%M:%S") + " Asia/Shanghai",
        "source": "sina",
        "contracts": contracts,
        "positions": POSITIONS,
        # legacy 单笔字段：LH2705 现余 1 手 @10270，不要写回已平的 10510 或 10770
        "position": position_summary("LH2705"),
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    marks = {c["symbol"]: c["last"] for c in contracts}
    try:
        print(update_pnl_history(contracts))
    except Exception as e:  # noqa: BLE001
        print(f"pnl: error {e}")
    print(
        f"ok {OUT} updatedAt={payload['updatedAt']} n={len(contracts)} "
        f"LH2701={marks.get('LH2701')} LH2703={marks.get('LH2703')} LH2705={marks.get('LH2705')}"
    )


if __name__ == "__main__":
    main()
