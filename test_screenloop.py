#!/usr/bin/env python3
"""
Self-contained tests for the fixed ~/Tools/screenloop/screenloop.

No external deps. Stdlib only. Run with:
    python3 test_screenloop.py

Exits 0 when every test passes, non-zero otherwise.

Each test imports the module fresh (via importlib) and re-points the module
attributes LOG/DATA/FRAMES/CONFIG_PATH at a fresh temp directory, so no
real log, config or frames are touched.
"""
import contextlib
import importlib.util
import io
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import traceback
from datetime import datetime, timedelta
from importlib.machinery import SourceFileLoader

SEED = 20261203
random.seed(SEED)

MODULE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "screenloop")

# ---------------------------------------------------------------- helpers


def load_module(tmp_dir):
    """Import screenloop fresh and point it at temp-dir paths."""
    loader = SourceFileLoader("screenloop", MODULE_PATH)
    spec = importlib.util.spec_from_file_location("screenloop", MODULE_PATH, loader=loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    data = os.path.join(tmp_dir, "data")
    os.makedirs(data, exist_ok=True)
    mod.DATA = data
    mod.LOG = os.path.join(data, "log.jsonl")
    mod.LOCK = os.path.join(data, ".lock")
    mod.CONFIG_PATH = os.path.join(tmp_dir, "config.json")
    return mod


def run_audit(mod, hours=72):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = mod.audit(hours)
    return rc, buf.getvalue()


def run_tick(mod):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = mod.tick()
    return rc, buf.getvalue()


def now_iso(offset_minutes=0.0):
    return (datetime.now().astimezone() - timedelta(minutes=offset_minutes)).isoformat(timespec="seconds")


def parse_fmt(s):
    """Parse an audit fmt string ('20m', '1h05m') to seconds."""
    s = s.strip()
    m = re.fullmatch(r"(\d+)h(\d+)m", s)
    if m:
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60
    m = re.fullmatch(r"(\d+)m", s)
    if m:
        return int(m.group(1)) * 60
    raise ValueError(f"unparseable duration: {s!r}")


def by_app_rows(out):
    """Parse the '## By app' table into {app: seconds}."""
    if "## By app" not in out:
        return {}
    section = out.split("## By app", 1)[1]
    section = section.split("##", 1)[0]  # stop at '## Top window titles'
    rows = {}
    for line in section.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if not cells or cells[0] == "app":
            continue
        if all(set(c) <= {"-"} and c for c in cells):
            continue  # separator row
        if len(cells) >= 2:
            app, secs = cells[0], cells[1]
            if app:
                rows[app] = parse_fmt(secs)
    return rows


def log_lines(*lines):
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- tests

TESTS = []


def test(name):
    def deco(fn):
        TESTS.append((name, fn))
        return fn

    return deco


@test("load_config: missing file returns defaults")
def t_load_missing():
    with tempfile.TemporaryDirectory(prefix="sl-test-") as td:
        mod = load_module(td)
        assert mod.load_config() == mod.DEFAULT_CONFIG


@test("load_config: malformed JSON returns defaults")
def t_load_malformed():
    with tempfile.TemporaryDirectory(prefix="sl-test-") as td:
        mod = load_module(td)
        with open(mod.CONFIG_PATH, "w") as f:
            f.write("{ not valid json !!!")
        assert mod.load_config() == mod.DEFAULT_CONFIG


@test("load_config: non-dict JSON (list) returns defaults")
def t_load_non_dict():
    with tempfile.TemporaryDirectory(prefix="sl-test-") as td:
        mod = load_module(td)
        with open(mod.CONFIG_PATH, "w") as f:
            f.write("[1, 2, 3]")
        assert mod.load_config() == mod.DEFAULT_CONFIG


@test("load_config: partial config honors valid keys, defaults the rest")
def t_load_partial():
    with tempfile.TemporaryDirectory(prefix="sl-test-") as td:
        mod = load_module(td)
        with open(mod.CONFIG_PATH, "w") as f:
            json.dump({"cadence_seconds": 30, "unknown_key": "ignored"}, f)
        cfg = mod.load_config()
        assert cfg["cadence_seconds"] == 30
        assert "unknown_key" not in cfg


@test("load_config: broken key value falls back to default (valid keys honored)")
def t_load_broken_value():
    with tempfile.TemporaryDirectory(prefix="sl-test-") as td:
        mod = load_module(td)
        with open(mod.CONFIG_PATH, "w") as f:
            json.dump({"cadence_seconds": "not-a-number"}, f)
        cfg = mod.load_config()
        assert cfg["cadence_seconds"] == mod.DEFAULT_CONFIG["cadence_seconds"]


@test("audit: skips malformed lines, tolerates missing/empty fields, keeps valid entries")
def t_audit_skips_malformed():
    with tempfile.TemporaryDirectory(prefix="sl-test-") as td:
        mod = load_module(td)
        valid = [
            {"ts": now_iso(10), "app": "Safari", "title": "Docs"},
            {"ts": now_iso(5), "app": "Notes"},               # missing title -> tolerated
            {"ts": now_iso(1), "app": "Mail", "title": ""},   # empty title -> tolerated
        ]
        malformed = [
            "foo",                                             # valid JSON, not a dict
            "123",
            "[1, 2]",
            '{"app": "BadMissingTs"}',                        # missing ts
            '{"app": "BadBadTs", "ts": "garbage-timestamp"}',  # invalid ts
            '{"ts": "' + now_iso(2) + '"}',                    # missing app
            '{"ts": "' + now_iso(2) + '", "app": ""}',        # empty app
            '{"ts": "' + now_iso(2) + '", "app": "   "}',     # whitespace-only app
            "not json at all {",
            "",                                                # blank line
        ]
        lines = [json.dumps(v) for v in valid] + malformed
        with open(mod.LOG, "w") as f:
            f.write(log_lines(*lines))
        rc, out = run_audit(mod, hours=72)
        assert rc == 0, f"audit should return 0 with valid entries, got {rc}"
        assert "Total logged" in out
        assert "Safari" in out
        assert "Notes" in out
        assert "Mail" in out
        assert "BadMissingTs" not in out
        assert "BadBadTs" not in out


@test("audit: empty log returns 1 and prints cleanly")
def t_audit_empty_log():
    with tempfile.TemporaryDirectory(prefix="sl-test-") as td:
        mod = load_module(td)
        with open(mod.LOG, "w") as f:
            f.write("")
        rc, out = run_audit(mod, hours=72)
        assert rc == 1, f"audit on empty log should return 1, got {rc}"
        assert out.strip(), "audit should print something, not nothing"
        assert "no log" in out.lower()
        # whitespace-only log behaves the same
        with open(mod.LOG, "w") as f:
            f.write("   \n\n  \n\n")
        rc, out = run_audit(mod, hours=72)
        assert rc == 1
        assert "no log" in out.lower()


@test("audit: missing log returns 1")
def t_audit_missing_log():
    with tempfile.TemporaryDirectory(prefix="sl-test-") as td:
        mod = load_module(td)
        rc, out = run_audit(mod, hours=72)  # LOG does not exist
        assert rc == 1
        assert out.strip()


@test("tick: unchanged frontmost app returns 2 and appends nothing")
def t_tick_unchanged():
    with tempfile.TemporaryDirectory(prefix="sl-test-") as td:
        mod = load_module(td)
        mod.get_frontmost = lambda: ("Safari", "")
        rc, out1 = run_tick(mod)
        assert rc == 0, f"first tick should log, got {rc}"
        rc, out2 = run_tick(mod)
        assert rc == 2, f"second tick should be 'unchanged', got {rc}"
        assert "unchanged" in out2.lower()
        with open(mod.LOG) as f:
            logged = [l for l in f if l.strip()]
        assert len(logged) == 1, f"second tick must not append a line, got {len(logged)}"


@test("tick: no frontmost window logs an (away) segment")
def t_tick_no_frontmost():
    with tempfile.TemporaryDirectory(prefix="sl-test-") as td:
        mod = load_module(td)
        mod.get_frontmost = lambda: (None, None)
        rc, out = run_tick(mod)
        assert rc == 0, f"away tick should log, got {rc}"
        assert "away" in out.lower()
        with open(mod.LOG) as f:
            logged = [json.loads(l) for l in f if l.strip()]
        assert len(logged) == 1
        assert logged[0]["app"] == "(away)"
        # second away tick is unchanged
        rc, out = run_tick(mod)
        assert rc == 2


@test("append_log/last_line: round trip across processes")
def t_append_round_trip():
    with tempfile.TemporaryDirectory(prefix="sl-test-") as td:
        mod = load_module(td)
        entry = {
            "ts": mod.now_iso(),
            "app": random.choice(["Safari", "Notes", "Mail"]),
        }
        mod.append_log(entry)
        # read it back from a fresh process (one process writes, the next reads)
        child_src = (
            "import sys, json, importlib.util\n"
            "from importlib.machinery import SourceFileLoader\n"
            f"loader = SourceFileLoader('screenloop', {MODULE_PATH!r})\n"
            f"spec = importlib.util.spec_from_file_location('screenloop', {MODULE_PATH!r}, loader=loader)\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "loader.exec_module(mod)\n"
            "mod.LOG = sys.argv[1]\n"
            "e = mod.last_line()\n"
            "print(json.dumps(e) if e else '')\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", child_src, mod.LOG],
            capture_output=True, text=True, timeout=60,
        )
        assert proc.returncode == 0, f"child process failed: {proc.stderr}"
        child_entry = json.loads(proc.stdout.strip() or "null")
        assert isinstance(child_entry, dict), f"expected dict, got {type(child_entry)}"
        assert child_entry == entry, f"round-trip mismatch: {child_entry!r} vs {entry!r}"


