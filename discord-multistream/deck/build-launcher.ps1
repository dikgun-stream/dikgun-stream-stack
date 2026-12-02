# Builds deck\Squad-Stream.exe from SquadLauncher.cs (in-box compiler, no SDK).
$ErrorActionPreference = 'Stop'
$deck = Split-Path -Parent $MyInvocation.MyCommand.Path
$src = Join-Path $deck 'SquadLauncher.cs'
$exe = Join-Path $deck 'Squad-Stream.exe'
Add-Type -TypeDefinition (Get-Content $src -Raw) `
    -OutputAssembly $exe `
    -OutputType WindowsApplication `
    -ReferencedAssemblies 'System.dll','System.Core.dll'
Write-Host "  built $exe"
