#Requires -Version 5.1
[CmdletBinding()]
param(
    [string]$EnginePath,
    [string]$Prefix = (Join-Path $HOME '.local'),
    [switch]$Offline,
    [switch]$NoShortcuts,
    [switch]$NoPath
)
$ErrorActionPreference='Stop'
$Prefix=[IO.Path]::GetFullPath($Prefix)
$CoderHome=Join-Path $Prefix 'share\coder'
$Bin=Join-Path $Prefix 'bin'
$NodeExe=(Get-Command node.exe -ErrorAction Stop).Source
$NpmExe=(Get-Command npm.cmd -ErrorAction Stop).Source
if(([version](& $NodeExe -p 'process.versions.node')).Major -lt 22){throw 'Node.js 22 or newer is required.'}
$Utf8=[Text.UTF8Encoding]::new($false)
$Utf8Bom=[Text.UTF8Encoding]::new($true)
$Receipt=Join-Path $CoderHome 'installed.json'
$Current=$null
if(Test-Path -LiteralPath $Receipt){$Current=Get-Content -LiteralPath $Receipt -Raw -Encoding UTF8 | ConvertFrom-Json}
$CmdPath=Join-Path $Bin 'coder.cmd'
$ScriptPath=Join-Path $Bin 'coder.ps1'
$LaunchPath=Join-Path $CoderHome 'launch.cjs'
$Links=@()
if(!$NoShortcuts){
    foreach($root in @([Environment]::GetFolderPath('DesktopDirectory'),[Environment]::GetFolderPath('Programs'))){
        if($root){
            $Links+=Join-Path $root 'Coder.lnk'
            $Links+=Join-Path $root 'Coder CLI.lnk'
        }
    }
}
foreach($file in @($CmdPath,$ScriptPath,$LaunchPath)+$Links){
    if(Test-Path -LiteralPath $file){
        $owned=$Current.entries | Where-Object {$_.path -eq $file -and $_.sha256 -eq (Get-FileHash -LiteralPath $file).Hash}
        if(!$owned){throw "Refusing to replace an unrelated file: $file"}
    }
}
if(!$NoPath){
    foreach($command in @(Get-Command coder -All -ErrorAction SilentlyContinue)){
        if($command.Source -notin @($CmdPath,$ScriptPath)){throw 'The name coder is already in use. Use a separate -Prefix with -NoPath -NoShortcuts.'}
    }
}
foreach($path in @($Bin,$CoderHome)){[void][IO.Directory]::CreateDirectory($path)}
$Settings=Join-Path $CoderHome 'settings.json'
if(!$EnginePath -and (Test-Path -LiteralPath $Settings)){
    $EnginePath=(Get-Content -LiteralPath $Settings -Raw -Encoding UTF8|ConvertFrom-Json).engine
}
if(!$EnginePath -and $env:CODER_ENGINE){$EnginePath=$env:CODER_ENGINE}
if(!$EnginePath){
    $existing=Get-Command opencode.exe -ErrorAction SilentlyContinue
    if($existing){$EnginePath=$existing.Source}
}
if(!$EnginePath){
    if((& $NodeExe -p 'process.arch') -ne 'x64'){throw 'Pass -EnginePath with a native OpenCode executable on this architecture.'}
    $EngineDir=Join-Path $CoderHome 'engine\2.6.7'
    $EnginePath=Join-Path $EngineDir 'opencode.exe'
    if(!(Test-Path -LiteralPath $EnginePath)){
        if($Offline){throw 'Offline installation needs -EnginePath.'}
        [void][IO.Directory]::CreateDirectory($EngineDir)
        $archive=Join-Path $EngineDir ('opencode-'+[guid]::NewGuid().ToString('N')+'.tgz')
        try{
            $url='https://registry.npmjs.org/@opencode/cli-windows-x64/-/cli-windows-x64-2.6.7.tgz'
            Write-Host 'Downloading the pinned OpenCode 2.6.7 engine...'
            $ProgressPreference='SilentlyContinue'
            Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $archive
            $expected='GcyU7j+4Q8SWX3unm+/15bhkp2e82zMCCzvdGmG5zKze8OoqFB4UDuElAtQDwLVEPezRTOd1kTsw5kGzkyQsFg=='
            $stream=[IO.File]::OpenRead($archive)
            $hash=[Security.Cryptography.SHA512]::Create()
            try{$actual=[Convert]::ToBase64String($hash.ComputeHash($stream))}finally{$hash.Dispose();$stream.Dispose()}
            if($actual -cne $expected){throw 'OpenCode archive checksum mismatch.'}
            & tar.exe -xzf $archive -C $EngineDir --strip-components 2 package/bin/opencode.exe
            if($LASTEXITCODE){throw 'Could not extract the OpenCode binary.'}
        }finally{if(Test-Path -LiteralPath $archive){Remove-Item -LiteralPath $archive}}
    }
}
$EnginePath=(Resolve-Path -LiteralPath $EnginePath).ProviderPath
if([IO.Path]::GetExtension($EnginePath) -ne '.exe'){throw 'Pass a native opencode.exe path.'}
$version=(& $EnginePath --version | Out-String).Trim()
if($LASTEXITCODE -or !$version){throw 'Unable to start OpenCode.'}
if($version -notmatch '(^|v|\s)2\.6\.7\b'){Write-Warning "Tested with OpenCode 2.6.7. Found $version."}