@test("last_line: skips blank/broken lines, returns most recent valid entry")
def t_last_line_skips():
    with tempfile.TemporaryDirectory(prefix="sl-test-") as td:
        mod = load_module(td)
        first = {"ts": now_iso(2), "app": "Safari"}
        second = {"ts": now_iso(1), "app": "Notes"}
        lines = [
            json.dumps(first),
            "",
            "{ broken json !!!",
            json.dumps(second),
            "",
            "foo",  # valid JSON but not a dict -> malformed
        ]
        with open(mod.LOG, "w") as f:
            f.write(log_lines(*lines))
        entry = mod.last_line()
        assert isinstance(entry, dict), f"expected dict, got {type(entry)}"
        assert entry["app"] == "Notes", f"expected latest valid entry (Notes), got {entry}"



@test("audit: total time math — parse Total logged and by-app rows")
def t_audit_total_math():
    with tempfile.TemporaryDirectory(prefix="sl-test-") as td:
        mod = load_module(td)
        base = datetime.now().astimezone() - timedelta(minutes=20)
        apps = ["Safari", "Safari", "Notes", "Safari"]
        entries = [
            {"ts": (base + timedelta(minutes=5 * i)).isoformat(timespec="seconds"),
             "app": apps[i]}
            for i in range(4)
        ]
        with open(mod.LOG, "w") as f:
            for e in entries:
                f.write(json.dumps(e) + "\n")
        rc, out = run_audit(mod, hours=72)
        assert rc == 0
        total_match = re.search(r"Total logged: \*\*([^*]+)\*\*", out)
        assert total_match, f"no 'Total logged' line in output:\n{out}"
        total_sec = parse_fmt(total_match.group(1))
        assert 14.0 * 60 <= total_sec <= 16.0 * 60, (
            f"expected ~15 minutes total (last open segment excluded), got {total_sec}s (raw: {total_match.group(1)!r})"
        )
        rows = by_app_rows(out)
        assert "Safari" in rows, f"Safari row missing from {out!r}"
        assert "Notes" in rows, f"Notes row missing from {out!r}"
        assert 9.0 * 60 <= rows["Safari"] <= 11.0 * 60, (
            f"Safari expected ~10m, got {rows['Safari']}s"
        )
        assert 4.0 * 60 <= rows["Notes"] <= 6.0 * 60, (
            f"Notes expected ~5m, got {rows['Notes']}s"
        )


