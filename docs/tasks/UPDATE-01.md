# UPDATE-01 Windows 定时检查与原地更新

- **负责人和分支**　Codex，源码构建提交 `a4cc499`（`codex/windows-auto-update`），正式清单提交 `1546041`（`codex/windows-updates`）。继承 0.3.7 登录和共享仓改动。
- **目标与范围**　交付 0.3.8 Windows x64 便携包。用户可设置检查间隔，发现新版后在下次启动提醒，可确认原地更新。保留 WebView2 登录配置、已保存密码和仓库数据。
- **已完成**　更新页支持手动检查、开关和 1–720 小时间隔。应用记录待提醒版本，启动后展示。独立助手校验官方 ZIP、备份 SQLite、替换程序并等待新版就绪，启动失败时回退。已更新 README、构建说明和版本记录。
- **验收**　通过便携版构建、`node tests/windows_updates.mjs` 和 `node tests/windows_portable_update.mjs artifacts/update-01/ComponentInventory-0.3.8-windows-x64.zip --official`。真实 WebView2 验证保存间隔、运行中记录待提醒版本、重开提醒、从正式 GitHub 下载并原地替换。使用无法就绪的候选版验证回退，两次切换后均能用原记住密码进入 SQLite 仓库。仓库、库存、到货、BOM HTTP 回归及共享草稿重启验证通过。
- **交付**　[0.3.8 正式清单](https://raw.githubusercontent.com/2518245269/Parts-Ready/refs/heads/codex/windows-updates/windows.json)与公开 ZIP 已复核，文件为 23,597,519 字节，SHA-256 `56b663c7783afa2932dbcdefe4f7d98d32d9c111b1b946b9e3edf65eed1aae67`。
- **阻塞与下一步**　无。旧版用户首次手动解压 0.3.8。下个正式版本沿用相同的版本固定路径发布。
