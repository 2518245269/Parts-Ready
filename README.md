# Parts-Ready · 元件库存与选型助手

用于管理实验室或个人的电子元件。按料号、型号、名称或规格找到元件，查看库存和库位，记录到货与领用；在投产前导入 BOM，按板数试算余量和缺口。多人可连接同一仓库服务，共用库存和操作流水。

Parts-Ready helps electronics labs manage shared component inventory, find parts by location, and check a bill of materials against stock to see what’s missing before a build.

当前 Windows 便携开发版为 **0.3.6**。本版覆盖规则匹配、人工确认和立创商城选料。Android 调试包属于早期版本，iOS 工程供开发构建。各版本的交付范围见 [版本记录](CHANGELOG.md)。

## 主要功能

- **共享仓库** — 注册、登录、建仓、邀请成员和切换仓库。
- **库存管理** — 管理元件档案、定制件和库位，查看余额及流水，执行入库、领用、盘点和移库。支持低库存提醒和无限量散料。
- **到货入库** — 支持单件和批量粘贴，查询仓内候选，核对实收件数、库位及预计余额后确认。草稿可在重启后恢复。
- **Windows 立创商城选料** — 在内置窗口复制商品详情，收集多件商品并整批带到入库草稿。侧栏可设默认库位和单件库位，两侧的数量与库位双向同步。
- **BOM 工作台** — 导入 CSV 或 XLSX，核对列映射、板数和元件匹配，查看缺料并生成采购清单；齐套后可确认领料，也可撤销已确认的领料。

## 安装与运行

### Windows 开发版

下载 [Windows 0.3.6 x64 ZIP](https://raw.githubusercontent.com/2518245269/Parts-Ready/refs/heads/codex/windows-updates/versions/0.3.6/ComponentInventory-0.3.6-windows-x64.zip)，将整个目录解压到自选位置，双击 `Inventory.Build.exe`。需要 .NET Framework 4.8 和 Microsoft Edge WebView2 Evergreen Runtime。开发包内含本机仓库服务。旧版本见 [GitHub Releases](https://github.com/2518245269/Parts-Ready/releases)。

第一次使用可注册账号并在「我的仓库」创建仓库。已有仓库时，沿用原仓库服务和原账号登录。共享仓库的 HTTPS 地址可在登录页的「仓库服务设置」中填写。

在客户端点「检查更新」，下载通过 SHA-256 校验的 ZIP。0.3.5 及更早的开发版可在更新页粘贴[官方更新清单地址](https://raw.githubusercontent.com/2518245269/Parts-Ready/refs/heads/codex/windows-updates/windows.json)。本机仓库升级前先备份数据。退出旧版并重启 Windows 后，把新版解压到新目录再启动，避免旧版随包启动的本机服务继续占用端口。原资料在本机应用数据目录或原共享服务中，沿用原账户登录即可接续。

当前优先交付 Windows 无 AI 版。AI 增强和 Windows 安装包暂缓。APK 等用户明确下令后再开始。

### 从源码运行

需要 Python 3.12 或更新版本和 Node.js 24。在 Windows PowerShell 的项目根目录运行以下命令启动后端。

```powershell
python -m venv .venv
./.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
./.venv/Scripts/python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8765
```

打开另一个终端并启动前端，浏览器打开终端显示的地址。

```powershell
npm ci
npm run dev
```

浏览器可验证仓库、库存、到货和 BOM 流程。内置商城窗口和系统文件选择等宿主功能以 Windows 客户端为准。共享服务部署及各平台的构建要求见 [构建说明](docs/build.md)。

## 使用方法

1. 登录后打开「我的仓库」，创建仓库或用邀请加入，再添加库位。
2. 在「元件库」搜索或建立档案。在「到货入库」填写来料、件数和库位，核对匹配结果及预计余额后确认入账。
3. 在 Windows 客户端可从到货页打开「立创商城选料」。在商品页点「复制详情」，在待入库列表填写件数、默认库位及需要单独指定的库位，再选「整批带回入库」。带回后可在任一侧修改件数或库位，确认前核对新预览。
4. 在「BOM 工作台」导入文件并填写板数，确认列映射与匹配。先处理缺料或待核对行，再确认领料。可以从库存和流水检查结果。

## 输入输出示例

**到货入库。** 若库位 `A-01` 的 `C25804` 已有 12 件，批量粘贴以下一行（用制表符分隔标识、实收件数和库位）。

```text
C25804	5	A-01
```

预览显示本次增加 **5 件**、预计 **17 件**。确认后余额为 **17 件**，并新增一笔入库流水。

**BOM 试算。** 使用项目提供的 [样例 CSV](tests/fixtures/minimum-bom.csv)。

```csv
Reference,Quantity,Value,Footprint,LCSC
R1 R2,2,10k,0603,C25804
C1,1,100nF,0603,C14663
```

选择 **3** 块板时，分别需要 **6 件** `C25804` 和 **3 件** `C14663`。若已匹配的可用量分别为 17 件和 1 件，试算缺口为 0 件和 2 件。补齐后可以重新试算并确认领料。

项目源码采用 [MIT 许可证](LICENSE)。运行包内第三方组件沿用各自的许可。
