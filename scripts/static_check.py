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
    parser.add_argument("--build", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--sources", nargs="+", choices=("xboot", "xboot_storage", "xboot_state", "xboot_settings", "xboot_menu", "xboot_menu_canvas", "xboot_keys"),
                        default=["xboot", "xboot_settings", "xboot_menu", "xboot_menu_canvas"])
    args = parser.parse_args()
    build = (args.build or ROOT / "build" / args.target).resolve()
    out = (args.output or ROOT / "artifacts/static-review").resolve()
    if not build.is_relative_to(ROOT) or not out.is_relative_to(ROOT):
        raise ValueError("analysis paths must stay inside X-Boot")
    out.mkdir(parents=True, exist_ok=True)
    for source in args.sources:
        command_file = build / f"cmd/.{source}.o.cmd"
        if not command_file.is_file():
            raise ValueError(f"run the {args.target} build before static analysis")
        line = command_file.read_text().splitlines()[0]
        command = shlex.split(line.split(":=", 1)[1])
        command = [arg for arg in command if not arg.startswith("-Wp,-MD,")]
        prefix = args.target if source == "xboot" else f"{args.target}-{source}"
        command[command.index("-o") + 1] = str(out / f"{prefix}-analyzed.o")
        command[-1] = str(ROOT / "src" / f"{source}.c")
        command += ["-fanalyzer", "-Werror", "-Warray-bounds=2", "-Wstringop-overflow=2",
                    "-Wmaybe-uninitialized"]
        (out / f"{prefix}-analyzer-command.json").write_text(json.dumps(command, indent=2) + "\n")
        log_path = out / f"{prefix}-gcc-analyzer.log"
        with log_path.open("w") as log:
            result = subprocess.run(command, cwd=build, stdout=log, stderr=subprocess.STDOUT)
        print(log_path.read_text(), end="")
        result.check_returncode()
        print(f"{args.target}/{source}: GCC -fanalyzer / warnings as errors passed")


if __name__ == "__main__":
    main()
