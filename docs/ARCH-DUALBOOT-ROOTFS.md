# Independent Arch Linux root image

`python3 scripts/prepare_arch_root.py` copies the existing 6 GiB Arch/Plasma
image from the read-only `MainlineLinux-OP8` sibling into
`artifacts/arch-dualboot`. It refuses to overwrite existing output. To reproduce
a new copy, pass a fresh `--output` directory below this repository's
`artifacts`. The script uses reflink or sparse copying, offline `debugfs`, and
filesystem checks; it neither mounts an image nor contacts a phone.

The input image's old modules are incompatible with the current payload BTF.
First prepare a locked module tree in this repository:

```sh
python3 scripts/prepare_matching_modules.py \
  --running-btf-sha256 5e0bec150a833efbe772b6a393d8382edbbd5d9542f4500e2969711f78d500c3 \
  --output artifacts/arch-touch-fix
```

That BTF value was independently measured by the device owner on this payload.
For another kernel, obtain a new matching BTF identity and review the pinned
identity in the rootfs importer; a matching `uname -r` is insufficient. The
module preparation script copies reference files read-only, checks all
allocated/BTF sections against the current build, and runs depmod only in its
own output. It never runs make or passes a sibling input to objcopy.

The rootfs importer requires the matching manifest and fullmodules tree by
default. For another prepared output, pass `--modules-manifest` and
`--modules-tree` explicitly. It verifies every locked file before copying the
root image, removes only the old `7.2.5-op8-mainline` module subtree inside the
copy, installs the exact compressed modules and depmod indexes, then extracts
each installed file for SHA verification. Extra old `.ko`, missing files,
source/build links, and mismatched BTF evidence are rejected. No new 6GiB root
has been generated with this revision yet; small real-ext4 import regression
tests passed separately.

The output has ext4 label `xboot-linux-root` and `/etc/xboot-root` identifying
`oneplus,instantnoodle`. Its first-boot grower checks the actual mounted root,
ext4 type, filesystem label, GPT name `linux_root`, PARTUUID
`61761b39-dd93-4ef7-b5f4-4efbcd9e38e7`, and exactly 118,004,645,888 partition
bytes before calling `resize2fs` on that root device. It does not alter GPT or
Android partitions. The filesystem remains 6 GiB in the installation image;
online expansion to the reviewed Linux half happens only after those checks.
Changing the GPT identity requires preparing a corresponding new image.

Both old Android slot-success units and the old generic root-grow service are
masked. The old growth marker is removed. Credentials, packages and Plasma are
retained; the one kernel-module release is replaced with the verified matching
tree. Passwords are not copied into this repository;
the original private `INITIAL-*-PASSWORD.txt` files remain in the sibling's
`artifacts/arch-rootfs`. Generated images contain those unchanged credentials
and are private mode 0600 and excluded from Git.

Audio services are masked at system, global-user, and existing-user levels.
The paired Linux device tree must also disable its sound node: service masks
alone cannot prevent direct access to an audio device. The image includes
`/usr/share/doc/xboot/SILENT-ROOTFS.txt` explaining future restoration. This
delivery preserves the user's current silence requirement and performs no
audio tests.

The USB oneshot preserves an already bound ACM/NCM gadget. If no gadget owns
the controller it creates an ACM/NCM debug link; it refuses to replace an
unrelated active gadget. An existing `usb0` static network configuration uses
172.16.42.1/24, with 172.16.42.2/24 on the host. SSH and the `ttyGS0` login
console are enabled. No automatic login or authentication bypass is added.

`manifest.json` records source/output SHA-256, exact partition identity,
overlay hashes, masks and offline checks. `e2fsck-repair.log` records counter
repair on the independent copy; `e2fsck.log` is the subsequent clean read-only
pass. `SUCCESS` is written only after those checks and source immutability
verification. `tests/test_arch_root_guard.py` executes the production growth
script against simulated command boundaries without opening a block device.
`tests/test_arch_modules.py` tests real small ext4 module replacement, stale
entry removal, unrelated inode preservation, and locked-input rejection.

Build and offline checks do not demonstrate hardware boot, USB enumeration,
SSH connectivity, graphical startup, or successful online growth. Those are
separate device-owner validation tasks.
