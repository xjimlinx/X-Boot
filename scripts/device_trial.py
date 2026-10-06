#!/usr/bin/env python3
"""Authorized temporary phone trial, with reconnect retries; no flash or erase.

Only use for a separately authorized device test. Artifacts stay in X-Boot.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
from op8_device import serial as _device_serial
SERIAL = _device_serial()


def run(tool, *args, timeout=5):
    try:
        return subprocess.run([tool, "-s", SERIAL, *args], capture_output=True,
                              text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("entry", choices=("baseline", "menu"))
    parser.add_argument("--observe-seconds", type=int, default=150)
    args = parser.parse_args()
    image = ROOT / "artifacts/op8-xeinos-silent" / (
        "xeinos-baseline-silent.img" if args.entry == "baseline"
        else "xboot-op8-experimental.img")
    out = ROOT / "artifacts/device-trial-20261004" / time.strftime(args.entry + "-%H%M%S")
    out.mkdir(parents=True)
    result = {"serial": SERIAL, "entry": args.entry, "temporary_boot": True,
              "flash_performed": False, "erase_performed": False,
              "image_sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
              "observations": [], "boot_completed": False}
    try:
        print("Waiting for bootloader (up to 45 seconds)", flush=True)
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            mode = run("fastboot", "getvar", "is-userspace", timeout=3)
            if mode is not None and mode.returncode == 0 and "is-userspace: no" in mode.stderr:
                break
            time.sleep(1)
        else:
            raise RuntimeError("Bootloader unavailable after reconnect retries")
        sent = run("fastboot", "boot", str(image), timeout=30)
        if sent is None:
            raise RuntimeError("Temporary boot command timed out; do not automatically retry")
        (out / "fastboot.log").write_text(sent.stdout + sent.stderr)
        print(sent.stdout + sent.stderr, flush=True)
        if sent.returncode:
            raise RuntimeError("Temporary boot command failed")
        start = time.monotonic()
        while time.monotonic() - start < args.observe_seconds:
            time.sleep(2)
            state = run("adb", "shell", "getprop ro.hardware.audio.primary; "
                        "getprop sys.boot_completed; getprop ro.bootmode; "
                        "getprop ro.build.display.id; getprop ro.build.version.sdk; "
                        "getprop ro.boot.xboot", timeout=3)
            if state is None or state.returncode:
                continue
            values = state.stdout.splitlines()
            elapsed = round(time.monotonic() - start, 1)
            result["observations"].append({"seconds": elapsed, "properties": values})
            print(f"ADB at {elapsed}s: " + repr(values), flush=True)
            if values and values[0] == "default":
                run("adb", "shell", "settings put system sound_effects_enabled 0; "
                    "settings put global charging_sounds_enabled 0; "
                    "settings put system lockscreen_sounds_enabled 0")
            if len(values) > 1 and values[1] == "1":
                result["boot_completed"] = True
                result["silent_primary_confirmed"] = values[0] == "default"
                if args.entry == "menu":
                    result["direct_handoff_confirmed"] = len(values) > 5 and values[5] == "1"
                    result["possible_fallback_to_original_boot"] = not result["direct_handoff_confirmed"]
                break
            if len(values) > 2 and values[2] == "recovery":
                result["returned_to_recovery"] = True
                break
    except BaseException as error:
        result["error"] = repr(error)
        raise
    finally:
        (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
        print("Result: " + str(out / "result.json"), flush=True)


if __name__ == "__main__":
    main()
