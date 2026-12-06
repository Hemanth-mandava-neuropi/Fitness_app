#!/usr/bin/env python3
"""
garmin_daily.py - pull daily Garmin Connect data into a folder Claude can read.

Setup (once):
    pip install --upgrade garminconnect curl_cffi
    python gramin_daily.py                             # asks email/password (+MFA) the first time

After that it logs in with saved tokens (~/.garminconnect), no password needed.

Usage:
    python gramin_daily.py              # re-fetch the last 7 days (run daily)
    python gramin_daily.py --days 28    # backfill more history

Output (default ~/garmin_daily):
    raw/YYYY-MM-DD.json   everything fetched for that day
    raw/extras-DATE.json  once-per-run metrics (lactate threshold, hill/endurance score)
    summary.csv           one row per day, all history
    latest.md             last 7 days, today's training call, performance metrics
    weekly.md             last 7 days vs previous 7, flags, 8-week trend  <- weekly review
"""

import argparse
import csv
import json
import re
import sys
from datetime import date, timedelta
from getpass import getpass
from pathlib import Path

from garminconnect import Garmin

TOKENSTORE = str(Path("~/.garminconnect").expanduser())
DEFAULT_OUT = Path("~/garmin_daily").expanduser()

FIELDS = [
    "date",
    # everyday health
    "steps", "resting_hr", "avg_stress", "active_kcal", "intensity_min",
    # body battery
    "body_battery_high", "body_battery_low", "bb_charged", "bb_at_wake",
    # sleep + sleep coach
    "sleep_score", "sleep_h", "deep_h", "rem_h", "sleep_need_h",
    # HRV
    "hrv_last_night", "hrv_weekly_avg", "hrv_baseline_low", "hrv_baseline_high", "hrv_status",
    # readiness + recovery
    "readiness", "readiness_level", "recovery_h",
    # training & performance
    "vo2max", "training_status", "acute_load", "chronic_load", "acwr", "load_focus", "fitness_age",
]


# ---------- login / fetch ----------

def login() -> Garmin:
    try:
        g = Garmin()
        g.login(TOKENSTORE)
        return g
    except Exception:
        print("No valid saved session - logging in with credentials (first run).")
        email = input("Garmin email: ").strip()
        password = getpass("Garmin password: ")
        g = Garmin(email, password, prompt_mfa=lambda: input("MFA code: ").strip())
        g.login(TOKENSTORE)  # saves tokens for next time
        return g


def safe(fn, *args, **kwargs):
    """Call one Garmin endpoint; a failure on one metric shouldn't kill the run."""
    try:
        return fn(*args, **kwargs)
    except Exception as e:
        return {"_error": f"{type(e).__name__}: {e}"}


def fetch_day(g: Garmin, day: str) -> dict:
    return {
        "stats": safe(g.get_stats, day),
        "sleep": safe(g.get_sleep_data, day),
        "hrv": safe(g.get_hrv_data, day),
        "readiness": safe(g.get_training_readiness, day),
        "training_status": safe(g.get_training_status, day),
        "max_metrics": safe(g.get_max_metrics, day),
        "fitness_age": safe(g.get_fitnessage_data, day),
    }


def fetch_extras(g: Garmin, day: str) -> dict:
    return {
        "lactate": safe(g.get_lactate_threshold),
        "hill": safe(g.get_hill_score, day),
        "endurance": safe(g.get_endurance_score, day),
    }


# ---------- helpers ----------

def dig(d, *path):
    for key in path:
        if isinstance(d, list):
            d = d[0] if d else None
        if not isinstance(d, dict):
            return None
        d = d.get(key)
    return d


def first(d):
    """Garmin keys some blocks by device id: {"3523246951": {...}} -> {...}"""
    return next(iter(d.values()), None) if isinstance(d, dict) else None


def phrase(s):
    """'PRODUCTIVE_6' -> 'PRODUCTIVE'"""
    return re.sub(r"_\d+$", "", s) if isinstance(s, str) else None


def hours(sec):
    return round(sec / 3600, 2) if isinstance(sec, (int, float)) else None


def rnd(x, n=1):
    return round(x, n) if isinstance(x, (int, float)) else None


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# ---------- daily summary ----------

