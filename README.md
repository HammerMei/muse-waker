# Muse waker

Wakes a sleeping Muse agent by loading its conversation page.

![A prince leans over a sleeping Muse to wake it](docs/muse-waker.jpg)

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
./muse_waker.py --login 'https://muse.ai/'

# Each wake, without a window:
./muse_waker.py --headless 'https://muse.ai/'

# The same with a visible window:
./muse_waker.py 'https://muse.ai/'
```

| Option | Meaning |
|--------|---------|
| `--login` | Open the page and wait, so you can sign in. Needs a window. |
| `--headless` | Load the page without showing a window. |
| `--profile DIR` | The profile directory that holds the login. Default `~/.muse-waker/chrome-profile`. |
| `--chrome PATH` | The browser to run. Default: the first one found. |
| `--no-keychain` | Do not use the system's key store for the cookies. For a machine reached over SSH. Give it on every run of a profile, from the first. |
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
| 2 | The login has expired: the browser landed on a different page, usually a login page, or the page shows the title muse.ai gives a visitor who is not signed in. Sign in again with `--login`. |
| 3 | The page could not be reached, or the browser or the page did not respond in time. |
| 64 | The command line is wrong. |

## Several agents on one machine

Give each Muse account its own profile directory. Sign in to each one once.

```bash
./muse_waker.py --profile ~/.muse-waker/first --login 'https://muse.ai/'
./muse_waker.py --profile ~/.muse-waker/second --login 'https://muse.ai/'
```

Two runs can overlap. Each browser picks its own DevTools port. One profile takes
one run at a time: a second run on a profile that is open exits with code 1.

## Signing in on a machine without a display

`--login` needs a window. A Linux machine with no display has none, so sign in on
another machine and move the login over as a file of cookies.

```bash
# On the machine where you signed in:
./muse_waker.py --profile ~/.muse-waker/first --export-cookies cookies.json

# Copy cookies.json to the other machine, then there:
./muse_waker.py --headless --profile ~/.muse-waker/first --import-cookies cookies.json 'https://muse.ai/'
rm cookies.json
```

The import run loads the page too, so its exit code says whether the login works
there. Later runs need only `--profile`. A cookie that ends with its browser session
is not in the file: it was gone when the browser that signed in quit. This works between macOS and Linux in both
directions. Copying the profile directory itself does not: each system encrypts the
cookies with its own key.

`cookies.json` is a credential. Whoever holds it is signed in as you. It is written
readable by its owner only. Delete it on both machines once it is imported.

### A Mac reached over SSH

On macOS the browser encrypts cookies with a key from the Keychain. A session that
came in over SSH cannot reach the Keychain, and the browser then keeps the cookies
in memory only. The import run is signed in, and the next run is not.

`--no-keychain` makes the browser use a fixed key in place of the Keychain's:

```bash
./muse_waker.py --headless --no-keychain --profile ~/.muse-waker/first --import-cookies cookies.json 'https://muse.ai/'
./muse_waker.py --headless --no-keychain --profile ~/.muse-waker/first 'https://muse.ai/'
```

Give it on every run of that profile, from the import on. A profile written with
the Keychain's key cannot be read without it, and the other way round, so start
from an empty profile directory. With a fixed key, the permissions on the profile
directory are all that guard the login.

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
