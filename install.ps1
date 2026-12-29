$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed (see messages above)." } }

$python = $null
foreach ($name in 'py', 'python') {
    if (Get-Command $name -ErrorAction SilentlyContinue) {
        & $name -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) { $python = $name; break }
    }
}
if (-not $python) {
    throw "Python 3.10 or newer is needed. Get it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then run install.bat again."
}

Write-Host "Setting up build environment..." -ForegroundColor Green
& $python -m venv .venv; Check "Creating the environment"
$venv = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
& $venv -m pip install --quiet --upgrade pip
& $venv -m pip install --quiet -r requirements.txt pyinstaller; Check "Installing packages"

Write-Host "Building spleek (a few minutes)..." -ForegroundColor Green
& $venv make_icon.py; Check "Creating the icon"
& $venv -m PyInstaller --noconfirm --clean --windowed --name spleek --icon spleek.ico --log-level WARN run.pyw; Check "Building"

$target = Join-Path $env:LOCALAPPDATA 'Programs\spleek'
Get-Process spleek -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Seconds 1
if (Test-Path $target) { Remove-Item $target -Recurse -Force }
New-Item -ItemType Directory -Force -Path $target | Out-Null
Copy-Item 'dist\spleek\*' $target -Recurse
Copy-Item 'uninstall.ps1' $target

$exe = Join-Path $target 'spleek.exe'
$shell = New-Object -ComObject WScript.Shell
foreach ($folder in [Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('Desktop')) {
    $link = $shell.CreateShortcut((Join-Path $folder 'spleek.lnk'))
    $link.TargetPath = $exe
    $link.WorkingDirectory = $target
    $link.Save()
}

Write-Host "Installed. Starting spleek..." -ForegroundColor Green
Start-Process $exe