def summarise(day: str, raw: dict) -> dict:
    s, sl, h, r = raw["stats"], raw["sleep"], raw["hrv"], raw["readiness"]
    ts, mm, fa = raw["training_status"], raw["max_metrics"], raw["fitness_age"]
    mod = dig(s, "moderateIntensityMinutes")
    vig = dig(s, "vigorousIntensityMinutes")
    status = first(dig(ts, "mostRecentTrainingStatus", "latestTrainingStatusData"))
    acute = dig(status, "acuteTrainingLoadDTO")
    balance = first(dig(ts, "mostRecentTrainingLoadBalance", "metricsTrainingLoadBalanceDTOMap"))
    need_min = dig(sl, "dailySleepDTO", "sleepNeed", "actual")
    recovery_min = dig(r, "recoveryTime")
    return {
        "date": day,
        "steps": dig(s, "totalSteps"),
        "resting_hr": dig(s, "restingHeartRate"),
        "avg_stress": dig(s, "averageStressLevel"),
        "active_kcal": dig(s, "activeKilocalories"),
        "intensity_min": None if mod is None and vig is None
                         else (mod or 0) + 2 * (vig or 0),  # Garmin counts vigorous double
        "body_battery_high": dig(s, "bodyBatteryHighestValue"),
        "body_battery_low": dig(s, "bodyBatteryLowestValue"),
        "bb_charged": dig(s, "bodyBatteryChargedValue"),
        "bb_at_wake": dig(s, "bodyBatteryAtWakeTime"),
        "sleep_score": dig(sl, "dailySleepDTO", "sleepScores", "overall", "value"),
        "sleep_h": hours(dig(sl, "dailySleepDTO", "sleepTimeSeconds")),
        "deep_h": hours(dig(sl, "dailySleepDTO", "deepSleepSeconds")),
        "rem_h": hours(dig(sl, "dailySleepDTO", "remSleepSeconds")),
        "sleep_need_h": rnd(need_min / 60, 2) if isinstance(need_min, (int, float)) else None,
        "hrv_last_night": dig(h, "hrvSummary", "lastNightAvg"),
        "hrv_weekly_avg": dig(h, "hrvSummary", "weeklyAvg"),
        "hrv_baseline_low": dig(h, "hrvSummary", "baseline", "balancedLow"),
        "hrv_baseline_high": dig(h, "hrvSummary", "baseline", "balancedUpper"),
        "hrv_status": dig(h, "hrvSummary", "status"),
        "readiness": dig(r, "score"),
        "readiness_level": dig(r, "level"),
        "recovery_h": rnd(recovery_min / 60) if isinstance(recovery_min, (int, float)) else None,
        "vo2max": dig(mm, "generic", "vo2MaxPreciseValue") or dig(mm, "generic", "vo2MaxValue")
                  or dig(ts, "mostRecentVO2Max", "generic", "vo2MaxPreciseValue"),
        "training_status": phrase(dig(status, "trainingStatusFeedbackPhrase")),
        "acute_load": dig(acute, "dailyTrainingLoadAcute"),
        "chronic_load": dig(acute, "dailyTrainingLoadChronic"),
        "acwr": dig(acute, "dailyAcuteChronicWorkloadRatio"),
        "load_focus": phrase(dig(balance, "trainingBalanceFeedbackPhrase")),
        "fitness_age": rnd(dig(fa, "fitnessAge")),
    }


def update_csv(path: Path, rows: list[dict]):
    existing = load_history(path)
    for row in rows:
        existing[row["date"]] = row
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for d in sorted(existing):
            w.writerow({k: existing[d].get(k) for k in FIELDS})


def load_history(path: Path) -> dict:
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        return {row["date"]: row for row in csv.DictReader(f)}


# ---------- analysis ----------

