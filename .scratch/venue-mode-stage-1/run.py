#!/usr/bin/env python3
"""Work the stage 1 tickets unattended, one /implement run per ticket.

Picks the frontier (open tickets whose blockers are resolved, lowest number
first), runs `claude -p "/implement <ticket>"` in a fresh session, then checks
that the run committed something and the test suite passes before marking the
ticket resolved.

When a run ends in an error (usage limit, network, crash), it waits and tries
the same ticket again, continuing from whatever the cut-off run left behind.
A run that finishes but leaves no commit or a failing suite gets one more
attempt; after that the ticket is marked ready-for-human and its dependants
are skipped.

Usage:  python3 .scratch/venue-mode-stage-1/run.py [--dry-run] [--only NN]
Stop:   touch .scratch/venue-mode-stage-1/STOP  (checked between runs)
Logs:   .scratch/venue-mode-stage-1/runs/
"""

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ISSUES = HERE / "issues"
RUNS = HERE / "runs"
STOP = HERE / "STOP"
SPEC = ".scratch/venue-mode/spec.md"
BRANCH = "venue-mode-stage-1"

RUN_TIMEOUT = 4 * 3600  # one ticket may not take longer than this
WAIT_DEFAULT = 30 * 60  # wait when the reset time is unknown
MAX_WAITS = 60  # about a day and a half of waiting per ticket
MAX_ATTEMPTS = 2  # completed runs per ticket before handing it to a human

CLAUDE = [
    "claude",
    "-p",
    "--output-format",
    "json",
    "--permission-mode",
    os.environ.get("RUNNER_PERMISSION_MODE", "auto"),
    "--permission-prompts",
    "none",
    "--disallowedTools",
    "Bash(git push:*)",
    *os.environ.get("RUNNER_CLAUDE_ARGS", "").split(),
]

PROMPT = """/implement {ticket}

You are running unattended: nobody can answer questions until the run ends.
- The spec is {spec}. Read it with the ticket.
- Where the ticket or spec leaves a choice open, pick the option closest to
  the spec and record the decision under `## Comments` at the end of the ticket.
- Skip steps the ticket marks as for the operator or as a hardware check; list
  them under `## Comments` as still to do.
- A previous attempt may have been cut off. Check `git status` and
  `git log {base}..HEAD` first and continue from what is there.
- Commit on the current branch. Never push. Don't edit the ticket's Status line.
{extra}"""


def log(msg):
    line = f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    print(line, flush=True)
    with open(RUNS / "runner.log", "a") as f:
        f.write(line + "\n")


def git(*args, check=True):
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=check, capture_output=True, text=True
    ).stdout.strip()


def tickets():
    out = {}
    for path in sorted(ISSUES.glob("[0-9][0-9]-*.md")):
        text = path.read_text()
        status = re.search(r"^\*\*Status:\*\*\s*(\S+)", text, re.M)
        blocked = re.search(r"^\*\*Blocked by:\*\*(.*)$", text, re.M)
        out[path.name[:2]] = {
            "path": path,
            "status": status.group(1) if status else "?",
            "blockers": re.findall(r"\b(\d{2})\b", blocked.group(1)) if blocked else [],
        }
    return out


def set_status(t, status, comment=None):
    text = t["path"].read_text()
    text = re.sub(r"^(\*\*Status:\*\*\s*)\S+", rf"\g<1>{status}", text, count=1, flags=re.M)
    if comment:
        if "\n## Comments" not in text:
            text = text.rstrip("\n") + "\n\n## Comments\n"
        text = text.rstrip("\n") + f"\n\n- Runner, {dt.date.today()}: {comment}\n"
    t["path"].write_text(text)
    git("add", str(t["path"]))
    git("commit", "-q", "-m", f"Mark ticket {t['path'].name[:2]} {status}", "-m",
        "Assisted-by: Claude Opus 5.5")


def frontier(all_tickets, skipped):
    for num, t in all_tickets.items():
        if t["status"] != "ready-for-agent" or num in skipped:
            continue
        if all(all_tickets.get(b, {}).get("status") == "resolved" for b in t["blockers"]):
            return num
    return None


def blocked_by_failure(all_tickets, failed):
    """Every open ticket that depends, directly or not, on a failed one."""
    out = set(failed)
    changed = True
    while changed:
        changed = False
        for num, t in all_tickets.items():
            if num not in out and t["status"] != "resolved" and set(t["blockers"]) & out:
                out.add(num)
                changed = True
    return out


def suite():
    env = dict(os.environ)
    env["PATH"] = f"{Path.home() / '.cargo/bin'}:{env['PATH']}"
    r = subprocess.run(
        "sh firmware/build-engine.sh && python3 -m unittest discover -s tests",
        shell=True, cwd=ROOT, env=env, capture_output=True, text=True, timeout=1800,
    )
    return r.returncode == 0, (r.stdout + r.stderr)[-3000:]


