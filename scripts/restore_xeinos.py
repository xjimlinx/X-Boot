#!/usr/bin/env python3
"""Restore the reviewed current-board XeinOS snapshot; never erase or reboot."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
from op8_device import serial as _device_serial
SERIAL = _device_serial()
TARGETS = ("super", "boot_a", "dtbo_a", "recovery_a", "vbmeta_system_a", "vbmeta_a")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    plan = json.loads((ROOT / "artifacts/op8-xeinos/restore-plan.json").read_text())
    assert tuple(p["partition"] for p in plan["partitions"]) == TARGETS
    assert all(p["verified_now"] and Path(p["path"]).stat().st_size == p["bytes"]
               for p in plan["partitions"])
    commands = [["fastboot", "-s", SERIAL, "flash", p["partition"], p["path"]]
                for p in plan["partitions"]]
    if not args.apply:
        print(json.dumps({"commands": commands, "erases": [], "automatic_reboot": False}, indent=2))
        return
    out = ROOT / "artifacts/device-trial-20261004" / time.strftime("restore-xeinos-%H%M%S")
    out.mkdir(parents=True)
    result = {"user_authorization": "Restore XeinOS, then test complete startup",
              "success": False, "steps": [], "userdata_erased": False,
              "persist_modified": False, "automatic_reboot": False}
    def var(key):
        r = subprocess.run(["fastboot", "-s", SERIAL, "getvar", key],
                           capture_output=True, text=True, timeout=5)
        m = re.search(re.escape(key) + r":\s*(\S+)", r.stdout + r.stderr)
        if r.returncode or not m:
            raise RuntimeError("Unable to confirm " + key)
        return m[1].lower()
    try:
        assert var("is-userspace") == "no" and var("current-slot") == "a"
        assert var("unlocked") == "yes"
        assert int(var("partition-size:super"), 0) == plan["partitions"][0]["bytes"]
        for command in commands:
            name = command[4]
            print("Restoring " + name, flush=True)
            started = time.time()
            r = subprocess.run(command, capture_output=True, text=True,
                               timeout=1800 if name == "super" else 180)
            (out / (name + ".log")).write_text(r.stdout + r.stderr)
            result["steps"].append({"partition": name, "return_code": r.returncode,
                                    "seconds": round(time.time() - started, 1)})
            print(r.stdout + r.stderr, flush=True)
            if r.returncode:
                raise RuntimeError("Flash failed: " + name)
        result["success"] = True
    except BaseException as exc:
        result["error"] = repr(exc)
        raise
    finally:
        (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
        print("Result: " + str(out / "result.json"), flush=True)


if __name__ == "__main__":
    main()
