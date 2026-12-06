# Fitness_app

Personal fitness tracking to train the smart way: pull my Garmin data every day, review it every week, and adjust training to hit my goals.

*Move your ass, buddy.*

## Goals

- **Mountain climbs**: build the legs and endurance to climb with a pack (Harz first, then the Alps)
- **Improve VO2 max**: raise aerobic capacity with Zone 2 base and weekly intervals
- **Recover well**: sleep 7.5 h+, keep HRV and resting heart rate on track

## How it works

```
Garmin watch  ->  Garmin Connect  ->  gramin_daily.py  ->  latest.md (daily)
                                                       ->  weekly.md (weekly review)
                                                       ->  summary.csv (all history)
```

1. **Every morning**, run the script. It downloads the last 7 days.
2. **Check `latest.md`**: "Today's call" says **EASY**, **MODERATE** or **GO** from HRV, resting HR and Body Battery.
3. **Every Monday**, read `weekly.md`. It compares this week with last week, flags problems, and shows an 8-week trend. Adjust next week's training based on it.

## What gets tracked

| Area | Metrics |
|---|---|
| Recovery | HRV (nightly + baseline), resting HR, Body Battery, Training Readiness, recovery time |
| Sleep | Sleep score, hours, deep/REM, sleep need (Sleep Coach) |
| Training | VO2 max, Training Status, acute/chronic load, load focus, lactate threshold, hill and endurance score |
| Everyday | Steps, stress, intensity minutes, active calories, fitness age |
| Activities | Duration, distance, elevation gain, avg HR, training effect |

## Setup

Requires Python 3.10+.

```bash
pip install --upgrade garminconnect curl_cffi
python gramin_daily.py             # first run asks for Garmin email, password and MFA code
python gramin_daily.py --days 28   # optional: backfill more history
```

After the first login, tokens are saved in `~/.garminconnect`, so later runs don't need a password.
Output goes to `~/garmin_daily/` (change with `--out <folder>`).

## Privacy

No health data or login tokens are stored in this repo. They stay on the local machine in `~/garmin_daily/` and `~/.garminconnect/`.

## Roadmap

- [x] Daily Garmin data pull + daily training call
- [x] Weekly review with flags and 8-week trend
- [ ] Run automatically every morning (Task Scheduler / cron)
- [ ] Hevy integration: strength workouts, volume and progression
- [ ] GitHub Actions CI: lint and test on every push
- [ ] Dashboard of progress toward goals