def stats(rows: list[dict]) -> dict:
    def vals(k):
        return [v for v in (num(r.get(k)) for r in rows) if v is not None]

    def avg(k):
        v = vals(k)
        return round(sum(v) / len(v), 1) if v else None

    def total(k):
        v = vals(k)
        return round(sum(v)) if v else None

    def last(k):
        for r in reversed(rows):
            if r.get(k) not in (None, ""):
                return r[k]
        return None

    short = sum(1 for r in rows
                if num(r.get("sleep_h")) and num(r.get("sleep_need_h"))
                and num(r["sleep_h"]) < num(r["sleep_need_h"]) - 0.5)
    return {
        "days": sum(1 for r in rows if num(r.get("steps"))),
        "sleep_h": avg("sleep_h"), "sleep_score": avg("sleep_score"), "sleep_need_h": avg("sleep_need_h"),
        "short_nights": short,
        "hrv": avg("hrv_last_night"), "rhr": avg("resting_hr"),
        "bb_high": avg("body_battery_high"), "bb_wake": avg("bb_at_wake"),
        "empty_days": sum(1 for r in rows if num(r.get("body_battery_low")) is not None
                          and num(r["body_battery_low"]) <= 10),
        "stress": avg("avg_stress"),
        "steps_day": avg("steps"), "intensity": total("intensity_min"), "kcal": total("active_kcal"),
        "readiness": avg("readiness"),
        "vo2max": num(last("vo2max")), "status": last("training_status"),
        "acwr": num(last("acwr")), "focus": last("load_focus"),
        "baseline_low": num(last("hrv_baseline_low")), "fitness_age": num(last("fitness_age")),
    }


def pct(a, b):
    return round((a - b) / b * 100) if a is not None and b else None


def weekly_flags(cur: dict, prev: dict) -> list[str]:
    f = []
    hrv_d, rhr_d = pct(cur["hrv"], prev["hrv"]), None
    if cur["rhr"] is not None and prev["rhr"] is not None:
        rhr_d = round(cur["rhr"] - prev["rhr"], 1)

    # recovery: HRV + RHR together
    if hrv_d is not None and rhr_d is not None:
        if hrv_d <= -7 and rhr_d >= 3:
            f.append(f"**Watch - recovery:** HRV {hrv_d}% and resting HR +{rhr_d} bpm vs last week. "
                     "Classic fatigue/stress/illness pattern: make the coming week easier.")
        elif hrv_d <= -7:
            f.append(f"**Watch - HRV:** down {abs(hrv_d)}% vs last week.")
        elif rhr_d >= 3:
            f.append(f"**Watch - resting HR:** up {rhr_d} bpm vs last week (fatigue, dehydration or stress).")
        elif hrv_d >= 5 and rhr_d <= 0:
            f.append(f"**Good - adapting:** HRV +{hrv_d}% with resting HR {rhr_d:+} bpm. Training is being absorbed.")
    if cur["hrv"] and cur["baseline_low"] and cur["hrv"] < cur["baseline_low"]:
        f.append(f"**Watch - HRV below baseline:** week avg {cur['hrv']} < Garmin balanced range ({cur['baseline_low']:.0f}+).")

    # sleep
    if cur["short_nights"] >= 3:
        f.append(f"**Watch - sleep:** {cur['short_nights']} nights >30 min short of Garmin's sleep need.")
    if cur["sleep_h"] and cur["sleep_h"] < 7:
        f.append(f"**Watch - sleep:** averaging {cur['sleep_h']} h/night (aim 7.5-8 h when training).")

    # energy
    if cur["bb_high"] and cur["bb_high"] < 75:
        f.append(f"**Watch - Body Battery:** avg high only {cur['bb_high']} - not recharging fully overnight.")
    if cur["empty_days"] >= 4:
        f.append(f"**Watch - Body Battery:** hit 10 or lower on {cur['empty_days']} days.")

    # load
    if cur["intensity"] is not None:
        if cur["intensity"] >= 150:
            f.append(f"**Good - intensity minutes:** {cur['intensity']} (goal 150).")
        else:
            f.append(f"**Low - intensity minutes:** {cur['intensity']} of 150 goal.")
    if cur["acwr"] is not None:
        if cur["acwr"] > 1.5:
            f.append(f"**Watch - load spike:** acute:chronic ratio {cur['acwr']:.2f} (>1.5 = injury risk).")
        elif cur["acwr"] < 0.8:
            f.append(f"**Low - load:** acute:chronic ratio {cur['acwr']:.2f} (<0.8 = fitness slipping).")
    st = cur["status"] or ""
    if any(k in st for k in ("STRAINED", "OVERREACHING", "UNPRODUCTIVE")):
        f.append(f"**Watch - Training Status:** {st}. Reduce intensity, prioritise sleep.")
    elif "DETRAINING" in st:
        f.append("**Low - Training Status:** DETRAINING. Add volume.")
    elif any(k in st for k in ("PRODUCTIVE", "PEAKING")):
        f.append(f"**Good - Training Status:** {st}.")

    # fitness
    if cur["vo2max"] and prev["vo2max"] and cur["vo2max"] != prev["vo2max"]:
        f.append(f"**VO2 max:** {prev['vo2max']} -> {cur['vo2max']}.")
    if not prev["days"]:
        f.append("No previous week to compare yet - this week becomes your baseline.")
    return f


