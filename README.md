# Cobofra Hood for Home Assistant

Control a Cobofra Bluetooth cooker hood from Home Assistant, locally and without the cloud. It is made for
hoods that work with the MY HOOD app, but you do not need the app.

- **Fan:** off and four speeds
- **Light:** on and off
- **Remote:** changes made with the hood's own remote show up right away
- **PIN:** set or change it from Home Assistant

> [!NOTE]
> This is new. The hood accepted every light and fan command from a computer, but control from Home Assistant
> and setting the PIN have not been tried on a real hood yet. [What has been tested](docs/development.md#test-report)

## Requirements

- Home Assistant 2026.10 or newer
- Bluetooth near the hood: an adapter in Home Assistant, or an
  [ESPHome Bluetooth proxy](https://esphome.io/components/bluetooth_proxy) with active connections

## Install

1. Download Cobofra Hood, then restart Home Assistant.

   [![Open Cobofra Hood in the Marketplace of your Home Assistant.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=Soren-Knudsen&repository=cobofra-hood&category=integration)

2. Add the hood and enter its PIN. If you do not know the PIN, choose four digits and turn on
   **Set this as the hood's new PIN**.

   [![Add Cobofra Hood to your Home Assistant.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=cobofra)

If the first button does not work, add `https://github.com/Soren-Knudsen/cobofra-hood` as a custom repository
of type Integration in the Marketplace (HACS before 2026.11).

## Good to know

- **No hood found, or it cannot connect:** move the Bluetooth adapter or proxy closer, and close any phone app
  connected to the hood. It seems to accept one connection at a time, and Home Assistant stays connected.
- **Change the PIN:** choose Reconfigure on the hood. Phones that control the hood must then use the new PIN.
- **Not supported:** dimming, the timer and the filter reminder.

To remove it, delete the hood under Devices & services, then remove Cobofra Hood in the Marketplace and restart.

---

The protocol, tests and recording tool are described in [Development](docs/development.md).
This is an unofficial project with no connection to Cobofra.
