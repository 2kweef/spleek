Get-Process spleek -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Seconds 1
Remove-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name spleek -ErrorAction SilentlyContinue
foreach ($folder in [Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('Desktop')) {
    Remove-Item (Join-Path $folder 'spleek.lnk') -ErrorAction SilentlyContinue
}
Remove-Item (Join-Path $env:APPDATA 'spleek') -Recurse -Force -ErrorAction SilentlyContinue
Set-Location $env:TEMP
Remove-Item (Join-Path $env:LOCALAPPDATA 'Programs\spleek') -Recurse -Force
