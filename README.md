# Muse waker (POC)

A proof of concept, kept on a local branch. Where it should live, and whether it
belongs in AgentCoop at all, is undecided.

**The question it answers:** when a Muse agent's VM is asleep, does loading its
conversation page in a logged-in browser and reloading once wake it?

The tool opens Google Chrome on its own profile directory, loads the page, reloads
once, prints a timestamp for each step and quits Chrome. It types nothing, sends no
Muse message, handles no credentials and does not talk to the gateway.

## Use

It needs `uv` and Google Chrome. Run it on the machine that holds the Muse login.

```bash
# Once: sign in by hand. The cookie stays in ~/.muse-waker/chrome-profile.
./muse_waker.py --login '<conversation URL>'

# Each wake attempt:
./muse_waker.py '<conversation URL>'
```

Output is one line per step: `launched`, `loaded`, `reloaded`, `exit`. Exit codes:

| Code | Meaning |
|------|---------|
| 0 | The page loaded and reloaded. |
| 1 | The DevTools port was already in use. |
| 2 | The browser landed on a different page, usually a login page. |
| 3 | Chrome or the page did not respond in time. |

A wake attempt reloads the live conversation page. Whether that is harmless while
the agent is mid-turn has not been tested, so run it only when the agent is idle
or asleep until that is measured.

## Judging a wake attempt

The tool does not measure anything. Read the gateway before and after:

1. Before the run, note the agent's last poll time and how long its pending wake
   has waited.
2. After the run, note how long until a new poll appears, and whether the pending
   wake is claimed and finished.
3. Count the tool as working only after two or three runs where the agent had not
   polled for a long time before and resumed shortly after. One run can be the VM
   waking by itself.
4. Separately, reload during a turn and check that the worker survives and does
   not reply twice.
