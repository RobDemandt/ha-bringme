# Bringme for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![Validate](https://github.com/RobDemandt/ha-bringme/actions/workflows/validate.yml/badge.svg)](https://github.com/RobDemandt/ha-bringme/actions/workflows/validate.yml)
[![Donate via PayPal](https://img.shields.io/badge/Donate-PayPal-00457C?logo=paypal&logoColor=white)](https://www.paypal.com/donate/?business=BZZYWAA958PNE&no_recurring=1&item_name=Home+Assistant+Bringme+Integration+Work&currency_code=EUR)

A custom Home Assistant integration for **Bringme Box** smart parcel lockers (`app.bringme.com`). Track when parcels are deposited in your building's Bringme Box, see who delivered them and when, and automate notifications when a parcel arrives or is picked up — without relying on email scraping.

## Features

- **Passwordless UI Login:** 2-step email + 6-digit verification code config flow (with automatic re-authentication if your session expires).
- **Binary Sensor:** `Parcel waiting` (`on` when at least one parcel is waiting in your Bringme Box).
- **Sensors:**
  - `Waiting parcels` — count of parcels waiting for pickup, with full details (`carrier`, `box_name`, `status`, `last_event_time`, `description`, etc.) in the `parcels` attribute.
  - `Latest waiting parcel` — carrier/label of the most recently deposited parcel.
  - `Outgoing parcels` — active outgoing parcels placed in the box.
  - `Last update` — diagnostic timestamp of the last successful sync.
- **Button:** `Refresh` — force an immediate poll.
- **Admin Action (`bringme.get_pickup_code`):** Returns your personal short pickup code, pickup QR code (`qr_code_base64` and `qr_code_data_uri`), and per-parcel pickup codes as action response data. Restricted to Home Assistant administrators so locker codes are never exposed in entity states, attributes, or events.
- **Events:**
  - `bringme_parcel_deposited` — fired when a new parcel is deposited in your Bringme Box.
  - `bringme_parcel_picked_up` — fired when a waiting parcel is picked up / cleared.

## Installation

### Home Assistant Marketplace / HACS (Custom Repository)
1. Open **Settings → Marketplace** (or **HACS → Integrations**).
2. Add this repository URL as a custom repository of type **Integration**.
3. Install **Bringme** and restart Home Assistant.

### Manual
1. Copy `custom_components/bringme` into your Home Assistant `config/custom_components/` directory.
2. Restart Home Assistant.

## Configuration

1. Go to **Settings → Devices & services → Add integration** and search for **Bringme**.
2. Enter your Bringme account email address.
3. Enter the 6-digit verification code emailed to you by Bringme.
4. Optionally adjust the polling interval (default: 5 minutes) via **Configure**.

## Automation Example

Notify your phone as soon as a parcel is deposited in your Bringme Box (optionally fetching your pickup code via the admin-only `bringme.get_pickup_code` action):

```yaml
alias: Bringme Parcel Deposited
trigger:
  - trigger: event
    event_type: bringme_parcel_deposited
action:
  - action: bringme.get_pickup_code
    response_variable: bringme_code
  - action: notify.mobile_app_your_phone
    data:
      title: "Parcel in Bringme Box"
      message: >-
        {{ trigger.event.data.carrier or 'A parcel' }} was delivered to
        {{ trigger.event.data.box_name or 'your Bringme Box' }}.
        {% if bringme_code.short_code %}Pickup code: {{ bringme_code.short_code }}{% endif %}
```

## Support

If you find this integration helpful and would like to support its development, donations via PayPal are greatly appreciated:

[![Donate with PayPal](https://www.paypalobjects.com/en_US/i/btn/btn_donateCC_LG.gif)](https://www.paypal.com/donate/?business=BZZYWAA958PNE&no_recurring=1&item_name=Home+Assistant+Bringme+Integration+Work&currency_code=EUR)

## Disclaimer

This is an independent, community-built integration and is not affiliated with, endorsed by, or supported by Bringme. It connects directly to your own Bringme account on `app.bringme.com` using the same web interface as your browser.
