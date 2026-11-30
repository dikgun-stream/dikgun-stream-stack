# Disable USB power management for the mouse receiver + USB root hubs.
# Run elevated (or via Streamer-Mode, which already elevates):
#   powershell -ExecutionPolicy Bypass -File tools\fix-usb-power.ps1
$ErrorActionPreference = 'Continue'
$changed = 0
Get-CimInstance -Namespace root\wmi -ClassName MSPower_DeviceEnable |
    Where-Object { $_.InstanceName -and ($_.InstanceName -match 'ROOT_HUB|VID_046D&PID_C54D|VID_046D&PID_C547|VID_046D&PID_C232') } |
    ForEach-Object {
        if ($_.Enable) {
            try {
                Set-CimInstance -InputObject $_ -Property @{ Enable = $false } -ErrorAction Stop
                Write-Host "  power-down disabled: $($_.InstanceName)"
                $changed++
            } catch {
                Write-Host "  FAILED $($_.InstanceName): $($_.Exception.Message.Split([char]10)[0])"
            }
        }
    }
# USB selective suspend off in the active power plan
powercfg /setacvalueindex SCHEME_CURRENT 2a737441-1930-4402-8d77-b2bebba308a3 48e6b7a6-50f5-4782-a5d4-53bb8f07e226 0 | Out-Null
powercfg /setdcvalueindex SCHEME_CURRENT 2a737441-1930-4402-8d77-b2bebba308a3 48e6b7a6-50f5-4782-a5d4-53bb8f07e226 0 | Out-Null
powercfg /setactive SCHEME_CURRENT
Write-Host "  usb selective suspend: off"
Write-Host "  done - $changed device(s) changed. Reboot for the hub settings to fully apply."
