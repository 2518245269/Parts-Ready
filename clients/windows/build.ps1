param(
    [string]$WixDll,
    [string]$Python,
    [string]$Version = '0.3.1',
    [string]$DevelopmentDirectory,
    [switch]$Acceptance,
    [switch]$AlsoAcceptance,
    [string]$PortableDirectory,
    [string]$PortableArchive,
    [switch]$SkipInstaller,
    [string]$LegacyDatabase
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$artifacts = Join-Path $root 'artifacts'
$sdkVersion = '1.0.4370.26'
$sdk = Join-Path $artifacts "webview2-$sdkVersion"
$compiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'

New-Item -ItemType Directory -Force -Path $artifacts | Out-Null
if (!(Test-Path (Join-Path $sdk 'lib/net462/Microsoft.Web.WebView2.WinForms.dll'))) {
    $archive = "$sdk.zip"
    if (!(Test-Path -LiteralPath $archive)) {
        $url = "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$sdkVersion/microsoft.web.webview2.$sdkVersion.nupkg"
        Invoke-WebRequest -Uri $url -OutFile $archive
    }
    Expand-Archive -LiteralPath $archive -DestinationPath $sdk -Force
}
$core = Join-Path $sdk 'lib/net462/Microsoft.Web.WebView2.Core.dll'
$forms = Join-Path $sdk 'lib/net462/Microsoft.Web.WebView2.WinForms.dll'
$loader = Join-Path $sdk 'runtimes/win-x64/native/WebView2Loader.dll'

Push-Location $root
$previousVersion = $env:VITE_INVENTORY_VERSION
$env:VITE_INVENTORY_VERSION = $Version
try {
    npm run build
    $staging = (New-Item -ItemType Directory -Force -Path (Join-Path $artifacts 'windows-build')).FullName
    $publish = (New-Item -ItemType Directory -Path (Join-Path $staging ([guid]::NewGuid().ToString()))).FullName
    try {
        & $compiler /nologo /optimize+ /codepage:65001 /platform:x64 /target:winexe "/out:$publish/Inventory.Build.exe" `
            /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /reference:System.Security.dll "/reference:$core" "/reference:$forms" `
            /reference:System.Net.Http.dll /reference:System.IO.Compression.dll /reference:System.IO.Compression.FileSystem.dll `
            (Join-Path $PSScriptRoot 'Program.cs') (Join-Path $PSScriptRoot 'PortableUpdate.cs')
        Copy-Item -LiteralPath $core, $forms, $loader -Destination $publish
        Copy-Item -LiteralPath (Join-Path $root 'frontend/dist') -Destination (Join-Path $publish 'wwwroot') -Recurse
        if ($DevelopmentDirectory) {
            $destination = (New-Item -ItemType Directory -Path $DevelopmentDirectory).FullName
            Copy-Item -Path (Join-Path $publish '*') -Destination $destination -Recurse
            return
        }
        if (!$Python) {
            $Python = Join-Path $root '.venv/Scripts/python.exe'
        }
        $serviceBuild = Join-Path $publish 'service-build'
        & $Python -m PyInstaller --noconfirm --noupx --onedir --windowed --name Inventory.LocalService `
            --paths $root --distpath $serviceBuild --workpath (Join-Path $serviceBuild 'work') `
            --specpath $serviceBuild --add-data "$(Join-Path $root 'backend/schema.sql'):backend" `
            (Join-Path $PSScriptRoot 'local_service.py')
        Move-Item -LiteralPath (Join-Path $serviceBuild 'Inventory.LocalService') -Destination (Join-Path $publish 'service')
        $resolvedServiceBuild = (Resolve-Path -LiteralPath $serviceBuild).Path
        if ((Split-Path -Parent $resolvedServiceBuild) -eq $publish) {
            Remove-Item -LiteralPath $resolvedServiceBuild -Recurse -Force
        }
        if ($PortableDirectory -or $PortableArchive) {
            if ($PortableArchive -and $LegacyDatabase) { throw 'A public portable archive cannot contain a development database path.' }
            & $compiler /nologo /optimize+ /codepage:65001 /platform:x64 /target:winexe "/out:$publish/Inventory.Update.exe" `
                /reference:System.Windows.Forms.dll /reference:System.Net.Http.dll /reference:System.IO.Compression.dll /reference:System.IO.Compression.FileSystem.dll `
                (Join-Path $PSScriptRoot 'UpdateInstaller.cs') (Join-Path $PSScriptRoot 'PortableUpdate.cs')
            Set-Content -LiteralPath (Join-Path $publish 'portable-update.version') -Value $Version -Encoding ascii
            if ($LegacyDatabase) {
                $legacy = [IO.Path]::GetFullPath($LegacyDatabase)
                Set-Content -LiteralPath (Join-Path $publish 'development-legacy-database.txt') -Value $legacy -Encoding utf8
            }
            if ($PortableDirectory) {
                $destination = (New-Item -ItemType Directory -Path $PortableDirectory).FullName
                Copy-Item -Path (Join-Path $publish '*') -Destination $destination -Recurse
            }
            if ($PortableArchive) {
                Compress-Archive -Path (Join-Path $publish '*') -DestinationPath $PortableArchive
            }
            Remove-Item -LiteralPath (Join-Path $publish 'portable-update.version'), (Join-Path $publish 'Inventory.Update.exe')
            if ($LegacyDatabase) {
                Remove-Item -LiteralPath (Join-Path $publish 'development-legacy-database.txt')
            }
        }
        if ($SkipInstaller) { return }
        $installer = Join-Path $PSScriptRoot 'Installer.wxs'
        $products = if ($AlsoAcceptance) { @($false, $true) } else { @([bool]$Acceptance) }
        foreach ($isAcceptance in $products) {
            $packageName = if ($isAcceptance) { "ComponentInventory-$Version-acceptance-win-x64.msi" } else { "ComponentInventory-$Version-win-x64.msi" }
            $productName = if ($isAcceptance) { 'Component Inventory Acceptance' } else { 'Component Inventory' }
            $upgradeCode = if ($isAcceptance) { 'BA9541C1-88E2-46DD-BA1E-573DAB3B6D64' } else { 'EED0D9FF-E270-4BC8-A42B-F4387B59DCE8' }
            $installName = if ($isAcceptance) { 'ComponentInventoryAcceptance' } else { 'ComponentInventory' }
            $arguments = @('build', $installer, '-arch', 'x64', '-ext', 'WixToolset.UI.wixext',
                '-d', "PublishDirectory=$publish", '-d', "Version=$Version", '-d', "ProductName=$productName",
                '-d', "UpgradeCode=$upgradeCode", '-d', "InstallName=$installName", '-d', "LicenseFile=$(Join-Path $PSScriptRoot 'Trial.rtf')",
                '-o', (Join-Path $artifacts $packageName))
            if ($WixDll) {
                dotnet $WixDll @arguments
            } else {
                wix @arguments
            }
        }
    } finally {
        if ((Split-Path -Parent $publish) -eq $staging) {
            Remove-Item -LiteralPath $publish -Recurse -Force
        }
    }
} finally {
    $env:VITE_INVENTORY_VERSION = $previousVersion
    Pop-Location
}
