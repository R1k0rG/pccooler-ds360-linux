#!/usr/bin/env python3
"""PCCooler DS360 display daemon."""
import glob
import os
import sys
import time

import hid

VID = 0x2E3C
PID = 0x0A15

INTERVAL = 0.5      # seconds between display updates
SLOW = 1.0          # log if a gap between updates is longer than this
HOT = 80            # log when the CPU reaches this temperature


def read_text(path: str) -> str:
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def find_cpu_sensor() -> str:
    """Find the CPU temperature file once, without touching other sensors."""
    for chip in ("k10temp", "zenpower", "coretemp"):
        for hwmon in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
            if read_text(f"{hwmon}/name") != chip:
                continue
            inputs = sorted(glob.glob(f"{hwmon}/temp*_input"))
            labels = {read_text(p.replace("_input", "_label")): p for p in inputs}
            for label in ("Tctl", "Tdie", "Package id 0"):
                if label in labels:
                    return labels[label]
            if inputs:
                return inputs[0]
    for zone in glob.glob("/sys/class/thermal/thermal_zone*"):
        if read_text(f"{zone}/type") == "x86_pkg_temp":
            return f"{zone}/temp"
    raise RuntimeError("CPU temperature sensor not found")


def build_report(temp: int) -> bytes:
    buf = [0] * 64
    buf[0] = 0x20  # Report ID
    buf[1] = 0x01  # Mode: CPU
    buf[2] = 0x01  # Power: ON
    buf[3] = 0x00  # Unit: Celsius
    buf[6] = buf[7] = max(0, min(temp, 255))
    return bytes(buf)


def main():
    sensor = find_cpu_sensor()
    print(f"CPU sensor: {sensor}", flush=True)

    d = hid.device()
    d.open(VID, PID)
    temp = 40
    was_hot = False
    last = next_tick = time.monotonic()
    try:
        while True:
            raw = read_text(sensor)
            if raw:  # keep the previous value if a read fails
                temp = int(raw) // 1000

            if d.write(build_report(temp)) < 0:
                raise OSError("HID write failed")
            d.read(64, timeout_ms=50)

            now = time.monotonic()
            if now - last > SLOW:
                print(f"Slow update: {now - last:.2f} s", flush=True)
            last = now
            if (temp >= HOT) != was_hot:
                was_hot = temp >= HOT
                print(f"CPU {temp} C ({'hot' if was_hot else 'normal'})", flush=True)

            next_tick = max(next_tick + INTERVAL, now)
            time.sleep(max(0, next_tick - time.monotonic()))
    except KeyboardInterrupt:
        pass
    finally:
        d.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # systemd restarts the service
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
