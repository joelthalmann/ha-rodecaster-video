"""Constants for the RØDECaster Video integration."""

DOMAIN = "rodecaster_video"
MANUFACTURER = "RØDE"

DEFAULT_PORT = 10024
DISCOVERY_PORT = 9999

CONF_SERIAL = "serial"
CONF_BASE_ID = "base_id"

# Seconds between two connection attempts while the device is unreachable.
RECONNECT_INTERVAL = 10
# Seconds to wait for the TCP connection to open.
CONNECT_TIMEOUT = 8
# Seconds between state refresh requests (keeps the link alive as well).
REFRESH_INTERVAL = 10
# If nothing at all was received for this long the link counts as dead.
WATCHDOG_TIMEOUT = 35

MODEL_NAMES = {
    0: "RØDECaster Video",
    1: "RØDECaster Video S",
    2: "RØDECaster Video Core",
}
