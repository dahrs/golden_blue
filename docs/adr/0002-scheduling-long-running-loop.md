# 0002 Run ticks from a long-running loop

- Status: accepted
- Date: 2026-12-26

## Context

A tick must run every minute (spec §0). The two options were a systemd timer that starts a new process
each minute, or one long-running process that ticks itself.

## Options

- **systemd timer, one process per tick.** Each tick is isolated, and a crash or leak can't carry over.
  The cost: about 1 s of `uv run` and import start-up every minute, and per-tick state (HTTP
  connections, parsed config, the in-memory cache index) is rebuilt every time.
- **Long-running loop** (`golden-blue run`, a systemd service with `Restart=on-failure`). It starts once,
  keeps its HTTP connections and config warm, and sees each tick's previous state. A bug that leaks
  memory or wedges the loop would affect every following tick.

## Decision

Long-running loop, the user's choice. It also matches how an app would run the engine later: as a
background process, not as one cron-like process per tick.

## Consequences

- The loop needs guards that a timer gets for free: no overlapping ticks, missed minutes skipped rather
  than caught up, a per-tick time budget with network timeouts, a clean stop on SIGTERM (spec §0.2).
- A failed tick is caught at the loop boundary and logged. Only a crash of the loop itself relies on
  systemd's restart.
- Users and subscriptions are re-read every tick, so CLI changes apply without a restart.
