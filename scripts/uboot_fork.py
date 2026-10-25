#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Create or reproduce a local X-Boot U-Boot fork. Host-only, no boot packaging.

snapshot exports the current X-Boot integration as Git commits and a patch series.
restore recreates that branch from the pinned upstream plus the exported series.
Both refuse to replace an existing checkout. All paths stay inside X-Boot.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from build import LOCK, ROOT, prepare


def run(*args, cwd=None, capture=False, log=None):
    result = subprocess.run(list(map(str, args)), cwd=cwd, check=True,
                            stdout=subprocess.PIPE if capture else log,
                            stderr=log, text=True)
    return result.stdout.strip() if capture else None


def inside(path):
    resolved = path.resolve()
    if resolved == ROOT or not resolved.is_relative_to(ROOT):
        raise ValueError("fork/export paths must be subdirectories inside X-Boot")
    return resolved


def clone(output):
    source = ROOT / "external/u-boot"
    if source.is_dir():
        actual = run("git", "rev-parse", "HEAD", cwd=source, capture=True)
        if actual != LOCK["commit"]:
            raise ValueError("upstream cache is not at the pinned commit")
        run("git", "clone", "--no-hardlinks", "--no-checkout", source, output)
    else:
        run("git", "clone", "--depth", "1", "--branch", LOCK["tag"],
            "--no-checkout", LOCK["url"], output)
    actual = run("git", "rev-parse", "HEAD", cwd=output, capture=True)
    if actual != LOCK["commit"]:
        raise ValueError("cloned upstream does not match the lock")
    run("git", "switch", "-c", "xboot/main", LOCK["commit"], cwd=output)
    run("git", "remote", "remove", "origin", cwd=output)
    run("git", "remote", "add", "upstream", LOCK["url"], cwd=output)
    # Automated integration snapshots do not impersonate an upstream author.
    run("git", "config", "user.name", "X-Boot integration", cwd=output)
    run("git", "config", "user.email", "xboot@localhost", cwd=output)


def commit(output, paths, title):
    run("git", "add", "--", *paths, cwd=output)
    run("git", "commit", "-m", title, cwd=output)


def defconfig(output, review, target):
    build = review / f"config-{target}"
    build.mkdir()
    log_path = review / f"config-{target}.log"
    with log_path.open("w") as log:
        def make(*targets):
            run("make", "-C", output, f"O={build}",
                "CROSS_COMPILE=aarch64-linux-gnu-", *targets, log=log)
        make("qcom_defconfig" if target == "op8" else "qemu_arm64_defconfig")
        fragment = ROOT / "configs" / ("instantnoodle.config" if target == "op8" else "qemu.config")
        run("bash", output / "scripts/kconfig/merge_config.sh", "-m", "-O", build,
            build / ".config", fragment, cwd=output, log=log)
        make("olddefconfig", "savedefconfig")
    dest = output / "configs" / f"xboot_{target}_defconfig"
    shutil.copyfile(build / "defconfig", dest)
    return str(dest.relative_to(output))


