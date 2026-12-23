from __future__ import annotations

import os

DEFAULT_LANGUAGE = "en"
SUPPORTED_LANGUAGES = ("en", "zh_CN")

_current = DEFAULT_LANGUAGE

# English is the source language: t() receives English text and returns the
# translation for the active language when one is available.
ZH_CN = {
    "MiBuds Controller": "小米耳机控制器",
    "MiBuds Controller for Linux": "MiBuds Controller for Linux",
    "Hide to tray": "隐藏到托盘",
    "Maximize / Restore": "最大化 / 还原",
    "Close": "关闭",
    "Devices": "设备",
    "Sound": "音效设置",
    "Audio": "音频管理",
    "Settings": "设置",
    "Logs": "日志",
    "Log": "日志",
    "Earbuds mini panel": "耳机迷你面板",
    "Close mini panel": "关闭迷你面板",
    "Earbuds": "耳机",
    "Xiaomi earbuds": "小米耳机",
    "Connected": "已连接",
    "Disconnected": "未连接",
    "Demo connected": "演示已连接",
    "Demo mode: all changes are simulated locally and are not sent to the earbuds.":
        "演示模式：所有设置修改仅在本地模拟，不会发送到耳机。",
    "REDMI Buds 8 Pro (demo)": "REDMI Buds 8 Pro（演示）",
    "Device connection": "设备连接",
    "Discover paired Xiaomi / Redmi earbuds through BlueZ. Connecting does not change system Bluetooth pairing.":
        "通过 BlueZ 发现已配对的小米 / Redmi 耳机。应用连接不会更改系统蓝牙配对。",
    "Session state": "会话状态",
    "Select an earbud and connect.": "请选择耳机后连接",
    "RCSP session connected": "RCSP 会话已连接",
    "Rescan": "重新扫描",
    "Scanning for paired devices": "正在扫描已配对设备",
    "Connect": "连接",
    "Disconnect": "断开连接",
    "Stop retry": "停止重试",
    "Closing session": "正在关闭会话",
    "Battery": "电量",
    "Live battery levels for both earbuds and the charging case.": "左右耳机与充电盒的实时电量",
    "Left earbud": "左耳机",
    "Right earbud": "右耳机",
    "Charging case": "充电盒",
    "Left": "左",
    "Right": "右",
    "Case": "盒",
    "Live reading": "实时读数",
    "No reading": "无读数",
    "Charging": "充电中",
    "Not charging": "未充电",
    "Noise control": "降噪状态",
    "Off, Noise cancelling and Transparency are mutually exclusive. The earbuds state is read back after each change.":
        "关闭、降噪与通透为同级三选一。修改后会回读耳机状态。",
    "Mode": "模式",
    "Off": "关闭",
    "Noise cancelling": "降噪",
    "Transparency": "通透",
    "Current state": "当前状态",
    "Ambient sound off": "环境声已关闭",
    "Noise cancelling on": "降噪已开启",
    "Transparency on": "通透已开启",
    "Setting noise cancelling mode": "正在设置降噪模式",
    "Device information": "设备信息",
    "Firmware version": "固件版本",
    "RFCOMM channel": "RFCOMM 通道",
    "Sound experience": "声音体验",
    "Low latency": "低延迟",
    "Reduces audio latency for gaming and video.": "在游戏音视频同步上提供低延迟体验",
    "Setting low latency": "正在设置低延迟",
    "Device controls": "设备控制",
    "Extra device settings read from and written to the earbuds over RCSP.":
        "通过 RCSP 读取并写入耳机的更多设备设置。",
    "Adaptive ANC": "自适应降噪",
    "Spatial audio": "空间音频",
    "Not supported by this device": "设备不支持",
    "Bluetooth audio": "蓝牙音频",
    "The codec is negotiated by BlueZ / PipeWire; the current RCSP protocol does not provide a codec write interface.":
        "编解码器由 BlueZ / PipeWire 协商；当前 RCSP 协议不提供编解码器写入接口。",
    "Current codec": "当前编解码器",
    "Audio profile": "音频 Profile",
    "Sample rate / channels": "采样率 / 声道",
    "PCM format": "PCM 格式",
    "Refresh": "刷新",
    "System sound settings": "系统声音设置",
    "Equalizer": "均衡器",
    "EQ is handled by EasyEffects for Linux system audio and is not written to the earbuds.":
        "EQ 由 EasyEffects 处理，作用于 Linux 系统音频，不会写入耳机。",
    "Detecting": "正在检测",
    "Launch EasyEffects": "启动 EasyEffects",
    "Get EasyEffects on Flathub": "在 Flathub 安装 EasyEffects",
    "Not installed (get it from Flathub, then refresh)": "未安装（请从 Flathub 安装后刷新）",
    "Could not open a browser automatically; install EasyEffects from {url}":
        "无法自动打开浏览器，请从 {url} 安装 EasyEffects",
    "Installed": "已安装",
    "Cancel": "取消",
    "Install": "安装",
    "Reading PipeWire audio information": "正在读取 PipeWire 音频信息",
    "Please select an earbud first, then read audio information.": "请先选择耳机，再读取音频信息。",
    "Noise cancelling level": "降噪强度",
    "Light to deep": "由轻到深",
    "Available in Noise cancelling mode": "仅在降噪模式下可用",
    "Turn off Adaptive ANC to adjust the level manually": "关闭自适应降噪后可手动调节强度",
    "Setting noise cancelling level": "正在设置降噪强度",
    "No Bluetooth audio output detected": "未检测到蓝牙音频输出",
    "Audio diagnostics": "音频诊断",
    "Could not open system sound settings automatically; open your desktop audio settings manually.":
        "无法自动打开系统声音设置，请手动打开桌面环境的音频设置。",
    "Failed to launch EasyEffects; check the Flatpak or package installation.":
        "EasyEffects 启动失败，请检查 Flatpak 或应用安装状态。",
    "Connection and window": "连接与窗口",
    "Auto reconnect": "自动重连",
    "Retry with exponential backoff after a dropped session until it succeeds or is stopped manually.":
        "会话中断后按指数退避自动重试，直到成功或手动停止",
    "Connect to last device on startup": "启动时连接上次设备",
    "Automatically connect to the last successfully used earbuds when the app starts.":
        "应用启动后自动连接上次成功使用的耳机",
    "Minimize to tray on close": "关闭时最小化到托盘",
    "The minimize button always hides to the tray; when enabled, closing the main window also keeps the background session alive. Quit from the tray to exit.":
        "最小化按钮始终隐藏到托盘；开启后关闭主窗口也保留后台会话，从托盘退出才会结束程序",
    "Start at login": "开机自启",
    "Start automatically in the current user's desktop session without sudo.":
        "在当前用户的桌面会话中自动启动，无需 sudo",
    "Language": "语言",
    "Changes take effect after restarting the application.": "重启应用后生效",
    "System language": "跟随系统语言",
    "Status refresh interval (seconds)": "状态刷新间隔（秒）",
    "Poll the earbuds periodically so the tray and window stay up to date. 0 disables background refresh.":
        "定时回读耳机状态以刷新托盘和窗口。设为 0 关闭后台刷新。",
    "Low battery notification": "低电量通知",
    "Notify when an earbud or the charging case drops below the threshold.":
        "耳机或充电盒电量低于阈值时发送系统通知。",
    "Low battery threshold (%)": "低电量阈值（%）",
    "Show battery in tray": "托盘显示电量数字",
    "Draw the lowest earbud battery level into the tray icon; panels with label support also show left/right/case next to it.":
        "把较低一侧耳机的电量画进托盘图标；支持标签的面板还会在图标旁显示左/右/盒电量。",
    "Local HTTP API": "本地 HTTP API",
    "Expose a JSON API on 127.0.0.1 for scripting and remote control.":
        "在 127.0.0.1 提供 JSON 接口，用于脚本与远程控制。",
    "HTTP port": "HTTP 端口",
    "HTTP API listening on 127.0.0.1:{port}": "HTTP API 正在监听 127.0.0.1:{port}",
    "HTTP API failed to start: {message}": "HTTP API 启动失败：{message}",
    "Protocol log": "协议日志",
    "Clear": "清空",
    "Main window": "主界面",
    "Open main window": "打开主界面",
    "Mini panel": "迷你面板",
    "Reconnect": "重新连接",
    "Quit": "退出",
    "Waiting for reconnect": "等待自动重连",
    "RCSP connected": "RCSP 已连接",
    "Charging (tray)": "充电中",
    "Please select the earbuds to reconnect.": "请先选择需要重连的耳机。",
    "Reconnecting to {name}": "正在重新连接 {name}",
    "Connecting to {name}": "正在连接 {name}",
    "No paired Xiaomi / Redmi earbuds found. Pair them in system Bluetooth first.":
        "没有找到已配对的小米 / Redmi 耳机，请先在系统蓝牙中配对。",
    "Automatic retry stopped": "已停止自动重试",
    "Select a paired earbud first.": "请先选择一款已配对耳机。",
    "Connected, but some state could not be read; check the protocol log for details.":
        "连接成功，但部分状态读取失败；详情请查看协议日志。",
    "Connection lost: {reason}; retrying in {delay} seconds (attempt {attempt}).":
        "连接中断：{reason}；{delay} 秒后自动重试（第 {attempt} 次）",
    "Retrying {name}": "正在自动重连 {name}",
    "{description} failed: {message}": "{description}失败：{message}",
    "Failed to update the interface: {exc}": "界面更新失败：{exc}",
    "Failed to enable autostart: {exc}": "设置开机自启失败：{exc}",
    "Updating {name}": "正在设置{name}",
    "Setting {name}: {message}": "设置{name}失败：{message}",
    "Low battery": "耳机低电量",
    "{name} battery is at {level}%.": "{name}电量仅剩 {level}%。",
    "Polling stopped": "轮询已停止",
    # tray menu labels
    "Low latency (menu)": "低延迟",
    "Left {level}%": "左耳 {level}%",
    "Right {level}%": "右耳 {level}%",
    "Case {level}%": "充电盒 {level}%",
    "Left {level}% (charging)": "左耳 {level}%（充电中）",
    "Right {level}% (charging)": "右耳 {level}%（充电中）",
    "Case {level}% (charging)": "充电盒 {level}%（充电中）",
    "{name} {level}%": "{name} {level}%",
    "{name} {level}% (charging)": "{name} {level}%（充电中）",
    "Left --": "左耳 --",
    "Right --": "右耳 --",
    "Case --": "充电盒 --",
    "Noise cancelling off": "关闭降噪",
    "Noise cancelling on (menu)": "主动降噪",
    "Transparency (menu)": "通透模式",
    # errors from bluez / client / cli
    "No BlueZ device found for {address}; pair it in system Bluetooth first":
        "BlueZ 中没有找到设备 {address}；请先在系统蓝牙中配对",
    "Timed out waiting for {name} to connect": "等待 {name} 进入连接状态超时",
    "Failed to connect to {name}: {error}": "连接 {name} 失败：{error}",
    "Could not find libbluetooth; on Fedora install bluez-libs": "找不到 libbluetooth；Fedora 可安装 bluez-libs",
    "Invalid Bluetooth address: {address}": "无效蓝牙地址：{address}",
    "Could not connect to the SDP server of {address}": "无法连接 {address} 的 SDP 服务器",
    "dbus-python is missing; on Fedora install python3-dbus": "缺少 dbus-python；Fedora 可安装 python3-dbus",
    "SDP service lookup failed (status={status}, errno={error})": "SDP 服务查询失败（status={status}, errno={error}）",
    "No RFCOMM channel found in the SDP record for {service_uuid}": "{service_uuid} 的 SDP 记录中没有找到 RFCOMM 通道",
    "SAFER+ response shorter than 16 bytes": "SAFER+ 响应不足 16 字节",
    "Connection closed": "连接已关闭",
    "Bluetooth connection lost": "蓝牙连接已断开",
    "Bluetooth disconnected": "蓝牙已断开",
    "Earbuds stopped responding": "耳机无响应",
    "RFCOMM read failed: {error}": "RFCOMM 读取失败：{error}",
    "earbud-initiated message": "耳机主动消息",
    "response": "响应",
    "Timed out waiting for {direction} for opcode 0x{opcode:02X}": "等待 opcode 0x{opcode:02X} 的{direction}超时",
    "Timed out waiting for authentication confirmation 0x{opcode:02X}": "等待鉴权确认 0x{opcode:02X} 超时",
    "GET_CONFIG response payload too short": "GET_CONFIG 响应载荷过短",
    "No paired Xiaomi/Redmi earbuds found; pair one first or pass --address": "没有找到已配对的小米/Redmi 耳机；请先配对，或用 --address 指定",
    "No paired devices in BlueZ": "BlueZ 中没有已配对设备",
    "Multiple candidates found; pass --address to choose one: {choices}": "找到多个候选设备，请用 --address 指定：{choices}",
    "{name} is not paired; pair it in system Bluetooth first": "{name} 尚未配对；请先在系统蓝牙中配对",
    "{name} is not connected and --no-connect was specified": "{name} 当前未连接，且指定了 --no-connect",
    "Read-only RCSP protocol probe for Xiaomi / Redmi earbuds on Linux; never writes earbud settings.":
        "Linux 小米耳机 RCSP 只读协议探针；不会写入耳机设置",
    "Print raw RCSP frames": "输出 RCSP 原始收发帧",
    "List paired BlueZ devices": "列出 BlueZ 已配对设备",
    "Look up the RFCOMM channel of the fd2d service": "查询 fd2d 服务的 RFCOMM 通道",
    "Bluetooth MAC address": "蓝牙 MAC 地址",
    "Connect, authenticate and read device state without writing": "连接、鉴权并只读设备状态",
    "Manually specify the RFCOMM channel and skip the SDP lookup": "手动指定 RFCOMM 通道，跳过 SDP 查询",
    "Timeout in seconds for each protocol response": "单次协议响应超时秒数",
    "Seconds to keep listening for notifications after reading state": "状态读取后继续监听通知的秒数",
    "Skip SAFER+ authentication (troubleshooting only)": "跳过 SAFER+ 鉴权，仅用于排查",
    "Do not initiate a connection; use the current system connection state": "不主动连接，只使用系统已连接状态",
    "Low battery notification title": "低电量通知",
    "Automation": "自动化",
    "Interface and notifications": "界面与通知",
    "{rate} / {channels} channels": "{rate} / {channels} 声道",
    "Let the earbuds adjust noise cancelling to your surroundings.": "让耳机根据周围环境自动调整降噪。",
    "Automatically adapt noise handling to the environment.": "根据环境自动调整噪声处理。",
    "Enable spatial audio rendering.": "开启空间音频渲染效果。",
    "Xiaomi earbuds Linux GUI controller": "小米耳机 Linux 图形控制器",
    "Use a local demo session without connecting to real earbuds": "使用本地模拟会话，不连接真实耳机",
    "Start hidden in the system tray": "启动后隐藏到系统托盘",
    "Spatial audio on": "空间音频已开启",
    "Spatial audio off": "空间音频已关闭",
    "Immersive sound": "沉浸声",
    "Adds immersion and a sense of space when listening.": "增加聆听耳机时的沉浸感和空间感",
    "Configure immersive audio, head tracking and scene rendering.": "配置沉浸声、头部追踪与场景渲染",
    "Audio mode": "音频模式",
    "Xiaomi spatial audio": "小米空间音频",
    "Dolby spatial audio": "杜比空间音频",
    "Select the spatial audio engine.": "选择空间音频引擎",
    "Head tracking": "头部追踪",
    "Keeps sound anchored in space and stable in direction when you turn your head.": "增加耳机的空间感和方向感，并在转头时保持声音的固定方向",
    "Virtual surround": "虚拟环绕",
    "Adds a virtual surround sound effect.": "增加虚拟环绕声效果",
    "Scene rendering": "场景渲染",
    "Standard": "标准",
    "Music": "音乐",
    "Video": "视频",
    "Game": "游戏",
    "Audiobook": "听书",
    "Adjusts the earbuds' sound balance for different content.": "可根据内容类型调整耳机的音效均衡器",
    "Available with Xiaomi spatial audio.": "仅在小米空间音频模式下可用",
    "Find earbuds": "查找耳机",
    "Ring one or both earbuds with their built-in locator tone. The tone is very loud, so remove the earbuds from your ears first.":
        "使用耳机自带的响铃功能查找左耳、右耳或双耳。响铃声音非常大，请先摘下耳机。",
    "Ring earbuds": "耳机响铃",
    "Choose which side to ring. Press Stop ringing to silence them.":
        "选择要响铃的一侧；按「停止响铃」可立即停止。",
    "Find left": "查找左耳",
    "Find right": "查找右耳",
    "Find both": "查找双耳",
    "Stop ringing": "停止响铃",
    "Ring earbuds?": "开始查找耳机？",
    "The locator tone is very loud. Remove the earbuds from your ears first to avoid hearing damage. Continue?":
        "响铃声音非常大，请先摘下耳机以免损伤听力。确定要继续吗？",
    "Ring now": "立即响铃",
    "Ringing earbuds": "正在响铃查找耳机",
    "Stopping ringing": "正在停止响铃",
    "Touch gestures": "触控手势",
    "Customize left and right earbud gestures.": "自定义左右耳触控手势。",
    "Single tap": "单击",
    "Double tap": "双击",
    "Triple tap": "三击",
    "Long press": "长按",
    "Swipe": "滑动",
    "No action": "无动作",
    "Play / pause": "播放/暂停",
    "Previous track": "上一曲",
    "Next track": "下一曲",
    "Volume up": "音量加",
    "Volume down": "音量减",
    "Noise control cycle": "降噪模式循环",
    "Volume control": "调节音量",
    "Long-press noise cycle": "长按降噪循环",
    "Choose at least two noise control modes for each earbud.": "每侧耳机至少选择两种降噪模式。",
    "Current action is not supported; choose a new action to overwrite it.": "当前动作不受支持；选择新动作可覆盖。",
}


def resolve_language(preference: str) -> str:
    if preference in SUPPORTED_LANGUAGES:
        return preference
    if preference == "system":
        locale = (os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or "")
        return "zh_CN" if locale.lower().startswith("zh") else DEFAULT_LANGUAGE
    return DEFAULT_LANGUAGE


def set_language(preference: str) -> str:
    global _current
    _current = resolve_language(preference)
    return _current


def get_language() -> str:
    return _current


def t(text: str, **kwargs: object) -> str:
    if _current == "zh_CN":
        translated = ZH_CN.get(text, text)
    else:
        translated = text
    if kwargs:
        try:
            return translated.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            return translated
    return translated