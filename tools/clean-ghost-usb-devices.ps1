# Remove stale "Unknown"/ghost USB device instances that pile up every time a
# receiver re-enumerates (17 receiver + 34 keyboard instances observed).
# Run elevated. Nothing physical is touched; Windows re-creates live devices on boot.
$ErrorActionPreference = 'Continue'
$ghosts = Get-PnpDevice -ErrorAction SilentlyContinue |
    Where-Object { $_.Status -eq 'Unknown' -and $_.InstanceId -match 'USB\\VID_' }
Write-Host "  ghost instances found: $($ghosts.Count)"
foreach ($g in $ghosts) {
    try {
        pnputil /remove-device "$($g.InstanceId)" 2>&1 | Out-Null
        Write-Host "  removed $($g.InstanceId)"
    } catch {
        Write-Host "  failed  $($g.InstanceId): $($_.Exception.Message.Split([char]10)[0])"
    }
}
Write-Host "  done - reboot to re-enumerate cleanly"
