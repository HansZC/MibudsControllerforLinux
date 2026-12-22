from __future__ import annotations

from dataclasses import dataclass
import json
import os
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


def get_audio_info(address: str) -> AudioInfo | None:
    try:
        output = subprocess.check_output(["pw-dump"], text=True, timeout=5)
        objects = json.loads(output)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    for item in objects:
        if item.get("type") != "PipeWire:Interface:Node":
            continue
        info = item.get("info", {})
        props = info.get("props", {})
        if props.get("media.class") != "Audio/Sink" or props.get("api.bluez5.address") != address:
            continue
        formats = info.get("params", {}).get("EnumFormat", [])
        selected = formats[0] if formats else {}
        return AudioInfo(
            sink_id=int(item["id"]),
            sink_name=str(props.get("node.name", "")),
            device_name=str(props.get("node.description", props.get("media.name", ""))),
            codec=str(props.get("api.bluez5.codec", "unknown")).upper(),
            profile=str(props.get("api.bluez5.profile", "unknown")),
            sample_rate=int(selected["rate"]) if selected.get("rate") else None,
            channels=int(selected["channels"]) if selected.get("channels") else None,
            format=str(selected.get("format", "unknown")),
        )
    return None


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
