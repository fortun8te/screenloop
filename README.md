# screenloop

Our own screenshot loop. Tiny, local, no daemon.

## What it does

- Every `cadence_seconds` (default 60), one short-lived Python process asks
  the Mac which app is frontmost.
- Only when the app **changes** is a line written to
  `log.jsonl` (`{ts, app, win}` — ~100 bytes per line). Nothing else is stored.
- Window-level detail: the frontmost window's title is captured when the app
  exposes it (best effort; some apps hide it).
- When the screen is locked, no frontmost window is visible, or the keyboard
  and mouse have been idle for more than `away_seconds` (default 30), the tick
  logs an `(away)` segment instead of bailing, so away stretches are tracked too.
- Entries older than `retention_days` (default 30) are auto-pruned once the
  log grows past 64 KB (and on `./screenloop prune`).
- `./screenloop audit 72` prints a weekly "where did your time go" breakdown
  by app. Timestamps are timezone-aware; malformed lines are skipped; the
  final open segment is only counted if it is recent (a locked/idle screen is
  never credited).

No daemon, no persistent memory, no screenshots. It cannot capture window
titles (AppleScript has no reliable path from this context) — it logs app-level
time, which is the part ActivityWatch logs too.

## Files

- `screenloop` — the one-file CLI
- `test_screenloop.py` — property tests (15 cases, stdlib only)
- `config.json` — cadence (default 60s) + retention_days (default 30) + away_seconds (default 30)
- data: `~/Library/Application Support/screenloop/` — `log.jsonl` + `.lock`
- `~/Library/LaunchAgents/local.michael.screenloop.plist` — launchd agent

## Commands

```bash
./screenloop tick           # one tick (what launchd runs)
./screenloop audit 72       # time breakdown, last 72 hours
./screenloop reality        # compact "what happened today" for the agent / SuperApp
./screenloop compact        # merge consecutive same-app segments (storage win)
./screenloop status         # last tick, disk usage
./screenloop prune          # drop entries older than retention_days
./screenloop install        # load the launchd agent
./screenloop uninstall      # remove the launchd agent
./screenloop run            # foreground test loop (Ctrl-C to stop)
python3 test_screenloop.py  # run the property tests
```

## Privacy

Only app names are logged. All data stays on this Mac. `./screenloop
uninstall` removes the agent.
