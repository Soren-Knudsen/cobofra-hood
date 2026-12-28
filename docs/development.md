# Development

- `custom_components/cobofra`: the Home Assistant integration
- `src/cobofra_tool`: the recording tool that found the commands

## Tests

| Tests | Command |
|---|---|
| Integration, with a simulated hood | `python tests_ha/run.py` (needs `pytest-homeassistant-custom-component`) |
| Recording tool, with made-up payloads | `uv run pytest` |

## Test report

Last updated 2026-12-28.

| What | Result |
|---|---|
| 68 tests in Home Assistant 2026.10.4, simulated hood | Passed |
| The same 68 tests in 2026.12.3, with one test-kit helper stubbed because no kit exists for it yet | Passed |
| `hood.py` from a Mac to the real hood: connect, read status, stay connected 16 s, disconnect | Worked |
| All light and fan commands to the real hood, sent with `hood replay` | Confirmed by the hood |
| Light and fan commands to the real hood, sent by the integration | Not tested |
| Setting a new PIN: MY HOOD did it in the recording, and the integration sends the same bytes | Not tested on the real hood |
| Setup, PIN entry and control in a real Home Assistant, directly or through a proxy | Not tested |
| MY HOOD while Home Assistant is connected | Not tested |

## Protocol

Captured 2026-12-28.

All commands are written without response to `a0e40002-…`. Replies and updates arrive as
notifications on `a0e40003-…`. `PP PP` is the hood's PIN in two
bytes; it is in the capture and must not go into shared code.

| Command | Bytes |
|---|---|
| Read status | `00 PP PP 01 01 00 00` |
| Light on / off | `00 PP PP 02 09 64 00 00` / `00 PP PP 02 09 00 00 00` |
| Fan speed 1, 2 | `00 PP PP 02 07 01 00 00`, `00 PP PP 02 07 02 00 00` |
| Fan speed 3, 4 | `00 PP PP 03 07 03 00 00`, `00 PP PP 03 07 04 00 00` |
| Fan off | `00 PP PP 03 07 00 00 00` |
| Set a new PIN `NN NN` | `00 00 00 03 05 NN NN 00 00` |

Status is `00 PP PP 06 01 SS LL 00 01 00`: `SS` is the fan speed (0-4) and `LL` the light
(`00` or `64`, which is 100). The hood confirms a command with `00 PP PP 02 RR 00` (`RR` is `07`
or `09`), then sends a new status. It also sends a status when the physical remote is used. It confirms a
new PIN with `00 NN NN 02 05 00` and sends no status.

PIN `ABCD` is sent as the numbers `CD`, `AB`. This fits both PINs in the recording, but has not been checked
against the app. If the app and Home Assistant disagree about a PIN, `encode_pin` in `protocol.py` is wrong.

Not known:

- Why speeds 1 and 2 use `02` where 0, 3 and 4 use `03`. Send each speed as captured.
- Whether light values between `00` and `64` dim the light.
- What the values behind `01 0e` (`00 00 00 00`) and `01 0f` (`67 02 00 00`) mean.
- When the hood checks `PP PP`. It answered a status request with a wrong PIN, using its own PIN in the
  answer, and it accepted a new PIN from an app that sent `00 00` as the old one. Whether it needs
  something else first, such as a button press, and whether it checks the PIN for light and fan is unknown.
- Timer: the app sent nothing to the hood during the timer steps.

In the 2026-12-28 capture the step names run one step late, because each action was done before Enter.

## Recording tool

Finds the hood's commands by recording the MY HOOD app on an iPhone. It needs a Mac.

Run it in Terminal or the Claude app's Terminal panel, and allow Bluetooth when macOS asks.

| Command | What it does | Sends commands to the hood |
|---|---|---|
| `uv run hood watch` | Shows the hood's broadcast and every change to it | No, never connects |
| `uv run hood inspect --save captures/gatt.json` | Lists services and listens for notifications | No |
| `uv run hood capture` | Records MY HOOD on a cabled iPhone, step by step | No, the app does |
| `uv run hood decode captures/<folder>` | Shows only the hood's traffic, next to each step | No |
| `uv run hood replay captures/<folder> 12 15` | Sends those captured writes again, unchanged | Yes, after you type `yes` or add `--yes` |

### Before a capture

1. Install `idevicebtlogger`: `brew install libimobiledevice`.
2. On the iPhone, install Apple's Bluetooth logging profile from
   https://developer.apple.com/bug-reporting/profiles-and-logs/?name=bluetooth and restart the phone.
3. Connect the iPhone by cable, unlock it, and close nRF Connect and MY HOOD.

Remove the profile when you are finished. `captures/` is ignored by git because a raw
trace holds all of the phone's Bluetooth traffic, not only the hood's.
