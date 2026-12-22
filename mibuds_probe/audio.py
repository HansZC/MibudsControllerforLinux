from __future__ import annotations

from dataclasses import dataclass, replace
import json
import os
import re
import shutil
import subprocess

EASYEFFECTS_APP_ID = "com.github.wwmm.easyeffects"
EASYEFFECTS_FLATHUB_URL = "https://flathub.org/en/apps/com.github.wwmm.easyeffects"


@dataclass(frozen=True)
class AudioInfo:
    sink_id: int
    sink_name: str
    device_name: str
    codec: str
    profile: str
    sample_rate: int | None
    channels: int | None
    format: str


@dataclass(frozen=True)
class AudioProbe:
    info: AudioInfo | None
    diagnostic: str = ""


def _address_matches(props: dict, node_name: str, address: str) -> bool:
    needle = address.strip().casefold()
    if not needle:
        return False
    encoded = needle.replace(":", "_")
    props_address = str(props.get("api.bluez5.address", "")).strip().casefold()
    if props_address and props_address == needle:
        return True
    node_folded = node_name.casefold()
    if encoded in node_folded or needle in node_folded:
        return True
    for key in ("device.name", "api.bluez5.path", "node.description"):
        value = str(props.get(key, "")).casefold()
        if value and (encoded in value or needle in value):
            return True
    return False


def _is_sink_node(props: dict) -> bool:
    media_class = str(props.get("media.class", "")).strip()
    node_name = str(props.get("node.name", "")).strip().casefold()
    if media_class in ("Audio/Sink", "Audio/Duplex"):
        return True
    # Some setups report a different or empty media.class on the BlueZ sink.
    return "sink" in media_class.casefold() or node_name.startswith("bluez_output.")


def _parse_int(value: object) -> int | None:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _format_from_pipewire(info: dict) -> tuple[int | None, int | None, str]:
    props = info.get("props") if isinstance(info.get("props"), dict) else {}
    params = info.get("params") if isinstance(info.get("params"), dict) else {}
    candidates: list[dict] = []
    props_format = {
        "format": props.get("audio.format"),
        "rate": props.get("audio.rate"),
        "channels": props.get("audio.channels"),
    }
    if any(value not in (None, "") for value in props_format.values()):
        candidates.append({k: v for k, v in props_format.items() if v not in (None, "")})
    active = params.get("Format")
    if isinstance(active, dict):
        candidates.append(active)
    elif isinstance(active, list):
        candidates.extend(item for item in active if isinstance(item, dict))
    enum_formats = params.get("EnumFormat")
    if isinstance(enum_formats, list):
        candidates.extend(item for item in enum_formats if isinstance(item, dict))

    rate: int | None = None
    channels: int | None = None
    pcm_format = "unknown"
    for candidate in candidates:
        if rate is None:
            rate = _parse_int(candidate.get("rate"))
        if channels is None:
            channels = _parse_int(candidate.get("channels"))
        if pcm_format == "unknown":
            value = candidate.get("format")
            if value:
                pcm_format = str(value).upper()
        if rate is not None and channels is not None and pcm_format != "unknown":
            break
    return rate, channels, pcm_format


def _probe_pipewire(address: str) -> tuple[AudioInfo | None, str]:
    try:
        output = subprocess.check_output(["pw-dump"], text=True, timeout=5)
    except FileNotFoundError:
        return None, "pw-dump is not installed"
    except subprocess.TimeoutExpired:
        return None, "pw-dump timed out"
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"pw-dump failed: {exc}"
    try:
        objects = json.loads(output)
    except ValueError as exc:
        return None, f"pw-dump returned invalid JSON: {exc}"
    if not isinstance(objects, list):
        return None, "pw-dump returned unexpected data"
    candidates: list[tuple[int, AudioInfo]] = []
    for item in objects:
        if not isinstance(item, dict) or item.get("type") != "PipeWire:Interface:Node":
            continue
        info = item.get("info") if isinstance(item.get("info"), dict) else {}
        props = info.get("props") if isinstance(info.get("props"), dict) else {}
        if not _is_sink_node(props):
            continue
        node_name = str(props.get("node.name", ""))
        if not _address_matches(props, node_name, address):
            continue
        rate, channels, pcm_format = _format_from_pipewire(info)
        priority = 0 if props.get("media.class") == "Audio/Sink" else 1
        candidates.append((priority, AudioInfo(
            sink_id=int(item.get("id", 0) or 0),
            sink_name=node_name,
            device_name=str(props.get("node.description", props.get("media.name", ""))),
            codec=str(props.get("api.bluez5.codec", "unknown")).upper(),
            profile=str(props.get("api.bluez5.profile", "unknown")),
            sample_rate=rate,
            channels=channels,
            format=pcm_format,
        )))
    if not candidates:
        return None, f"pw-dump: no matching Bluetooth audio sink for {address}"
    candidates.sort(key=lambda entry: entry[0])
    return candidates[0][1], ""


def _parse_pactl_sinks(output: str) -> list[dict]:
    sinks: list[dict] = []
    current: dict | None = None
    in_properties = False
    for raw_line in output.splitlines():
        stripped = raw_line.strip()
        if raw_line.startswith("Sink #"):
            if current is not None:
                sinks.append(current)
            current = {
                "id": _parse_int(raw_line.split("#", 1)[1].strip()) or 0,
                "name": "",
                "description": "",
                "sample": "",
                "props": {},
            }
            in_properties = False
            continue
        if current is None:
            continue
        if in_properties:
            if raw_line.startswith(("\t", " ")) and " = " in stripped:
                key, value = stripped.split(" = ", 1)
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] == '"':
                    value = value[1:-1]
                current["props"][key.strip()] = value
                continue
            if raw_line.startswith(("\t", " ")):
                continue
            in_properties = False
        if stripped == "Properties:":
            in_properties = True
        elif stripped.startswith("Name:"):
            current["name"] = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("Description:"):
            current["description"] = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("Sample Specification:"):
            current["sample"] = stripped.split(":", 1)[1].strip()
    if current is not None:
        sinks.append(current)
    return sinks


