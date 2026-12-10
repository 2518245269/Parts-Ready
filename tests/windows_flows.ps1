param(
    [Parameter(Mandatory)][string]$Client,
    [string]$Service = 'http://127.0.0.1:18768',
    [switch]$BundledService,
    [switch]$Recovery,
    [switch]$Lcsc,
    [string]$PreviousClient,
    [string]$UpdateManifest,
    [string]$DownloadedZip,
    [string]$ClientService,
    [switch]$IntakeOnly
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Windows.Forms
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class IntakeTestDialog
{
    [DllImport("user32.dll")]
    public static extern IntPtr GetDlgItem(IntPtr dialog, int id);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern IntPtr FindWindowEx(IntPtr parent, IntPtr previous, string className, string name);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern IntPtr SendMessage(IntPtr handle, uint message, IntPtr parameter, string value);
    [DllImport("user32.dll")]
    public static extern bool PostMessage(IntPtr handle, uint message, IntPtr parameter, IntPtr value);
}
'@
$automation = [System.Windows.Automation.AutomationElement]
$tree = [System.Windows.Automation.TreeScope]
$condition = [System.Windows.Automation.Condition]::TrueCondition

function Request($Path, $Method = 'GET', $Body = $null) {
    $parameters = @{ Uri = "$Service/api$Path"; Method = $Method }
    if ($script:token) { $parameters.Headers = @{ Authorization = "Bearer $script:token" } }
    if ($null -ne $Body) {
        $parameters.ContentType = 'application/json; charset=utf-8'
        $parameters.Body = ConvertTo-Json -InputObject $Body -Compress -Depth 8
    }
    Invoke-RestMethod @parameters
}

function Find-Element([scriptblock]$Filter, [string]$Description, $Parent = $script:Window, [int]$Attempts = 65) {
    for ($attempt = 0; $attempt -lt $Attempts; $attempt++) {
        $found = $Parent.FindAll($tree::Descendants, $condition) |
            Where-Object { try { & $Filter } catch [System.Windows.Automation.ElementNotAvailableException] { $false } } |
            Select-Object -First 1
        if ($null -ne $found) { return $found }
        Start-Sleep -Milliseconds 200
    }
    throw "Missing: $Description"
}

function Named($Name) {
    Find-Element { $_.Current.Name -eq $Name } $Name
}

function Click($Name) {
    $element = Find-Element {
        $_.Current.Name -eq $Name -and $_.Current.IsEnabled -and
        ($_.Current.ControlType -eq [System.Windows.Automation.ControlType]::Button)
    } $Name
    $invoke = $null
    $toggle = $null
    $expand = $null
    if ($element.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$invoke)) {
        $invoke.Invoke()
    } elseif ($element.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$toggle)) {
        $toggle.Toggle()
    } elseif ($element.TryGetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern, [ref]$expand)) {
        $expand.Expand()
    } else {
        $element.SetFocus()
        [System.Windows.Forms.SendKeys]::SendWait('{ENTER}')
    }
}

function Fill($Name, $Value) {
    $field = Find-Element {
        $_.Current.Name -like "$Name*" -and $_.Current.IsEnabled -and
        ($_.Current.ControlType -eq [System.Windows.Automation.ControlType]::Edit -or
         $_.Current.ControlType -eq [System.Windows.Automation.ControlType]::Spinner)
    } $Name
    $pattern = $null
    if (!$field.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$pattern)) {
        throw "Cannot set $Name"
    }
    $pattern.SetValue($Value)
}

function Check-Text($Text, [int]$Attempts = 65) {
    $null = Find-Element { ([string]$_.Current.Name).Contains($Text) } $Text -Attempts $Attempts
}

function Location-Combo($Name) {
    $combo = Find-Element {
        $_.Current.Name -eq $Name -and $_.Current.IsEnabled -and
        $_.Current.ControlType -eq [System.Windows.Automation.ControlType]::ComboBox
    } $Name
    return $combo
}

