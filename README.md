# Asendia Parcel Tracker

<!-- ha-marketplace:exclude-start -->
[![Release](https://img.shields.io/github/v/release/ha-parcel-integrations/ha-asendia.svg)](https://github.com/ha-parcel-integrations/ha-asendia/releases)
[![Downloads](https://img.shields.io/github/downloads/ha-parcel-integrations/ha-asendia/total.svg)](https://github.com/ha-parcel-integrations/ha-asendia/releases)
[![Marketplace](https://img.shields.io/badge/Marketplace-Custom-41BDF5.svg)](https://hacs.xyz)
[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
<!-- ha-marketplace:exclude-end -->

> 📦 Part of [**ha-parcel-integrations**](https://ha-parcel-integrations.github.io/), a family of package-tracking integrations for Home Assistant that all publish the same parcel format, statuses and events, so they plug into cross-carrier automations and the optional [Parcel Aggregator](https://github.com/ha-parcel-integrations/ha-parcel-aggregator). Browse the other carriers on the website.
>
> 💬 Questions or feedback? Join the discussion on the [Home Assistant community](https://community.home-assistant.io/t/packages-postnl-dhl-nl-dpd-and-gls-parcel-integration/112433/).

A custom Home Assistant integration that tracks your [Asendia](https://a1.asendiausa.com/tracking/) parcels: cross-border parcels sent through Asendia USA, from the moment the sender announces them, including the scans of the postal service Asendia hands them to. No account is needed — you enter the tracking code yourself, just like on Asendia's tracking page.

> **Early release (0.9.x).** Asendia's own scans, the hand-over to a postal service, out for delivery and delivered have been seen on real parcels. The wording for pickup points, returns and problems has not been seen yet: until it has, a parcel's status stays at its last known step and the integration logs a warning asking you to report the new wording.

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Installation](#installation)
- [Configuration](#configuration)
- [Options](#options)
- [Removal](#removal)
- [Sensors](#sensors)
- [Parcel status reference](#parcel-status-reference)
- [Events](#events)
- [Services](#services)
- [Examples](#examples)
- [Debugging](#debugging)
- [Troubleshooting](#troubleshooting)
- [Related integrations](#related-integrations)
- [Disclaimer](#disclaimer)
- [Contributing](#contributing)
- [License](#license)

## Features

- Track any number of Asendia parcels by tracking code — no account needed
- Per-parcel sensor with the canonical status (`registered` / `in_transit` / …), Asendia's own status text, the parcel weight and a tracking link (the next postal service's own page once Asendia has handed the parcel over)
- Summary sensors: incoming parcels, next delivery, recently delivered parcels
- Read-only **Deliveries** calendar (stays empty: Asendia publishes no expected delivery time)
- `asendia.track_parcel` / `asendia.untrack_parcel` services, so a dashboard button can add a parcel
- A `contents` field on every parcel, set in your own words with the `asendia.update_contents` service; a change shows at once, without contacting the carrier
- Events + device triggers for no-code automations (parcel registered, status changed, delivered, delivery time changed)
- Opt-in per-parcel status history
- Manual refresh button and a diagnostic last-update sensor

## Requirements

- Home Assistant 2025.12 or newer
- An Asendia parcel and its tracking code from the shipping confirmation
  (for example `AS…US` or `LS…CH`) — no account needed
- The parcel must be one Asendia USA's tracking page knows: if
  [a1.asendiausa.com/tracking](https://a1.asendiausa.com/tracking/) finds it,
  so does this integration

<!-- ha-marketplace:exclude-start -->
## Installation

### Marketplace (recommended)

Click the button below to open this repository in the Marketplace, then install **Asendia**:

[![Open your Home Assistant instance and open a repository inside the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=ha-parcel-integrations&repository=ha-asendia&category=integration)

Or add it by hand: in the Marketplace, choose the three-dot menu → **Custom repositories**, add `https://github.com/ha-parcel-integrations/ha-asendia` as an **Integration** and install **Asendia**.

Restart Home Assistant if it asks you to.

### Manual

Copy `custom_components/asendia` into your `config/custom_components/` folder and restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

## Configuration

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=asendia)

Add the integration via **Settings → Devices & Services → Add Integration → Asendia**. There is nothing to fill in: the hub is created immediately (Asendia tracking needs no account).

Then add parcels via the integration's **Configure** dialog, the [`asendia.track_parcel`](#services) service, or a [dashboard button](examples/dashboards/add_parcel_card.yaml). The tracking code is on your shipping confirmation email.

## Options

Open **Configure** on the integration entry:

| Section | Option | Default | Description |
|---|---|---|---|
| Parcels | Add / remove | — | Manage the tracked tracking codes. Changes apply immediately, no restart. |
| Delivered parcels | Filter by / amount | last 7 days | How long delivered parcels stay visible on the delivered sensor. |
| Parcel history | Include status history | off | Adds a `history` attribute per parcel with each status update. |

Polling isn't one of these settings: the integration polls on a dynamic,
status-driven schedule with nothing to configure.

## Dynamic polling

Polling isn't a setting here — the integration adjusts its own cadence to
what your tracked parcels are actually doing:

- **Quiet hours** — no polling between 00:00–06:00 local time, aside from one
  catch-up check at each end of that window (around midnight and around 6
  AM), so an overnight update is never missed.
- **Hot (every 15 minutes)** — while any tracked parcel is out for delivery
  today, starting an hour before its delivery window opens (or immediately if
  no window is known yet).
- **Normal (every 45 minutes)** — for anything else still on its way.
- **Fully paused** — once every tracked parcel has been delivered, or nothing
  is tracked at all, polling stops until you add a parcel back (adding one
  always triggers an immediate check, regardless of the pause).
- A small, fixed per-hub offset is added on top, so not every Asendia
  hub out there polls at exactly the same second.

Asendia publishes no delivery window, so a parcel switches to the 15-minute
cadence as soon as it is out for delivery.

## Removal

Standard HA removal applies: **Settings → Devices & Services → Asendia → ⋮ → Delete**. Nothing is stored on Asendia's side.

## Sensors

| Entity | Description |
|---|---|
| `sensor.asendia_incoming_parcels` | Number of active tracked parcels, full list under the `parcels` attribute |
| `sensor.asendia_parcel_<code>` | One per tracked parcel; state is the canonical status, attributes carry the full normalised parcel |
| `sensor.asendia_next_delivery` | Earliest expected delivery moment across all active parcels (stays empty: Asendia publishes none) |
| `sensor.asendia_en_route_to_pickup_point` | Incoming parcels on their way to a pickup point that have not arrived yet (0 until pickup-point wording has been seen) |
| `sensor.asendia_awaiting_pickup` | Incoming parcels that are ready to collect at a pickup point (0 until pickup-point wording has been seen) |
| `sensor.asendia_delivered_parcels` | Recently delivered parcels (see the retention option) |
| `calendar.asendia_deliveries` | Read-only calendar of expected deliveries, no extra API calls |
| `sensor.asendia_last_successful_update` | Diagnostic: when Asendia was last polled successfully |

A delivered parcel moves from its per-parcel sensor to the delivered sensor automatically.

## Parcel status reference

The `status` field is the carrier-agnostic enum shared by the whole integration family:

| Status | Meaning |
|---|---|
| `registered` | The sender announced the parcel to Asendia, or the postal service it goes to expects it |
| `in_transit` | Processed, sorted or dispatched by Asendia, or moving through the next postal service's network |
| `out_for_delivery` | With the courier for delivery today |
| `delivered` | Delivered |
| `unknown` | Not found by Asendia's tracker yet, or a step we have not mapped yet |

`at_pickup_point`, `returning` and `problem` are part of the shared vocabulary
but have not been seen on an Asendia parcel yet. When a parcel reaches a step we do not know, it keeps its last known
status and the integration logs a warning with a link to report it.

The carrier's own human-readable text is always available as `raw_status`.

## Events

The integration fires these on the event bus (also available as device triggers on the Asendia device):

| Event | When |
|---|---|
| `asendia_parcel_registered` | A new parcel appears in the active list |
| `asendia_parcel_status_changed` | A parcel's canonical status changes (`old_status` / `new_status` in the payload), except the final hop to delivered |
| `asendia_parcel_delivered` | A parcel is delivered |
| `asendia_parcel_delivery_time_changed` | The expected delivery window changes |

Every payload is the full normalised parcel plus the hub's `device_id`. Events are suppressed on the first refresh after start-up.

## Services

| Service | Fields | Description |
|---|---|---|
| `asendia.track_parcel` | `tracking_code`, `contents` (optional) | Start tracking a parcel, optionally noting what is in it |
| `asendia.untrack_parcel` | `tracking_code` | Stop tracking a parcel |
| `asendia.update_contents` | `tracking_code`, `contents` | Set what is in a parcel, tracked or not; an empty `contents` clears it. With several accounts it goes to every account that lists the code; name one with the optional `config_entry_id` (needed for a code no account lists yet) |

## Examples

Ready-to-paste automations and dashboard snippets live in [`examples/`](examples/), including tracking a new parcel straight from a dashboard.

### Community Lovelace cards

Third-party cards that work with this integration's sensors:

- [jonisnet/ha-parcel-card](https://github.com/jonisnet/ha-parcel-card)
- [klaptafel/ha-package-tracker-card](https://github.com/klaptafel/ha-package-tracker-card)

## Debugging

```yaml
logger:
  logs:
    custom_components.asendia: debug
```

## Troubleshooting

- **A parcel shows `unknown`** — Asendia's tracker does not know the code (yet). That is normal before the first scan, and for parcels Asendia USA never handled or that are too old; check the code on [Asendia's tracking page](https://a1.asendiausa.com/tracking/). It picks up automatically once the tracker knows it.
- **Every parcel stops updating and the log says the Asendia tracking page changed** — Asendia changed its tracking page in a way the integration cannot follow yet. Please [open an issue](https://github.com/ha-parcel-integrations/ha-asendia/issues/new?template=unrecognised_status.yml).
- **A status logs "Unrecognised Asendia status"** — please [open an issue](https://github.com/ha-parcel-integrations/ha-asendia/issues/new?template=unrecognised_status.yml) with the logged line so the mapping can be extended.

## Related integrations

This integration is part of [**ha-parcel-integrations**](https://ha-parcel-integrations.github.io/) — a family of
parcel-carrier integrations that all publish the same canonical parcel format,
statuses and events.

- [**Parcel Aggregator**](https://github.com/ha-parcel-integrations/ha-parcel-aggregator) rolls every installed carrier
  up into one set of sensors.
- Browse [the organisation](https://ha-parcel-integrations.github.io/) for the current list of supported carriers.

## Disclaimer

This is an independent, community-built project. It is not affiliated with, endorsed by, sponsored by, or supported by Asendia, Home Assistant, or any other third party referenced in this project. Please don't contact Asendia for support with this integration.

All third-party trademarks, trade names, product names, logos, and other brand assets are the property of their respective owners. References to them are solely to identify the relevant carrier or service and do not imply affiliation, sponsorship, or endorsement. Nothing in this project grants or implies any licence or right to use third-party brand assets.

This integration may rely on public, unofficial, or undocumented carrier interfaces, accessed with your own account or API key where required. These may change or be withdrawn without notice and may be subject to Asendia's terms. Data is sent only to Asendia's own services or those of its group; this project operates no servers of its own. You are responsible for ensuring that your use complies with applicable law and those terms. Use is at your own risk; see the [licence](LICENSE) for warranty limitations.

This integration uses the same public tracking service as Asendia's tracking page and follows how that page is built, so a change to the page can stop it working until the integration is updated.

## Contributing

Pull requests and issues are welcome. Please open an issue before
submitting a large change.

## License

[MIT](LICENSE)
