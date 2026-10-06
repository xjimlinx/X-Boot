#!/usr/bin/env python3
"""Build the reviewed LPI fix in X-Boot artifacts; never contact a device."""
import argparse
import difflib
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import shutil
import subprocess
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def require_hash(path, expected):
    if not path.is_file() or sha(path) != expected:
        raise ValueError(f"Hash-pinned input mismatch: {path}")


def run(command, **kwargs):
    return subprocess.run(command, check=True, **kwargs)


def cp_tree(source, destination):
    destination.mkdir()
    run(["cp", "-a", "--reflink=auto", str(source) + "/.", str(destination)])


def rewrite_cache(cache, source, old_source, old_out):
    # Extra stale prefixes come from the environment, not the source tree.
    source_prefixes = [str(old_source)]
    out_prefixes = [str(old_out)]
    if os.environ.get("OP8_AOSP"):
        source_prefixes.append(os.environ["OP8_AOSP"] + "/kernel/oneplus/sm8250")
        out_prefixes.append(os.environ["OP8_AOSP"] + "/out/op8-kernel-no-cfi")
    changed = []
    for path in cache.rglob("*"):
        if path.is_symlink():
            target = os.readlink(path)
            replacement = target
            for old in source_prefixes:
                replacement = replacement.replace(old, str(source))
            for old in out_prefixes:
                replacement = replacement.replace(old, str(cache))
            if replacement != target:
                path.unlink()
                path.symlink_to(replacement)
        elif path.is_file() and (path.suffix in (".cmd", ".d") or path.name == "Makefile"):
            old_data = path.read_bytes()
            data = old_data
            for old in source_prefixes:
                data = data.replace(old.encode(), str(source).encode())
            for old in out_prefixes:
                data = data.replace(old.encode(), str(cache).encode())
            if data != old_data:
                stat = path.stat()
                path.write_bytes(data)
                os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
                changed.append(str(path.relative_to(cache)))
    # A relative or unexpected source link must also point into this copy.
    link = cache / "source"
    if link.is_symlink():
        link.unlink()
    elif link.exists():
        raise ValueError("Unexpected non-symlink cache/source")
    link.symlink_to(source)
    return changed