function Select-Location($Name, $Index, $Expected) {
    for ($attempt = 0; $attempt -lt 4; $attempt++) {
        $combo = Location-Combo $Name
        $combo.SetFocus()
        $expand = $null
        if ($combo.TryGetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern, [ref]$expand)) {
            $expand.Expand()
            [System.Windows.Forms.SendKeys]::SendWait('{HOME}' + ('{DOWN}' * $Index) + '{ENTER}')
        } else {
            [System.Windows.Forms.SendKeys]::SendWait('{F4}{HOME}' + ('{DOWN}' * $Index) + '{ENTER}')
        }
        Start-Sleep -Milliseconds 250
        $value = $null
        if ($combo.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$value) -and
            $value.Current.Value -eq $Expected) { return }
    }
    Check-Location $Name $Expected
}

function Check-Location($Name, $Expected) {
    $combo = Location-Combo $Name
    $value = $null
    $selection = $null
    for ($attempt = 0; $attempt -lt 50; $attempt++) {
        if ($combo.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$value)) {
            $actual = $value.Current.Value
        } elseif ($combo.TryGetCurrentPattern([System.Windows.Automation.SelectionPattern]::Pattern, [ref]$selection)) {
            $actual = ($selection.Current.GetSelection() | ForEach-Object { $_.Current.Name }) -join ', '
        }
        if ($actual -eq $Expected) { return }
        Start-Sleep -Milliseconds 200
    }
    throw "Expected the selection $Expected in $Name but got '$actual'"
}

function Find-AppWindow($AppProcess) {
    $pidQuery = [System.Windows.Automation.PropertyCondition]::new($automation::ProcessIdProperty, $AppProcess.Id)
    for ($i = 0; $i -lt 80; $i++) {
        $found = $automation::RootElement.FindFirst($tree::Children, $pidQuery)
        if ($found) { return $found }
        Start-Sleep -Milliseconds 200
    }
    throw 'Windows application did not open'
}

function Check-Balance($Expected) {
    $quantity = (Request "$route/components/$($resistor.id)/balances")[0].quantity
    if ($quantity -ne $Expected) { throw "Expected quantity $Expected, got $quantity" }
}

function Open-BomFile($Path) {
    $picker = Find-Element {
        $_.Current.Name -like '导入 CSV 或 XLSX*' -and
        $_.Current.ControlType -eq [System.Windows.Automation.ControlType]::Button
    } 'BOM 文件选择器'
    $picker.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
    $dialog = Find-Element {
        $_.Current.ClassName -eq '#32770' -and
        $_.Current.ControlType -eq [System.Windows.Automation.ControlType]::Window
    } 'BOM 打开文件对话框'
    $handle = [IntPtr]$dialog.Current.NativeWindowHandle
    $combo = [IntakeTestDialog]::GetDlgItem($handle, 1148)
    $filename = [IntakeTestDialog]::FindWindowEx($combo, [IntPtr]::Zero, 'Edit', $null)
    if ($filename -eq [IntPtr]::Zero) {
        $inner = [IntakeTestDialog]::FindWindowEx($combo, [IntPtr]::Zero, 'ComboBox', $null)
        $filename = [IntakeTestDialog]::FindWindowEx($inner, [IntPtr]::Zero, 'Edit', $null)
    }
    $open = [IntakeTestDialog]::GetDlgItem($handle, 1)
    if ($filename -eq [IntPtr]::Zero -or $open -eq [IntPtr]::Zero) { throw 'The native file chooser controls were unavailable' }
    $null = [IntakeTestDialog]::SendMessage($filename, 12, [IntPtr]::Zero, $Path)
    $null = [IntakeTestDialog]::PostMessage($handle, 0x111, [IntPtr]1, $open)
}

