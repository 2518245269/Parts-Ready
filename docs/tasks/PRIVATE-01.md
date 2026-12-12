# PRIVATE-01 私有服务与共享仓管理

- **目标与范围**　自托管说明、发布包的仓库连接默认值、同服务用户名冲突提醒、管理员设置、黑名单和共享草稿命名。
- **负责人和分支**　Codex，`codex/private-warehouse-controls`，基线 `b3ee3f6`，交付标签 `v0.3.10`。
- **已完成**　已移除构建时注入远程仓库地址的入口，README 和部署说明已更新。客户端提示重复注册并保留注册页，数据库沿用现有唯一约束。所有者可任免管理员和管理黑名单，管理员可调整普通成员的库存编辑权限。到货页支持新建命名草稿和按版本改名。
- **验证**　`npm run build` 通过。设置测试用远程地址变量后，前端产物未包含该地址。两台隔离服务同名注册均成功，`tests/warehouse_smoke.py` 通过，覆盖大小写重复注册、账号保护、管理权限、黑名单和草稿改名冲突。`tests/shared_restart.py` 通过。Chrome 无头浏览器使用新的浏览器配置和隔离库，走通重复注册提醒、授权与撤销、拉黑与解除、新建与重命名。 `git diff --check` 通过。
- **交付**　Windows x64 便携包 0.3.10 已发布。源码 `2446aaa`，更新清单提交 `ce1fd5b`。客户端与自托管服务使用同一版本可获得全部功能。[GitHub Release](https://github.com/LordofJadedSword/Parts-Ready/releases/tag/v0.3.10)
- **发布验证**　`node tests/windows_portable_update.mjs` 使用 0.3.10 ZIP 通过启动提醒、目录替换、失败回退和登录接续测试。`node tests/windows_updates.mjs` 通过。公开清单、更新分支 ZIP 的 Git 对象和 Release 附件的 SHA-256 均已核对。
- **下一步**　使用两台独立的私有 HTTPS 服务和两台 Windows 客户端，复验多服务切换、成员权限、共享草稿改名与数据隔离。具体步骤见本地进度记录。
