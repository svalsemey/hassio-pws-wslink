[![Marketplace Default](https://img.shields.io/badge/Marketplace-Default-blue?style=flat&logo=homeassistant&logoSize=auto)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=svalsemey&repository=hassio-pws-wslink&category=integration)
[![Validate](https://github.com/svalsemey/hassio-pws-wslink/actions/workflows/validate.yml/badge.svg)](https://github.com/svalsemey/hassio-pws-wslink/actions/workflows/validate.yml)
[![Total Downloads](https://img.shields.io/github/downloads/svalsemey/hassio-pws-wslink/total.svg)](https://github.com/svalsemey/hassio-pws-wslink/releases)
[![Latest Release Downloads](https://img.shields.io/github/downloads/svalsemey/hassio-pws-wslink/latest/total.svg)](https://github.com/svalsemey/hassio-pws-wslink/releases/latest)
[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-orange?logo=buy-me-a-coffee)](https://www.buymeacoffee.com/sebastien_valsemey)

# PWS / WSLink Weather Station for Home Assistant

Receive the data of your weather station directly in Home Assistant, without
any cloud service. The station pushes its readings to Home Assistant on your
local network, using the Personal Weather Station / Weather Underground (PWS/WU)
or the WSLink protocol, and every module it reports gets its own device and
sensors.

It is designed for stations such as **Sencor**, **Bresser** and **Garni**, and
compatible models able to upload to a custom server.

---

## Use cases

- Retract an awning or close shutters when the wind gusts get too strong.
- Skip the garden irrigation after a rainy day.
- Get warned at once when a water leak sensor gets wet.
- Get warned when lightning strikes nearby.
- Ventilate a room when its CO₂ level rises.
- Know when the weather station stops sending data.

---

## Features

- Native UI configuration flow, reconfigurable at any time (no YAML required)
- Multiple stations supported: add the integration once per station
- Local push architecture (`iot_class: local_push`): no polling, no cloud
- Supports both **PWS/WU** and **WSLink** protocols
- Credential validation (station ID / password), compared in constant time
- HTTPS awareness in config flow:
  - If Home Assistant is detected as non-HTTPS, a confirmation warning is shown before continuing
- Automatic entity discovery:
  - Sensors are created as soon as the station sends the matching data
  - New entities appear immediately, without reloading the integration
  - Newly detected modules trigger a translated persistent notification
- Device topology:
  - The base station is exposed as a hub device
  - Each detected module gets its own device, linked to the hub
  - Any module device can be removed manually from its device page
- Rich weather and environmental sensor coverage:
  - Indoor/outdoor temperature & humidity
  - Pressure, wind speed/direction/gust, rain metrics
  - UV, solar radiation, dew point, feels like, heat index, wind chill
  - Lightning sensors (time, distance, strike counters)
  - Optional air-quality sensors (PM, HCHO, VOC, CO₂, CO) when reported
- Lightning handling:
  - The last strike time is derived from the elapsed minutes reported by the station
  - Strikes are detected from the counters as well, so a burst is never missed
  - Implausible payloads, such as a rebooted station, are ignored
- Silent station detection: entities become unavailable when the station stops
  sending data, and come back with the next data received
- Diagnostics with the last payload received, the fields not supported yet and
  the rejected requests with their reason
- Translated in 27 languages

---

## Requirements

- Home Assistant **2026.11** or newer
- The `http` integration enabled (default)
- A weather station capable of sending data to a custom server
- Network connectivity from the station to Home Assistant
- For stations uploading over HTTPS only: Home Assistant reachable over HTTPS,
  natively, through a reverse proxy or through the
  [WSLink proxy app](https://github.com/schizza/wslink-addon)

---

## Installation

### Marketplace

1. Go to **Settings → Marketplace** and search for **PWS / WSLink Weather Station**.
2. Install the integration and restart Home Assistant.

You can also open the integration in the Marketplace directly:

[![Open your Home Assistant instance and open the repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=svalsemey&repository=hassio-pws-wslink&category=integration)

### Manual installation

1. Copy `custom_components/pws_wslink` into the `custom_components` folder of
   your Home Assistant configuration.
2. Restart Home Assistant.

---

## Configuration

### Station setup

Configure the custom upload target of your station (custom server, or
customized server in the WSLink app) with the address of Home Assistant and the
endpoint of the protocol it uses:

| Protocol | Endpoint |
| --- | --- |
| PWS / Weather Underground | `/weatherstation/updateweatherstation.php` |
| WSLink | `/data/upload.php` |

Both endpoints accept `GET` and `POST`. Choose a station ID and a password on
the station, and enter the same values in the integration. Many stations set
up in the WSLink app actually send the PWS protocol: when in doubt, start with
the PWS / WUnderground mode.

In the WSLink app, this setting is under **Settings → Weather server → Other
server**. ProWeatherLive has no such setting: its **Weather Server** page only
forwards the data to a fixed list of online services.

### Adding the integration

Go to **Settings → Devices & services → Add integration**, select
**PWS / WSLink Weather Station** and enter:

- **Station ID**: the station ID configured on the station
- **Station password**: the password configured on the station
- **API mode**: the protocol the station uses, **PWS / WeatherUnderground** or
  **WS-Link**

### HTTPS

Many recent weather stations send data over HTTPS only. If Home Assistant is
not reachable over HTTPS on your local network, uploads may fail depending on
the station, so the integration shows a **confirmation warning** whenever Home
Assistant is detected as non-HTTPS.

- **Station sends HTTPS**: an HTTPS endpoint is required, either native, through
  your own reverse proxy, or through the
  [WSLink proxy app](https://github.com/schizza/wslink-addon), which
  terminates TLS and forwards the requests to Home Assistant over local HTTP.
- **Station sends plain HTTP**: no proxy is needed, point the station to port
  `8123` of Home Assistant.

### Reconfiguration

After changing the station ID, the password or the protocol on the weather
station, open the integration page and select **Reconfigure** on the station
entry to enter the same values. The integration reloads with the new settings;
the sensors already discovered are kept. A new station ID also renames the
entry.

### Multiple stations

Several weather stations can be configured side by side: add the integration
once per station, each with its own station ID and password. All stations share
the same two endpoints, and incoming payloads are routed to the right station by
the credentials they carry, so stations can use the same protocol or a different
one each. Two stations cannot share the same station ID.

---

## Entities

Two platforms are used: **sensor** and **binary sensor**. Nothing is created up
front: an entity appears the first time the station reports the matching field,
so your own list depends on the modules you actually own.

### Devices and modules

The base station is exposed as a hub device, with the station ID as its serial
number. Every module reported by the station becomes its own device attached to
that hub: outdoor sensor, extra channels, lightning sensor, water leak sensors,
air-quality sensors, and so on. Channel-based modules also expose a diagnostic
sensor holding their channel number, disabled by default: enable it from the
device page when needed.

To remove a module you no longer own, open its device page and use
**⋮ → Delete**. The device and its entities are removed right away. Removal is
not permanent by design: if the station keeps reporting the module, it comes
back on the next payload, along with a detection notification. To make the
removal stick, unpair the module from the station.

### Base station (hub)

| Entity | Type | PWS/WU | WSLink |
| --- | --- | :---: | :---: |
| Temperature | sensor | ✅ | ✅ |
| Humidity | sensor | ✅ | ✅ |
| Barometric pressure | sensor | ✅ | ✅ |
| Battery | binary sensor | — | ✅ |

### Outdoor sensor (Type 1)

| Entity | Type | PWS/WU | WSLink |
| --- | --- | :---: | :---: |
| Temperature | sensor | ✅ | ✅ |
| Humidity | sensor | ✅ | ✅ |
| Dew point | sensor | ✅ | ✅ |
| Heat index | sensor | computed | ✅ |
| Wind chill | sensor | computed | ✅ |
| Feels like temperature | sensor | — | ✅ |
| Wet-bulb globe temperature | sensor | — | ✅ |
| Wind speed | sensor | ✅ | ✅ |
| Wind gust | sensor | ✅ | ✅ |
| Wind direction | sensor | ✅ | ✅ |
| Bearing | sensor | derived | derived |
| Rain rate | sensor | ✅ | ✅ |
| Rainfall (daily total) | sensor | ✅ | ✅ |
| Rainfall (hourly, weekly, monthly, yearly) | sensor | — | ✅ |
| Solar irradiance | sensor | ✅ | ✅ |
| UV index | sensor | ✅ | ✅ |
| Battery | binary sensor | — | ✅ |

### Channels 1 to 7 (Type 2/3/4)

Thermo-hygrometer, pool and soil sensors. In PWS/WU mode these come from the
`soiltemp` and `soilmoisture` fields.

| Entity | Type | PWS/WU | WSLink |
| --- | --- | :---: | :---: |
| Temperature | sensor | ✅ | ✅ |
| Humidity | sensor | ✅ | ✅ |
| Channel number (disabled by default) | sensor (diagnostic) | ✅ | ✅ |
| Battery | binary sensor | — | ✅ |

### WSLink-only modules

| Module | Entities |
| --- | --- |
| Lightning sensor (Type 5) | Last strike time, distance, strike counts over the last hour, 5 minutes, 30 minutes, 1 hour and 1 day, battery (binary) |
| Water leak sensor 1 to 7 (Type 6) | Water leak (binary), channel number (diagnostic), battery (binary) |
| PM sensor (Type 8) | PM2.5, PM10, PM2.5 AQI, PM10 AQI, battery (%) |
| HCHO/VOC sensor (Type 9) | Formaldehyde, VOC level, battery (%) |
| CO₂ sensor (Type 10) | Carbon dioxide, battery (%) |
| CO sensor (Type 11) | Carbon monoxide, battery (%) |

**computed**: the station does not report the value in this mode, so the
integration derives it from the outdoor temperature, humidity and wind speed,
with the formulas of the US National Weather Service.

**derived**: the bearing is the compass point matching the reported wind
direction, exposed as a separate entity.

Battery levels are reported either as a low/normal flag, exposed as a binary
sensor, or as a 0 to 5 level, exposed as a percentage sensor. Both are placed in
the diagnostic section of the device page.

---

## Examples

The examples use the entity IDs created on a Home Assistant instance in
English, and a phone registered with the Home Assistant Companion app as
*My phone*; replace them with your own, listed in **Settings → Devices &
services → Entities**. Thresholds are expressed in the units Home Assistant
displays, metric here.

Each example is a complete automation: create a new automation, open the ⋮
menu, select **Edit in YAML** and paste it.

### Retract the awning on strong wind gusts

- **Trigger**: *Outdoor sensor Wind gust* rises above 40 km/h
- **Action**: Cover: Close *Awning*

<details>
<summary>Example YAML configuration</summary>

```yaml
alias: "Retract the awning on strong wind gusts"
triggers:
  - trigger: numeric_state
    entity_id: sensor.outdoor_sensor_wind_gust
    above: 40
actions:
  - action: cover.close_cover
    target:
      entity_id: cover.awning
```

</details>

### Skip the irrigation after a rainy day

- **Trigger**: every day at 20:00
- **Condition**: *Outdoor sensor Rainfall (daily total)* is below 5 mm
- **Action**: Switch: Turn on *Garden irrigation* for 20 minutes

<details>
<summary>Example YAML configuration</summary>

```yaml
alias: "Skip the irrigation after a rainy day"
triggers:
  - trigger: time
    at: "20:00:00"
conditions:
  - condition: numeric_state
    entity_id: sensor.outdoor_sensor_rainfall_daily_total
    below: 5
actions:
  - action: switch.turn_on
    target:
      entity_id: switch.garden_irrigation
  - delay:
      minutes: 20
  - action: switch.turn_off
    target:
      entity_id: switch.garden_irrigation
```

</details>

### Notify a water leak

- **Trigger**: *Water leak sensor 1 Water leak* turns on
- **Action**: Notifications: Send a notification via mobile_app_my_phone

<details>
<summary>Example YAML configuration</summary>

```yaml
alias: "Notify a water leak"
triggers:
  - trigger: state
    entity_id: binary_sensor.water_leak_sensor_1_water_leak
    to: "on"
actions:
  - action: notify.mobile_app_my_phone
    data:
      title: "Water leak"
      message: "Water leak sensor 1 detects water."
```

</details>

### Notify lightning nearby

- **Trigger**: *Lightning sensor Lightning (last strike time)* changes
- **Condition**: *Lightning sensor Lightning (distance)* is below 10 km
- **Action**: Notifications: Send a notification via mobile_app_my_phone

<details>
<summary>Example YAML configuration</summary>

```yaml
alias: "Notify lightning nearby"
triggers:
  - trigger: state
    entity_id: sensor.lightning_sensor_lightning_last_strike_time
    not_to:
      - unknown
      - unavailable
conditions:
  - condition: numeric_state
    entity_id: sensor.lightning_sensor_lightning_distance
    below: 10
actions:
  - action: notify.mobile_app_my_phone
    data:
      title: "Lightning nearby"
      message: >-
        Lightning struck {{ states('sensor.lightning_sensor_lightning_distance') }} km away.
```

</details>

### Ventilate when the CO₂ level rises

- **Trigger**: *CO₂ sensor Carbon dioxide (CO₂)* rises above 1000 ppm
- **Action**: Fan: Turn on *Ventilation*

<details>
<summary>Example YAML configuration</summary>

```yaml
alias: "Ventilate when the CO₂ level rises"
triggers:
  - trigger: numeric_state
    entity_id: sensor.co2_sensor_carbon_dioxide_co2
    above: 1000
actions:
  - action: fan.turn_on
    target:
      entity_id: fan.ventilation
```

</details>

### Notify when the station stops sending data

- **Trigger**: *Outdoor sensor Temperature* becomes unavailable
- **Action**: Notifications: Send a notification via mobile_app_my_phone

<details>
<summary>Example YAML configuration</summary>

```yaml
alias: "Notify when the station stops sending data"
triggers:
  - trigger: state
    entity_id: sensor.outdoor_sensor_temperature
    to: unavailable
actions:
  - action: notify.mobile_app_my_phone
    data:
      title: "Weather station"
      message: "The weather station stopped sending data."
```

</details>

---

## Data updates

The integration never polls the station: the station pushes its readings to
Home Assistant at its own upload interval, set on the station or in its app,
and every sensor is updated as soon as a payload arrives.

- **New fields**: the first time the station reports a field, the matching
  entity is created on the spot, without reloading, and a notification lists
  the modules newly detected.
- **Missing values**: when a payload no longer carries the value of an entity,
  that entity becomes `unavailable` until the value comes back. In WSLink mode,
  a module reported as disconnected makes all its entities unavailable.
- **Silent station**: when the station stops sending data, all its entities
  become `unavailable` until it sends again, and both events are logged once.
  The station is deemed silent once it missed 3 payloads in a row, based on the
  interval between its last two payloads, and never before 5 minutes nor after
  1 hour of silence; 15 minutes are tolerated until that interval is known.
- **After a restart**: until the station sends its first payload, the entities
  keep an unknown state rather than becoming unavailable.
- **Lightning**: the strike time and distance only change when a new strike is
  detected, from the elapsed time or the strike counters reported by the
  station. The last strike known before a restart is kept, and shown again as
  soon as the station reports.

---

## Known limitations

- The station must reach Home Assistant on your local network: Home Assistant
  never connects to the station, and stations cannot be discovered.
- Both protocols carry the station ID and password in the request, in clear
  text over plain HTTP.
- The heat index and wind chill are only computed for PWS stations; WSLink
  stations report their own values.
- Two lightning strikes within the same minute share one timestamp, as the
  station reports whole minutes, but both are counted.
- The silent station detection relies on the refresh timer of the integration:
  it is inactive when **Enable polling for changes** is turned off in the system
  options of the entry.
- A station that was offline does not send its missed readings afterwards, so
  the history has a gap for that period.
- A removed module comes back as long as the station reports it.
- The endpoints stay registered until Home Assistant restarts, even once the
  integration is removed: they then reject every request.

---

## Security and privacy

- Data flows locally, from the station to Home Assistant; no cloud account is
  needed by this integration.
- The endpoints are served by the Home Assistant HTTP server without Home
  Assistant authentication, as stations cannot present an access token. The
  credentials carried by each payload are compared in constant time, and
  rejected requests feed the IP ban protection of Home Assistant.
- The integration never writes the station credentials to its logs, debug logs
  included. However, the IP ban protection of Home Assistant logs the full URL
  of a rejected request, which holds the password the station sent.
- Diagnostics redact the station ID, the password, the entry title and its
  unique ID, and keep the last payload without its credentials. Review the file
  before attaching it to a public issue.
- Over plain HTTP, credentials and readings can be seen on your network: prefer
  HTTPS when the station supports it, and keep the endpoints within your local
  network.

---

## Troubleshooting

- No data arriving:
  - Verify station target URL, host/IP, and port
  - Confirm the protocol (PWS/WU vs WSLink) matches the integration settings;
    many stations set up in the WSLink app actually send the PWS protocol
  - Check credentials (station ID / password)
  - If your station sends HTTPS, verify your HTTPS endpoint/proxy setup; if the
    proxy never sees the station, it probably sends plain HTTP to port 8123
  - Test the endpoints by hand, as described below
- The wrong station received the data:
  - Both stations use the same credentials; give each one its own station ID
- Unauthorized errors: the log line ends with the reason, also shown in the
  diagnostics with the number of rejected requests and the time of the last one:
  - `wrong_password`: the station ID is known, but the password differs
  - `wrong_protocol`: the credentials match a station configured for the other
    API mode; reconfigure the entry with the API mode the station uses
  - `unknown_station`: no configured station uses the station ID received
  - `missing_credentials`: the request carries no station ID or password
  - Repeated failures may get the station IP banned by Home Assistant when
    `login_attempts_threshold` is set; behind the WSLink proxy app, the
    banned address is the app one (`172.30.x.x`), which then blocks every
    upload: check `ip_bans.yaml`
- Missing sensors:
  - Sensors appear only after station sends corresponding keys at least once
- A deleted module came back:
  - The station is still reporting it; stop or unpair the module at the station
- Entities stay `unavailable`:
  - The module is reported as disconnected, the station stopped sending that
    data, or the station stopped sending data altogether
- Lightning strike time looks stuck:
  - It only moves when a new strike is detected; check the strike counters
  - Two strikes within the same minute share one timestamp, but both are counted

### Testing the endpoints

Send a payload by hand from a computer of your network, with the station ID and
password of the integration entry. For the PWS / WUnderground mode:

```bash
curl "http://<HA_IP>:8123/weatherstation/updateweatherstation.php?ID=<station_id>&PASSWORD=<password>&tempf=68"
```

For the WSLink mode:

```bash
curl "http://<HA_IP>:8123/data/upload.php?wsid=<station_id>&wspw=<password>&intem=21.5"
```

`OK` means the integration works: a temperature sensor appears, and the next
data sent by the station overwrites the test value. `401` means the request was
rejected, for the reason given in the log and the diagnostics. To test the HTTPS
proxy app as well, send the same request to its address and port with
`curl -k "https://<HA_IP>:<proxy_port>/..."`.

When the hand-made request works but the station data never arrives, the station
does not reach Home Assistant: check its URL, port and protocol, and the logs of
the HTTPS proxy app if you use one.

### Logs and diagnostics

Download the diagnostics from the integration page to attach them to an issue:
they show the last payload received, without the station credentials, its time,
the fields not supported yet, and the rejected requests with their reason.

Enable debug logs from the integration page (**Enable debug logging**): every
payload received is then logged, without the station credentials. The same
logs can be enabled from YAML:

```yaml
logger:
  default: info
  logs:
    custom_components.pws_wslink: debug
```

---

## Removal

1. Go to **Settings → Devices & services → PWS / WSLink Weather Station**, open
   the ⋮ menu of the station entry and select **Delete**. All its devices and
   entities are removed.
2. Turn off the custom server upload on the station: otherwise its requests keep
   being rejected, which may get it banned when `login_attempts_threshold` is set.
3. To remove the integration itself, uninstall it from **Settings →
   Marketplace**, then restart Home Assistant, which also removes its endpoints.
4. If a station or the WSLink proxy app got banned, remove its address from
   `ip_bans.yaml` and restart Home Assistant.

---

## Translations

The integration is translated in Arabic, Chinese (Simplified), Czech, Danish,
Dutch, English, Finnish, French, German, Greek, Hebrew, Hindi, Hungarian,
Italian, Japanese, Korean, Norwegian Bokmål, Polish, Portuguese, Romanian,
Russian, Slovak, Slovenian, Spanish, Swedish, Turkish and Ukrainian.

English texts live in `strings.json`, copied to `translations/en.json`. To fix
or add a translation, edit the matching file in `translations/` and open a pull
request; see [CONTRIBUTING.md](CONTRIBUTING.md).

---

## Credits

Special thanks to **Lukas Svoboda** ([@schizza](https://github.com/schizza)) for
his major work on the original Sencor SWS integration, on which this
integration is very largely based, and for the WSLink proxy app:

- https://github.com/schizza/SWS-12500-custom-component
- https://github.com/schizza/wslink-addon

---

## License

MIT, see [LICENSE](LICENSE).
