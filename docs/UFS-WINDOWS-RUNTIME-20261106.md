# Paired Windows UFS runtime trial

The producer remains the previously hardware-qualified retained-platform
U-Boot `dedef9874de4ce0898934a29a1959da11d5a2f771915ff180b7ac5d0cf124ccb`.
No bootloader hardware code changed in this checkpoint. The RAM packer now
labels the explicit Windows consumer profile `windows-runtime-lease-v1`,
distinct from the standalone observation/NOP/read profiles.

The report decoder accepts a separately selected Windows-kernel kind UFK1,
requires NOP+read evidence and 32-bit NTSTATUS, and rejects P0-overlapping DMA.
It cannot reinterpret the UEFI kind as a kernel pass. Five host unit tests
passed. The opt-in `--kernel-probe --nop-probe --read-probe` crash reader uses
only the reserved report at `0x98b10200`, requires the runtime trial/nonce and
checks the exact range against the captured Sahara table. It does not load
Firehose, reset a device, read disk contents or change a mapping.

Paired Windows code and host verification are documented in sibling
Windows-OP8 `docs/UFS-WINDOWS-KERNEL-20261106.md`. The candidate does not expose
a disk; it runs fixed capacity/GPT reads under Windows ownership and returns
results through the already working USB function. No hardware pass yet.

Private trial is `artifacts/ufs-kernel-runtime-trial-20261106-v1`:

| Component | SHA-256 |
| --- | --- |
| Firmware Image | `f0d81f9316e9b7a6e1230b1c8571ae9f02134c2858a9565261fdc3cc251fd3e8` |
| FAT | `bc4e85fb71191987a1ce321cde795df4e1616ae73f36bce4f472751ae135780e` |
| RAM image | `bc2806ac9c2a772c4eb22040bc73bf30500f8a7629b899ca08503029bdc83707` |

Target reconnect/fastboot identity and existing Linux/SSH passed. The new FAT
was atomically published/read back in `/boot/xboot-store`. Before/after hashes
match for installed boot_a `ffeacfa1...`, Android/Linux files, settings, prior
payload and seven protected peer partitions. Logs/bindings stay in private
`artifacts/ufs-kernel-runtime-stage-20261106-v1`. Linux was requested to reboot
to bootloader for a RAM-only trial; no test result exists at this checkpoint.
No partition was flashed or repartitioned. Original P0 remains unresolved.

## Subsequent real observations

v1/v2 returned the UFS broker failure over the working Windows USB function.
v2 exported a complete bounded 32KiB RAM log: XEO0003/op8ufs was selected and
the INF imported, but the driver had CM problem 52 / C0000428. The paired FAT's
default BCD lacked TESTSIGNING. This is a native signing-policy failure, not
an accepted UFS command failure. Windows-OP8 now reproduces the single-element
private BCD correction using canonical hive comparison; firmware, SYS and
hardware setup are unchanged by that correction.

The fixed USB reboot command was ACKed and Windows returned to installed
X-Boot. A subsequent `xboot fastboot` entered 900e; seven diagnostics were
captured, then exactly one identity-bound Sahara reset returned fastboot.
No extra manual step was requested. WinPE USB reboot is observed; direct
bootloader routing still has that failure/recovery path.

The v3 test-signing candidate returned to Linux before a diagnostic USB function
was captured. No Windows-owned I/O pass exists. v4 therefore starts USB before
UFS driver installation, with separate fixed ACK-before-action commands for
load, GET_REPORT refresh and one read trial. Phone acceptance of these stages
is pending; do not equate control ACKs with completed driver operations.

Latest paired trial is `artifacts/ufs-kernel-runtime-trial-20261106-v4`; its FAT
is `b757612c07d7bff00d69ae577c4b1ea89eae46393ecce31173ac70850a84d016`.
New-file publication/readback and unchanged installed boot, OS files, settings
and protected peers passed on each existing-Linux return. Private evidence
remains under corresponding `ufs-kernel-runtime-stage-20261106-v*` directories.

## Latest: v4/v5 loading passed; v6 awaits reconnect

v4/v5 loaded the paired Windows diagnostic and returned a fresh bound kernel
record (`stages=3`, STATUS_PENDING, native PnP problem zero). The v5 isolated
live HC/SMMU check then lost USB about 12 seconds after its control ACK and
returned to Linux. No allocation, HCE start, NOP or media request was issued
in that isolated operation. This is not a Windows read pass or a demonstrated
DMA/media failure.

The already prepared v6 trial separates HC identity and SMMU identity reads,
without scanning or hardware writes. FAT SHA-256 is
`26c4c5c148030a725a0cc4d51f434c6f7f69f611411a60399d47ffaffa429d0d`;
RAM image SHA-256 is
`7e73f133d3f4e1f15893a252ad718a902486cfd2d24218e1bb1323bff9d5236b`.
It has not been published or booted: OP8 was absent from host USB before SSH
publication. No bootloader hardware code or installed selector changed.
Reuse `artifacts/ufs-kernel-runtime-trial-20261106-v6` and its fresh nonce
after exact target reconnect and the existing publication preflight.