@test("last_line: all malformed log returns None (no crash)")
def t_last_line_all_malformed():
    with tempfile.TemporaryDirectory(prefix="sl-test-") as td:
        mod = load_module(td)
        lines = [
            "foo",
            "123",
            "[1, 2]",
            '{"app": "Safari"}',
            '{"ts": "not-a-date", "app": "Safari"}',
            '{"ts": "' + now_iso(1) + '"}',
            '{"ts": "' + now_iso(1) + '", "app": ""}',
            '{"ts": "' + now_iso(1) + '", "app": "   "}',
            "{ broken !!!",
            "",
        ]
        with open(mod.LOG, "w") as f:
            f.write(log_lines(*lines))
        assert mod.last_line() is None


@test("now_iso: parseable and recent")
def t_now_iso():
    with tempfile.TemporaryDirectory(prefix="sl-test-") as td:
        mod = load_module(td)
        ts = mod.now_iso()
        parsed = datetime.fromisoformat(ts)
        assert (datetime.now().astimezone() - parsed).total_seconds() < 60


# ---------------------------------------------------------------- runner

@test("prune: drops entries older than retention, keeps recent")
def t_prune_retention():
    with tempfile.TemporaryDirectory(prefix="sl-test-") as td:
        mod = load_module(td)
        mod.CONFIG_PATH = os.path.join(td, "config.json")
        with open(mod.CONFIG_PATH, "w") as f:
            json.dump({"cadence_seconds": 60, "retention_days": 30}, f)
        old = (datetime.now().astimezone() - timedelta(days=45)).isoformat(timespec="seconds")
        recent = (datetime.now().astimezone() - timedelta(days=2)).isoformat(timespec="seconds")
        with open(mod.LOG, "w") as f:
            f.write(json.dumps({"ts": old, "app": "Safari"}) + "\n")
            f.write(json.dumps({"ts": recent, "app": "Notes"}) + "\n")
        rc = mod.prune()
        assert rc == 0
        with open(mod.LOG) as f:
            kept = [json.loads(l) for l in f if l.strip()]
        assert len(kept) == 1
        assert kept[0]["app"] == "Notes"


