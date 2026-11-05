#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Resolve the target device serial without committing a device identifier.

Require ``OP8_SERIAL`` explicitly. Never select the only/first attached phone:
another phone may be connected while the intended OP8 is absent.
"""
import os


def serial():
    value = os.environ.get("OP8_SERIAL")
    if value and value.isascii() and not any(c.isspace() for c in value):
        return value
    raise SystemExit(
        "Set OP8_SERIAL to the intended OP8 USB serial; automatic device selection is disabled")