def todays_call(today_row: dict, history: dict, today: str) -> str:
    prior = [history[d] for d in sorted(history) if d < today][-7:]
    base = stats(prior)
    hrv, rhr, bb = (num(today_row.get(k)) for k in ("hrv_last_night", "resting_hr", "body_battery_high"))
    if len([r for r in prior if num(r.get("hrv_last_night"))]) < 3 or hrv is None:
        return "Not enough history yet (needs 3+ nights of HRV) - default to easy/moderate."
    reasons = [f"HRV {hrv:.0f} vs 7-day avg {base['hrv']}",
               f"resting HR {rhr:.0f} vs {base['rhr']}" if rhr and base["rhr"] else None,
               f"Body Battery high {bb:.0f}" if bb is not None else None]
    why = ", ".join(x for x in reasons if x)
    rdy = today_row.get("readiness")
    if rdy not in (None, ""):
        why += f", Training Readiness {rdy}"
    if hrv < base["hrv"] * 0.9 or (rhr and base["rhr"] and rhr >= base["rhr"] + 5) or (bb is not None and bb < 50):
        return f"**EASY** - Zone 2 or rest, no intervals ({why})."
    if hrv >= base["hrv"] * 0.97 and (not rhr or not base["rhr"] or rhr <= base["rhr"] + 2) and (bb is None or bb >= 75):
        return f"**GO** - hard session OK, e.g. VO2 max intervals ({why})."
    return f"**MODERATE** - steady session, no max efforts ({why})."


# ---------- reports ----------

def show(v, suffix=""):
    return "" if v in (None, "") else f"{v}{suffix}"


