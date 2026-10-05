#!/usr/bin/env python3
"""Analyze X-Boot C with the target's real build flags; never contact a device."""
import argparse
import json
from pathlib import Path
import shlex
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("op8", "qemu"), default="op8")
    args = parser.parse_args()
    build = ROOT / "build" / args.target
    command_file = build / "cmd/.xboot.o.cmd"
    if not command_file.is_file():
        raise ValueError(f"run make {args.target} before static analysis")
    line = command_file.read_text().splitlines()[0]
    command = shlex.split(line.split(":=", 1)[1])
    command = [arg for arg in command if not arg.startswith("-Wp,-MD,")]
    out = ROOT / "artifacts/static-review"
    out.mkdir(parents=True, exist_ok=True)
    command[command.index("-o") + 1] = str(out / f"{args.target}-analyzed.o")
    command[-1] = str(ROOT / "src/xboot.c")
    command += ["-fanalyzer", "-Werror", "-Warray-bounds=2", "-Wstringop-overflow=2",
                "-Wmaybe-uninitialized"]
    (out / f"{args.target}-analyzer-command.json").write_text(json.dumps(command, indent=2) + "\n")
    log_path = out / f"{args.target}-gcc-analyzer.log"
    with log_path.open("w") as log:
        result = subprocess.run(command, cwd=build, stdout=log, stderr=subprocess.STDOUT)
    print(log_path.read_text(), end="")
    result.check_returncode()
    print(f"{args.target}: GCC -fanalyzer / warnings as errors passed")


if __name__ == "__main__":
    main()
