# OP8 USB handoff regression, 2026-11-05

Status: a failure path is identified; the revised stop sequence is built and
host-tested, not yet accepted on the phone. Installed boot_a remains
`ffeacfa15e07648ce0d65df644092833a8dc73a326b4be3d109f9a4e5a60975e`.
No further partition write is part of this investigation.

## What the captured scene establishes

The later native-start RAM trial entered Qualcomm 900E. Seven small diagnostic
regions were exported from the explicitly bound OP8 USB serial. Its captured
handoff FDT contains the expected new FAT CRC `7adacfaf`, and bounded reads of
the existing framebuffer decode X-Boot's **E1** stage marker. E1 is emitted when
`xboot_usb_fw_handoff_prepare()` returns an error. The old caller then enters an
unconditional WFE loop even for a preparation error. This supplies a concrete
path from failed handoff to watchdog/export; it does not establish the cause
of every earlier black screen, nor the open CPU-page P0.

The original installed-menu 900E scene was not captured before its enumeration
ended; that first event remains unattributed. The later "No power driver
interface" WinPE result is also a separate failure.

The same native-start RAM image was subsequently retried with the host console
kept open until device disconnect. Before loading firmware it reported PHY
stage 9, initialization status 0 and an available QSCRATCH snapshot. After the
payload SHA-256 and UFS stop passed, its final received line was:

```text
PHYCFG=00102400 GFLADJ=8c80c8a0 ID=33313130 DCTL=80000a00 DSTS=0003ef90
```

Thus those initialization prerequisites passed on that retry. The final screen
has not yet been reported; disconnect alone cannot distinguish successful
handoff from failure. No USB-close race is established by this observation.

Subsequent user observation: the phone is now in WinPE and recognizes the
dock. The last host-issued boot was the held-console retry of RAM image
`a6db4a66a4d0fd0d50f8a11ee5cc94f8a530f453eacb7ce34ae435b8b8bd6f03`.
There is no live image attestation or confirmation of intervening manual
boots. Crucially, the revised `9d14185b...` stop-helper candidate below has
only been prepared, never sent to the phone. Do not credit that new code for
this result or declare either the USB-close hypothesis or the E1 cause proven.
The report establishes visible WinPE and dock recognition; sustained power,
input, hotplug and device-to-PC communication are separate observations.

## Source difference and candidate