$Manifest=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'package.json') -Raw -Encoding UTF8|ConvertFrom-Json
$Id=$Manifest.version+'-'+[guid]::NewGuid().ToString('N').Substring(0,10)
$App=Join-Path $CoderHome ('versions\'+$Id)
[void][IO.Directory]::CreateDirectory($App)
foreach($name in @('package.json','package-lock.json','bin','lib','web','assets','examples','docs','CONTRIBUTING.md','LICENSE','THIRD_PARTY.md','README.md','README.zh-CN.md')){
    $source=Join-Path $PSScriptRoot $name
    if(Test-Path -LiteralPath $source){Copy-Item -LiteralPath $source -Destination $App -Recurse}
}
$npmArgs=@('ci','--ignore-scripts','--no-audit','--no-fund','--omit=dev','--registry=https://registry.npmjs.org/')
if($Offline){$npmArgs+='--offline'}
Push-Location -LiteralPath $App
try{
    & $NpmExe @npmArgs
    if($LASTEXITCODE){throw 'Dependency installation failed. Inspect the npm error above.'}
    & $NodeExe -e "require('./lib/server.cjs');require('diff');require('@vscode/tree-sitter-wasm')"
    if($LASTEXITCODE){throw 'Coder module check failed.'}
}finally{Pop-Location}
$Entry=Join-Path $App 'bin\coder.cjs'
$launch=@'
'use strict'
const fs=require('node:fs'),path=require('node:path')
const record=JSON.parse(fs.readFileSync(path.join(__dirname,'installed.json'),'utf8'))
process.env.CODER_HOME=__dirname
process.env.CODER_ENGINE=process.env.CODER_ENGINE||record.engine
const cli=require(record.entry)
cli.main(process.argv.slice(2)).catch(e=>{
  console.error('Coder · '+require(path.join(path.dirname(record.entry),'../lib/acp.cjs')).errorText(e))
  process.exitCode=1
})
'@
$wrapper="@echo off`r`n`"$NodeExe`" `"$LaunchPath`" %*`r`nexit /b %errorlevel%`r`n"
$psWrapper="& '"+$NodeExe.Replace("'","''")+"' '"+$LaunchPath.Replace("'","''")+"' @args`r`nexit `$LASTEXITCODE`r`n"
[IO.File]::WriteAllText($LaunchPath,$launch,$Utf8)
[IO.File]::WriteAllText($CmdPath,$wrapper,[Text.Encoding]::Default)
[IO.File]::WriteAllText($ScriptPath,$psWrapper,$Utf8Bom)
if($Links.Count){
    $Shell=New-Object -ComObject WScript.Shell
    foreach($file in $Links){
        $link=$Shell.CreateShortcut($file)
        if($file.EndsWith('Coder CLI.lnk')){
            $link.TargetPath=$NodeExe
            $link.Arguments='"'+$LaunchPath+'" --last'
            $link.WindowStyle=1
            $link.Description='Coder CLI - Open the most recent project'
        }else{
            $link.TargetPath=Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
            $link.Arguments='-NoLogo -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "'+$ScriptPath+'" gui --last'
            $link.WindowStyle=7
            $link.Description='Coder - Open the graphical workbench'
        }
        $link.WorkingDirectory=$HOME
        $link.IconLocation=(Join-Path $App 'assets\coder.ico')+',0'
        $link.Save()
    }
}
$addedPath=$false
if(!$NoPath){
    $existingPath=[string][Environment]::GetEnvironmentVariable('Path','User')
    if($Bin -notin $existingPath.Split(';')){
        [Environment]::SetEnvironmentVariable('Path',($existingPath.TrimEnd(';')+';'+$Bin).TrimStart(';'),'User')
        $addedPath=$true
    }
    if($Bin -notin $env:Path.Split(';')){$env:Path=$Bin+';'+$env:Path}
}
$entries=foreach($file in @($CmdPath,$ScriptPath,$LaunchPath)+$Links){
    [ordered]@{path=$file;sha256=(Get-FileHash -LiteralPath $file).Hash}
}
$record=[ordered]@{id=$Id;engine=$EnginePath;entry=$Entry;source=$PSScriptRoot;addedPath=($Current.addedPath -or $addedPath);entries=@($entries)}
$receiptTemp=$Receipt+'.'+[guid]::NewGuid().ToString('N')
[IO.File]::WriteAllText($receiptTemp,($record|ConvertTo-Json -Depth 6),$Utf8)
if(Test-Path -LiteralPath $Receipt){[IO.File]::Replace($receiptTemp,$Receipt,($Receipt+'.previous'))}else{[IO.File]::Move($receiptTemp,$Receipt)}
& $NodeExe $LaunchPath version
if($LASTEXITCODE){throw 'Coder launch check failed.'}
Write-Host "CLI  $ScriptPath"
Write-Host 'Start with coder setup, coder gui or coder in a project directory.'
