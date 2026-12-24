# Muse waker

Wakes a sleeping Muse agent by loading its conversation page.

A Muse agent runs in a VM that goes to sleep when nobody is looking at it. While it
sleeps it does not poll anything, so a message that waits for it elsewhere stays
unread. Loading the agent's conversation page in a signed-in browser wakes the VM.
This tool does that one thing, without a person.

It opens Chrome or Chromium on its own profile directory, loads the page, keeps it
open for 20 seconds, prints a timestamp for each step and quits the browser. It
types nothing and sends no Muse message. You sign in by hand, once, and the cookie
stays in the profile directory.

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
| `--export-cookies FILE` | Write the profile's login cookies to FILE and exit. Takes no URL. |
| `--import-cookies FILE` | Put the cookies from FILE into the profile, then load the page as usual. |
| `--trace` | Print every request the page makes: time, method and URL without its query. |

The browser is the first of these that exists: Google Chrome or Chromium in
`/Applications`, then `google-chrome`, `google-chrome-stable`, `chromium` and
`chromium-browser` on the `PATH`.

Output is one line per step: `launched`, `loaded`, `exit`. Exit codes:

| Code | Meaning |
|------|---------|
| 0 | The page loaded. |
| 1 | It could not start: no browser was found, the browser exited at once (the profile may be open in another browser), or the cookie file is not usable. |
| 2 | The browser landed on a different page, usually a login page. Sign in again with `--login`. |
| 3 | The page could not be reached, or the browser or the page did not respond in time. |
| 64 | The command line is wrong. |

## Several agents on one machine

Give each Muse account its own profile directory. Sign in to each one once.

```bash
./muse_waker.py --profile ~/.muse-waker/mallet --login '<mallet conversation URL>'
./muse_waker.py --profile ~/.muse-waker/billow --login '<billow conversation URL>'
```

Two runs can overlap. Each browser picks its own DevTools port. One profile takes
one run at a time: a second run on a profile that is open exits with code 1.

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

`--login` needs a window. A Linux machine with no display has none, so sign in on
another machine and move the login over as a file of cookies.

```bash
# On the machine where you signed in:
./muse_waker.py --profile ~/.muse-waker/mallet --export-cookies cookies.json

# Copy cookies.json to the other machine, then there:
./muse_waker.py --headless --profile ~/.muse-waker/mallet --import-cookies cookies.json '<conversation URL>'
rm cookies.json
```

The import run loads the page too, so its exit code says whether the login works
there. Later runs need only `--profile`. A cookie that ends with its browser session
is not in the file: it was gone when the browser that signed in quit. This works between macOS and Linux in both
directions. Copying the profile directory itself does not: each system encrypts the
cookies with its own key.

`cookies.json` is a credential. Whoever holds it is signed in as you. It is written
readable by its owner only. Delete it on both machines once it is imported.

On Ubuntu 23.10 and later, install Chrome from Google's package. A Chrome unpacked
into a home directory does not start there: the system refuses it a sandbox.

## Tests

```bash
uv run --with pytest --with websockets pytest
```

`test_real_browser.py` loads a local page in a real headless browser. It is skipped
on a machine with neither Chrome nor Chromium.

## License

MIT. See [LICENSE](LICENSE).
