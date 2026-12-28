#Requires -Version 5.1
[CmdletBinding(SupportsShouldProcess=$true)]
param([string]$Prefix = (Join-Path $HOME '.local'))
$ErrorActionPreference='Stop'
$Prefix=[IO.Path]::GetFullPath($Prefix)
$CoderHome=Join-Path $Prefix 'share\coder'
$Bin=Join-Path $Prefix 'bin'
$Receipt=Join-Path $CoderHome 'installed.json'
if(!(Test-Path -LiteralPath $Receipt)){throw 'No Coder installation receipt for this prefix.'}
$Installed=Get-Content -LiteralPath $Receipt -Raw -Encoding UTF8 | ConvertFrom-Json
$Allowed=@((Join-Path $Bin 'coder.ps1'),(Join-Path $Bin 'coder.cmd'),(Join-Path $CoderHome 'launch.cjs'))
foreach($root in @([Environment]::GetFolderPath('DesktopDirectory'),[Environment]::GetFolderPath('Programs'))){
    if($root){
        $Allowed+=Join-Path $root 'Coder.lnk'
        $Allowed+=Join-Path $root 'Coder CLI.lnk'
    }
}
foreach($item in $Installed.entries){
    if($item.path -notin $Allowed){throw 'Unexpected entry in the installation receipt.'}
    if(!(Test-Path -LiteralPath $item.path -PathType Leaf)){continue}
    $actual=(Resolve-Path -LiteralPath $item.path).ProviderPath
    $hash=[Security.Cryptography.SHA256]::Create()
    $stream=[IO.File]::OpenRead($actual)
    try{$sum=[BitConverter]::ToString($hash.ComputeHash($stream)).Replace('-','')}finally{$hash.Dispose();$stream.Dispose()}
    if($actual -ne $item.path -or $sum -ne $item.sha256){
        Write-Warning "Skipping changed file $($item.path)"
        continue
    }
    if($PSCmdlet.ShouldProcess($actual,'Remove the Coder launcher')){Remove-Item -LiteralPath $actual}
}
if($Installed.addedPath -and !(Get-ChildItem -LiteralPath $Bin -Force | Select-Object -First 1)){
    $Old=[string][Environment]::GetEnvironmentVariable('Path','User')
    $Filtered=($Old.Split(';') | Where-Object {$_ -ne $Bin}) -join ';'
    if($PSCmdlet.ShouldProcess($Bin,'Remove the empty Coder directory from user PATH')){
        [Environment]::SetEnvironmentVariable('Path',$Filtered,'User')
    }
}
Write-Host "Kept application files, local settings, sessions and reports under $CoderHome"
