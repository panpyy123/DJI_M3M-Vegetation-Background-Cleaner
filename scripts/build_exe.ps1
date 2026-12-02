# 构建 VegExtract 免安装 exe（onedir）
# 输出：dist\VegExtract\VegExtract.exe
$ErrorActionPreference = "Stop"
$Root = Split-Path $PSScriptRoot -Parent
Push-Location $Root
try {
    $VenvPy = Join-Path $Root ".venv\Scripts\python.exe"
    if (Test-Path $VenvPy) {
        $Py = $VenvPy
    } elseif (Test-Path "C:\ProgramData\anaconda3\python.exe") {
        $Py = "C:\ProgramData\anaconda3\python.exe"
    } else {
        $Py = "python"
    }
    Write-Host "使用 Python: $Py"

    Write-Host "[1/3] 生成图标 ..."
    & $Py scripts\make_icon.py

    Write-Host "[2/3] PyInstaller 打包（体积较大，需数分钟）..."
    & $Py -m PyInstaller --noconfirm --clean VegExtract.spec

    Write-Host "[3/3] 完成！输出目录："
    Get-Item (Join-Path $Root "dist\VegExtract\VegExtract.exe") | Select-Object FullName, Length
}
finally {
    Pop-Location
}