The priority remains comparing the existing successful 8T platform/native
storage chain before expanding custom driver work. Detailed references and
the limits of the host-only UniXNU audit are recorded in sibling Windows-OP8
`docs/UFS-REFERENCE-RECHECK-20261106.md`. The user's conditional Windows install
authorization does not qualify this pending diagnostic as install-ready.

The user subsequently reconnected Linux after shutting down. v6 publication,
readback and RAM boot passed. Windows returned bound matching HC/SMMU IDs and
CPU-only noncached allocation/zero/verify/free (`stages=275`, pending), with no
device DMA/media operation. Fixed USB reboot followed by installed-console
Linux selection worked without a key action. Before/after protected state
was unchanged.

The fresh v7 trial is published/read back and RAM-booted; its FAT is
`f33f9af1ae90619b916777f44d68647e1ba12bc9eef3088551eb8a295ac42489`.
It separates the normal-memory gate, stopped HC state, bound UFS contexts
and extra global SMR scan into four independently reported read-only subsets.
These subsets are pending on hardware; the producer and installed selector
remain unchanged. The disconnect statement above is historical.

All v7 validator subsets subsequently passed, including the two owned UFS
contexts and the 87-entry SMR scan. The original combined live checker still
reset into installed Linux. This narrows the outstanding failure to combined
execution; it does not establish a power, mapping, SIMD or media root cause.
No controller start or device DMA/media operation was sent in these subsets.

v8 is published/read back and RAM-booted with FAT
`ea65bd030339045a0670e1871d2fbf17312c48aa986127448f6a583acfb075d5`.
It adds a fixed checksum/nonce-bound last-step record at `0x98b10800/64` inside
the existing reserved lease page. On reset, try to catch the exact installed
X-Boot console before Linux and read only `md.b 98b10800 40`; sibling Windows
`tools/decode-ufs-trace.py` validates it against the v8 trial. Retention and
hardware trace results remain unverified. Producer/installed selector and
protected state are unchanged; no partition flash was made.

v8 subsequently returned pending/stages 7 from the instrumented combined
checker, then the fixed **Windows-owned** NOP/init/capacity/primary-GPT trial
passed status 0/stages 8191. Geometry and CRC `98b00f4e` match Linux; controller
stop, matching post-stop platform and DMA release passed. Private evidence is
in sibling Windows `artifacts/ufs-kernel-live-20261106-v8-read`. This is a new
kernel I/O milestone; it does not establish a writable disk, installed Windows
or a root-cause fix for the uninstrumented validator reset. The one-shot lease
is consumed; phone remains in RAM WinPE with USB usable and controller stopped.
No reset occurred, so breadcrumb warm-reset retention remains unverified.

The fixed USB reboot then returned to Linux; protected state matched. Read-only
layout/space inspection completed, but USB disappeared during a later FIT
download with no host reboot/partition command. No OP8 interface is currently
visible; cause and user observation are pending. The earlier RAM-WinPE state
is historical. No real backup, fsck repair, shrink, GPT change or install ran.

Sibling Windows has prepared an independent RAM-only, initially read-only
rescue from the known accepted embedded Linux fallback. Its v4 image is
`2f1655268361a48e0cd97ce82958e4fd9db9b85e808343474284e56a5280401d`.
The canonical mapped P0 verifier and standard ARM userspace clone/restore/
shrink rehearsal on a synthetic regular file passed. Rescue hardware boot,
key-only USB SSH and its timed return to fastboot remain unverified. Current
external Linux FIT was not downloaded/verified identical to this fallback.
See Windows `docs/WINDOWS-STORAGE-20261028.md`; its conditional partition draft
preserves Android and proposes Linux about 44GiB plus dedicated Windows
ESP/MSR/64GiB/recovery. Isolation interpretation remains a pending user choice.

Subsequent maintenance work actually booted the sibling Windows RAM rescue,
validated key-only USB SSH/unmounted read-only UFS and unchanged layout, then
qualified software return to fastboot after including the existing matching
qcom_pon module. No backup/shrink/GPT change was started before the user powered
off the phone. See sibling Windows `docs/OFFLINE-RESCUE-20261106.md`.

On the next connection the user reported Android returning to recovery. The
installed selector and B-slot hashes still matched. An explicit normal reboot
and installed X-Boot's verified independent Android entry reached the lockscreen
and boot_completed=1; flight recorder/all eight timers were healthy in bounded
observation. No selector flash or fallback restoration was needed. The actual
running kernel ELF omits the earlier SYS_POWER_OFF reason-clear fix, which can
leave its diagnostic recovery pre-arm set. This is a verified routing regression,
not proof of the initial reset's cause. Preserve P0 as open and do not blame
Windows storage/partition damage without evidence. Detailed findings are in
`../XeinOS-Kernel/compatibility/ANDROID-RECOVERY-20261106.txt` (sibling root).
Phone is left in normal Android; Windows installation remains incomplete.