def archive(output, variant, lock, elapsed):
    target = output / variant
    target.mkdir()
    for relative in ("arch/arm64/boot/Image", "vmlinux", "System.map", ".config",
                     "include/config/kernel.release", "include/generated/compile.h"):
        run(["cp", "-a", "--reflink=auto", str(output / "out" / relative),
             str(target / Path(relative).name)])
    image = (target / "Image").read_bytes()
    begin = image.index(b"IKCFG_ST") + 8
    end = image.index(b"IKCFG_ED", begin)
    config = gzip.decompress(image[begin:end])
    if config != (target / ".config").read_bytes():
        raise ValueError("Built Image config does not match its output .config")
    require_hash(target / ".config", lock["assets_sha256"]["kernel.config"])
    (target / "Image.gz").write_bytes(gzip.compress(image, mtime=0))
    notes = subprocess.check_output(["readelf", "-n", str(target / "vmlinux")], text=True)
    (target / "elf-notes.txt").write_text(notes)
    build_id = re.search(r"Build ID: (\S+)", notes)
    if not build_id:
        raise ValueError("Missing ELF GNU build ID")
    report = {"build_id": build_id[1], "elapsed_seconds": elapsed,
              "child_maxrss_kib": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
              "sha256": {name: sha(target / name) for name in
                         ("Image", "Image.gz", ".config", "compile.h")},
              "kernel_release": (target / "kernel.release").read_text().strip(),
              "device_tested": False}
    (target / "manifest.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--aosp-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True,
                        help="New directory below this X-Boot repository's artifacts/")
    parser.add_argument("--seed-out", type=Path,
                        help="Optional hash-pinned op8-kernel-no-cfi output cache")
    parser.add_argument("--jobs", type=int, default=32)
    parser.add_argument("--check-only", action="store_true", help="Read-only input checks")
    parser.add_argument("--prepare-only", action="store_true", help="Copy, but do not compile")
    args = parser.parse_args()
    lock = json.loads((HERE / "inputs.lock.json").read_text())
    aosp = args.aosp_root.resolve()
    original = aosp / "kernel/oneplus/sm8250"
    toolchain = aosp / "prebuilts/clang/host/linux-x86" / lock["toolchain_name"]
    make = aosp / lock["make_relative"]
    output = args.output.resolve()
    if not output.is_relative_to((ROOT / "artifacts").resolve()) or output == ROOT / "artifacts":
        raise ValueError("Output must be a new child of X-Boot artifacts/")
    if output.exists():
        raise ValueError("Refusing to replace existing output")
    if not 1 <= args.jobs <= 32:
        raise ValueError("--jobs must be 1..32")
    if any(char.isspace() for path in (aosp, output) for char in str(path)):
        raise ValueError("Kernel Kbuild paths must not contain whitespace")
    for name, expected in lock["assets_sha256"].items():
        require_hash(HERE / name, expected)
    head = subprocess.check_output(["git", "-C", str(original), "rev-parse", "HEAD"], text=True).strip()
    if head != lock["source_head"]:
        raise ValueError("Readonly source HEAD differs from the reviewed kernel")
    changed = subprocess.check_output(["git", "-C", str(original), "diff", "--name-only", "HEAD"],
                                      text=True).splitlines()
    msi_file = "drivers/pci/controller/pci-msm-msi.c"
    if set(changed) - {msi_file}:
        raise ValueError(f"Unexpected source changes: {changed}")
    lpi_file = "techpack/audio/soc/pinctrl-lpi.c"
    require_hash(original / lpi_file, lock["source_files"][lpi_file]["baseline_sha256"])
    msi_hash = sha(original / msi_file)
    if msi_hash not in lock["source_files"][msi_file].values():
        raise ValueError("Inherited MSI source differs from both reviewed versions")
    require_hash(make, lock["make_sha256"])
    for name, expected in lock["toolchain_executables_sha256"].items():
        require_hash(toolchain / "bin" / name, expected)
    if args.seed_out:
        seed = args.seed_out.resolve()
        require_hash(seed / "arch/arm64/boot/Image", lock["optional_seed"]["Image_sha256"])
        require_hash(seed / ".config", lock["assets_sha256"]["kernel.config"])
    if args.check_only:
        print("Readonly pinned source/config/patch/toolchain/cache checks PASS")
        return

    output.mkdir(parents=True)
    source, cache = output / "source", output / "out"
    cp_tree(original, source)
    git_metadata = source / ".git"
    if git_metadata.is_symlink() or git_metadata.is_file():
        git_metadata.unlink()
    elif git_metadata.is_dir():
        shutil.rmtree(git_metadata)
    (source / ".scmversion").write_text(lock["scm_suffix"] + "\n")
    if msi_hash == lock["source_files"][msi_file]["head_sha256"]:
        run(["patch", "--no-backup-if-mismatch", "-p1", "-d", str(source),
             "-i", str(HERE / "inherited-msi.patch")])
    require_hash(source / msi_file, lock["source_files"][msi_file]["inherited_sha256"])
    rewritten = []
    if args.seed_out:
        cp_tree(seed, cache)
        rewritten = rewrite_cache(cache, source, original, seed)
    else:
        cache.mkdir()
        shutil.copyfile(HERE / "kernel.config", cache / ".config")
    provenance = {"input_lock": lock, "readonly_source": str(original),
                  "isolated_source": str(source), "isolated_out": str(cache),
                  "rewritten_dependencies": rewritten, "baseline_keeps_inherited_msi": True,
                  "seed_is_not_original_running_binary": True}
    (output / "preparation.json").write_text(json.dumps(provenance, indent=2) + "\n")
    if args.prepare_only:
        print(f"Prepared baseline-only isolation at {output}; no build run")
        return
    env = os.environ.copy()
    env.update(lock["fixed_environment"])
    env["PATH"] = str(toolchain / "bin") + os.pathsep + env.get("PATH", "")
    command = [str(make), "-C", str(source), "O=" + str(cache), *lock["make_flags"],
               "-j" + str(args.jobs), "Image"]
    for variant in ("baseline", "candidate"):
        if variant == "candidate":
            run(["patch", "--no-backup-if-mismatch", "-p1", "-d", str(source),
                 "-i", str(HERE / "lpi-clock-defer.patch")])
            require_hash(source / lpi_file, lock["source_files"][lpi_file]["candidate_sha256"])
            difference = "".join(difflib.unified_diff(
                (original / lpi_file).read_text().splitlines(True),
                (source / lpi_file).read_text().splitlines(True),
                fromfile="a/" + lpi_file, tofile="b/" + lpi_file))
            if difference != (HERE / "lpi-clock-defer.patch").read_text():
                raise ValueError("Candidate source differs from the exact reviewed patch")
        start = time.monotonic()
        with (output / (variant + "-build.log")).open("w") as log:
            run(command, env=env, stdout=log, stderr=subprocess.STDOUT)
        print(variant, json.dumps(archive(output, variant, lock,
                                         round(time.monotonic() - start, 2))))
    for name in (".config", "compile.h", "kernel.release"):
        if (output / "baseline" / name).read_bytes() != (output / "candidate" / name).read_bytes():
            raise ValueError("Baseline/candidate configuration or build identity changed")


if __name__ == "__main__":
    main()
