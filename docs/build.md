# 三端最小构建与安装

从项目根目录用 Node.js 24 LTS 执行 `npm ci`。仓库以 `package-lock.json` 锁定 JavaScript 依赖。三端测试用例一致。

1. 安装后启动，确认标题为“元件库存与选型助手”，并显示相应平台名。
2. 点击“测试连接”，确认界面显示 HTTP 200。默认访问 NuGet 公共 HTTPS 索引，也可填写开启跨域访问的 HTTPS 测试服务地址。
3. 点击“选择 CSV 或 XLSX 文件”，从系统选择器打开 [minimum-bom.csv](../tests/fixtures/minimum-bom.csv)。确认显示文件名、字节数及 CSV 原文。iPhone 先将样例保存到“文件”。
4. 记录设备型号、系统版本、安装包大小、三项结果和失败信息。Windows 版本功能见 README。

## Windows

Windows 0.3.0 提供[安装包](../artifacts/ComponentInventory-0.3.0-win-x64.msi)和[项目内直接启动入口](../artifacts/ComponentInventory-0.3.0-win-x64/Inventory.Build.exe)。安装向导可选择目录。安装后从开始菜单打开 **Component Inventory**，首次使用在应用中注册。客户端和仓库服务都包含在包内，运行依赖 .NET Framework 4.8 与 WebView2 Evergreen Runtime。

