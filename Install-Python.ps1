#Requires -Version 5.1
[CmdletBinding()]
param(
    [string]$Prefix = (Join-Path $HOME '.local'),
    [string]$Python = '',
    [switch]$PythonOnly,
    [switch]$SkipShortcuts
)
$ErrorActionPreference = 'Stop'
$SourceRoot = [IO.Path]::GetFullPath($PSScriptRoot)
$Prefix = [IO.Path]::GetFullPath($Prefix)
$AppRoot = Join-Path $Prefix 'share\coder\native'
$EnvironmentPath = Join-Path $AppRoot 'desktop'
$PythonExe = Join-Path $EnvironmentPath 'Scripts\python.exe'
$PythonWindow = Join-Path $EnvironmentPath 'Scripts\pythonw.exe'
$Bin = Join-Path $Prefix 'bin'
$UvCommand = Get-Command uv.exe -ErrorAction SilentlyContinue
if (!(Test-Path -LiteralPath (Join-Path $SourceRoot 'src\coder\gui\window.py'))) {
    throw 'Run this installer from a complete Coder source distribution.'
}
function Invoke-CoderTool {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Coder setup failed ($LASTEXITCODE)." }
}
New-Item -ItemType Directory -Path $AppRoot,$Bin -Force | Out-Null
if (!(Test-Path -LiteralPath $PythonExe)) {
    if ($UvCommand) {
        if (!$Python) { $Python = '3.12' }
        Invoke-CoderTool $UvCommand.Source @('venv','--python',$Python,$EnvironmentPath)
    } else {
        if (!$Python) { $Python = 'python.exe' }
        Invoke-CoderTool $Python @('-I','-m','venv',$EnvironmentPath)
    }
}
$Spec = if ($PythonOnly) { "$SourceRoot[desktop]" } else { "$SourceRoot[native,desktop]" }
if ($UvCommand) {
    Invoke-CoderTool $UvCommand.Source @('pip','install','--python',$PythonExe,'--reinstall-package','coder-workbench',$Spec)
} else {
    Invoke-CoderTool $PythonExe @('-I','-m','pip','install','--upgrade',$Spec)
}
if (!$PythonOnly) {
    Invoke-CoderTool $PythonExe @('-I','-X','utf8','-m','coder.build_native')
}
$Register = 'import sys; from coder.config import save_settings; from coder.gui import Window; save_settings(source=sys.argv[1])'
Invoke-CoderTool $PythonExe @('-I','-c',$Register,$SourceRoot)
Invoke-CoderTool $PythonExe @('-I','-m','coder','--version')
$Launcher = Join-Path $Bin 'coder-py.cmd'
$Marker = ':: Coder Python launcher'
if ((Test-Path -LiteralPath $Launcher) -and (Get-Content -LiteralPath $Launcher -First 1) -ne $Marker) {
    throw "Another launcher already uses $Launcher. Run the Python executable directly."
}
$Body = "$Marker`r`n@echo off`r`n`"$PythonExe`" -I -X utf8 -m coder %*`r`nexit /b %errorlevel%`r`n"
[IO.File]::WriteAllText($Launcher,$Body,[Text.Encoding]::Default)
if (!$SkipShortcuts) {
    $Desktop = [Environment]::GetFolderPath('DesktopDirectory')
    $Programs = [Environment]::GetFolderPath('Programs')
    $Shell = New-Object -ComObject WScript.Shell
    $Icon = Join-Path $SourceRoot 'src\coder\resources\coder.ico'
    foreach ($Folder in @($Desktop,$Programs)) {
        if (!$Folder -or !(Test-Path -LiteralPath $Folder)) { continue }
        foreach ($Interface in @('gui','chat')) {
            $Name = if ($Interface -eq 'gui') { 'Coder Python.lnk' } else { 'Coder Python CLI.lnk' }
            $Path = Join-Path $Folder $Name
            $Link = $Shell.CreateShortcut($Path)
            if ((Test-Path -LiteralPath $Path) -and $Link.Description -ne 'Coder native Python workbench') {
                Write-Warning "Existing shortcut preserved: $Path"
                continue
            }
            $Link.TargetPath = if ($Interface -eq 'gui') { $PythonWindow } else { $PythonExe }
            $Link.Arguments = if ($Interface -eq 'gui') { '-I -X utf8 -m coder gui --last' } else { '-I -X utf8 -m coder chat --last' }
            $Link.Description = 'Coder native Python workbench'
            $Link.IconLocation = "$Icon,0"
            $Link.WorkingDirectory = $AppRoot
            $Link.Save()
        }
    }
}
Write-Host "Desktop: $PythonWindow -I -m coder gui --last"
Write-Host "CLI:     $Launcher"
