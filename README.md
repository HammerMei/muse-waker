# Muse waker

Wakes a sleeping Muse agent by loading its conversation page.

A Muse agent runs in a VM that goes to sleep when nobody is looking at it. While it
sleeps it does not poll anything, so a message that waits for it elsewhere stays
unread. Loading the agent's conversation page in a signed-in browser wakes the VM.
This tool does that one thing, without a person.

It opens Chrome or Chromium on its own profile directory, loads the page, keeps it
open for 20 seconds, prints a timestamp for each step and quits the browser. It
types nothing, sends no Muse message and handles no credentials. You sign in by
hand, once, and the cookie stays in the profile directory.

It runs on macOS and Linux. It needs [`uv`](https://docs.astral.sh/uv/) and Google
Chrome or Chromium.

## Use

```bash
# Once: sign in by hand, then quit that browser.
./muse_waker.py --login '<conversation URL>'

# Each wake, without a window:
./muse_waker.py --headless '<conversation URL>'

# The same with a visible window:
./muse_waker.py '<conversation URL>'
```

| Option | Meaning |
|--------|---------|
| `--login` | Open the page and wait, so you can sign in. Needs a window. |
| `--headless` | Load the page without showing a window. |
| `--profile DIR` | The profile directory that holds the login. Default `~/.muse-waker/chrome-profile`. |
| `--chrome PATH` | The browser to run. Default: the first one found. |
| `--dwell S` | Seconds to keep the page open after it has loaded. Default 20. |
| `--load-timeout S` | Seconds to wait for the page to load. Default 60. |
| `--port N` | The local DevTools port. Default: one that is free. |
| `--trace` | Print every request the page makes: time, method and URL without its query. |

The browser is the first of these that exists: Google Chrome or Chromium in
`/Applications`, then `google-chrome`, `google-chrome-stable`, `chromium` and
`chromium-browser` on the `PATH`.

Output is one line per step: `launched`, `loaded`, `exit`. Exit codes:

| Code | Meaning |
|------|---------|
| 0 | The page loaded. |
| 1 | No browser was found, or the `--port` given was already in use. |
| 2 | The browser landed on a different page, usually a login page. Sign in again with `--login`. |
| 3 | The browser or the page did not respond in time. |

## Several agents on one machine

Give each Muse account its own profile directory. Sign in to each one once.

```bash
./muse_waker.py --profile ~/.muse-waker/mallet --login '<mallet conversation URL>'
./muse_waker.py --profile ~/.muse-waker/billow --login '<billow conversation URL>'
```

Two runs can overlap. Each one picks its own DevTools port.

## With AgentCoop

[AgentCoop](https://github.com/HammerMei/agentcoop) can run a command when a wake
has waited unclaimed for an agent. That command is this tool:

```bash
coop --config ~/.coop/mallet.toml doorbell run --after 60 -- \
  /path/to/muse_waker.py --headless --profile ~/.muse-waker/mallet '<conversation URL>'
```

`--after 60` leaves an agent that is awake a minute to take the wake by itself. One
`coop doorbell run` serves one agent, so two agents are two commands, each with its
own connection file and its own profile.

## Signing in on a machine without a display

`--login` needs a window. On a Linux machine with no display there is none. A way
to sign in there has not been worked out yet.

## Tests

```bash
uv run --with pytest --with websockets pytest
```

`test_real_browser.py` loads a local page in a real headless browser. It is skipped
on a machine with neither Chrome nor Chromium.

## License

MIT. See [LICENSE](LICENSE).
