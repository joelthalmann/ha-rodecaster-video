"""Standalone tests (no Home Assistant needed): python3 tests/test_client.py"""
import asyncio, os, struct, sys, types

PKG_DIR = os.path.join(os.path.dirname(__file__), "..", "custom_components", "rodecaster_video")
pkg = types.ModuleType("rcv"); pkg.__path__ = [os.path.abspath(PKG_DIR)]
sys.modules["rcv"] = pkg
from rcv.osc import encode_message, frame, decode_packet, FrameReader  # noqa: E402
from rcv.client import RodecasterVideoClient, parse_discovery_response  # noqa: E402


def test_osc_roundtrip():
    pkt = encode_message("/show/record", 1, 0.5, "abc", b"\x01\x02")
    (m,) = decode_packet(pkt)
    assert m.address == "/show/record" and m.args == [1, 0.5, "abc", b"\x01\x02"], m
    # bundle
    inner = encode_message("/show/live", 1)
    bundle = b"#bundle\x00" + b"\x00" * 8 + struct.pack(">i", len(inner)) + inner
    assert [x.address for x in decode_packet(bundle)] == ["/show/live"]
    # split framing
    r = FrameReader(); data = frame(pkt) + frame(inner)
    out = r.feed(data[:5]) + r.feed(data[5:20]) + r.feed(data[20:])
    assert out == [pkt, inner]
    print("osc ok")


def test_discovery_parse():
    i = parse_discovery_response(b'<RcvDevice name="Studio" serial_no="ABC123" sw_version="1.2.3" device_model="0" type="RodeCasterVideo"/>')
    assert i.serial == "ABC123" and i.model == 0 and i.name == "Studio"
    print("discovery ok")


async def fake_device(received):
    async def handle(reader, writer):
        fr = FrameReader()
        async def rx():
            while data := await reader.read(4096):
                for p in fr.feed(data):
                    received.extend(m.address for m in decode_packet(p))
        t = asyncio.create_task(rx())
        await asyncio.sleep(0.2)
        writer.write(frame(encode_message("/show/recordEnabled", 1)) + frame(encode_message("/show/record", 1)))
        await writer.drain(); await asyncio.sleep(0.2)
        writer.write(frame(encode_message("/show/record", 0)) + frame(encode_message("/show/live", 1)))
        await writer.drain(); await asyncio.sleep(0.2)
        writer.close(); t.cancel()   # device "switched off"
    return await asyncio.start_server(handle, "127.0.0.1", 0)


async def test_client():
    received, states = [], []
    server = await fake_device(received)
    port = server.sockets[0].getsockname()[1]
    c = RodecasterVideoClient("127.0.0.1", port, on_update=states.append,
                              reconnect_interval=60, refresh_interval=0.1, watchdog_timeout=5)
    c.start()
    await asyncio.sleep(0.9)
    server.close()
    await c.stop()
    summary = [(s.connected, s.recording, s.streaming) for s in states]
    print("states:", summary)
    print("sent:", received[:6])
    assert received[:4] == ["/show", "/remote", "/device/refresh", "/device"]
    assert (True, True, False) in summary
    assert (True, False, True) in summary
    assert summary[-1] == (False, False, False)
    print("client ok")


async def test_unreachable():
    states = []
    c = RodecasterVideoClient("127.0.0.1", 1, on_update=states.append, reconnect_interval=60)
    c.start(); await asyncio.sleep(0.3); await c.stop()
    assert c.state.connected is False
    print("unreachable ok")


async def test_follow_new_ip():
    """Device unreachable at old IP -> found by serial at new IP -> reconnects."""
    import rcv.client as cl
    received = []
    server = await fake_device(received)
    port = server.sockets[0].getsockname()[1]
    moved = []

    async def fake_discover(timeout=3.0):
        return [cl.DeviceInfo("RCV", "SER1", "1", 0, "127.0.0.1")]

    orig = cl.async_discover_devices
    cl.async_discover_devices = fake_discover
    try:
        c = RodecasterVideoClient("old-ip.invalid", port, serial="SER1", on_host_change=moved.append,
                                  reconnect_interval=0.05, refresh_interval=0.1, watchdog_timeout=5)
        c.start()
        for _ in range(60):
            if c.state.connected:
                break
            await asyncio.sleep(0.05)
        await c.stop()
    finally:
        cl.async_discover_devices = orig
        server.close()
    assert moved == ["127.0.0.1"], moved
    assert c.host == "127.0.0.1"
    assert received[:1] == ["/show"], received
    print("follow ip ok")


if __name__ == "__main__":
    test_osc_roundtrip(); test_discovery_parse()
    asyncio.run(test_client()); asyncio.run(test_unreachable()); asyncio.run(test_follow_new_ip())
    print("ALL PASSED")