def write_latest(path: Path, rows: list[dict], activities, history: dict, extras: dict):
    today = date.today().isoformat()
    cols = ["date", "sleep_score", "sleep_h", "sleep_need_h", "hrv_last_night", "hrv_status", "resting_hr",
            "body_battery_high", "bb_at_wake", "avg_stress", "steps", "intensity_min", "readiness", "recovery_h"]
    lines = [f"# Garmin - last {len(rows)} days (generated {today})", ""]
    today_row = next((r for r in rows if r["date"] == today), None)
    if today_row:
        lines += ["## Today's call", "", todays_call(today_row, history, today), ""]

    lines += ["## Daily", "", "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for row in sorted(rows, key=lambda x: x["date"], reverse=True):
        lines.append("| " + " | ".join(show(row[c]) for c in cols) + " |")

    cur = stats(sorted(rows, key=lambda x: x["date"]))
    lines += ["", "## Training & performance", "",
              f"- VO2 max: {show(cur['vo2max']) or 'not yet calculated (needs outdoor GPS walk/run/hike with HR)'}",
              f"- Fitness age: {show(cur['fitness_age'])}",
              f"- Training Status: {show(cur['status']) or 'not yet available'}",
              f"- Acute:chronic load ratio: {show(cur['acwr'])}",
              f"- Training Load Focus: {show(cur['focus']) or 'not yet available'}",
              f"- Lactate threshold HR: {show(dig(extras['lactate'], 'speed_and_heart_rate', 'heartRate'), ' bpm') or 'not yet available'}",
              f"- Hill score: {show(dig(extras['hill'], 'overallScore')) or 'not yet available'}",
              f"- Endurance score: {show(dig(extras['endurance'], 'overallScore')) or 'not yet available'}",
              "", "## Activities", ""]
    if isinstance(activities, list) and activities:
        for a in activities:
            mins = round((a.get("duration") or 0) / 60)
            km = round((a.get("distance") or 0) / 1000, 2)
            gain = a.get("elevationGain")
            lines.append(f"- {str(a.get('startTimeLocal', ''))[:16]} | {a.get('activityName')} "
                         f"({dig(a, 'activityType', 'typeKey')}) | {mins} min | {km} km | "
                         f"+{round(gain or 0)} m | avg HR {a.get('averageHR')} | "
                         f"aerobic TE {a.get('aerobicTrainingEffect')} | anaerobic TE {a.get('anaerobicTrainingEffect')}")
    else:
        lines.append("- none")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_weekly(path: Path, history: dict):
    today = date.today()
    end = today - timedelta(days=1)  # last complete day
    span = lambda a, b: [history[d] for d in sorted(history)
                         if (end - timedelta(days=a)).isoformat() <= d <= (end - timedelta(days=b)).isoformat()]
    cur, prev = stats(span(6, 0)), stats(span(13, 7))

    rows = [("Days with data", "days", ""), ("Sleep (h)", "sleep_h", ""), ("Sleep need (h)", "sleep_need_h", ""),
            ("Sleep score", "sleep_score", ""), ("HRV (ms)", "hrv", ""), ("Resting HR", "rhr", ""),
            ("Body Battery high", "bb_high", ""), ("Body Battery at wake", "bb_wake", ""),
            ("Days BB <=10", "empty_days", ""), ("Avg stress", "stress", ""), ("Steps / day", "steps_day", ""),
            ("Intensity min (total)", "intensity", ""), ("Active kcal (total)", "kcal", ""),
            ("Training Readiness", "readiness", ""), ("VO2 max", "vo2max", ""), ("Acute:chronic", "acwr", "")]
    lines = [f"# Garmin weekly review - generated {today}", "",
             f"Last 7 days = {(end - timedelta(days=6))} to {end}; previous = the 7 days before.", "",
             "| Metric | Last 7 days | Previous 7 | Change |", "|---|---|---|---|"]
    for label, k, _ in rows:
        a, b = cur[k], prev[k]
        ch = ""
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and prev["days"]:
            ch = f"{a - b:+.1f}"
        lines.append(f"| {label} | {show(a)} | {show(b)} | {ch} |")
    lines += ["", f"Training Status: {show(cur['status']) or 'n/a'} | Load focus: {show(cur['focus']) or 'n/a'}",
              "", "## Flags", ""]
    lines += [f"- {x}" for x in weekly_flags(cur, prev)] or ["- nothing notable"]

    # 8-week calendar trend (Mon-Sun)
    weeks = {}
    for d, r in history.items():
        dd = date.fromisoformat(d)
        weeks.setdefault(dd - timedelta(days=dd.weekday()), []).append(r)
    lines += ["", "## 8-week trend (Mon-Sun)", "",
              "| Week of | Days | Sleep h | Sleep score | HRV | RHR | BB high | Stress | Steps/day | Intensity min | VO2 max |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for wk in sorted(weeks)[-8:]:
        s = stats(sorted(weeks[wk], key=lambda r: r["date"]))
        if not s["days"]:
            continue
        lines.append(f"| {wk} | {s['days']} | {show(s['sleep_h'])} | {show(s['sleep_score'])} | {show(s['hrv'])} | "
                     f"{show(s['rhr'])} | {show(s['bb_high'])} | {show(s['stress'])} | {show(s['steps_day'])} | "
                     f"{show(s['intensity'])} | {show(s['vo2max'])} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------- main ----------

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--days", type=int, default=7, help="how many days back to (re)fetch")
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = p.parse_args()

    (args.out / "raw").mkdir(parents=True, exist_ok=True)
    g = login()

    today = date.today()
    days = [(today - timedelta(days=i)).isoformat() for i in range(args.days)]
    rows = []
    for day in days:
        raw = fetch_day(g, day)
        (args.out / "raw" / f"{day}.json").write_text(json.dumps(raw, indent=1, default=str), encoding="utf-8")
        rows.append(summarise(day, raw))
        print(f"{day}: ok")

    extras = fetch_extras(g, days[0])
    (args.out / "raw" / f"extras-{days[0]}.json").write_text(json.dumps(extras, indent=1, default=str),
                                                              encoding="utf-8")
    activities = safe(g.get_activities_by_date, days[-1], days[0])

    csv_path = args.out / "summary.csv"
    update_csv(csv_path, rows)
    history = load_history(csv_path)
    write_latest(args.out / "latest.md", rows[:7], activities, history, extras)
    write_weekly(args.out / "weekly.md", history)
    print(f"Done -> {args.out / 'latest.md'}  and  {args.out / 'weekly.md'}")


if __name__ == "__main__":
    sys.exit(main())