def _sample_spec_values(sample: str, props: dict) -> tuple[int | None, int | None, str]:
    rate: int | None = None
    channels: int | None = None
    pcm_format = "unknown"
    match = re.search(r"(\S+)\s+(\d+)ch\s+(\d+)Hz", sample)
    if match:
        pcm_format = match.group(1).upper()
        channels = int(match.group(2))
        rate = int(match.group(3))
    if rate is None:
        rate = _parse_int(props.get("audio.rate"))
    if channels is None:
        channels = _parse_int(props.get("audio.channels"))
    if pcm_format == "unknown" and props.get("audio.format"):
        pcm_format = str(props["audio.format"]).upper()
    return rate, channels, pcm_format


def _probe_pactl(address: str) -> tuple[AudioInfo | None, str]:
    if not shutil.which("pactl"):
        return None, "pactl is not installed"
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    env.pop("LANGUAGE", None)
    try:
        output = subprocess.check_output(
            ["pactl", "list", "sinks"],
            text=True,
            timeout=5,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return None, "pactl timed out"
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"pactl failed: {exc}"
    for sink in _parse_pactl_sinks(output):
        props = sink["props"]
        node_name = str(props.get("node.name") or sink["name"])
        if not _is_sink_node(props | {"node.name": node_name}):
            continue
        if not _address_matches(props, node_name, address):
            continue
        rate, channels, pcm_format = _sample_spec_values(sink["sample"], props)
        return AudioInfo(
            sink_id=int(sink["id"]),
            sink_name=node_name,
            device_name=str(
                props.get("device.description")
                or props.get("media.name")
                or sink["description"]
            ),
            codec=str(props.get("api.bluez5.codec", "unknown")).upper(),
            profile=str(props.get("api.bluez5.profile", "unknown")),
            sample_rate=rate,
            channels=channels,
            format=pcm_format,
        ), ""
    return None, f"pactl: no matching Bluetooth audio sink for {address}"


def probe_audio_info(address: str) -> AudioProbe:
    pw_info, pw_diagnostic = _probe_pipewire(address)
    pactl_info, pactl_diagnostic = _probe_pactl(address)
    if pw_info is None and pactl_info is None:
        diagnostic = "; ".join(part for part in (pw_diagnostic, pactl_diagnostic) if part)
        return AudioProbe(None, diagnostic)
    if pw_info is None:
        return AudioProbe(pactl_info, "")
    if pactl_info is None:
        return AudioProbe(pw_info, "")
    # pactl reports the negotiated PCM sample specification; prefer it over
    # the node's format capabilities when both probes succeed.
    return AudioProbe(replace(
        pw_info,
        sample_rate=pactl_info.sample_rate or pw_info.sample_rate,
        channels=pactl_info.channels or pw_info.channels,
        format=pactl_info.format if pactl_info.format != "unknown" else pw_info.format,
        codec=pw_info.codec if pw_info.codec != "UNKNOWN" else pactl_info.codec,
        profile=pw_info.profile if pw_info.profile != "unknown" else pactl_info.profile,
    ), "")


def get_audio_info(address: str) -> AudioInfo | None:
    return probe_audio_info(address).info


def open_audio_settings() -> bool:
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
    commands = []
    if "gnome" in desktop:
        commands.append(["gnome-control-center", "sound"])
    elif "kde" in desktop:
        commands.append(["systemsettings", "multimedia"])
    commands.extend((
        ["gnome-control-center", "sound"],
        ["systemsettings", "multimedia"],
    ))
    for command in commands:
        if shutil.which(command[0]):
            try:
                subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                return True
            except OSError:
                continue
    return False


def easyeffects_command() -> list[str] | None:
    executable = shutil.which("easyeffects")
    if executable:
        return [executable]
    if shutil.which("flatpak"):
        return ["flatpak", "run", EASYEFFECTS_APP_ID]
    return None


def easyeffects_installed() -> bool:
    if shutil.which("easyeffects"):
        return True
    if not shutil.which("flatpak"):
        return False
    # Check both installations explicitly: the app may have been installed
    # per-user or system-wide.
    for scope in ("--user", "--system"):
        try:
            output = subprocess.check_output(
                ["flatpak", "list", scope, "--app", "--columns=application"],
                text=True,
                timeout=5,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if EASYEFFECTS_APP_ID in output.split():
            return True
    return False


def open_easyeffects_flathub_page() -> bool:
    """Open the EasyEffects Flathub page in the default browser.

    Installation is deliberately left to the user: running a long
    Flatpak install from inside the app held the GUI worker (and with
    it every earbud control) hostage for minutes, and network failures
    there are the user's to resolve anyway.
    """
    for command in (["xdg-open", EASYEFFECTS_FLATHUB_URL], ["gio", "open", EASYEFFECTS_FLATHUB_URL]):
        if not shutil.which(command[0]):
            continue
        try:
            subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return True
        except OSError:
            continue
    return False


def launch_easyeffects() -> bool:
    command = easyeffects_command()
    if command is None:
        return False
    try:
        subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False