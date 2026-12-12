# WIN-02 Windows 无 AI 补齐与版本接续

## 0.3.6 正式更新与共享入库验收

后续已完成实体第二台热点跨网同仓，以及 0.3.6／0.3.7 双客户端草稿同步和重复确认。常驻服务部署仍待启动。 [最新共享仓交接](SHARED-01.md)

- **负责人和分支**　Codex，`codex/lcsc-location-sync`。正式更新源位于 `codex/windows-updates`，提交 `0073f7c`。
- **在线更新**　构建时使用 `clients/windows/build.ps1 -Version 0.3.6 -SkipInstaller`。0.3.5 用正式 HTTPS 地址发现 0.3.6 并下载。客户端完成 SHA-256 校验，Windows 保存的 ZIP 也与清单一致（19,557,501 字节，SHA-256 `3a3198632084edbedb19d9054ae2d1cdd5fbf4c7925bec609d61a6fac63130fb`）。0.3.6 查更新显示已是最新版。[更新清单](https://raw.githubusercontent.com/2518245269/Parts-Ready/refs/heads/codex/windows-updates/windows.json)
- **升级接续**　`tests/windows_flows.ps1 -BundledService -PreviousClient … -UpdateManifest … -DownloadedZip …`。两版使用同一个隔离数据库和 WebView2 配置。旧版创建账号、仓库及原始流水，入库 12 件，再保存 A3 的 9 件草稿。切换新版后用原账号登录，自动打开原仓，12 件和原流水仍在。恢复草稿、确认入库后 A3 余额为 21。测试用备用服务端口，避免干扰正在运行的本机仓库。
- **更早的本机库**　下载版运行 `tests/windows_flows.ps1 -Recovery` 通过，核对拒绝重复注册、切回旧仓、原账号登录、原仓 24 件及原流水、重开客户端后仍能接续。
- **共享入库与恢复**　`tests/intake_smoke.py <本机地址> <公网 HTTPS 地址>` 走同一隔离服务。所有者从本机、可编辑成员从公网 HTTPS 并发确认同一草稿，只产生一份回执。同编号重发返回原回执，只读成员确认返回 403，两侧都读到 37 件，流水与回执相符。临时公网隧道使用测试库。两端调用来自同一 Windows 主机，第二台物理 Windows 和常驻共享服务待验。`python -m backend.backup` 的副本 `quick_check` 为 `ok`，逐表数据一致，恢复副本已启动服务。
- **共享仓 Windows 界面**　下载版运行 `tests/windows_flows.ps1 -Service <本机地址> -ClientService <公网 HTTPS 地址> -IntakeOnly` 通过。界面经公网 HTTPS 登录、批量入库 25 件再快加 2 件，本机路径核得最终 39 件。隧道与测试服务已关闭。
- **交付范围**　Windows x64 便携开发 ZIP。AI、Windows 安装包、APK 按用户排期暂缓。

## 0.3.1 历史记录

2026-12-10 已归档 Windows 无 AI 0.3.1。按验收记录选取 `artifacts/windows-dev/0.3.1`，保存运行包与当前源码。123 个源码文件和 93 个运行文件逐一通过 SHA-256 比对。用 PowerShell 7 对归档包的临时副本执行 `tests/windows_flows.ps1 -Recovery`，确认启动、隔离旧仓接续及重启恢复。未来从归档源码复制到独立目录开发。[归档说明](../../artifacts/milestones/windows-no-ai-0.3.1/README.md)

- **目标与范围**　修复升级换库造成的账号和仓库接续问题，补齐 README Windows 无 AI 业务，加入在线检查与下载。使用开发构建验收。
- **负责人和分支**　当前 Codex 会话，`feat/windows-first`，尚无提交。
- **兼容性检查**　核对了两种既有数据库来源及回环服务，保留各自的数据，并通过隔离副本验证接续。
- **已完成**　0.3.1 开发版提供“旧版工作区仓库”与“Windows 本机仓库”入口、独立注册页、上次仓库恢复与迁移前备份。BOM 支持精确分配原料件数到各库位、库存偏好、图号版本和制式识别、人工核实起订量和包装倍数后计算采购建议，以及按仓缓存商城数据。Windows 提供 HTTPS 更新清单检查、发行说明和经 SHA-256 校验的下载。
- **验收**　`clients/windows/build.ps1 -SkipInstaller` 构建通过。四项 HTTP 验收脚本均通过。使用两份迁移前的同名账号测试库运行 `tests/windows_flows.ps1 -Recovery`，通过拒绝重复注册、切回旧仓、原余额 24 件及原流水、重启后恢复仓库和更新页 HTTPS 校验。两份迁移前备份的 `quick_check` 均为 `ok`。常规 Windows UI 测试通过登录、批量与快加入库、原生文件选择和 BOM 领料。`node tests/windows_updates.mjs` 通过版本比较、清单边界、大小及哈希校验。
- **旧库入口**　开发版可选“旧版工作区仓库”后以原密码登录。正式更新源的配置和下载验收见上方 0.3.6 记录。
