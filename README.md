# Cobofra Hood for Home Assistant

Controls a Cobofra Bluetooth cooker hood (the ones used with the MY HOOD app) from Home Assistant, locally
and without the cloud. This is an unofficial project with no connection to Cobofra.

It is new: light and fan control from Home Assistant has not been tested on a real hood yet.
See the [test report](#test-report-2026-12-28).

## Home Assistant integration

`custom_components/cobofra` adds the hood as a fan with four speeds (`fan.cobofra`) and a light
(`light.cobofra`). It needs Home Assistant 2026.10 or newer, and a Bluetooth adapter or an
[ESPHome Bluetooth proxy](https://esphome.io/components/bluetooth_proxy) with active connections near the hood.

### Install

1. Make a Home Assistant backup.
2. Click the button, download Cobofra Hood and restart Home Assistant.

   [![Open Cobofra Hood in the Marketplace of your Home Assistant.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=Soren-Knudsen&repository=cobofra-hood&category=integration)

3. Click this button and enter the hood's PIN. If you do not know it, choose four digits and turn on
   "Set this as the hood's new PIN". You do not need the MY HOOD app, but if a phone has it, close it first.
   The hood must be within Bluetooth range.

   [![Add Cobofra Hood to your Home Assistant.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=cobofra)

If the first button does not work, open the Marketplace (HACS before 2026.11) and add
`https://github.com/Soren-Knudsen/cobofra-hood` as a custom repository of type Integration. You can also copy
`custom_components/cobofra` to `/config/custom_components/cobofra` yourself.

### Remove

Delete the hood under Devices & services, remove it in the Marketplace (or delete the folder) and restart.

### How it behaves

- It stays connected, so changes made with the physical remote show up right away. MY HOOD probably
  cannot connect at the same time. To use the app, disable the integration first.
- A command counts only when the hood confirms it. Otherwise Home Assistant shows an error.
- When the connection is lost, both entities become unavailable, and it reconnects by itself.
- Turning the fan on without a speed uses the last speed, or 2 the first time, like the remote.
- To change the PIN later, choose Reconfigure on the hood. Phones with MY HOOD must then use the new PIN.
- PIN `ABCD` is sent as the numbers `CD`, `AB`. This fits both PINs in the recording, but has not been
  checked against the app. If setup rejects the right PIN, or MY HOOD rejects one set here, `encode_pin` in
  `protocol.py` is wrong.
- There is no dimming, timer or filter entity, because no recording shows how they work.

Tests: `python tests_ha/run.py` with `pytest-homeassistant-custom-component`.

### Test report, 2026-12-28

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

## Recording tool

Investigates a Cobofra Bluetooth cooker hood (the ones used with the MY HOOD app).
It finds the hood's commands by recording the app. Every command in the protocol table has been sent from a Mac and confirmed by the hood (2026-12-28).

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

## Protocol (captured 2026-12-28)

All commands are written without response to `a0e40002-…`. Replies and updates arrive as
notifications on `a0e40003-…`. `PP PP` is two bytes that belong to this hood's pairing; they are
in the capture and must not go into shared code.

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
or `09`), then sends a new status. It confirms a new PIN with `00 NN NN 02 05 00` and sends no status. It also sends a status when the physical remote is used.

Not known:

- Why speeds 1 and 2 use `02` where 0, 3 and 4 use `03`. Send each speed as captured.
- Whether light values between `00` and `64` dim the light.
- What the values behind `01 0e` (`00 00 00 00`) and `01 0f` (`67 02 00 00`) mean.
- When the hood checks `PP PP`. It answered a status request with a wrong PIN, using its own PIN in the
  answer, and it accepted a new PIN from an app that sent `00 00` as the old one. Whether it needs
  something else first, such as a button press, and whether it checks the PIN for light and fan is unknown.
- Timer: the app sent nothing to the hood during the timer steps.

In the 2026-12-28 capture the step names run one step late, because each action was done before Enter.

Tests: `uv run pytest`. They use made-up payloads.