def snapshot(output, patches, review):
    source = prepare()
    clone(output)
    changed = run("git", "diff", "--name-only", cwd=source, capture=True).splitlines()
    added = run("git", "ls-files", "--others", "--exclude-standard", cwd=source, capture=True).splitlines()
    paths = sorted(set(changed + added))
    for name in paths:
        src = source / name
        if not src.is_file() or not src.resolve().is_relative_to(source):
            raise ValueError(f"unsupported integration path: {name}")
        dest = output / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
    app = [name for name in paths if
           (name.startswith("cmd/") and name != "cmd/bootmenu.c") or name == "board/qualcomm/xboot.env"]
    platform = [name for name in paths if name not in app]
    commit(output, app, "X-Boot: integrate Linux/Android manager, menu, settings and diagnostics")
    commit(output, platform, "X-Boot: integrate OP8 runtime, USB, keys and Qualcomm platform fixes")
    configs = [defconfig(output, review, target) for target in ("op8", "qemu")]
    shutil.copyfile(ROOT / "src/xboot_menu_font.LICENSE", output / "cmd/xboot_menu_font.LICENSE")
    (output / "XBOOT.md").write_text(f'''# X-Boot — derived from U-Boot

This branch is a standalone X-Boot bootloader source tree based on U-Boot
{LOCK['tag']} ({LOCK['commit']}). Existing upstream copyright and per-file
licences remain in place; the font notice is cmd/xboot_menu_font.LICENSE.
The integration commits snapshot the X-Boot working tree, including changes
that have not been deployed or hardware-validated. They are not upstream commits.

Build entirely on the host, using a fresh output directory:

```sh
make O=/absolute/path/to/new-output CROSS_COMPILE=aarch64-linux-gnu- xboot_op8_defconfig
make O=/absolute/path/to/new-output CROSS_COMPILE=aarch64-linux-gnu- -j8
```

Use xboot_qemu_defconfig for the emulation target. Compiling either target does
not boot a device. OP8 packaging still needs the outer Android boot container,
the device control DT and Linux/Android FIT payloads from the X-Boot tools.
No device access, packaging or deployment is performed by this fork export.

Settings currently reside in RAM. Vendor fastboot/recovery reset changes need
hardware validation. This snapshot does not add persistent settings or a UFS
fastboot flashing backend. Preserve the strict Android unlock/slot checks.

The upstream cache may have shallow history. The upstream remote records its
origin; deeper history can be fetched later if needed. Git merge/rebase onto
new upstream releases must be followed by host tests and target builds.
''')
    shutil.copyfile(ROOT / "AGENTS.md", output / "AGENTS.md")
    commit(output, configs + ["cmd/xboot_menu_font.LICENSE", "XBOOT.md", "AGENTS.md"],
           "X-Boot: add standalone OP8/QEMU configurations and provenance")
    patches.mkdir(parents=True)
    run("git", "format-patch", "--no-signature", "-o", patches,
        f"{LOCK['commit']}..HEAD", cwd=output)
    series = sorted(patches.glob("*.patch"))
    (patches / "series").write_text("".join(p.name + "\n" for p in series))
    manifest = {
        "upstream": LOCK,
        "branch": "xboot/main",
        "snapshot_commit": run("git", "rev-parse", "HEAD", cwd=output, capture=True),
        "snapshot_tree": run("git", "rev-parse", "HEAD^{tree}", cwd=output, capture=True),
        "root_commit": run("git", "rev-parse", "HEAD", cwd=ROOT, capture=True),
        "working_tree_snapshot": True,
        "patch_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in series},
        "device_contact": False,
    }
    (patches / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def restore(output, patches):
    manifest = json.loads((patches / "manifest.json").read_text())
    if manifest["upstream"] != LOCK:
        raise ValueError("fork patch series does not match the upstream lock")
    names = (patches / "series").read_text().splitlines()
    if not names or set(names) != set(manifest["patch_sha256"]):
        raise ValueError("fork patch series and manifest disagree")
    for name in names:
        if Path(name).name != name or not name.endswith(".patch"):
            raise ValueError("invalid patch name")
        if hashlib.sha256((patches / name).read_bytes()).hexdigest() != manifest["patch_sha256"][name]:
            raise ValueError(f"fork patch checksum mismatch: {name}")
    clone(output)
    run("git", "am", "--", *(patches / name for name in names), cwd=output)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("snapshot", "restore"))
    parser.add_argument("--output", type=Path, default=ROOT / "forks/u-boot")
    parser.add_argument("--patch-dir", type=Path, default=ROOT / "patches/u-boot")
    args = parser.parse_args()
    output, patches = inside(args.output), inside(args.patch_dir)
    if output == patches or output.is_relative_to(patches) or patches.is_relative_to(output):
        raise ValueError("fork checkout and exported patches must not overlap")
    if output.exists():
        raise ValueError(f"refusing to replace existing checkout: {output}")
    if args.mode == "snapshot" and patches.exists():
        raise ValueError(f"refusing to replace existing patch export: {patches}")
    output.parent.mkdir(parents=True, exist_ok=True)
    (ROOT / "artifacts").mkdir(exist_ok=True)
    review = Path(tempfile.mkdtemp(prefix="fork-review-", dir=ROOT / "artifacts"))
    os.environ.setdefault("SOURCE_DATE_EPOCH", "1790956800")
    os.environ["KBUILD_BUILD_USER"] = "xboot"
    os.environ["KBUILD_BUILD_HOST"] = "host"
    manifest = snapshot(output, patches, review) if args.mode == "snapshot" else restore(output, patches)
    tree = run("git", "rev-parse", "HEAD^{tree}", cwd=output, capture=True)
    if tree != manifest["snapshot_tree"]:
        raise ValueError("restored tree does not match the fork snapshot")
    (review / "result.json").write_text(json.dumps({"mode": args.mode, "checkout": str(output),
        "patches": str(patches), "tree": tree, "device_contact": False}, indent=2) + "\n")
    print(f"X-Boot fork ready: {output} (xboot/main), tree {tree}")
    print(f"Host export record: {review}")


if __name__ == "__main__":
    main()