构建使用 Windows 自带的 .NET Framework 编译器、WiX CLI 5.0.2、WiX UI 扩展、PowerShell 7 和 Python。以下示例通过 .NET SDK 安装 WiX CLI。[.NET SDK 下载](https://dotnet.microsoft.com/download) · [WebView2 Runtime 部署](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)

```powershell
dotnet tool install --global wix --version 5.0.2
$env:DOTNET_ROLL_FORWARD = 'Major'
wix extension add -g WixToolset.UI.wixext/5.0.2
python -m venv .venv
./.venv/Scripts/python.exe -m pip install -r backend/requirements.txt pyinstaller==6.20.0
./clients/windows/build.ps1
msiexec.exe /i .\artifacts\ComponentInventory-0.3.0-win-x64.msi
```

MSI 为当前用户安装。开始菜单打开 **Component Inventory**。测试包未签名，发布签名在阶段 5 处理。原来的 HTTPS 和 BOM 验证页可从应用底部的“构建诊断”打开。

再次双击 MSI 会进入 Windows Installer 的维护流程。日常使用从开始菜单或所选安装目录打开程序。

### Windows 仓库服务

#### 0.3.1 开发版接回旧仓库

从[项目内开发版](../artifacts/windows-dev/0.3.1/Inventory.Build.exe)启动。登录页选择“仓库服务设置” → “旧版工作区仓库” → “保存并返回登录”，输入原用户名和密码。切回“Windows 本机仓库”可进入 0.3.0 存入用户目录的数据。远程仓库继续使用原来的 HTTPS 地址。两个本机库各自保留。开发版通过 8767 和 8768 连接原数据文件，与原来的 8765、8766 服务并存。首次升级旧库或当前库前，开发版会在用户配置目录的 `backups` 下保存 SQLite 快照。

```powershell
./clients/windows/build.ps1 -Version 0.3.1 -SkipInstaller `
  -LegacyDatabase .\data\inventory.sqlite3 `
  -PortableDirectory .\artifacts\windows-dev\0.3.1
```

#### 在线更新源

Windows 0.3.6 预置[官方更新清单](https://raw.githubusercontent.com/2518245269/Parts-Ready/refs/heads/codex/windows-updates/windows.json)，0.3.5 等旧开发版可手动填写此地址。自建发行可通过环境变量 `VITE_INVENTORY_UPDATE_MANIFEST` 预置，或由用户在应用里配置。服务器需允许 `https://inventory.localhost` 跨域读取清单和同源的 ZIP 或 MSI 文件。使用实际文件读数填写 `bytes` 与 `sha256`，文件和清单使用直达地址。

构建支持自动安装的便携包时，从项目根目录执行以下命令。ZIP 根目录包含 `Inventory.Build.exe`、`Inventory.Update.exe`、`portable-update.version`、`wwwroot` 和 `service`。

```powershell
./clients/windows/build.ps1 -Version 0.3.9 -SkipInstaller `
  -PortableArchive artifacts/ComponentInventory-0.3.9-windows-x64.zip
```

```json
{
  "version": "0.3.9",
  "notes": "更新内容",
  "file": "ComponentInventory-0.3.9-windows-x64.zip",
  "url": "./versions/0.3.9/ComponentInventory-0.3.9-windows-x64.zip",
  "bytes": 12345,
  "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
}
```

官方更新源使用 `codex/windows-updates` 分支。发布时提交新版 ZIP 到 `versions/<版本>/`，更新根目录的 `windows.json`，将文件和清单一起推送。每个版本使用固定路径。自动安装使用官方清单和上例的文件命名，自定义更新源、MSI 和开发目录可以校验后手动安装。

自动更新在程序目录的上级创建 `.parts-ready-update-*`，先验证 ZIP 和解压结果，再关闭客户端、停止该安装目录的本机服务并备份 SQLite。旧程序保留在更新目录的 `previous`，快照位于本机应用数据的 `backups`。新版在原路径启动，随包服务和 WebView2 页面就绪后完成升级。启动检查失败时尝试回退程序及 SQLite；共享仓库仍由原服务器管理。部署目录及其上级均需可写。

可运行 `node tests/windows_portable_update.mjs <便携 ZIP>`，使用独立端口、用户配置和 SQLite 文件验证 Windows 更新接续。

0.3.9 便携更新助手把此次更新的 SQLite 快照和上一版程序放在同一个更新目录。每次确认新版启动成功后，只保留当前安装目录的上一版及其快照。清理范围是同一安装的已完成更新目录。0.3.8 留下的目录没有安装归属记录，可在确认无需回退后手动清理。

安装版启动时自动检查并启动随包的本机服务，地址为 `http://127.0.0.1:8766`，数据默认保存在 `%LOCALAPPDATA%\ComponentInventory\data\inventory.sqlite3`。独立的 8766 端口用于保留 0.2.0 开发服务及其原有数据。要继续使用原仓库，在登录页下方的“仓库服务设置”选择已升级的原服务地址。升级原服务前先备份其数据文件。

从源代码开发时，用 Python 3.12 或更新版本在项目根目录执行以下命令。

```powershell
python -m venv .venv
./.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
./.venv/Scripts/python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8765
```

保留服务终端开启。源码前端默认连接 `http://127.0.0.1:8765`，开发宿主可以在服务设置中切换。登录后在“我的仓库”创建、加入或切换仓库。服务端默认使用项目根目录下的 `data/inventory.sqlite3`，可用环境变量 `INVENTORY_DB` 指定文件。

### 共享服务与备份

将仓库服务运行在自己控制的常在线主机上，由 HTTPS 反向代理转发至同机 Uvicorn。把以下站点块中的示例域名替换成部署域名，并让代理能够签发可信证书。客户端登录前在「仓库服务设置」填写自己的 HTTPS 根地址。发布包使用回环地址作为初始连接地址。发行时仅打包程序与初始化结构，远程服务连接、账号凭据和仓库数据均由使用者管理。

共享服务启动时将 `INVENTORY_PUBLIC_ORIGIN` 设为客户端使用的 HTTPS 根地址。临时域名换址后，用新地址和同一 SQLite 文件重启服务。该文件包含用于验证换址的服务签名密钥。另设独立测试实例时使用独立数据库。

```caddyfile
inventory.example.org {
    reverse_proxy 127.0.0.1:8765
}
```

通过服务管理器让 Uvicorn 随主机启动，给服务账户的数据目录保留读写权限。保持 SQLite 文件位于同一台服务主机的本地磁盘。

Linux 主机可使用以下 systemd 配置。示例假定已创建 `parts-ready` 服务账户，把源码和虚拟环境放在 `/opt/parts-ready`，并安装后端依赖。`StateDirectory` 让服务重启或替换程序目录后仍使用同一份数据库。

```ini
[Unit]
Description=Parts-Ready shared warehouse
After=network.target

[Service]
User=parts-ready
WorkingDirectory=/opt/parts-ready
StateDirectory=parts-ready
Environment=INVENTORY_DB=/var/lib/parts-ready/inventory.sqlite3
Environment=INVENTORY_PUBLIC_ORIGIN=https://inventory.example.org
ExecStart=/opt/parts-ready/.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8765
Restart=on-failure
RestartSec=2

[Install]
WantedBy=multi-user.target
```

保存为 `/etc/systemd/system/parts-ready.service` 后，执行 `sudo systemctl daemon-reload` 和 `sudo systemctl enable --now parts-ready`。由前面的 Caddy HTTPS 站点转发请求，客户端统一配置该域名。部署验收见 [SHARED-01](tasks/SHARED-01.md)。

```powershell
./.venv/Scripts/python.exe -m backend.backup .\data\inventory.sqlite3 .\backups\inventory-2026-12-10.sqlite3
```

备份命令用 SQLite 快照复制并执行完整性检查，目标需要是新文件。恢复时先从备份复制出独立工作文件，把 `INVENTORY_DB` 指向副本并启动测试服务，核对账号、余额和流水后再切换正式实例。

## Android

可试装 [0.3.0 Android 调试 APK](../artifacts/ComponentInventory-0.3.0-android-debug.apk)。首次打开后，在登录页下方设置共享仓库的 HTTPS 地址，随后用已有账号登录或注册。

安装 JDK 21、Android SDK Platform 36、Build-Tools 35.0.0 和 Platform-Tools。命令行构建时将 `JAVA_HOME` 指向 JDK 根目录，将 `ANDROID_HOME` 指向 SDK 根目录，并让 `adb` 可从终端运行。手机需启用 USB 调试并在屏幕上授权连接。[Capacitor Android 环境](https://capacitorjs.com/docs/v8/getting-started/environment-setup) · [Android 调试桥](https://developer.android.com/tools/adb)

在 Windows 上，将完整工作区复制或检出到仅含 ASCII 字符的路径，例如 `inventory-build`。Android Gradle Plugin 会拒绝当前含中文的工作区路径。

```powershell
npm run sync:android
Push-Location clients/android
./gradlew.bat :app:assembleDebug
Pop-Location
adb devices -l
adb install -r clients/android/app/build/outputs/apk/debug/app-debug.apk
adb shell am start -n io.inventory.components/.MainActivity
```

macOS/Linux 可将 `./gradlew.bat` 换成 `bash ./gradlew`。生成的 APK 使用调试签名。

## iPhone

项目已同步 0.3.0 业务资源。通过下列步骤用有权限的 Mac 编译并签名。

在可运行 Xcode 26 或更新版本的 macOS 上安装 Node.js 和 Xcode，在根目录执行以下命令。Capacitor 依赖由 Xcode 的 Swift Package Manager 解析。[Capacitor 环境要求](https://capacitorjs.com/docs/v8/main/reference/support-policy)

```sh
npm ci
npm run sync:ios
xcodebuild -project clients/ios/App/App.xcodeproj -scheme App \
  -configuration Debug -destination 'generic/platform=iOS Simulator' \
  -derivedDataPath artifacts/ios-simulator CODE_SIGNING_ALLOWED=NO build
open clients/ios/App/App.xcodeproj
```

真机验证时，在 Xcode 的 **Signing & Capabilities** 选择有权限的 Team，开启自动签名。若默认的 `io.inventory.components` 未能注册，使用团队拥有的唯一 Bundle Identifier。连接并信任 iPhone，开启 Developer Mode，在 Xcode 选择真机并运行 **App** scheme。Personal Team 可以直接进行个人设备测试。需要发给他人试装时，再使用团队有权限的 TestFlight 或 Ad Hoc 分发。[Apple 开发账号](https://developer.apple.com/help/account/basics/about-your-developer-account/) · [Xcode 安装到真机](https://developer.apple.com/documentation/xcode/running-your-app-on-simulated-or-physical-devices)
