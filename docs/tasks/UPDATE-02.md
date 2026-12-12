# UPDATE-02 Windows 更新备份保留上一版

- **负责人和分支**　Codex，`codex/windows-backup-retention`，基线 `604617c`。
- **范围**　正常更新成功后保留本次升级前的程序和 SQLite 快照，删除同一安装更早的已完成更新备份。失败更新的回退材料、独立安装和手动备份继续保留。
- **进展**　更新助手已把自动快照与程序备份放在同一个事务目录。新版就绪后写入安装归属记录，按该记录清理更早的备份。0.3.8 旧助手创建的目录没有归属记录。
- **验证**　构建 0.3.9 成功。`node tests/windows_portable_update.mjs artifacts/retention-verified/ComponentInventory-0.3.9-windows-x64.zip` 和 `node tests/windows_updates.mjs` 均通过。第二次成功替换删除第一次的程序和快照。中途失败可恢复程序、SQLite 和已记住的登录，独立安装及手动备份保留。
- **交付与下一步**　0.3.9 本地包位于 `artifacts/retention-verified/ComponentInventory-0.3.9-windows-x64.zip`。正式版沿用 GitHub 更新分支，保留策略从使用 0.3.9 更新助手执行的升级生效。升级到 0.3.9 本身仍由原版本的助手完成。
- **发布验收**　源码和发布标签 `v0.3.9` 指向 `624262d`，更新清单提交 `3f6431a`。已核对公开清单版本、更新分支 ZIP 的 Git 对象和 GitHub Release 附件的 SHA-256。无待处理发布步骤。[GitHub Release](https://github.com/LordofJadedSword/Parts-Ready/releases/tag/v0.3.9)