$suffix = [guid]::NewGuid().ToString('N')
$env:WEBVIEW2_USER_DATA_FOLDER = Join-Path $env:TEMP "inventory-acceptance-$suffix"
$clientPath = (Resolve-Path -LiteralPath $Client).Path
$ownedService = Join-Path (Split-Path -Parent $clientPath) 'service/Inventory.LocalService.exe'
$previousService = $null
$launchPath = $clientPath
if ($PreviousClient) {
    if (!$BundledService -or $Recovery) { throw 'Upgrade requires the portable bundled service' }
    $launchPath = (Resolve-Path -LiteralPath $PreviousClient).Path
    $previousService = Join-Path (Split-Path -Parent $launchPath) 'service/Inventory.LocalService.exe'
    $env:INVENTORY_LOCAL_STATE = Join-Path $env:TEMP "inventory-upgrade-state-$suffix"
}
if ($Recovery) {
    $fixtureDirectory = Split-Path -Parent $clientPath
    $Service = 'http://127.0.0.1:8772'
    if (Get-NetTCPConnection -LocalPort 8771,8772 -State Listen -ErrorAction SilentlyContinue) {
        throw 'Recovery test needs ports 8771 and 8772'
    }
    & ./.venv/Scripts/python.exe tests/upgrade_fixture.py $fixtureDirectory
    if ($LASTEXITCODE -ne 0) { throw 'Recovery fixture failed' }
    $env:INVENTORY_DB = Join-Path $fixtureDirectory 'current.sqlite3'
    $env:INVENTORY_LOCAL_STATE = Join-Path $fixtureDirectory 'runtime-state'
    Set-Content -LiteralPath (Join-Path $fixtureDirectory 'development-legacy-database.txt') -Value (Join-Path $fixtureDirectory 'legacy.sqlite3') -Encoding UTF8
}
if ($BundledService) {
    $bundledPort = if (Test-Path -LiteralPath (Join-Path (Split-Path -Parent $launchPath) 'development-legacy-database.txt')) { 8771 } else { 8766 }
    $Service = "http://127.0.0.1:$bundledPort"
    if (Get-NetTCPConnection -LocalPort $bundledPort -State Listen -ErrorAction SilentlyContinue) {
        throw "The bundled service test needs unused port $bundledPort"
    }
    $env:INVENTORY_DB = Join-Path $PWD "artifacts/installed-$suffix.sqlite3"
}
$timer = [Diagnostics.Stopwatch]::StartNew()
$process = Start-Process -FilePath $launchPath -PassThru -WindowStyle Normal
try {
    $ready = $false
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        try {
            $ready = (Invoke-WebRequest -Uri "$Service/openapi.json" -UseBasicParsing -TimeoutSec 1).StatusCode -eq 200
        } catch { }
        if ($ready) { break }
        Start-Sleep -Milliseconds 250
    }
    if (!$ready) { throw 'Warehouse service did not start' }
    if ($Recovery) {
        $script:Window = Find-AppWindow $process
        $null = Named '账号登录'
        Click '注册新账号'
        Fill '用户名' 'upgrade_fixture'
        Fill '密码' 'UpgradeFixture-Password'
        Click '注册并登录'
        Check-Text '请返回登录'
        Click '仓库服务设置'
        Click '旧版工作区仓库'
        Click '保存并返回登录'
        Fill '用户名' 'upgrade_fixture'
        Fill '密码' 'UpgradeFixture-Password'
        Click '登录'
        Click '升级验收旧仓 所有者'
        Check-Text '24 件'
        Check-Text '原始流水'
        Click '退出登录'
        $null = $process.CloseMainWindow()
        if (!$process.WaitForExit(6000)) { throw 'Recovery test could not restart the desktop client' }
        $process = Start-Process -FilePath $clientPath -PassThru -WindowStyle Normal
        $script:Window = Find-AppWindow $process
        Check-Text '旧版工作区仓库'
        Fill '用户名' 'upgrade_fixture'
        Fill '密码' 'UpgradeFixture-Password'
        Click '登录'
        Check-Text '24 件'
        Check-Text '原始流水'
        Click '检查更新'
        Check-Text '当前版本 0.3.6'
        Fill '更新源地址' 'http://updates.example.test/windows.json'
        Click '检查新版本'
        Check-Text '更新源须使用 HTTPS'
        Click '返回'
        Write-Output 'Windows upgrade acceptance passed: duplicate registration refused, original account reconnected to legacy stock and persisted across restart'
        return
    }
    if ($BundledService) {
        $sidecarPid = (Get-NetTCPConnection -LocalPort $bundledPort -State Listen | Select-Object -First 1).OwningProcess
        if ((Get-Process -Id $sidecarPid).Path -ne ($previousService ?? $ownedService)) { throw 'The response came from a different service' }
        Write-Output "Installed sidecar started from selected folder in $($timer.ElapsedMilliseconds) ms"
    }
