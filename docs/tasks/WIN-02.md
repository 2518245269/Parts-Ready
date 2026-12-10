# WIN-02 Windows 无 AI 补齐与版本接续

2026-12-10 已归档 Windows 无 AI 0.3.1。按验收记录选取 `artifacts/windows-dev/0.3.1`，保存运行包与当前源码。123 个源码文件和 93 个运行文件逐一通过 SHA-256 比对。用 PowerShell 7 对归档包的临时副本执行 `tests/windows_flows.ps1 -Recovery`，确认启动、隔离旧仓接续及重启恢复。未来从归档源码复制到独立目录开发。[归档说明](../../artifacts/milestones/windows-no-ai-0.3.1/README.md)

- **目标与范围**　修复升级换库造成的账号和仓库接续问题，补齐 README Windows 无 AI 业务，加入在线检查与下载。使用开发构建验收。
- **负责人和分支**　当前 Codex 会话，`feat/windows-first`，尚无提交。
- **兼容性检查**　核对了两种既有数据库来源及回环服务，保留各自的数据，并通过隔离副本验证接续。
- **已完成**　0.3.1 开发版提供“旧版工作区仓库”与“Windows 本机仓库”入口、独立注册页、上次仓库恢复与迁移前备份。BOM 支持精确分配原料件数到各库位、库存偏好、图号版本和制式识别、人工核实起订量和包装倍数后计算采购建议，以及按仓缓存商城数据。Windows 提供 HTTPS 更新清单检查、发行说明和经 SHA-256 校验的下载。
- **验收**　`clients/windows/build.ps1 -SkipInstaller` 构建通过。四项 HTTP 验收脚本均通过。使用两份迁移前的同名账号测试库运行 `tests/windows_flows.ps1 -Recovery`，通过拒绝重复注册、切回旧仓、原余额 24 件及原流水、重启后恢复仓库和更新页 HTTPS 校验。两份迁移前备份的 `quick_check` 均为 `ok`。常规 Windows UI 测试通过登录、批量与快加入库、原生文件选择和 BOM 领料。`node tests/windows_updates.mjs` 通过版本比较、清单边界、大小及哈希校验。
- **待验证**　正式 HTTPS 发布源尚未配置。商城按现阶段约定保留网页搜索与人工回填。
- **下一步**　用户可用开发版选“旧版工作区仓库”后以原密码登录。发布源就绪后，配置其清单并用正式证书验证一次实际下载。Windows 安装包与 APK 按用户排期。