The old bridge clears DCTL.RunStop and polls DSTS.DevCtrlHlt without ending
active data transfers or acknowledging events. Modern Linux documents both
requirements in `dwc3_gadget_soft_disconnect()`. The local read-only ACK 6.18
reference at `b261002c2a5952e7a8807a9233b15d923ef92df1` contains that sequence.
See the [Linux DWC3 implementation](https://kernel.googlesource.com/pub/scm/linux/kernel/git/torvalds/linux/+/333a396d71ce4083da31ccbf30772bf2da1509b4/drivers/usb/dwc3/gadget.c).
This is a real missing lifecycle operation and a plausible explanation for E1;
the captured first error does not contain a numeric return code proving which
check or timeout failed.

The candidate keeps the pinned U-Boot driver, controller binding and USB2
ownership contract. Its opt-in helper:

- freezes ACM TX/RX resubmission before quiescing;
- waits a bounded interval for an existing EP0 transfer to reach SETUP;
- issues checked EndTransfer commands for active data endpoints, preserving
  request allocations on errors;
- temporarily clears USB2 sleep/suspend bits around RunStop, as Linux does;
- retires pending events while waiting for DevCtrlHlt, retaining buffers and
  suppressing function callbacks that could resubmit I/O or free ACM state;
- permits normal teardown only after a proven halt, preserving powered PHY
  resources for the existing UEFI consumer.

Retiring the final event ring without dispatching callbacks is specific to
this one-way firmware transfer; the context will be destroyed after halt,
never resumed. Ordinary USB console and Android/Linux paths retain their
normal event handling. Invalid event counts, unfinished EP0, failed commands
and halt timeout all abort without freeing an uncertain DMA context.

Preparation errors before ownership changes return to the menu. Errors after
quiescing print the error and request the existing standard reset, retaining
buffers until reset; the WFE loop remains only as a fallback if reset itself
returns. This reset behavior still needs phone validation.

## Verification and remaining acceptance

Eight USB host regressions pass, including ASan/UBSan runs of the actual stop
helper, ACM callbacks, QSCRATCH and PHY code. The controller fixture withholds
halt until events are acknowledged, checks EndTransfer-before-Stop ordering,
ring wrap, preserved PHY bits, and bounded command/EP0/halt/ring errors. Eleven
Sahara tests and the explicit-device-selection test pass. The 32-thread OP8
normal Windows-menu build passes. None is phone or WinPE acceptance.

| Prepared object | SHA-256 |
| --- | --- |
| Revised menu U-Boot without appended DT | `be95a21e1efea969495aa43225600c5468e55bd41719e3f73c26f87ba890be6d` |
| RAM boot candidate, 61956096 bytes | `9d14185b89ce108db3421f676df7f7761c16044f7278a6447922b5a95614c217` |
| Native-start WinPE FAT | `eb2693ab240b88377d3e988947b15ada5568f3630d06a7ec60fdbf167d45b136` |

The packer verifies byte-identical Android/Linux payloads and unchanged
store/settings bindings; the existing firmware Image remains `19009ac4...`.

The crash tools now require an explicit expected serial, revalidate the USB
enumeration before claiming it, and refuse to substitute another connected
phone. Diagnostics, serials and images remain private ignored artifacts.

Next acceptance is a RAM boot through this same menu/settings path into WinPE,
then automatic dock startup with the native-start Windows package. Do not
update boot_a until those results are observed. Keep Android/Linux files,
settings, reservations and protected peer partitions unchanged.

## First revised-handoff phone trial: function-mode WinPE

The user returned OP8 to fastboot and requested direct USB communication. The
first phone test of the revised stop helper therefore uses the previously
audited function-mode environment, rather than changing that hive or adding
the host-power driver. Its RAM image SHA-256 is
`30e53cd1fc91b4cf263363721ded35c4bc40c5b118f264d29f6fb445b208e460`.
It uses the same revised menu U-Boot `be95a21e...`, accepted function firmware
Image `ff34600f8afbe4bb5cce574ea58561bb5e4bd6e2445b59491933a4f6cb9c24f0`,
and unchanged complete-config FAT
`9a72c59978b4097d74208343c13941e680e1a9eaa3aaa8926fae3a0409cdaab8`.
The packer verifies identical Android/Linux payloads and unchanged settings
bindings. There was one explicitly addressed RAM boot and no partition flash.

The bound USB console verified the full external payload hash and UFS stop;
the host kept the console open until natural disconnect. The user then
confirmed the phone reached the USBFN test window. This establishes one
successful WinPE handoff with the revised code, not closure of all E1 causes.
A subsequent bounded 120-second observation of that same USB port found no
echo device and sent no echo payload. The live application's state and the
new UFX trace page are requested before another candidate is considered.
Private capture files are in `artifacts/usbfn-handoff-fix-stage-20261105`.

## Prepared single-view and UFS ownership observation

The user reports that the trace window covers the echo window and asks about
touch or proceeding directly to UFS. The sibling Windows project now prepares
one automatically rotating window containing both live echo status and trace
results. Its WIM/profile/import audit and complete FAT readback pass; the
content-named FAT is not yet on the phone. This display change does not fix
USB transport or implement touch.

A RAM-only UFS observation profile was also built, using the existing
read-only pre-stop UFS/SMMU observer and the new USB stop helper:

```sh
python3 scripts/build.py op8 --jobs 32 --firmware --ufs-smmu-observe \
  --output build/ufs-ownership-single-view-20261105
```

This diagnostic profile deliberately does not enable persistent settings,
firmware autostart, or the warm-state probe. It performs the normal full UFS
shutdown after observation and does not expose a UFS controller to Windows.
The existing Android/Linux FITs, their settings binding and reservations are
preserved by packaging. No new phone operation occurred during preparation.

| Prepared object | SHA-256 |
| --- | --- |
| Observation U-Boot without DT | `bd64b7fc999a980b142c60895c424305c8e3c876dda541125ccd911f0a2677a2` |
| RAM boot container | `7c6058ee117c2abcbfe2d8e67e72abefb0936ec59076cbe824b4c0a0dd39e0b8` |
| Single-view function FAT | `c4965dc99d0dd21e5fe22c7b7d751daf1e01befc4e22e1406d3f11862b698759` |

Before that container is used, publish and fully read back only its new
content-named FAT under the existing authorized Linux private store. The
candidate remains unbooted and has no phone ownership/SMMU result yet. These
observations can support UFS initialization work independently of direct USB
communication. See the sibling
[input/storage decision record](../../Windows-OP8/docs/INPUT-AND-STORAGE-NEXT-20261105.md).

## Deployed RAM observation and user-requested pause

The new FAT was atomically published and completely read back through existing
Linux. Original boot_a, Android/Linux files, settings and seven peer-partition
hashes matched afterwards. Linux returned to fastboot normally in about 84
seconds. The prepared `7c6058ee...` container was RAM-booted once, and the bound
console verified the external FAT and successful full UFS stop before USB
handoff. The user's photo confirms the combined WinPE display is visible.

The first pre-stop UFS SMMU sample has unique exact SID matches: `0x0e0` in
bank 3 and `0x4e0` in bank 2; the existing offline snapshot checker accepts
both as inherited identity contexts. The working UFSHCI reports version 3.0,
empty request doorbells, and a successful subsequent normal shutdown. No warm
retention, UEFI UFS change, Windows storage exposure or install occurred.

The same photo shows the GenericUSBFn child started and the echo app stopped
at GET_CLASS_INFO with a misleading zero error. The native metadata-completion
contract is now the next client fix; it has not been implemented. The host
watch found no echo device and sent no echo payload.

The user is shutting down the phone and host and explicitly requests a pause.
All bounded acquisition processes have ended; no SSH master or child agent
remains. No partition operation is pending. Save/resume details are in the
sibling [authoritative pause checkpoint](../../Windows-OP8/docs/RESUME-20261105.md).
Do not resume device work until the user returns. Private evidence is retained
in `artifacts/ufs-single-view-stage-20261105`; installed boot_a remains
`ffeacfa1...`, and P0 remains open.

## Resumed: client metadata repair candidate prepared offline

The user resumed and asked to be called when the phone connection is needed.
The sibling Windows project fixed GET_CLASS_INFO completion handling and
passed its actual-client ASan/UBSan regression, ARM64 build, imports/profile
checks and full FAT readback. The latest photo's zero-error line motivated
this fix; the pinned native UFX handler fills the metadata but completes
without an Information byte count. The new client validates the metadata and
records BOOL/count separately, while retaining real transfer-length checks.

The new FAT is `8774dae70e378e8262cea8735c1ef934ff92d8678676b0dc41bdd431cde85b28`.
Its new RAM container is
`f69e47078a0c95b1c0637a3e69fcde73b9244679de49d3db4f91350fec50fcbb`
(61952000 bytes), in `artifacts/usbfn-metadata-fix-trial-20261105-v1`.
Packaging uses the unchanged observer U-Boot `bd64b7fc...` and unchanged
firmware `ff34600f...` from the preceding successful WinPE launch. Original
Android/Linux payloads remain byte-identical. Only the user-mode echo client
changed relative to the last combined-view FAT audit; kernel drivers,
hive/profile/startup and reader are unchanged.

This is offline preparation, with no phone contact or new store publication.
Fresh target/protected-state inspection and atomic publication of the new FAT
must precede a RAM trial. Installed boot_a stays `ffeacfa1...`; no flash is
planned for this repair. Require real enumeration and matching bidirectional
echo before calling communication usable. UFS remains fully stopped and not
exposed to Windows; P0 remains open. See the sibling
[repair and candidate record](../../Windows-OP8/docs/USB-METADATA-COMPLETION-20261105.md).

The user subsequently connected OP8 in recovery. The exact-target path entered
fastboot, booted existing Linux, atomically published the new FAT and verified
its full readback. Original boot/OS files, settings and seven protected peer
partitions matched. The user requested prioritizing Linux's slow shutdown;
its journal isolated a 90-second iio-sensor-proxy stop timeout. A user-requested,
per-service Linux rootfs drop-in bounded that wait to five seconds, preserving
normal startup/SIGTERM and all global limits. Service stop/restart and a normal
reboot passed; reboot-to-fastboot decreased from 96.4 to 23.114 seconds in the
observed pair. Sensor backend repair remains pending. MainlineLinux-OP8 commit
`1248a00` records that mitigation separately.

The prepared metadata-fix container was then RAM-booted once. Its bound console
verified the new external FAT and firmware hashes, full UFS stop and explicit
USB handoff; the console was held until natural disconnect. No flash occurred.
The host is awaiting the function interface and phone application result;
this launch record does not yet establish WinPE/USB echo acceptance.

The same port then enumerated the intended `OP8 USB echo diagnostic` function
at 480 Mbps, configuration 1. The first echo attempt stopped at host libusb
open with errno 13; the current usbfs node lacks write access for the desktop
user. No bulk payload was sent and echo acceptance remains pending. The user
was asked for a temporary ACL on only the identified current enumeration.
This is a host access prerequisite, not another OP8 controller/profile change.

## Event notification completion repair

After host access was granted, the first bulk OUT request timed out. Standard
endpoint-status reads worked and neither bulk endpoint was halted. The next
phone photo shows class metadata validation (HS pipes IN 0x11 / OUT 0x01),
successful bus activation, then `BUS_EVENT bytes=0` and metadata error 0x0D.
No receive request had been submitted by the application.

The sibling Windows project separately audited the actual notification queue:
UFX internal 0x2ac036 dispatches to RVA 0x57f0; its queue callback at 0x48c0
retrieves and copies a 12-byte notification, then completes with no Information
through WdfRequestComplete at 0x4b04. The old assumption about a complete
reported event length was incorrect for this path. The client now validates
filled event tags and the payload fields it consumes even when the native
completion count is zero. Empty/invalid/truncated responses still fail, and
all real bulk byte-count checks remain. Actual-helper ASan/UBSan regression,
ARM64 build and WIM/FAT audits passed.

The new FAT is `8dc9776a9e9255b5396c7f0bf349df2b0590465b25cdd93d26b220440a90f69e`,
and the new RAM container is
`47baaa9349a4b3deed1eef51ef479e8992dda02a27182ce0e35f88e3785860a1`.
U-Boot, firmware, drivers, profile and reader are unchanged. The new file was
atomically published and fully read back through Linux; all original protected
hashes/settings matched. Another normal reboot reached fastboot in 23.234 s.
The RAM candidate loaded and verified the new external payload, completed
normal UFS stop and explicit USB handoff, retaining the console until its
natural disconnect. Real echo remains pending at this launch checkpoint.

The event-fix trial subsequently enumerated the bound echo device again.
It has a new usbfs node, so the old temporary ACL is no longer effective.
The host watcher waits for access rather than misreporting a no-langid error
or sending to a different device. A narrowly product-matched uaccess rule is
prepared and syntax-verified in Windows-OP8; the user has been given absolute
installation paths. The rule is not yet observed on the host. No second bulk
attempt or echo pass is established for this new image; keep the phone in
its current directly connected function test while resolving host access.

## Accepted RAM USB data milestone

The installed host rule plus a settled udev trigger applied the active-user
ACL to the existing echo enumeration. Without another phone reboot, the
first matching random bidirectional echo passed. Eight rounds of eleven
sizes (1, 31, 32, 63, 64, 65, 127, 255, 256, 511, 512) then passed all 88
transfers, 15336 payload bytes each direction, compared byte-for-byte.
The sibling host tool's new reproducible command also passed. These results
accept data communication for RAM image `47baaa93...` / FAT `8dc9776a...`,
not only enumeration. No new X-Boot source/firmware change was needed.

The phone remains in the directly connected RAM echo service. The installed
Windows/dock menu stays unchanged; remote commands/log export, general file
transfer, host/function role switching, UFS and long-term/suspend acceptance
are separate unfinished work. P0 remains open. Evidence remains private in
`artifacts/usbfn-event-fix-stage-20261105-v2`. See the sibling
[reproducible acceptance command and limits](../../Windows-OP8/docs/USB-METADATA-COMPLETION-20261105.md).