$credentials = @{ username = 'desktop_' + $suffix.Substring(0, 8); password = "WinLab-$suffix" }
$null = Request '/accounts' 'POST' $credentials
$script:token = (Request '/sessions' 'POST' $credentials).token
$warehouse = Request '/warehouses' 'POST' @{ name = 'Windows 端到端验收仓' }
$route = "/warehouses/$($warehouse.id)"
$a3 = Request "$route/locations" 'POST' @{ name = 'A3' }
$resistor = Request "$route/components" 'POST' @{
    sku = 'R-017'; name = '薄膜电阻'; model = 'RX0603F10K'; catalog_code = 'C25804'; footprint = '0603'; specs = '10 kΩ 1%'
}
$null = Request "$route/components" 'POST' @{ sku = 'R-018'; name = '厚膜电阻'; footprint = '0603'; specs = '10 kΩ 5%' }
$null = Request "$route/components" 'POST' @{ sku = 'WIRE-A'; name = '六芯线束 Rev.A'; kind = 'custom' }
$null = Request "$route/stock-movements" 'POST' @{
    component = $resistor.id; location = $a3.id; operation = 'receipt'; quantity = 12; reason = '验收期初'; operation_key = [guid]::NewGuid()
}
    $script:Window = Find-AppWindow $process
    $null = Named '账号登录'
    Click '仓库服务设置'
    Fill '服务地址' $(if ($ClientService) { $ClientService } else { $Service })
    Click '保存并返回登录'
    Fill '用户名' $credentials.username
    Fill '密码' $credentials.password
    Click '登录'
    Click 'Windows 端到端验收仓 所有者'
    $null = Named '元件库'
    if ($PreviousClient) {
        Click '到货入库'
        Click '批量入库'
        Fill '粘贴到货清单' "R-017`t9`tA3"
        Click '导入并匹配'
        Check-Text '确认这 1 种、9 件'
        Click '保存到草稿'
        Check-Text '已保存到草稿'
        Check-Balance 12
        Click '检查更新'
        Check-Text '当前版本 0.3.5'
        if ($UpdateManifest) {
            Fill '更新源地址' $UpdateManifest
            Click '检查新版本'
            Check-Text '可用版本 0.3.6'
            Click '校验并下载'
            Check-Text '文件已完成 SHA-256 校验' 620
            if ($DownloadedZip) {
                $manifest = Invoke-RestMethod -Uri $UpdateManifest
                for ($i = 0; $i -lt 60 -and !(Test-Path -LiteralPath $DownloadedZip); $i++) { Start-Sleep -Milliseconds 200 }
                if ((Get-FileHash -LiteralPath $DownloadedZip).Hash -ne $manifest.sha256) { throw 'Downloaded ZIP SHA-256 differs from the manifest' }
            }
        }
        $null = $process.CloseMainWindow()
        if (!$process.WaitForExit(7000)) { throw 'The old client did not close' }
        Get-Process -Id $sidecarPid -ErrorAction Stop | Stop-Process
        Wait-Process -Id $sidecarPid -Timeout 8 -ErrorAction SilentlyContinue
        $process = Start-Process -FilePath $clientPath -PassThru -WindowStyle Normal
        $script:Window = Find-AppWindow $process
        Fill '用户名' $credentials.username
        Fill '密码' $credentials.password
        Click '登录'
        Check-Text '12 件'
        Check-Balance 12
        $ledger = Request "$route/stock-movements"
        if ($ledger.items[0].reason -ne '验收期初') { throw 'Original stock movement missing after upgrade' }
        Click '到货入库'
        Check-Text '已恢复上次的入库草稿'
        Click '匹配并预览'
        Check-Text '确认这 1 种、9 件'
        Click '确认这 1 种、9 件'
        Check-Text '已入库 9 件'
        Check-Balance 21
        if ((Request "$route/components/$($resistor.id)/balances")[0].id -ne $a3.id) { throw 'Restored draft did not post to A3' }
        if ($UpdateManifest) {
            Click '检查更新'
            Check-Text '当前版本 0.3.6'
            Click '检查新版本'
            Check-Text '当前版本 0.3.6 已是最新可用版本'
        }
        Write-Output 'Windows 0.3.5 to 0.3.6: original sign-in, selected warehouse, stock 12, original movement, draft 9 at A3, final stock 21'
        return
    }
    Click '到货入库'
    Click '批量入库'
    Fill '粘贴到货清单' "R-017`t20`tA3`nR-017`t5`tA3`n10 kΩ 0603`t10`tA3`n六芯线束 Rev.B`t3`tA3"
    Click '导入并匹配'
    $null = Named '确认这 1 种、25 件'
    Check-Text '疑似新件与拟新建'
    Check-Text '待选'
    $link = Named '查立创商城'
    $valuePattern = $null
    if ($link.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$valuePattern)) {
        if ($valuePattern.Current.Value -notlike 'https://so.szlcsc.com/global.html?k=*') {
            throw 'Expected an encoded marketplace search link'
        }
    }
    Check-Balance 12
    Click '确认这 1 种、25 件'
    Check-Text '已入库 25 件'
    Check-Balance 37
    Click '新草稿'
    Click '单件快加'
    Fill '标识或描述' 'R-017'
    Check-Text '本仓候选'
    Click '增加一件'
    Click '增加一件'
    Click '匹配并预览'
    Click '确认这 1 种、2 件'
    Check-Text '已入库 2 件'
    Check-Balance 39
    if ($IntakeOnly) {
        Write-Output 'Windows intake acceptance passed: shared warehouse, batch receipt 25, single receipt 2, final balance 39'
        return
    }
    Click 'BOM 工作台'
    Check-Text '导入 CSV 或 XLSX'
    $fixture = Join-Path $env:TEMP "windows-bom-$suffix.csv"
    [IO.File]::WriteAllText($fixture, "仓内料号,数量`r`nR-017,5`r`n", [System.Text.UTF8Encoding]::new($true))
    Open-BomFile $fixture
    Check-Text ([IO.Path]::GetFileName($fixture))
    Click '匹配并试算'
    Check-Text '1 行齐套'
    Click '确认领料'
    Check-Text '已入账'
    Check-Balance 34
    if ($Lcsc) {
        $b2 = Request "$route/locations" 'POST' @{ name = 'B2' }
        Click '到货入库'
        Click '立创商城选料'
        Click '在软件内打开立创商城'
        $marketDialog = Find-Element { $_.Current.Name -eq '立创商城 · 选料' -and $_.Current.ProcessId -eq $process.Id } '立创商城窗口' $automation::RootElement
        $mainWindow = $script:Window
        $script:Window = $marketDialog
        Check-Text '待入库商品'
        $oldClipboard = [System.Windows.Forms.Clipboard]::GetDataObject()
        $oldText = [System.Windows.Forms.Clipboard]::GetText()
        try {
            $one = @('名称：1x2P 间距:2.54mm 方针 直插', '型号：B-2100S02P-A110', '品牌：Ckmtw(灿科盟)', '封装：插件,P=2.54mm', '编号：C124375')
            $two = @('名称：1x3P 间距:2.54mm 方针 直插', '型号：B-2100S03P-A110', '品牌：Ckmtw(灿科盟)', '封装：插件,P=2.54mm', '编号：C124376')
            [System.Windows.Forms.Clipboard]::SetText(($one -join [Environment]::NewLine))
            Check-Text '1 种 · 1 件'
            Fill '实收件数 B-2100S02P-A110' '4'
            [System.Windows.Forms.Clipboard]::SetText(($two -join [Environment]::NewLine))
            Check-Text 'B-2100S03P-A110'
            Fill '实收件数 B-2100S03P-A110' '7'
            Select-Location '立创默认库位' 1 'A3'
            Check-Location '立创默认库位' 'A3'
            Select-Location '商品库位 B-2100S03P-A110' 3 'B2'
            [System.Windows.Forms.Clipboard]::SetText(($one -join [Environment]::NewLine))
            Check-Text '商品已在列表中，保留原数量'
            Check-Text '2 种 · 11 件'
            $marketDialog.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern).Close()
            $script:Window = $mainWindow
            Click '在软件内打开立创商城'
            $marketDialog = Find-Element { $_.Current.Name -eq '立创商城 · 选料' -and $_.Current.ProcessId -eq $process.Id } '重新打开商城' $automation::RootElement
            $script:Window = $marketDialog
            Check-Text '2 种 · 11 件'
            Click '整批带回入库'
        } finally {
            $script:Window = $mainWindow
            try {
                if ($oldClipboard) { [System.Windows.Forms.Clipboard]::SetDataObject($oldClipboard, $true, 10, 50) }
                else { [System.Windows.Forms.Clipboard]::Clear() }
            } catch {
                if ($oldText) { [System.Windows.Forms.Clipboard]::SetText($oldText) }
                else { Write-Warning 'Could not restore the previous clipboard object' }
            }
        }
        Check-Text '疑似新件'
        Click '在软件内打开立创商城'
        $marketDialog = Find-Element { $_.Current.Name -eq '立创商城 · 选料' -and $_.Current.ProcessId -eq $process.Id } '已带回的商城列表' $automation::RootElement
        $script:Window = $marketDialog
        Check-Text '2 种 · 11 件'
        Check-Text '已在本草稿'
        Fill '实收件数 B-2100S02P-A110' '6'
        Check-Text '2 种 · 13 件'
        $marketDialog.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern).Close()
        $script:Window = $mainWindow
        Click '拟新建元件'
        Click '更新预览'
        Check-Text '确认这 1 种、6 件'
        Fill '草稿实收件数 B-2100S02P-A110' '5'
        Select-Location '草稿库位 B-2100S02P-A110' 2 'B2'
        Click '在软件内打开立创商城'
        $marketDialog = Find-Element { $_.Current.Name -eq '立创商城 · 选料' -and $_.Current.ProcessId -eq $process.Id } '数量同步的商城列表' $automation::RootElement
        $script:Window = $marketDialog
        Check-Text '2 种 · 12 件'
        Check-Location '商品库位 B-2100S02P-A110' 'B2'
        Select-Location '商品库位 B-2100S02P-A110' 2 'A3'
        Fill '实收件数 B-2100S02P-A110' '8'
        Check-Text '2 种 · 15 件'
        $marketDialog.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern).Close()
        $script:Window = $mainWindow
        Click '确认这 1 种、8 件'
        Check-Text '已入库 8 件'
        $null = $process.CloseMainWindow()
        if (!$process.WaitForExit(7000)) { throw 'Could not restart the desktop client' }
        $process = Start-Process -FilePath $clientPath -PassThru -WindowStyle Normal
        $script:Window = Find-AppWindow $process
        Fill '用户名' $credentials.username
        Fill '密码' $credentials.password
        Click '登录'
        Click '到货入库'
        Check-Text '已恢复上次的入库草稿'
        Check-Text 'C124376'
        Click '立创商城选料'
        Click '在软件内打开立创商城'
        $mainWindow = $script:Window
        $marketDialog = Find-Element { $_.Current.Name -eq '立创商城 · 选料' -and $_.Current.ProcessId -eq $process.Id } '重启后的商城列表' $automation::RootElement
        $script:Window = $marketDialog
        Check-Text '1 种 · 7 件'
        $marketDialog.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern).Close()
        $script:Window = $mainWindow
        Click '拟新建元件'
        Click '匹配并预览'
        Click '确认这 1 种、7 件'
        Check-Text '已入库 7 件'
        $verified = (Request "$route/components?q=C124375").items[0]
        $second = (Request "$route/components?q=C124376").items[0]
        if ($verified.model -ne 'B-2100S02P-A110' -or $verified.quantity -ne 8 -or $second.quantity -ne 7) {
            throw 'Expected both copied manufacturer parts to retain their quantities'
        }
        Click '新草稿'
        Click '立创商城选料'
        Click '在软件内打开立创商城'
        $mainWindow = $script:Window
        $marketDialog = Find-Element { $_.Current.Name -eq '立创商城 · 选料' -and $_.Current.ProcessId -eq $process.Id } '新批次的商城列表' $automation::RootElement
        $script:Window = $marketDialog
        Check-Location '立创默认库位' '暂不指定'
        $marketDialog.GetCurrentPattern([System.Windows.Automation.WindowPattern]::Pattern).Close()
        $script:Window = $mainWindow
        Click '批量入库'
        Fill '粘贴到货清单' "R-017`t9`tA3"
        $null = $process.CloseMainWindow()
        if (!$process.WaitForExit(7000)) { throw 'Could not restart after a local-only edit' }
        $process = Start-Process -FilePath $clientPath -PassThru -WindowStyle Normal
        $script:Window = Find-AppWindow $process
        Fill '用户名' $credentials.username
        Fill '密码' $credentials.password
        Click '登录'
        Click '到货入库'
        Check-Text '已恢复上次的入库草稿'
        Click '导入并匹配'
        Check-Text '确认这 1 种、9 件'
        Check-Balance 34
        $oneBalance = (Request "$route/components/$($verified.id)/balances")[0]
        $twoBalance = (Request "$route/components/$($second.id)/balances")[0]
        if ($oneBalance.id -ne $a3.id -or $twoBalance.id -ne $b2.id) {
            throw 'Expected the first commodity in A3 and the individual override in B2'
        }
        Write-Output 'Windows draft acceptance passed: sidebar 6, draft 5, sidebar 8, latest stock 8 + 7, restart resume and partial receipt cleanup'
        Write-Output 'Windows location acceptance passed: queue default A3, override B2, draft-to-sidebar and sidebar-to-draft changes'
        Write-Output 'Windows local-only draft acceptance passed: unprocessed clipboard text restored after close and restart'
    }
    Write-Output 'Windows UI acceptance passed: login, batch 25 from 12 to 37, pending lines, marketplace link, live single arrival +2 and BOM issue -5'
} catch {
    if ($script:Window) {
        $script:Window.FindAll($tree::Descendants, $condition) |
            ForEach-Object { try { "$($_.Current.Name) $($_.Current.ControlType.ProgrammaticName)" } catch {} } |
            Where-Object { $_ -match '窗口|文件名|打开|BOM|入库|库存|领料|余额|status|仓库|登录|地址|剪贴板' } |
            Select-Object -First 45 | Write-Output
    }
    throw
} finally {
    if (!$process.HasExited) {
        $null = $process.CloseMainWindow()
    }
    if ($BundledService -or $Recovery) {
        $running = Get-Process -Name 'Inventory.LocalService' -ErrorAction SilentlyContinue | Where-Object { $_.Path -in @($ownedService, $previousService) }
        if ($running) { $running | Stop-Process -ErrorAction SilentlyContinue }
    }
}
