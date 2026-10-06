#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Resolve the target device serial without committing a device identifier.

Order: the ``OP8_SERIAL`` environment variable, else the single device reported
by ``fastboot devices``. Callers keep their own safety guards on top.
"""
import os
import subprocess


def serial():
    value = os.environ.get("OP8_SERIAL")
    if value:
        return value
    try:
        out = subprocess.check_output(["fastboot", "devices"], text=True, timeout=5)
    except Exception:  # fastboot missing, no device, or timeout
        out = ""
    devices = [line.split()[0] for line in out.splitlines() if line.strip()]
    if len(devices) == 1:
        return devices[0]
    raise SystemExit(
        "No unique device: set OP8_SERIAL, or connect exactly one fastboot device")
