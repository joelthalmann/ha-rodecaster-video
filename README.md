<img src="custom_components/rodecaster_video/brand/icon.png" width="96" align="right" alt="">

# RØDECaster Video für Home Assistant

[![HACS](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz)
[![Validate](https://github.com/joelthalmann/ha-rodecaster-video/actions/workflows/validate.yml/badge.svg)](https://github.com/joelthalmann/ha-rodecaster-video/actions/workflows/validate.yml)

Von **captureme** · *English summary below*

Eigene Integration (custom component). Sie verbindet sich über das Netzwerk mit dem
RØDECaster Video und zeigt in Home Assistant an, ob das Gerät **an** ist und ob gerade
**aufgenommen** oder **gestreamt** wird. Damit lässt sich z. B. eine ON-AIR-Lampe an
einem Zigbee-Schalter automatisch schalten.

## Entitäten

| Entität (deutsch / englisch) | Bedeutung |
|---|---|
| `binary_sensor.…_online` | Gerät ist eingeschaltet und erreichbar |
| `binary_sensor.…_aufnahme` / `…_recording` | Aufnahme läuft |
| `binary_sensor.…_livestream` / `…_streaming` | Livestream läuft |
| `binary_sensor.…_on_air` | Aufnahme **oder** Livestream läuft |

Ist das Gerät aus oder nicht erreichbar, stehen Aufnahme, Livestream und On Air auf
**aus**. Die Lampe geht dann also auch aus. Die Integration versucht alle 10 Sekunden,
die Verbindung neu aufzubauen. Nach dem Einschalten des RØDECaster ist der Status also
nach spätestens etwa 10 Sekunden wieder da. Statusänderungen kommen sofort per Push an,
ohne Abfrage-Intervall.

## Installation

Voraussetzung: Home Assistant **2026.3** oder neuer.

### Über HACS (empfohlen)

[![In HACS öffnen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=joelthalmann&repository=ha-rodecaster-video&category=integration)

1. Klicke auf den Button oben. Alternativ gehst du in HACS auf **⋮ → Benutzerdefinierte
   Repositories**, trägst `https://github.com/joelthalmann/ha-rodecaster-video` ein und wählst den Typ **Integration**.
2. Lade **RØDECaster Video** herunter und starte Home Assistant neu.
3. Öffne **Einstellungen → Geräte & Dienste → Integration hinzufügen → „RØDECaster Video“**.

### Manuell

Kopiere den Ordner `custom_components/rodecaster_video` nach
`/config/custom_components/rodecaster_video` und starte Home Assistant neu.

Tipp: Gib dem RØDECaster Video im Router eine **feste IP-Adresse** (DHCP-Reservierung).

Bei der Einrichtung sucht die Integration automatisch nach RØDECaster-Video-Geräten im
Netzwerk und zeigt sie zur Auswahl an. Die IP lässt sich weiterhin manuell eingeben.

**Anderes Gerät oder neue IP:** In der Integration auf **⋮ → Neu konfigurieren** gehen.
Dort erscheint dieselbe Geräteauswahl. Die Entitäts-IDs bleiben dabei gleich, Automationen
funktionieren also weiter.

**IP automatisch nachführen:** Die Integration merkt sich die Seriennummer. Ist das Gerät
unter der gespeicherten IP nicht erreichbar, sucht sie nach jedem dritten Fehlversuch
(etwa alle 30 Sekunden) im Netzwerk nach dieser Seriennummer. Findet sie das Gerät unter
einer neuen IP, übernimmt sie diese automatisch.

## ON-AIR-Lampe schalten

### Variante A: Blueprint (empfohlen)

1. Kopiere `blueprints/automation/rodecaster_video/on_air_lamp.yaml` nach
   `/config/blueprints/automation/rodecaster_video/on_air_lamp.yaml`.
2. Gehe auf **Einstellungen → Automationen & Szenen → Blueprints**. Dort wählst du
   **„RØDECaster Video – ON AIR Lampe“** und klickst auf **Automation erstellen**.
3. Wähle den Sensor (*Aufnahme* oder *On Air*) und deinen Zigbee-Schalter.

### Variante B: Automation als YAML

Die Entitäts-IDs passt du an deine an:

```yaml
alias: ON AIR Lampe
mode: restart
triggers:
  - trigger: state
    entity_id: binary_sensor.rodecaster_video_aufnahme
  - trigger: homeassistant
    event: start
actions:
  - action: >-
      {{ 'switch.turn_on' if is_state('binary_sensor.rodecaster_video_aufnahme', 'on')
         else 'switch.turn_off' }}
    target:
      entity_id: switch.on_air_lampe
```

## Technik

* Protokoll: OSC über TCP, Port 10024, mit 4-Byte-Längenpräfix (Little Endian). Dasselbe
  Protokoll nutzt das [Bitfocus-Companion-Modul](https://github.com/bitfocus/companion-module-rode-rcv).
* Beim Verbinden werden `/show`, `/remote`, `/device/refresh` und `/device` gesendet.
  Danach geht alle 10 s ein Refresh raus, der die Verbindung gleichzeitig am Leben hält.
* Ausgewertet werden `/show/record` und `/show/live`, sowie als Rückfalloption die
  LED-Farben der REC- und LIVE-Tasten.
* Name, Seriennummer und Firmware holt die Integration per UDP-Broadcast „RodeBroadcast“
  auf Port 9999.
* Keine zusätzlichen Python-Pakete nötig.
* Das Icon und das Logo liegen in `custom_components/rodecaster_video/brand/`. Das ist ein
  eigenes Motiv, nicht das RØDE-Logo. Home Assistant zeigt sie ab Version 2026.3 an.

Das Protokoll ist von RØDE nicht offiziell dokumentiert. Ein Firmware-Update kann es
theoretisch ändern.

## Tests

```bash
python3 tests/test_client.py                 # ohne Home Assistant
PYTHONPATH=. pytest tests/test_ha.py          # mit pytest-homeassistant-custom-component
```

## English summary

Custom Home Assistant integration for the **RØDECaster Video**. It connects over the local
network (OSC over TCP, port 10024) and provides binary sensors for *online*, *recording*,
*streaming* and *on air*. Updates are pushed instantly, with no polling. Devices are found
automatically on the network, and a changed IP is picked up via the serial number. A
blueprint for switching an ON AIR lamp is included. Install it via HACS as a custom
repository (category *Integration*). Requires Home Assistant 2026.3 or newer.

## Hinweis / Disclaimer

Dies ist ein privates Community-Projekt von captureme. Es steht in keiner Verbindung zu
RØDE Microphones und wird nicht von RØDE unterstützt. „RØDE“ und „RØDECaster“ sind Marken
von RØDE Microphones. Das verwendete Netzwerkprotokoll ist nicht offiziell dokumentiert.

This is an independent community project, not affiliated with or endorsed by RØDE
Microphones. Licensed under the [MIT License](LICENSE).
