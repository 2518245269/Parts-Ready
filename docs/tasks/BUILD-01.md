# BUILD-01 三端最小构建

2026-12-10 Windows 0.3.0 业务验收后恢复移动端构建。本次实施在 `feat/windows-first`，负责人为当前 Codex 会话，无新提交。以下保留原最小构建证据。

- **Windows 0.3.0**　WiX 安装包包含内置仓库服务。发布 MSI 字节数 17,534,976，SHA-256 为 `92AE3823D6E20921DF0597B9E3A16E9990A47B2CB24D12E1103FC56AA24B4726`。用独立验收产品标识的同构安装包，以自选 `artifacts/Windows custom install 0.3` 安装，退出码 0。发布 MSI 的 `InstallDirDlg`、`BrowseDlg` 均存在。从该目录启动后，绑定端口的进程路径确属该目录的自带服务，约 1.6 至 3 秒能访问本机 API，安装文件共 37,512,976 字节。
- **Android 0.3.0**　位于 `artifacts/ComponentInventory-0.3.0-android-debug.apk`，大小 4,180,878 字节，SHA-256 为 `8C6EA6C2786D0498B25412675FD10F6D4C81C9DB37D036209B58C8440068F97A`。Gradle 72 项通过，`apksigner verify` 验签，纯 ASCII 路径副本经 `aapt dump badging` 核对包名、版本、SDK 和联网权限，副本与交付文件哈希相同。
- **iOS 0.3.0**　`npx cap sync ios` 成功，JavaScript 资源哈希与 Windows 发布资源相同。苹果编译签名和 Android/iOS 真机仍待环境到位。跨网络测试使用同一 HTTPS 服务，配置与备份方式见[构建说明](../build.md)。

- **目标与范围**　验证 Windows、Android、iPhone 安装启动、HTTPS 连接和通过系统文件选择读取 BOM。验收依据为 README 第 7 节。
- **负责人和分支**　当前 Codex 会话，`feat/build-01`。
- **最近提交**　初始目录只有 README。已初始化 Git，当前源码和文档尚未提交，本机未配置 Git 作者或私有远端。
- **已完成**　建立交接文件，完成共享验证界面、三端宿主工程和 [构建与安装说明](../build.md)。
- **验证方式与结果**　`npm run build`、`npm run sync:android`、`npm run sync:ios` 均成功，`npm audit --audit-level=high` 报告 0 项。Windows 已通过安装和运行检查。Android 已通过 APK 构建与包校验。iOS 已完成工程生成与资源检查。
- **阻塞**　`adb devices -l` 当前为空。当前 Windows 主机没有 Xcode，也没有可用的 macOS 构建机、签名团队及 iPhone 设备。
- **下一步**　连接一台 Android 调试设备，按 [Android 构建说明](../build.md#android) 安装本轮 APK，逐项验证。按 [iPhone 构建说明](../build.md#iphone) 在 macOS 运行 Xcode 编译并安装到真机。

## Windows

2026-12-10 在 Windows 11 家庭版 x64（10.0.26200）、WebView2 158.0.4370.61 验证。通过 `clients/windows/build.ps1` 生成 `artifacts/ComponentInventory-win-x64.msi`，大小 294,912 字节，SHA-256 为 `A6C65CF15B1D29D626E4653BC53F89A86BCD67B26709477F551FC3EF660A36A3`。

`msiexec` 安装退出码为 0。安装目录文件合计 1,023,230 字节，WebView2 运行时和用户配置缓存另计。从安装目录启动，点击 HTTPS 测试收到 200，打开系统文件对话框并读取 87 字节的 `minimum-bom.csv`，页面显示两行样例数据。安装日志位于 `artifacts/windows-install.log`。

## Android

2026-12-10 使用 Microsoft OpenJDK 21.0.13.1、Gradle Wrapper 8.14.3、Android SDK Platform 36 和 Build-Tools 35.0.0。AGP 拒绝了原工作区的含中文路径。在本机纯 ASCII 路径的临时副本运行 `gradlew.bat :app:assembleDebug`，72 个任务执行成功。

`artifacts/ComponentInventory-android-debug.apk` 大小 4,154,974 字节，SHA-256 为 `4147E7CC4683860ED2A99CB134FAB814B33A56914F0200F4B18057CDE3FD102F`。`apksigner verify` 通过 APK v2 签名验证。`aapt dump badging` 确认版本 0.1.0、包名 `io.inventory.components`、启动入口 `MainActivity`、联网权限、最低 API 24 和目标 API 36。逐文件比对包内 Web 资源与 `frontend/dist` 一致。

`adb devices -l` 设备列表为空，Windows Hypervisor Platform 未启用，设备上的安装、启动、HTTPS 和文件选择均待验证。

## iPhone

已生成 `clients/ios/App/App.xcodeproj` 并同步 Swift Package Manager 依赖和 Web 资源。通过脚本解析 `Info.plist` 和 Capacitor 配置，确认显示名和 Bundle Identifier，并逐文件比对同步后的 Web 内容与 `frontend/dist` 一致。

当前 Windows 主机没有可用的 macOS/Xcode 环境。模拟器编译、设备签名、可安装构建和 iPhone 真机检查均待执行。构建、签名和测试分发入口见 [iPhone 构建说明](../build.md#iphone)。