def reset_wait(text):
    """Seconds until the usage limit resets, if the message names a time."""
    m = re.search(r"\|(\d{10})\b", text)  # "usage limit reached|<epoch>"
    if m:
        return max(60, int(m.group(1)) - int(time.time()) + 120)
    return WAIT_DEFAULT


def run_claude(num, t, base, extra, attempt):
    stamp = f"{dt.datetime.now():%Y%m%d-%H%M%S}"
    out_path = RUNS / f"{num}-{stamp}-a{attempt}.json"
    prompt = PROMPT.format(
        ticket=t["path"].relative_to(ROOT), spec=SPEC, base=base, extra=extra
    )
    log(f"ticket {num}: claude run (attempt {attempt}), log {out_path.name}")
    try:
        r = subprocess.run(
            CLAUDE + [prompt], cwd=ROOT, capture_output=True, text=True,
            timeout=RUN_TIMEOUT,
        )
        raw = r.stdout + ("\n--- stderr ---\n" + r.stderr if r.stderr else "")
        code = r.returncode
    except subprocess.TimeoutExpired as e:
        raw, code = f"timeout after {RUN_TIMEOUT}s\n{e.stdout or ''}", -1
    out_path.write_text(raw if isinstance(raw, str) else raw.decode())
    try:
        result = json.loads(r.stdout) if code != -1 else {}
    except (json.JSONDecodeError, UnboundLocalError):
        result = {}
    errored = code != 0 or result.get("is_error", True)
    return errored, raw


def work(num, all_tickets):
    t = all_tickets[num]
    base = git("rev-parse", "HEAD")
    attempts, waits, extra = 0, 0, ""
    while True:
        if STOP.exists():
            log("STOP file found, exiting")
            sys.exit(0)
        errored, raw = run_claude(num, t, base, extra, attempts + 1)
        if errored:
            waits += 1
            if waits > MAX_WAITS:
                set_status(t, "ready-for-human", "runs kept failing with errors; see runs/.")
                return False
            wait = reset_wait(raw)
            tail = raw.strip().splitlines()[-1:] or [""]
            log(f"ticket {num}: run ended in an error ({tail[0][:200]}); "
                f"waiting {wait // 60} min, then retrying")
            time.sleep(wait)
            extra = "\nThe previous run was cut off (usage limit or error). Continue it."
            continue
        attempts += 1
        committed = git("rev-list", "--count", f"{base}..HEAD") != "0"
        dirty = git("status", "--porcelain")
        ok, output = suite()
        if committed and ok and not dirty:
            set_status(t, "resolved")
            log(f"ticket {num}: resolved")
            return True
        problems = []
        if not committed:
            problems.append("no commit was made")
        if dirty:
            problems.append("uncommitted changes remain:\n" + dirty)
        if not ok:
            problems.append("the test suite fails:\n" + output)
        log(f"ticket {num}: finished but not done ({'; '.join(p.splitlines()[0] for p in problems)})")
        if attempts >= MAX_ATTEMPTS:
            set_status(t, "ready-for-human",
                       f"not done after {attempts} runs: {'; '.join(p.splitlines()[0] for p in problems)}. See runs/.")
            return False
        extra = ("\nThe previous run finished, but the runner found:\n- "
                 + "\n- ".join(problems) + "\nFix this and finish the ticket.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="print the order and exit")
    ap.add_argument("--only", help="work just this ticket number, e.g. 03")
    args = ap.parse_args()
    RUNS.mkdir(exist_ok=True)

    if args.dry_run:
        all_tickets, done = tickets(), set()
        order = []
        while True:
            for num in all_tickets:
                t = all_tickets[num]
                if num not in done and t["status"] == "ready-for-agent" and all(
                    b in done or all_tickets[b]["status"] == "resolved" for b in t["blockers"]
                ):
                    order.append(num)
                    done.add(num)
                    break
            else:
                break
        print("order:", " ".join(order) or "(nothing to do)")
        return

    if git("status", "--porcelain", "--untracked-files=no"):
        sys.exit("The working tree has uncommitted changes; commit or stash them first.")
    if git("branch", "--show-current") != BRANCH:
        exists = git("rev-parse", "--verify", "--quiet", BRANCH, check=False)
        git("checkout", "-q", *([] if exists else ["-b"]), BRANCH)
    log(f"runner started on branch {BRANCH}")

    failed = set()
    while True:
        all_tickets = tickets()
        skipped = blocked_by_failure(all_tickets, failed)
        num = args.only if args.only else frontier(all_tickets, skipped)
        if args.only and all_tickets[num]["status"] != "ready-for-agent":
            num = None
        if num is None:
            left = [n for n, t in all_tickets.items() if t["status"] != "resolved"]
            log(f"nothing more to do; not resolved: {' '.join(left) or 'none'}")
            return
        if not work(num, all_tickets):
            failed.add(num)
            log(f"ticket {num}: handed to a human; skipping tickets that depend on it")
        if args.only:
            return


if __name__ == "__main__":
    main()
