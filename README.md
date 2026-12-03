# screenloop

Our own screenshot loop. Tiny, local, no daemon.

## What it does

- Every `cadence_seconds` (default 60), one short-lived Python process asks
  the Mac which app is frontmost.
- Only when the app **changes** is a line written to
  `log.jsonl` (`{ts, app}` — ~100 bytes per line). Nothing else is stored.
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
- `config.json` — cadence (default 60s)
- data: `~/Library/Application Support/screenloop/` — `log.jsonl` + `.lock`
- `~/Library/LaunchAgents/local.michael.screenloop.plist` — launchd agent

## Commands

```bash
./screenloop tick           # one tick (what launchd runs)
./screenloop audit 72       # time breakdown, last 72 hours
./screenloop status         # last tick, disk usage
./screenloop install        # load the launchd agent
./screenloop uninstall      # remove the launchd agent
./screenloop run            # foreground test loop (Ctrl-C to stop)
python3 test_screenloop.py  # run the property tests
```

## Privacy

Only app names are logged. All data stays on this Mac. `./screenloop
uninstall` removes the agent.
