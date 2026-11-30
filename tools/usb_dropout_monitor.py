"""Log USB device status changes with timestamps so a mouse dropout names itself.

Polls the PnP device list (fast enough for dropouts that Windows logs at default
verbosity) and appends any change: which device, from/to what status, and when.
"""
import datetime, json, subprocess, time, os

OUT = os.path.join(os.environ["TEMP"], "usb_dropouts.log")
PS = ("Get-PnpDevice -Class USB,Mouse,HIDClass,AudioEndpoint,Media -ErrorAction SilentlyContinue | "
      "Select-Object InstanceId,Status,FriendlyName | ConvertTo-Json -Compress")

def snapshot() -> dict:
    try:
        raw = subprocess.run(["powershell", "-NoProfile", "-Command", PS],
                             capture_output=True, text=True, timeout=25).stdout.strip()
        data = json.loads(raw) if raw else []
        if isinstance(data, dict):
            data = [data]
        return {d["InstanceId"]: (d.get("Status") or "?", d.get("FriendlyName") or "") for d in data}
    except Exception as exc:
        return {"__error__": (str(exc)[:80], "")}

def log(msg: str) -> None:
    stamp = datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]
    with open(OUT, "a", encoding="utf-8") as f:
        f.write(f"{stamp} {msg}\n")

prev = snapshot()
log(f"=== monitor started, {len(prev)} device(s) tracked ===")
print(f"tracking {len(prev)} devices -> {OUT}", flush=True)
while True:
    time.sleep(0.7)
    cur = snapshot()
    for dev, state in cur.items():
        if dev == "__error__":
            continue
        if dev not in prev:
            log(f"ADDED   {state[0]:7} {state[1][:60]}  [{dev[:60]}]")
        elif prev[dev][0] != state[0]:
            log(f"CHANGED {prev[dev][0]} -> {state[0]:7} {state[1][:60]}")
    for dev, state in prev.items():
        if dev not in cur:
            log(f"GONE    {state[0]:7} {state[1][:60]}  [{dev[:60]}]")
    prev = cur
