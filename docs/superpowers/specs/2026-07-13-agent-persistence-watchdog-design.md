# Agent persistence: ONLOGON + 5-minute watchdog

Date: 2026-07-13
Status: approved

## Problem

The self-serve installer (`server/api.py`, the `_PS_INSTALL` heredoc) registers the
Windows agent with a single scheduled task using `schtasks /SC ONLOGON`, then starts
one hidden process. `ONLOGON` fires **only at an interactive Windows logon**. There is
no crash-restart and no periodic trigger, so if that process ever stops — crash, user
logoff, or sleep/resume without a fresh logon — nothing relaunches the agent until the
next logon.

Observed in production (droplet `monitor.getcoverageins.com`, 2026-07-13): machine
`LESTER` enrolled 2026-06-29 18:58 UTC, shipped 4 activity events over a 31-second
window (the install + dashboard-check), `last_seen_ts` 18:59:37, and then went silent
for two weeks. `agent_health` has zero rows. The computer stayed on; the agent process
did not come back. Net effect: the tracker records nobody.

## Goal

The agent stays running on a machine that is left on for days, and recovers on its own
after a crash — without requiring admin rights (employee self-enroll must keep working).

## Design

All changes are confined to the `_PS_INSTALL` PowerShell template in `server/api.py`.
No changes to the agent Python code or the prebuilt `.exe`; no rebuild required. The
agent's own outbox already buffers-and-retries and survives abrupt kills, so a
relaunched process resumes cleanly without data loss.

### 1. watchdog.ps1 (written next to the exe at install)

Written to `%LOCALAPPDATA%\CoverageAgent\watchdog.ps1`. Its whole job is
check-before-launch so two agents never run at once:

```powershell
$Exe = Join-Path $env:LOCALAPPDATA 'CoverageAgent\coverage-agent.exe'
if (-not (Get-Process -Name 'coverage-agent' -ErrorAction SilentlyContinue)) {
    Start-Process -FilePath $Exe -WindowStyle Hidden
}
```

### 2. Two per-user scheduled tasks (no admin)

- `CoverageAgent` — `/SC ONLOGON` — instant start at login (unchanged fast path).
- `CoverageAgentWatchdog` — `/SC MINUTE /MO 5` — runs
  `powershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File watchdog.ps1`
  every 5 minutes. Restarts the agent within 5 min of any crash and keeps it alive on a
  machine that is simply left on.

`ExecutionPolicy Bypass` is scoped to the single watchdog invocation, not machine-wide.

### 3. Start now (unchanged)

`Start-Process` the exe hidden immediately after install, so it runs without waiting for
the first watchdog tick.

## Why this is safe

- **No duplicate agents:** the `Get-Process` gate in watchdog.ps1 means the 5-min task is
  a no-op whenever the agent is already running.
- **No data loss on restart:** the agent buffers events in a local SQLite outbox
  (`agent_outbox.db`) and ships with retry; a relaunched process drains the same outbox.
- **Still no admin:** per-user `LOCALAPPDATA` dir + per-user tasks. Employee self-enroll
  is unaffected.

## Deploy / rollout

1. Edit `server/api.py`, commit, push.
2. On the droplet: `git -C /opt/coverage pull && systemctl restart coverage`.
3. Re-run the install one-liner on `LESTER` (and any future machine) so the two-task
   setup replaces the old single task. `schtasks ... /F` overwrites the existing
   `CoverageAgent` task in place.
4. Machines installed before this change keep the stale single `ONLOGON` task until they
   re-run the installer. There is no server-push to existing agents; re-install is the
   upgrade path.

## Verification

The installer is PowerShell and can't be unit-tested from macOS. After deploy, fetch the
rendered `/install.ps1?code=...` from the running server and confirm:
- `watchdog.ps1` content is written correctly (proper `$env:LOCALAPPDATA` expansion),
- both `schtasks /Create` lines are present and syntactically valid,
- the immediate `Start-Process` line is retained.
End-to-end confirmation is the `LESTER` re-install producing a fresh `last_seen_ts` and
`agent_health` rows, plus continued check-ins past the next hour.

## Out of scope (YAGNI)

Windows service / nssm wrapper; agent self-watchdog (parent monitors child); any exe
rebuild. These were the heavier options considered and not chosen.
