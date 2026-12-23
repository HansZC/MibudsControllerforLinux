# MiBudsController Linux

> 非官方 Linux 小米 / Redmi 耳机控制工具，基于 BlueZ 与 RCSP 协议，通过蓝牙 Classic RFCOMM 控制 Redmi Buds 8 Pro。

MiBudsController Linux 是一个使用 Python、GTK 4 和 libadwaita 开发的 Linux 桌面应用。项目参考了 [FallenLeeee/MiBudsController](https://github.com/FallenLeeee/MiBudsController) 的 Windows 实现，并参考 [OpenFreebuds](https://github.com/melianmiko/OpenFreebuds) 的桌面托盘控制理念：动态托盘图标、电量显示、降噪快捷设置、后台刷新、低电量通知和本地 HTTP 控制接口。

当前版本：**0.3.4**

English: [README.md](README.md)

## 0.3.4 更新亮点

- **触控手势自定义**：可分别自定义左右耳的单击、双击、三击、长按和滑动动作（RCSP 配置 `0x0002`），并选择长按循环切换的降噪模式（配置 `0x000A`，至少两种）。已在 Redmi Buds 8 Pro 固件 1.3.8.3 上验证。
- **查找耳机**：使用耳机自带响铃（配置 `0x0009`）查找左耳、右耳或双耳，响铃前有听力安全确认，可手动停止，30 秒自动停止。
- **断连检测更快**：BlueZ 看门狗每 5 秒检查系统蓝牙连接状态，断连后约 10 秒内提示，不再长时间显示旧电量；查询出错不会误判离线，轮询兜底改为连续 2 轮完全无应答才离线。
- **自动重连修复**：自动重试期间重新连接耳机时，成功的重连曾被误判为过期结果丢弃并泄漏 RFCOMM 会话，之后每次连接都报 `Errno 16`（设备或资源忙）且所有选项变灰。已修复。
- 包含 0.3.3 的全部功能：托盘电量图标、手动降噪强度滑杆和蓝牙音频检测修复。

## 0.3.3 更新亮点

- **托盘图标显示电量**：将较低一侧耳机的电量百分比（没有耳机上报时使用充电盒电量）通过 `IconPixmap` 直接绘制到托盘图标中，在忽略 `XAyatanaLabel` 的 KDE Plasma 上也能看到电量；支持标签的面板仍显示左 / 右 / 盒电量标签。关闭电量显示开关、没有读数或未连接时回退静态模式图标。
- **手动降噪强度**：Redmi Buds 8 Pro 新增 20 档降噪强度滑杆（线值 0–19，界面显示 1–20，由轻到深，配置 `0x0B`）；档位编码、范围和写入回读已在固件 1.3.8.3 上验证。滑杆仅在“降噪”模式下显示，自适应降噪开启时禁用；手动调节前会先关闭自适应降噪。
- **蓝牙音频与编解码器检测**：音频探测现支持 BlueZ 地址大小写不敏感匹配、相容更多蓝牙音频 Sink 节点布局，在 `pw-dump` 未找到 Sink 时回退到 `pactl`，并优先读取当前协商的 PCM 采样规格而非格式能力列表。仍未检测到时，音频页面会显示可见的诊断结果，而不再只显示“未检测到蓝牙音频输出”。
- **控制切换更快**：切换降噪或其他配置后只定向回读变更项，不再执行完整状态读取，控件约 1 秒内即可恢复响应；部分回读会保留之前的电量和配置读数。
- **更稳健的连接判定**：单次写入/回读失败或单次空轮询不再判定会话丢失，仅在连续 3 次完全无应答后才进入离线；后台任务失败也会恢复控件可用状态。
- **EasyEffects**：未安装 EasyEffects 时按钮会在默认浏览器打开其 Flathub 页面；已安装时直接启动 EasyEffects。
- 包含 0.3.2 的全部功能：KDE Plasma 托盘刷新修复与迷你面板改进。

## 0.3.2 更新亮点

- **KDE Plasma 托盘修复**：托盘属性改用标准 StatusNotifierItem 类型，补发 KDE 监听的 `NewIcon` / `NewTitle` / `NewToolTip` 信号，并使用可随主题着色的符号图标，图标可正常刷新且在深色面板下保持可见。
- **迷你面板**：点击“主界面”按钮后自动关闭迷你面板。
- 包含 0.3.1 的全部功能：自适应降噪、空间音频二级菜单、UI 优化、Arch Linux 包与实验性 ARM64 构建。

## 0.3.1 更新亮点

- **自适应降噪**：自适应降噪开关现可读取并写入耳机配置，已在 Redmi Buds 8 Pro 上验证；原重复的 “Smart noise” 入口已移除，因为测试固件中它与自适应降噪指向同一配置项。
- **空间音频**：音效设置中新增空间音频二级菜单，支持沉浸声、小米 / 杜比音频模式、头部追踪、虚拟环绕和场景渲染；使用正确的写入与回读通道，确保界面与耳机状态同步。
- **UI 优化**：设备控制项分组更清晰，耳机不支持的控制项会自动禁用，每次回读后界面状态会同步刷新。
- **Arch Linux 包**：提供可直接安装的 `any` 架构包，并在仓库内附带 PKGBUILD 与 `.SRCINFO`。
- **实验性 ARM64 包**：已发布 ARM64 版 AppImage 和 deb 供测试。由于没有真实的 ARM64 Linux 设备，尚未在实体硬件上验证；详见[实验性 ARM64 安装包](#实验性-arm64-安装包)。

## 功能

- 多语言界面：**默认英文**，可在设置中切换简体中文（重启后生效）
- 通过 BlueZ 发现已配对的小米 / Redmi 耳机，并动态查询厂商控制服务的 RFCOMM 通道
- RFCOMM 连接与 SAFER+ 鉴权，RCSP 会话管理
- 左右耳机与充电盒电量显示
- 固件版本、VID/PID 和连接通道显示
- 降噪模式切换：关闭、降噪、通透
- Redmi Buds 8 Pro 手动降噪强度滑杆（20 档，由轻到深）
- 低延迟模式开关
- 通过 RCSP 读写的更多设备控制项：自适应降噪，以及空间音频二级菜单（沉浸声、小米 / 杜比音频模式、头部追踪、虚拟环绕、场景渲染；已在 Redmi Buds 8 Pro 上验证，仅设备支持时可用）
- 查找耳机：使用耳机自带响铃（RCSP 配置 `0x09`）查找左耳、右耳或双耳，响铃前有听力安全确认，30 秒自动停止
- 触控手势：自定义左右耳的单击、双击、三击、长按和滑动动作，以及长按降噪模式循环（RCSP 配置 `0x02` 与 `0x0A`）
- 断连检测：BlueZ 看门狗每 5 秒检查系统蓝牙连接状态，断连后约 10 秒内提示，不再长时间显示旧电量
- 自动重连与指数退避、启动时自动连接上次设备
- 系统托盘（StatusNotifierItem + DBusMenu）：
  - 图标随当前降噪模式变化
  - 将电量百分比直接绘制到托盘图标（KDE Plasma 可用）；支持标签的 AppIndicator 类面板仍会显示左 / 右 / 盒电量
  - 菜单包含电量、降噪模式、低延迟、重新连接、断开连接和退出
- 可配置的后台状态轮询，托盘与窗口实时刷新
- 低电量系统通知（阈值可配置）
- 迷你面板（电量、降噪切换、关闭按钮）
- 自建标题栏最小化按钮，在 GNOME Wayland 下始终隐藏到托盘
- 开机自启（用户级 `~/.config/autostart`，无需 sudo）
- PipeWire 蓝牙音频信息显示，支持 `pactl` 回退与可见诊断（当前协商的编解码器、Profile、采样率、声道与 PCM 格式）
- EasyEffects 检测、启动与 Flathub 安装入口
- 内置本地 HTTP JSON API（仅监听 `127.0.0.1`），用于脚本和远程控制
- RCSP 原始帧与协议日志
- 无真实设备写入的演示模式
- KDE Plasma 集成：托盘使用 KDE 原生 StatusNotifierItem / com.canonical.dbusmenu 协议，桌面入口包含 KDE 分类与 StartupWMClass，“系统声音设置”会调用 `systemsettings multimedia`
- AppImage、deb、RPM（带 GPG 签名）、Arch Linux 包（`any`），以及实验性的 ARM64 AppImage / deb 包

## 界面截图

以下截图来自较早的中文版本，布局与当前版本一致。

### 设备页面
![设备页面](docs/screenshots/device.png)

### 音效设置
![音效设置](docs/screenshots/sound.png)

### 协议日志
![协议日志](docs/screenshots/log.png)

### 音频管理
![音频管理](docs/screenshots/audio-v02.png)

### 迷你面板
![迷你面板](docs/screenshots/mini-v02.png)

## 支持范围

### 已验证设备
- **Redmi Buds 8 Pro**
- 测试固件版本：`1.3.8.3`
- 测试环境：Fedora Linux 45、BlueZ、Bluetooth Classic

其他小米 / Redmi 耳机可能支持部分功能，协议、固件和功能映射可能不同，不保证兼容。

### 系统要求
- Linux 桌面环境（GNOME 或 KDE Plasma）
- BlueZ 蓝牙服务
- 支持 Bluetooth Classic RFCOMM 的蓝牙适配器
- 耳机已由系统蓝牙完成配对
- x86_64 或 ARM64 架构（x86_64 构建已验证；ARM64 构建为实验性）

> 仅支持 BLE 的适配器无法使用本项目。耳机的厂商控制服务不会通过普通 BLE GATT 暴露。

## 工作原理

1. 通过 BlueZ D-Bus 获取已配对设备及其连接状态。
2. 使用 `libbluetooth` 查询控制服务 `0000fd2d-0000-1000-8000-00805f9b34fb` 的 SDP 记录。
3. 从协议描述符中取得 RFCOMM 通道并建立 Socket 连接。
4. 完成 SAFER+ 挑战应答与鉴权确认。
5. 使用 RCSP 帧读取设备信息、运行信息和配置项。
6. 写入降噪、低延迟等设置后回读确认状态。

RFCOMM 通道由设备动态决定，不硬编码。Redmi Buds 8 Pro 在测试设备上使用通道 `28`，其他设备或固件可能不同。

## 安装

### AppImage
```bash
chmod +x MiBudsController-0.3.4-x86_64.AppImage
./MiBudsController-0.3.4-x86_64.AppImage
```
AppImage 已包含 Python、GTK 4、libadwaita 和蓝牙相关运行库，但仍需要宿主系统提供兼容的 glibc、D-Bus 和 BlueZ。当前 AppImage 在 Fedora 45 上构建；较旧的系统可能因 glibc 版本不足而无法运行。另提供实验性的 ARM64 构建 `MiBudsController-0.3.4-aarch64.AppImage`，详见[实验性 ARM64 安装包](#实验性-arm64-安装包)。

### Fedora / RHEL 系 RPM
RPM 带 GPG 签名。如果已获取公钥文件（`mibuds-controller-signing-key.asc`），可先导入：
```bash
sudo rpmkeys --import ./mibuds-controller-signing-key.asc
```
再安装 RPM：
```bash
sudo dnf install ./mibuds-controller-0.3.4-1.fc45.noarch.rpm
```
签名公钥指纹：
```text
EAC41C9F4C8C63F97F98710A7CCBE5B4D4FED2BE
```

### Debian / Ubuntu 系 DEB
```bash
sudo apt install ./mibuds-controller_0.3.4-1_amd64.deb
```

ARM64 用户可尝试实验性的 `mibuds-controller_0.3.4-1_arm64.deb`，详见[实验性 ARM64 安装包](#实验性-arm64-安装包)。

### Arch Linux
直接安装预构建包：
```bash
sudo pacman -U ./mibuds-controller-0.3.4-1-any.pkg.tar.zst
```

或使用仓库内的 PKGBUILD 从源码构建：
```bash
cd packaging/arch
makepkg -si
```

该包标记为 `any` 架构，也可安装于 Arch Linux ARM 系统（同样适用 ARM64 实验性说明）。

### 实验性 ARM64 安装包
Release 页面提供以下实验性 ARM64 构建：

- `MiBudsController-0.3.4-aarch64.AppImage`
- `mibuds-controller_0.3.4-1_arm64.deb`

这些包是在没有实体 ARM64 Linux 设备的情况下打包的，仅在模拟环境中做了基础检查（Python、GTK 4 / libadwaita / Gio 导入与包结构），**尚未经过真实 ARM64 硬件测试**。蓝牙 / BlueZ 集成、宿主运行库兼容性、托盘行为以及对真实耳机的控制都可能与已验证的 x86_64 构建存在差异。欢迎有 ARM64 设备的用户测试并反馈问题。

标记为 `noarch` 的 RPM 和 `any` 的 Arch Linux 包同样可以安装到 ARM64 系统，但也存在相同的未实机验证限制。

### 从源码运行
Fedora：
```bash
sudo dnf install python3 python3-gobject gtk4 libadwaita python3-dbus bluez bluez-libs
./mibuds-gui
```
Debian / Ubuntu：
```bash
sudo apt install python3 python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 python3-dbus bluez libbluetooth3
./mibuds-gui
```
不同发行版的软件包名称和版本可能略有差异。

## 使用说明

1. 在系统蓝牙设置中配对并连接 Redmi Buds 8 Pro。
2. 启动 `mibuds-gui`。
3. 在“设备”中选择耳机并点击“连接”，等待鉴权和状态同步完成。
4. 在设备页面查看电量、固件和降噪状态，并在“降噪”模式下通过强度滑杆调节手动降噪档位。
5. 在“音效设置”中切换低延迟和自适应降噪，并打开“空间音频”二级菜单配置沉浸声、音频模式、头部追踪、虚拟环绕和场景渲染。
6. 在“音频管理”中查看当前编解码器、采样率和音频 Profile，并启动 EasyEffects（未安装时打开其 Flathub 页面）调整 Linux 系统 EQ。
7. 在“设置”中管理自动重连、启动时连接、关闭时最小化到托盘、开机自启、语言、刷新间隔、托盘电量显示、低电量通知和本地 HTTP API。

“断开连接”只会关闭应用持有的 RCSP 会话，**不会断开系统蓝牙音频连接**。会话意外中断后，应用默认按指数退避自动重试；点击“停止重试”或关闭“自动重连”即可停止。

系统托盘菜单提供“打开主界面”“迷你面板”、电量显示、降噪模式、“低延迟”“重新连接”“断开连接”和“退出”。标题栏的最小化按钮始终将窗口隐藏到托盘。GNOME Wayland 不会向应用上报原生最小化状态，因此通过窗口菜单或系统快捷键触发的原生最小化只会进入任务栏；请使用标题栏的最小化按钮隐藏到托盘。

### 本地 HTTP API

在设置中开启“本地 HTTP API”。服务仅监听 `127.0.0.1`（默认端口 `8765`）。

```bash
curl http://127.0.0.1:8765/status
curl -X POST http://127.0.0.1:8765/anc -H 'Content-Type: application/json' -d '{"mode": "anc"}'
curl -X POST http://127.0.0.1:8765/noise_level -H 'Content-Type: application/json' -d '{"level": 10}'
curl -X POST http://127.0.0.1:8765/low_latency -H 'Content-Type: application/json' -d '{"enabled": true}'
curl -X POST http://127.0.0.1:8765/config/0x25 -H 'Content-Type: application/json' -d '{"value": "01"}'
```

接口：
- `GET /status` → 连接状态、设备、电量、降噪模式、低延迟和配置项
- `POST /anc` → `{"mode": "off" | "anc" | "transparency"}` 或 `0 | 1 | 2`
- `POST /noise_level` → `{"level": 1..20}`（手动降噪强度，由轻到深；会先关闭自适应降噪）
- `POST /low_latency` → `{"enabled": true | false}`
- `POST /config/<十六进制 id>` → `{"value": "<十六进制字节>"}`（例如 `0x25`）
- `POST /reconnect`、`POST /disconnect`、`POST /refresh`、`POST /show`、`POST /mini`

动作会排队到 GUI 线程并立即返回 `202 Accepted` 与 `{"ok": true, ...}`；非法请求返回 `400`，不可用操作（未连接 / 忙碌）返回 `409`。

### 演示模式
```bash
./mibuds-gui --demo
```

### 命令行协议探针
命令行工具默认只读，不提供设置写入命令。
```bash
./mibuds-probe list
./mibuds-probe inspect --address 24:B2:31:96:68:50 --json
./mibuds-probe --verbose probe --address 24:B2:31:96:68:50 --no-connect --timeout 8 --json
```
如果 SDP 查询失败但已知通道：
```bash
./mibuds-probe --verbose probe --address 24:B2:31:96:68:50 --channel 28 --no-connect --json
```
`--no-connect` 表示只使用系统当前已连接状态，不主动调用 BlueZ 设备连接。

## 项目结构

```text
.
├── mibuds-gui                 # GTK 图形界面入口
├── mibuds-probe               # 只读协议探针入口
├── mibuds_probe/
│   ├── audio.py                # PipeWire 编解码器与 EasyEffects 集成
│   ├── bluez.py                # BlueZ D-Bus、SDP 与 RFCOMM 传输
│   ├── client.py               # RCSP 会话、鉴权、状态与配置读写
│   ├── cli.py                  # 命令行界面
│   ├── gui.py                  # GTK 4 / libadwaita 图形界面
│   ├── http_api.py             # 本地 HTTP JSON 控制接口
│   ├── i18n.py                 # 英文（默认）/ 简体中文文案
│   ├── protocol.py             # RCSP 帧、SAFER+、TLV 与配置常量
│   ├── settings.py             # 用户设置与开机自启
│   ├── tray.py                 # StatusNotifierItem 托盘与 DBusMenu
│   ├── assets/tray-icons/      # 自定义托盘图标（hicolor 主题）
│   └── __init__.py             # 版本信息
├── packaging/                 # 桌面入口、图标、Arch PKGBUILD、RPM spec 与构建脚本
├── tests/                     # 协议、会话、GUI、托盘、HTTP API 与 i18n 测试
├── docs/screenshots/          # README 截图
└── LICENSE                    # MIT 许可证
```

## 开发与测试

```bash
python3 -m unittest discover -s tests -v
```

GUI 测试需要可用的图形显示环境（`DISPLAY` 或 `WAYLAND_DISPLAY`），托盘测试需要会话 D-Bus，否则会自动跳过。

## 尚未实现 / 已知限制

- GNOME Wayland 不向应用上报原生最小化状态，原生最小化无法隐藏到托盘。
- 未实现全局热键；Wayland 限制全局快捷键，可结合桌面快捷键与 HTTP API 使用。
- 界面为 GTK 4 / libadwaita；KDE Plasma 集成依赖原生 StatusNotifierItem / DBusMenu 协议与桌面入口，暂时没有独立的 Qt 版本。
- 佩戴检测、手势配置和耳机内置 EQ 当前 RCSP 实现尚未暴露；EQ 由 EasyEffects 作用于 Linux 系统音频。
- 多耳机配置与配对向导尚未提供。
- ARM64 安装包为实验性构建：仅在模拟环境中完成打包和基础检查，尚未在实体 ARM64 硬件上验证。
- “Smart noise” 不再单独列出：在测试固件中它与自适应降噪（`0x25`）指向同一配置项。
- 手动降噪强度滑杆目前仅对 Redmi Buds 8 Pro（`VID/PID 2717:50e3`）启用，其他机型会隐藏并显示为不支持。

## 故障排除

### 找不到耳机
- 确认耳机已在系统蓝牙中配对。
- 确认设备名称包含 `Redmi`、`Xiaomi` 或 `Buds`。
- 使用 `./mibuds-probe list` 检查 BlueZ 是否能发现设备。
- 使用 `--address` 指定蓝牙 MAC 地址。

### 托盘图标不显示或不刷新
- 确认 GNOME 已启用 “AppIndicator and KStatusNotifierItem Support” 扩展（KDE Plasma 原生支持 StatusNotifierItem）。
- 应用启动后会注册到 `org.kde.StatusNotifierWatcher`；即使耳机未连接，图标也应保持可见。
- 属性与图标变化通过标准 `PropertiesChanged` 信号发送；若已连接却仍显示离线图标，请确认使用 0.2.5 或更高版本并重启应用。
- 可用以下命令检查注册项：
```bash
gdbus call --session --dest org.kde.StatusNotifierWatcher \
  --object-path /StatusNotifierWatcher \
  --method org.freedesktop.DBus.Properties.Get \
  org.kde.StatusNotifierWatcher RegisteredStatusNotifierItems
```

### 连接超时
- 确认耳机已开机，必要时打开充电盒。
- 先在系统蓝牙中手动连接一次。
- 断开耳机与其他手机或电脑的连接。
- 使用 `bluetoothctl info <MAC>` 检查 `Connected` 状态。

### 未检测到蓝牙音频信息
- 确认已安装 `pw-dump`（PipeWire）或 `pactl`（PulseAudio / pipewire-pulse）。
- 未找到蓝牙音频输出时，音频页面会显示“音频诊断”行及探测结果。
- 在耳机和蓝牙音频 Profile 都连接后点击刷新。
- KDE 下请先在系统设置中确认 Profile；本应用只读取当前协商状态。

### SDP 查询失败或 Host is down
- SDP 查询通常需要耳机已经可连接。
- 先完成系统蓝牙连接，再运行 `inspect` 或 `probe`。
- 检查 BlueZ 服务：`systemctl status bluetooth`。

### 找不到 fd2d 服务
- 当前型号可能不支持该厂商控制协议。
- 固件或区域版本可能未暴露控制服务。
- 查看 `./mibuds-probe list --json` 中的 `has_control_service`。

### SAFER+ 鉴权失败
- 使用 `--verbose` 保存并检查 TX/RX 帧。
- 确认没有其他应用同时占用厂商控制通道。
- 不同固件可能使用不同的鉴权变体，需要进一步适配。

### 设置后状态没有变化
- 等待自动回读完成。
- 查看日志中是否出现 opcode `0x00` 的异常 ACK。
- 部分能力受固件、区域和耳机当前状态限制。

## 安全与隐私
- 项目为非官方实现，与小米 / Redmi 无隶属关系。
- 只向用户选择的已配对耳机发送 RCSP 指令。
- 命令行探针仅执行读取，不修改耳机设置。
- HTTP API 默认关闭，开启后仅监听 `127.0.0.1`。
- 默认不包含遥测、云服务或远程上传功能。
- 协议日志仅显示在当前进程内，不自动写入持久化文件。

使用前请备份重要耳机设置，并自行承担使用风险。

## 许可证
本项目采用 [MIT License](LICENSE)。

SAFER+ 实现来源于 Gadgetbridge 相关认证代码的移植；协议参考 FallenLeeee/MiBudsController。

## 致谢
- [FallenLeeee/MiBudsController](https://github.com/FallenLeeee/MiBudsController)
- [melianmiko/OpenFreebuds](https://github.com/melianmiko/OpenFreebuds)
- [Gadgetbridge](https://github.com/Freeyourgadget/Gadgetbridge)
- [BlueZ](https://github.com/bluez/bluez)
- GTK 4、libadwaita 与 KDE 社区
