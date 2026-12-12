# UPDATE-01 Windows 定时检查与原地更新

- **负责人和分支**　Codex，`codex/windows-auto-update`，基线提交 `47fb186`。继承工作区内 0.3.7 登录和共享仓改动。
- **目标与范围**　交付 0.3.8 Windows x64 便携包。用户可设置检查间隔，发现新版后在下次启动提醒，可确认原地更新。保留 WebView2 登录配置、已保存密码和仓库数据。
- **已完成**　更新页支持手动检查、开关和 1–720 小时间隔。应用记录待提醒版本，启动后展示。独立助手校验官方 ZIP、备份 SQLite、替换程序并等待新版就绪，启动失败时回退。已更新 README、构建说明和版本记录。
- **验收**　通过便携版构建、`node tests/windows_updates.mjs` 和 `node tests/windows_portable_update.mjs artifacts/update-01/ComponentInventory-0.3.8-windows-x64.zip`。真实 WebView2 验证运行中设置通知、重开提醒、目录替换、失败回退，以及两次切换后以原记住密码进入 SQLite 仓库。
- **交付与下一步**　ZIP 为 23,597,519 字节，SHA-256 `56b663c7783afa2932dbcdefe4f7d98d32d9c111b1b946b9e3edf65eed1aae67`。将源码和文档同步到任务分支，发布 ZIP 与官方清单，复核公开下载。
