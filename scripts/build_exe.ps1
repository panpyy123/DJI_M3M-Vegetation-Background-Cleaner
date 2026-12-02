# 构建 VegExtract 免安装 exe（onedir），并按版本号归档为独立可运行文件夹
# 输出：VegExtract-v<版本号>\VegExtract.exe（同时保留 dist\VegExtract\VegExtract.exe）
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
    $Version = (& $Py -c "import tifclean; print(tifclean.__version__)").Trim()
    if (-not $Version) { throw "无法读取 tifclean.__version__" }
    $VersionDir = Join-Path $Root "VegExtract-v$Version"
    Write-Host "使用 Python: $Py | 版本: v$Version"

    Write-Host "[1/4] 生成图标 ..."
    & $Py scripts\make_icon.py

    Write-Host "[2/4] PyInstaller 打包（体积较大，需数分钟）..."
    & $Py -m PyInstaller --noconfirm --clean VegExtract.spec

    Write-Host "[3/4] 生成版本独立可运行目录: $VersionDir ..."
    if (Test-Path $VersionDir) { Remove-Item -Recurse -Force $VersionDir }
    Copy-Item -Recurse -Force (Join-Path $Root "dist\VegExtract") $VersionDir

    if (Test-Path (Join-Path $Root "build")) {
        Remove-Item -Recurse -Force (Join-Path $Root "build")
    }

    Write-Host "[4/4] 完成！版本目录可执行文件："
    Get-Item (Join-Path $VersionDir "VegExtract.exe") | Select-Object FullName, Length
}
finally {
    Pop-Location
}