@test("config: retention_days is loaded and validated")
def t_config_retention():
    with tempfile.TemporaryDirectory(prefix="sl-test-") as td:
        mod = load_module(td)
        with open(mod.CONFIG_PATH, "w") as f:
            json.dump({"cadence_seconds": 60, "retention_days": 7}, f)
        cfg = mod.load_config()
        assert cfg["retention_days"] == 7
        with open(mod.CONFIG_PATH, "w") as f:
            json.dump({"cadence_seconds": 60, "retention_days": 0}, f)
        cfg = mod.load_config()
        assert cfg["retention_days"] == 30



@test("tick: idle > 50s logs (away) even with a frontmost app")
def t_tick_idle_away():
    with tempfile.TemporaryDirectory(prefix="sl-test-") as td:
        mod = load_module(td)
        mod.get_frontmost = lambda: ("Safari", "")
        mod.idle_seconds = lambda: 120.0
        rc, out = run_tick(mod)
        assert rc == 0
        with open(mod.LOG) as f:
            logged = [json.loads(l) for l in f if l.strip()]
        assert logged[0]["app"] == "(away)"


@test("tick: logs window title when available")
def t_tick_window_title():
    with tempfile.TemporaryDirectory(prefix="sl-test-") as td:
        mod = load_module(td)
        mod.get_frontmost = lambda: ("Safari", "GitHub - repo")
        mod.idle_seconds = lambda: 0.0
        rc, out = run_tick(mod)
        assert rc == 0
        with open(mod.LOG) as f:
            logged = [json.loads(l) for l in f if l.strip()]
        assert logged[0]["win"] == "GitHub - repo"



@test("compact: merges consecutive same-app segments, keeps first timestamp")
def t_compact():
    with tempfile.TemporaryDirectory(prefix="sl-test-") as td:
        mod = load_module(td)
        with open(mod.LOG, "w") as f:
            f.write(json.dumps({"ts": "2026-12-03T10:00:00+01:00", "app": "Safari", "win": "A"}) + "\n")
            f.write(json.dumps({"ts": "2026-12-03T10:01:00+01:00", "app": "Safari", "win": "A"}) + "\n")
            f.write(json.dumps({"ts": "2026-12-03T10:02:00+01:00", "app": "Notes", "win": "B"}) + "\n")
            f.write(json.dumps({"ts": "2026-12-03T10:03:00+01:00", "app": "Safari", "win": "A"}) + "\n")
        rc = mod.compact()
        assert rc == 0
        with open(mod.LOG) as f:
            kept = [json.loads(l) for l in f if l.strip()]
        assert len(kept) == 3
        assert kept[0]["ts"] == "2026-12-03T10:00:00+01:00"
        assert kept[0]["app"] == "Safari"


def main():
    passed = 0
    failures = 0
    for name, fn in TESTS:
        try:
            fn()
            print(f"PASS  {name}")
            passed += 1
        except Exception as e:
            print(f"FAIL  {name}")
            print(f"      {e}")
            print(traceback.format_exc().rstrip())
            failures += 1
    print()
    total = passed + failures
    print(f"=== summary: {passed}/{total} passed, {failures} failed ===")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
