# 构建 VegExtract 免安装 exe（onedir）
# 输出：dist\VegExtract\VegExtract.exe
$ErrorActionPreference = "Stop"
$Root = Split-Path $PSScriptRoot -Parent
Push-Location $Root
try {
    Write-Host "[1/3] 生成图标 ..."
    & .\.venv\Scripts\python.exe scripts\make_icon.py

    Write-Host "[2/3] PyInstaller 打包（体积较大，需数分钟）..."
    & .\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean VegExtract.spec

    Write-Host "[3/3] 完成！输出目录："
    Get-Item (Join-Path $Root "dist\VegExtract\VegExtract.exe") | Select-Object FullName, Length
}
finally {
    Pop-Location
}
