# 发票整理小工具 V1.0 打包脚本（Windows 绿色免安装 onedir）
# 用法：在项目根目录执行  powershell -ExecutionPolicy Bypass -File build\build.ps1
param([string]$ReleaseName = ("release-" + (Get-Date -Format "yyyyMMdd-HHmmss")))
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
if ($ReleaseName -notmatch '^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$') {
    throw "Invalid release name."
}
$release = Join-Path $root "dist\$ReleaseName"
if (Test-Path -LiteralPath $release) {
    throw "Release directory already exists; use another name: $release"
}

$py = ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host "未找到 .venv，正在创建并安装依赖..."
    uv venv .venv --python 3.12
    if ($LASTEXITCODE -ne 0) { throw "Could not create the Python environment." }
    uv pip install --python .venv\Scripts\python.exe `
        PySide6 rapidocr-onnxruntime openpyxl pypdfium2 pillow pyinstaller defusedxml
    if ($LASTEXITCODE -ne 0) { throw "Could not install the application dependencies." }
}

& $py -c "import openpyxl; assert openpyxl.DEFUSEDXML"
if ($LASTEXITCODE -ne 0) { throw "Install defusedxml in .venv before building." }

New-Item -ItemType Directory -Path (Join-Path $root "dist") -Force | Out-Null
New-Item -ItemType Directory -Path $release | Out-Null
& $py -m PyInstaller --distpath $release build\invoice_tool.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 打包失败" }

# The spec emits exactly one application directory.
$dist = @(Get-ChildItem -LiteralPath $release -Directory)
if ($dist.Count -ne 1) { throw "Expected one application directory under $release." }
$dist = $dist[0]
$manual = Get-ChildItem -LiteralPath $root -Filter "*.html" -File
if ($manual) {
    $manual | Copy-Item -Destination $dist.FullName
    Copy-Item -LiteralPath (Join-Path $root "docs") -Destination $dist.FullName -Recurse
}

Write-Host ""
Write-Host ("打包完成：" + $dist.FullName)
Write-Host "将该文件夹整体拷贝到任意 Windows 电脑，双击其中的 exe 即可运行（无需安装任何环境）。"
