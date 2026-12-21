from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .i18n import set_language, t
from .bluez import BlueZ, Device, RfcommTransport, find_rfcomm_channel
from .client import ProtocolError, RcspClient
from .protocol import CONTROL_SERVICE_UUID
from .settings import Settings


def _select_device(bluez: BlueZ, address: str | None) -> Device:
    devices = bluez.list_devices()
    if address:
        return bluez.get_device(address)
    exact = [device for device in devices if device.name.casefold() == "redmi buds 8 pro"]
    candidates = exact or [
        device for device in devices
        if device.paired and any(word in device.name.casefold() for word in ("redmi", "xiaomi", "buds"))
    ]
    if not candidates:
        raise RuntimeError(t("No paired Xiaomi/Redmi earbuds found; pair one first or pass --address"))
    if len(candidates) > 1:
        choices = ", ".join(f"{device.name} ({device.address})" for device in candidates)
        raise RuntimeError(t("Multiple candidates found; pass --address to choose one: {choices}", choices=choices))
    return candidates[0]


def _print_device(device) -> None:
    state = "connected" if device.connected else "disconnected"
    service = "fd2d" if CONTROL_SERVICE_UUID in device.service_uuids else "no-fd2d"
    print(f"{device.name}\t{device.address}\t{state}\t{service}")


def command_list(args: argparse.Namespace) -> int:
    devices = BlueZ().list_devices()
    if args.json:
        print(json.dumps([
            {
                "name": device.name,
                "address": device.address,
                "connected": device.connected,
                "paired": device.paired,
                "trusted": device.trusted,
                "has_control_service": CONTROL_SERVICE_UUID in device.service_uuids,
            }
            for device in devices
        ], ensure_ascii=False, indent=2))
        return 0
    if not devices:
        print(t("No paired devices in BlueZ"))
        return 0
    print("NAME\tADDRESS\tSTATE\tCONTROL_SERVICE")
    for device in devices:
        _print_device(device)
    return 0


def command_inspect(args: argparse.Namespace) -> int:
    bluez = BlueZ()
    device = _select_device(bluez, args.address)
    channel = find_rfcomm_channel(device.address)
    result = {
        "name": device.name,
        "address": device.address,
        "connected": device.connected,
        "control_service": CONTROL_SERVICE_UUID,
        "rfcomm_channel": channel,
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"Device: {device.name} ({device.address})")
        print(f"BlueZ connected: {device.connected}")
        print(f"Control service: {CONTROL_SERVICE_UUID}")
        print(f"RFCOMM channel: {channel}")
    return 0


def command_probe(args: argparse.Namespace) -> int:
    bluez = BlueZ()
    device = _select_device(bluez, args.address)
    if not device.paired:
        raise RuntimeError(t("{name} is not paired; pair it in system Bluetooth first", name=device.name))
    if args.no_connect:
        if not device.connected:
            raise RuntimeError(t("{name} is not connected and --no-connect was specified", name=device.name))
    else:
        device = bluez.ensure_connected(device, timeout=args.timeout)

    logger = (lambda message: print(message, file=sys.stderr, flush=True)) if args.verbose else None
    if logger:
        logger(f"BLUEZ device={device.name} address={device.address} connected={device.connected}")
    channel = args.channel or find_rfcomm_channel(device.address)
    if logger:
        logger(f"RFCOMM address={device.address} channel={channel}")

    transport = RfcommTransport(device.address, channel, timeout=min(args.timeout, 1.0))
    client = RcspClient(transport, timeout=args.timeout, logger=logger)
    try:
        client.start()
        auth = "skipped" if args.skip_auth else client.authenticate()
        result = client.read_state()
        result.update({
            "device": {
                "name": device.name,
                "address": device.address,
                "rfcomm_channel": channel,
            },
            "authentication": auth,
            "frames_received": len([direction for direction, _ in client.frames if direction == "RX"]),
        })
        if args.listen > 0:
            result["listen_frames"] = client.listen(args.listen)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"Device: {device.name} ({device.address})")
            print(f"RFCOMM channel: {channel}")
            print(f"Authentication: {auth}")
            print(json.dumps(result["device_info"], ensure_ascii=False, indent=2))
            print(json.dumps(result["run_info"], ensure_ascii=False, indent=2))
            print(json.dumps(result["configs"], ensure_ascii=False, indent=2))
            if result["errors"]:
                print("Errors:")
                for error in result["errors"]:
                    print(f"  - {error}")
        return 2 if result["errors"] else 0
    finally:
        client.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mibuds-probe",
        description=t("Read-only RCSP protocol probe for Xiaomi / Redmi earbuds on Linux; never writes earbud settings."),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--verbose", action="store_true", help=t("Print raw RCSP frames"))
    subparsers = parser.add_subparsers(dest="command", required=True)

    list_parser = subparsers.add_parser("list", help=t("List paired BlueZ devices"))
    list_parser.add_argument("--json", action="store_true")
    list_parser.set_defaults(handler=command_list)

    inspect_parser = subparsers.add_parser("inspect", help=t("Look up the RFCOMM channel of the fd2d service"))
    inspect_parser.add_argument("--address", help=t("Bluetooth MAC address"))
    inspect_parser.add_argument("--json", action="store_true")
    inspect_parser.set_defaults(handler=command_inspect)

    probe_parser = subparsers.add_parser("probe", help=t("Connect, authenticate and read device state without writing"))
    probe_parser.add_argument("--address", help=t("Bluetooth MAC address"))
    probe_parser.add_argument("--channel", type=int, help=t("Manually specify the RFCOMM channel and skip the SDP lookup"))
    probe_parser.add_argument("--timeout", type=float, default=5.0, help=t("Timeout in seconds for each protocol response"))
    probe_parser.add_argument("--listen", type=float, default=0.0, help=t("Seconds to keep listening for notifications after reading state"))
    probe_parser.add_argument("--skip-auth", action="store_true", help=t("Skip SAFER+ authentication (troubleshooting only)"))
    probe_parser.add_argument("--no-connect", action="store_true", help=t("Do not initiate a connection; use the current system connection state"))
    probe_parser.add_argument("--json", action="store_true")
    probe_parser.set_defaults(handler=command_probe)
    return parser


def main(argv: list[str] | None = None) -> int:
    set_language(Settings().language)
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.handler(args)
    except KeyboardInterrupt:
        print("Interrupted", file=sys.stderr)
        return 130
    except (RuntimeError, OSError, ProtocolError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
