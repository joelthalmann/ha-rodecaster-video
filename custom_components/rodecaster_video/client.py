"""Async network client for the RØDECaster Video.

Pure asyncio, no Home Assistant imports, so it can be tested standalone.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import contextlib
from dataclasses import dataclass, replace
import logging
import re
import socket
import time

from .const import (
    CONNECT_TIMEOUT,
    DEFAULT_PORT,
    DISCOVERY_PORT,
    RECONNECT_INTERVAL,
    REFRESH_INTERVAL,
    WATCHDOG_TIMEOUT,
)
from .osc import FrameReader, OscDecodeError, OscMessage, decode_packet, encode_message, frame

_LOGGER = logging.getLogger(__name__)

# LED colour codes the device uses for the REC / LIVE buttons.
_LED_COLOUR_ACTIVE = 14
_LED_RECORD = "/device/leds/120/colour"
_LED_LIVE = "/device/leds/121/colour"


@dataclass(frozen=True)
class RodecasterState:
    """Snapshot of the device state."""

    connected: bool = False
    recording: bool = False
    streaming: bool = False
    record_enabled: bool | None = None
    stream_enabled: bool | None = None

    @property
    def on_air(self) -> bool:
        """True while recording or streaming."""
        return self.recording or self.streaming


@dataclass(frozen=True)
class DeviceInfo:
    """Information returned by the UDP discovery request."""

    name: str | None = None
    serial: str | None = None
    sw_version: str | None = None
    model: int | None = None
    host: str | None = None


class CannotConnect(Exception):
    """Raised when the device cannot be reached."""


def _as_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value == 1
    if isinstance(value, str):
        return value.strip() in ("1", "true", "True")
    return False


async def async_test_connection(host: str, port: int = DEFAULT_PORT) -> None:
    """Open and close a TCP connection, raise CannotConnect on failure."""
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port), CONNECT_TIMEOUT
        )
    except (OSError, TimeoutError) as err:
        raise CannotConnect(str(err)) from err
    writer.close()
    with contextlib.suppress(Exception):
        await writer.wait_closed()


_ATTR_RE = re.compile(r'(\w+)="([^"]*)"')


def parse_discovery_response(data: bytes, host: str | None = None) -> DeviceInfo | None:
    """Parse the <RcvDevice .../> XML the device answers with."""
    text = data.decode("utf-8", errors="replace")
    if "RcvDevice" not in text:
        return None
    attrs = dict(_ATTR_RE.findall(text))
    model: int | None = None
    with contextlib.suppress(KeyError, ValueError):
        model = int(attrs["device_model"])
    return DeviceInfo(
        name=attrs.get("name") or None,
        serial=attrs.get("serial_no") or None,
        sw_version=attrs.get("sw_version") or None,
        model=model,
        host=host,
    )


async def _async_discovery_request(
    target: str, timeout: float, stop_after_first: bool
) -> list[DeviceInfo]:
    """Send "RodeBroadcast" to UDP 9999 and collect the XML answers."""
    loop = asyncio.get_running_loop()
    found: dict[str, DeviceInfo] = {}
    done = asyncio.Event()

    class _Protocol(asyncio.DatagramProtocol):
        def datagram_received(self, data: bytes, addr) -> None:  # type: ignore[override]
            info = parse_discovery_response(data, addr[0])
            if info is not None:
                found[addr[0]] = info
                if stop_after_first:
                    done.set()

    transport = None
    try:
        transport, _ = await loop.create_datagram_endpoint(
            _Protocol, local_addr=("0.0.0.0", 0), family=socket.AF_INET, allow_broadcast=True
        )
        # UDP may get lost: ask a few times.
        for _ in range(3):
            transport.sendto(b"RodeBroadcast", (target, DISCOVERY_PORT))
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(done.wait(), timeout / 3)
            if done.is_set():
                break
    except OSError as err:
        _LOGGER.debug("RØDECaster discovery to %s failed: %s", target, err)
    finally:
        if transport is not None:
            transport.close()
    return list(found.values())


async def async_discover_info(host: str, timeout: float = 2.0) -> DeviceInfo | None:
    """Ask one device for name/serial/firmware via UDP (port 9999)."""
    devices = await _async_discovery_request(host, timeout, stop_after_first=True)
    return devices[0] if devices else None


async def async_discover_devices(timeout: float = 3.0) -> list[DeviceInfo]:
    """Find all RØDECaster Video devices on the local network (broadcast)."""
    devices = await _async_discovery_request("255.255.255.255", timeout, stop_after_first=False)
    return sorted(devices, key=lambda d: (d.name or "", d.host or ""))


class RodecasterVideoClient:
    """Keeps a persistent connection to the device and tracks its state."""

    def __init__(
        self,
        host: str,
        port: int = DEFAULT_PORT,
        on_update: Callable[[RodecasterState], None] | None = None,
        *,
        serial: str | None = None,
        on_host_change: Callable[[str], None] | None = None,
        reconnect_interval: float = RECONNECT_INTERVAL,
        refresh_interval: float = REFRESH_INTERVAL,
        watchdog_timeout: float = WATCHDOG_TIMEOUT,
    ) -> None:
        self.host = host
        self.port = port
        self._on_update = on_update
        self.serial = serial
        self._on_host_change = on_host_change
        self._failures = 0
        self._reconnect_interval = reconnect_interval
        self._refresh_interval = refresh_interval
        self._watchdog_timeout = watchdog_timeout

        self.state = RodecasterState()
        self._task: asyncio.Task | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._last_rx = 0.0
        self._wakeup = asyncio.Event()

    # ------------------------------------------------------------------ public

    def start(self) -> None:
        """Start the background connection loop."""
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(
                self._run(), name=f"rodecaster_video_{self.host}"
            )

    async def stop(self) -> None:
        """Stop the background loop and close the connection."""
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._close_writer()

    def reconnect_now(self) -> None:
        """Skip the reconnect wait (e.g. after the user pressed refresh)."""
        self._wakeup.set()

    async def async_send(self, address: str, *args) -> None:
        """Send an OSC message to the device."""
        if self._writer is None or self._writer.is_closing():
            raise CannotConnect("Not connected")
        self._writer.write(frame(encode_message(address, *args)))
        await self._writer.drain()

    async def async_set_recording(self, active: bool) -> None:
        """Start or stop recording."""
        await self.async_send("/show/record", 1 if active else 0)

    async def async_set_streaming(self, active: bool) -> None:
        """Start or stop streaming."""
        await self.async_send("/show/live", 1 if active else 0)

    # ---------------------------------------------------------------- internal

    def _set_state(self, **changes) -> None:
        new_state = replace(self.state, **changes)
        if new_state != self.state:
            self.state = new_state
            if self._on_update is not None:
                try:
                    self._on_update(new_state)
                except Exception:  # noqa: BLE001
                    _LOGGER.exception("Error in RØDECaster Video update callback")

    def _close_writer(self) -> None:
        if self._writer is not None:
            with contextlib.suppress(Exception):
                self._writer.close()
            self._writer = None

    async def _run(self) -> None:
        while True:
            try:
                await self._connect_and_listen()
            except asyncio.CancelledError:
                self._close_writer()
                raise
            except (OSError, TimeoutError, CannotConnect) as err:
                _LOGGER.debug("RØDECaster Video %s not reachable: %s", self.host, err)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error in RØDECaster Video connection")
            finally:
                self._close_writer()

            # Device is off / unreachable: nothing is being recorded.
            self._set_state(connected=False, recording=False, streaming=False)

            self._failures += 1
            if self.serial and self._failures % 3 == 0 and await self._async_follow_device():
                continue  # new IP found: connect right away

            self._wakeup.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wakeup.wait(), self._reconnect_interval)

    async def _async_follow_device(self) -> bool:
        """Look for our serial number on the network; adopt a changed IP."""
        for device in await async_discover_devices():
            if device.serial == self.serial and device.host and device.host != self.host:
                _LOGGER.warning(
                    "RØDECaster Video %s moved from %s to %s", self.serial, self.host, device.host
                )
                self.host = device.host
                if self._on_host_change is not None:
                    self._on_host_change(device.host)
                return True
        return False

    async def _connect_and_listen(self) -> None:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), CONNECT_TIMEOUT
        )
        self._writer = writer
        sock = writer.get_extra_info("socket")
        if sock is not None:
            with contextlib.suppress(OSError):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)

        _LOGGER.info("Connected to RØDECaster Video at %s:%s", self.host, self.port)
        self._failures = 0
        self._last_rx = time.monotonic()
        self._set_state(connected=True)

        # Same start sequence as the official Companion module.
        for address in ("/show", "/remote", "/device/refresh", "/device"):
            await self.async_send(address)

        refresh = asyncio.get_running_loop().create_task(self._refresh_loop())
        try:
            await self._read_loop(reader)
        finally:
            refresh.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await refresh

    async def _refresh_loop(self) -> None:
        while True:
            await asyncio.sleep(self._refresh_interval)
            if time.monotonic() - self._last_rx > self._watchdog_timeout:
                _LOGGER.info("RØDECaster Video %s stopped responding", self.host)
                self._close_writer()
                return
            try:
                await self.async_send("/device/refresh")
                await self.async_send("/device")
            except (OSError, CannotConnect):
                self._close_writer()
                return

    async def _read_loop(self, reader: asyncio.StreamReader) -> None:
        frames = FrameReader()
        while True:
            try:
                data = await asyncio.wait_for(
                    reader.read(65536), self._watchdog_timeout + self._refresh_interval
                )
            except TimeoutError as err:
                raise CannotConnect("No data received") from err
            if not data:
                raise CannotConnect("Connection closed by device")
            self._last_rx = time.monotonic()
            for packet in frames.feed(data):
                try:
                    messages = decode_packet(packet)
                except OscDecodeError as err:
                    _LOGGER.debug("Cannot decode OSC packet: %s", err)
                    continue
                for message in messages:
                    self._handle_message(message)

    def _handle_message(self, message: OscMessage) -> None:
        address = message.address
        value = message.args[0] if message.args else None

        if address == "/show/record":
            self._set_state(recording=_as_bool(value))
        elif address == "/show/live":
            self._set_state(streaming=_as_bool(value))
        elif address == "/show/recordEnabled":
            self._set_state(record_enabled=_as_bool(value))
        elif address == "/show/liveEnabled":
            self._set_state(stream_enabled=_as_bool(value))
        elif address == _LED_RECORD and self.state.record_enabled:
            self._set_state(recording=value == _LED_COLOUR_ACTIVE)
        elif address == _LED_LIVE and self.state.stream_enabled:
            self._set_state(streaming=value == _LED_COLOUR_ACTIVE)
