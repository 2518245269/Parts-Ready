# LCSC-01 立创商品带入入库

- **负责人和分支**　当前 Codex 会话，`feat/windows-first`，尚无提交。
- **目标**　Windows 到货入库打开立创原网页，支持整段复制商品资料并填充入库草稿。
- **起点**　以独立目录 `artifacts/milestones/windows-lcsc-0.3.2/source` 开发，保留 0.3.1 基线。已验证公开商品页返回 C124375、完整型号、品牌和封装。
- **实现**　浏览窗口使用独立 WebView2 用户资料目录。窗体工具栏读取用户主动复制的文字并送回所属仓库的入库草稿。也支持系统浏览器复制再粘贴。匹配使用 C 编号和完整型号等字段，同号但型号冲突会留待核对。商品详情页直连返回 403，采用立创原网页路径。
- **验收**　0.3.2 不生成安装包。独立源码中 `npm run build`、`node tests/lcsc_product.mjs`、`tests/lcsc_flow.py`、原到货和 BOM 回归通过。Windows UI 验证打开商城子窗口、带回按钮存在、粘贴五字段、拟建和确认入库。API 验证 C124375 首次入库 6 件，再次导入选中原档并预览 12 件，完整型号冲突时入库量为零。
- **产物与下一步**　[开发版](../../artifacts/milestones/windows-lcsc-0.3.2/windows/Inventory.Build.exe)。如商城登录或页面在内置窗口无法完成，可用系统浏览器打开同一页面，复制并回到入库页。Android APK 和 Windows 安装包按既定安排暂停。
