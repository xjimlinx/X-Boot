# UFS pre-stop observation

The Windows storage investigation needs evidence about the OP8 controller
state after the existing read-only X-Boot payload load and before its normal
shutdown. `scripts/build.py op8 --ufs-observe --firmware-autostart` opts into
printing standard UFSHCI capability/version/status, queue run/doorbell, and
interrupt registers while controller clocks are still acquired. The build
option defaults off, requires the OP8 integration source and storage support,
and does not change the normal stop sequence, retain DMA, initialize a second
owner, enable Windows UFS, issue extra UFS commands or write partitions.

Host storage tests execute the real stop code with observation both enabled
and disabled, including timeout/failure paths. This does not validate OP8
hardware. A RAM-only candidate was prepared using the existing boot_a backup,
byte-identical Android/Linux fallback payloads, and the already published
Setup payload. It is not a flashable image. Pre-stop state does not prove
that a warm handoff is safe: descriptor lifetime, power, SMMU and ownership
must be designed and validated separately.

The opt-in candidate was temporarily booted on OP8 after matching fastboot
identity, unlocked state, slot and candidate hash. Its captured pre-stop report
was `CAP=1587031f VER=00000300 HCS=0000010f HCE=00000001`,
`IE=00070ef5 IS=00000000 TRRS=00000001 TRDB=00000000 TMRRS=00000001
TMDB=00000000`. X-Boot then reported controller stop result 0 and proceeded
to USB ownership transfer. These are sequential register reads, not an atomic
snapshot; no conclusion about interrupt or DMA stability across handoff is
established. In particular the observed HCI version differs from the Exynos
miniport's explicit 2.1-only warm-state check; its vendor assumptions are not
an OP8 driver. Physical Windows UFS access and installation remain unverified.

An additional opt-in `--ufs-smmu-observe` build reads the inherited OP8 SMMU
stream-match records for SIDs 0x0e0 and 0x4e0 before the ordinary UFS stop and
before UEFI SEC can detach streams. It reports all matching SMRs/S2CRs and,
when the recorded bank and register offsets are within the diagnostic MMIO
window, its CBAR/SCTLR. It does not change a stream or preserve a context. A
fake-MMIO host test checks the bounded scan and rejects invalid identification;
that does not prove MMIO access is safe on the phone. Any inaccessible MMIO
may abort the diagnostic, so this candidate requires review before a temporary
trial and remains untested. A new RAM-only image with SHA-256
`93907dfea38134547ad01de23dca9ae299944ed10129d020bdac136261ead7d4` was
prepared and its Android/Linux fallback payloads remained byte-identical.
The image has not been sent to the phone or written to any partition.

An opt-in `--ufs-warm-probe` now attempts to stop interrupt and both legacy
queues while HCE stays enabled and verifies the doorbells are clear. It then
always attempts the existing full controller shutdown; it does not hand warm
UFS to firmware or Windows. A failed warm probe remains a failure even if full
shutdown succeeds, so the existing storage poison guard prevents handoff and
retains allocations. Fake-register tests cover warm success, normal shutdown
and a stuck doorbell followed by full shutdown. The combined SMMU/queue probe
RAM image SHA-256 is
`9a57fa65abf384d321093e0a78e0152490b561112fd9ee0fc45e924be3fa26ef`;
it retains byte-identical OS fallbacks and has not been run on the phone.
Read-only SMMU observation and queue register writes are distinct operations;
this diagnostic writes controller registers but does not issue media commands.

## Follow-up platform contract, 2026-11-05

The user started UFS work after real WinPE USB echo passed. An audit of the
actual inbox storufs found that its Qualcomm-8996 feature branch writes
HC+0x3744 after link startup; OP8's pinned v4 PHY layout assigns that address
to RX lane 0 SJ_PER1, while its PCS LINECFG_DISABLE is at HC+0x3d48. This is
an offline layout mismatch, not an observed native-driver failure. The sibling
Windows project has a hash-bound instruction/source audit; do not deploy the
native QCOM flag by copying an ID or patch a single proprietary instruction.

The HC observer now reads HW_VERSION and five clock/configuration registers
before any stop write, all within the accepted HC range. Existing host storage
regressions assert the reads happen while HCE is enabled and do not change
normal stop writes. Seven tests passed with LD_PRELOAD unset; the 32-job ARM64
build passed. The RAM profile combines this with the existing bounded queue
probe and full shutdown. Its intended command is `xboot firmware-check`,
returning to the console without a UEFI/Windows start or new media access.

RAM image SHA-256:
`be7e4910fec06db5d761c3d3d4be0d9291e6af1da13a5b6c670548bd5b1a9277`.
U-Boot without DT:
`8e124ca60c954e669a615bf98baa4730dd4c8f23afeae8b6994b8937d03651e7`.
It reuses already published FAT `8dc9776a...` and unchanged firmware
`ff34600f...`. All OS payloads/reservations are preserved. The matched OP8 temporarily booted
this image and `xboot firmware-check` returned successfully to the USB console.
No UEFI/Windows start, partition flash or protected write occurred. See the sibling
[platform contract](../../Windows-OP8/docs/UFS-PLATFORM-CONTRACT-20261105.md).


The real-device follow-up reported Qualcomm HW_VERSION `40020000` (4.2.0),
SYS1CLK `0000012c`, TXCLK `00000000`, CFG0 `00000001`, CFG1 `1c00052c`,
CFG2 `3f0113ff`. Both exact UFS stream matches remained the previously observed
identity contexts (SID 0x0e0 -> bank 3, 0x4e0 -> bank 2; CBAR 0001f000,
SCTLR 000000e0). The bounded queue probe reported HCE=1, HCS=0000010f
with queues/doorbells stopped, and normal full controller stop returned 0.
The existing 738197504-byte FAT passed its SHA-256 check. Captured private
console evidence is in the ignored ufs-platform-contract-stage-20261105-v1
artifact directory. These results validate queue quiescence in this one trial,
not resource retention across SEC or native Windows storage.


## Standard link restart experiment

The next opt-in profile is `--ufs-generic-restart-probe`: it performs normal
full HCE stop while the old driver still owns clocks/PHY/allocations, then
tries HCE enable and one standard UIC DME_LINK_STARTUP. It never enables a
transfer/task queue, programs a descriptor base, rings a doorbell, sends SCSI
or query commands, or transfers resource ownership. It always attempts full
stop again, and any probe failure remains latched through the existing close
policy. The standard sequence was compared with the pinned EDK II
UfsEnableHostController/UfsExecUicCommands/UfsDeviceDetection code; the
post-write stabilization delay also follows the pinned U-Boot HCE logic.

The first RAM image (`92e75b9f3a563e052136cd4cd13a7f2a5399450717bdf4748162a308a7da34ac`)
reported phase 4, status -EIO, HCE=1, HCS=0000000f, IS=00000404,
UIC-result=0. Thus the command completed and device-present was set, but the
UIC error bit was also set; the experiment correctly did not declare a clean
link pass. Final full stop succeeded (0), the failed close poisoned storage,
and no firmware handoff occurred. Layer-specific error registers were not
captured by that initial binary; they must not be guessed from IS alone.

An explicit follow-up `--ufs-qcom-restart-probe` uses the working pinned
Qualcomm pre-link core-clock/40ns timing and TX LCC helpers before the same
link command. Unlike the existing upstream notification wrapper, it propagates
the first clock-setup failure instead of overwriting it with the LCC result.
Both profiles now report the five UIC error-layer registers before shutdown.
All diagnostic options default off and are prohibited by the normal firmware
menu builder. Host fault injection covers HCE/ready/command timeouts, UIC
errors, missing device, a restarted queue, bad UIC status, wrong revision,
pre-link failure and initial/final stop failures, with an independent MMIO
write whitelist. Eight storage regressions pass with ASan/UBSan.

During preparation between these trials the completed first check was in the
USB console. An explicit `xboot fastboot` request led to 05c6:900e rather than
fastboot. Seven small declared diagnostics were captured with the bound
read-only Sahara tool, then one previously authorized Sahara reset returned
the exact OP8 to fastboot automatically. This was a host-requested watchdog
reboot after a passed check, not an unsolicited crash during the UFS check.
Do not call this path a reliable direct-to-fastboot reset. Private evidence
is under `artifacts/ufs-generic-restart-stage-20261105-v1`.


The Qualcomm-pre-link follow-up also ran on the matched OP8. Its clock/LCC
helper returned 0, but link startup still reported IS=00000404, HCS=0000000f,
UIC-result=0. The captured layer registers were PA=80000010 and DL/N/T/DME=0.
Pinned Linux `ufshcd_update_uic_error` identifies PA generic bit 0x10 as a
LINERESET indication; it must not be guessed to be a board power fault or
called harmless from the register alone. This comparison did not establish
that adding the clock helper fixes the indication. Full stop again returned 0.
Image SHA-256: `6d3bd83749a39aa20042078583b901563de86fb73d96c52376c8f686b039b64d`.

A further separate `--ufs-nop-restart-probe` enables actual descriptor DMA
through the **original owner's** existing buffers/mapping after link startup.
It permits continuation only for a clean result or the precisely recorded
PA-only LINERESET state and requires a real matching NOP IN, clear doorbells
and no fresh interrupt error before reporting success. It reuses upstream
command construction, cache maintenance, bounded polling and completion/OCS
parsing, then additionally rejects non-NOP or wrong LUN/tag replies. Only the
transfer list is programmed/run; task queue and interrupt delivery stay off.
It does not call SCSI, query flags/descriptors, device-init, filesystem or media
write routines. The caller always performs full HCE shutdown; uncertainty
retains buffers through the existing poison path. This is distinct from the
link-only profiles above and is not a second-owner/SMMU handoff.

Nine ASan/UBSan storage regressions now pass, including actual generated NOP
wrapper tests for timeouts, wrong response/tag, a stuck doorbell, fresh error,
busy task queue and missing original buffers. The normal profile still has
all restart experiments disabled. The 32-job NOP profile build is being
prepared; hardware NOP response remains pending at this checkpoint.


## Original-owner restart/NOP hardware milestone

The separately gated NOP profile passed on the matched OP8 in a RAM boot:

```text
UFS generic restart: upstream QCOM pre-link status=0
UFS restart: LINERESET recorded; require actual NOP response
UFS restart NOP: status=0 response=20000000 DB=00000000 IS=00000000 IE=00000000
UFS generic restart: phase=6 status=0 HCE=00000001 HCS=0000000f IS=00000000 UIC-result=00000000
UFS generic restart errors: PA=80000010 DL=00000000 N=00000000 T=00000000 DME=00000000
UFS generic restart: probe=0 final-stop=0
X-Boot storage: controller stop result=0
```

The full existing FAT also passed SHA-256 verification and the check returned
to the USB console. Thus HCE/link restart plus upstream Qualcomm pre-link
setup and a real NOP IN work **while the original owner retains clocks, PHY,
buffers and SMMU mappings**. This establishes neither cold power-up by UEFI,
resource transfer across SEC nor Windows disk access. No disk content was
read/written by the NOP; existing FAT loading is the separate ordinary reader.
The captured LINERESET must remain visible; do not turn this precise diagnostic
continuation into a general runtime error suppression rule.

Reproduction source is `7fff852` with pinned U-Boot `127a42c7257a6ffbbd1575ed1cbaa8f5408a44b3`:

```sh
python3 scripts/build.py op8 --jobs 32 --firmware --ufs-smmu-observe \
  --ufs-nop-restart-probe --output build/ufs-platform-contract-20261105-v1
env -u LD_PRELOAD python3 -m unittest discover -s tests -p test_storage.py
```

U-Boot SHA-256 `cd9d01ac2789b3ba841d4de18a61d8064486ef3b990d86a4187c1273851c9e2e`;
RAM image `4f7f25c0af4921d73566f8be0081b854b9d9a940594acce09c5177d99fbb3646`.
Firmware/FAT stay ff34600f.../8dc9776a..., both OS fallbacks and original/P0
reservations remain unchanged. Private console/build/packaging evidence is
`artifacts/ufs-nop-restart-stage-20261105-v1`. No partition was flashed.


## Paired stopped-HCE platform transfer

`--ufs-power-handoff` is a separate RAM-only producer option. It cannot be
combined with the normal firmware menu or restart/NOP experiments. Only a
paired firmware/FAT binding, a fresh per-trial nonce, and a successful file
read/hash arm the transfer. The actual driver fully stops HCE before capturing
two equal, exact OP8 HC/SMMU snapshots, freeing old descriptors and retaining
its acquired PHY/clocks/reference clock. The storage core adds DM_REMOVE_NO_PD
only for that request so device removal cannot implicitly turn the GDSC off.
Unsuccessful input uses ordinary teardown. Retained ownership cannot be
cancelled or reopened; subsequent normal OS storage use is refused. Setup
failures after retention reset instead of silently freeing/reusing resources.

A 128-byte separately versioned contract carries no old DMA address. Its
consumer checks before/after upstream SEC SMMU detach and in DXE, retaining
only exact unique UFS streams and the inherited nontranslating banks. The
paired consumer maps only the 0x3000-byte HC region. It publishes no physical
storage protocol or Windows ACPI controller. Its report uses an explicitly
reserved RAM page and a fresh nonce; an intentional standalone diagnostic
watchdog reset makes the small report exportable without copying screen text.
`capture_ufs_handoff.py` requires the captured USB enumeration and exact trial
nonce, reads only that declared RAM extent, and rejects stale/corrupt or
inconsistent success records. No image upload or storage command is sent.

Ten producer storage regressions, two report-decoder tests and ten packaging
regressions passed; the 32-job ARM64 producer build passed. The consumer's
actual SEC parser/conditional detach test, memory-map lifecycle test and
14-module firmware audit passed. The paired hardware trial subsequently passed;
the earlier original-owner NOP milestone remains a separate test.
See sibling Windows-OP8/docs/UFS-POWER-HANDOFF-20261105.md for consumer scope.

The RAM image `74d6d34822710824d9bfec5f786d7fcb22b3caa1185f214619ad4e5d9c02e27b`
used producer `82b139d` (U-Boot SHA-256
`dedef9874de4ce0898934a29a1959da11d5a2f771915ff180b7ac5d0cf124ccb`)
and consumer `9a760ba` (firmware Image
`366c1d17618e50c306cbdec2ce1a5bf965feda8c92ab115714c4eb9d3b4522fa`).
Actual firmware entry/conditional SEC detach/DXE comparison completed. The
304-byte exported report passed fresh trial nonce/checksum, all stages (15),
status 0 and complete claim/live equality. Private evidence is in
`artifacts/ufs-power-handoff-stage-20261105-v1`.

The debug-export transition was the intentional report watchdog, not an
unsolicited hardlockup. One bound Sahara reset succeeded; fastboot was not
observed, and the phone subsequently enumerated as existing Linux. No boot_a
rewrite or new payload file was needed. The trial starts no consumer DMA and
qualifies no physical media access. Next is consumer-owned buffers and an
actual NOP response before restricted read-only storage integration. The
UniXNU 8T source comparison in sibling Windows-OP8 confirms the relevance of
retaining clocks/PHY/DMA reachability, but its HCE-enabled XNU takeover cannot
be copied directly into this stopped-controller UEFI/Windows lifecycle.

## Consumer-owned NOP milestone

The unchanged accepted producer U-Boot was paired with the explicit new
consumer NOP profile. RAM image SHA-256
`1816f3200516fac863375fa76228b03c4983860b2e4ff6d13007118e2bba2f4f`,
firmware Image `bf7badcb93482a8278c93e950b0b3a47c0b121f4a87c4a0e3bf99a6c90492b60`.
The original owner again verified the full existing FAT, fully stopped HCE
and transferred the exact platform resources. The consumer then allocated
its own two UC pages, restarted HCE/link and obtained a real matching NOP IN.
The separately bound 512-byte report passed fresh nonce/checksum, stages 511,
status 0, OCS 0, exact response header and all stopped/freed postconditions.

Private evidence: `artifacts/ufs-owned-nop-stage-20261105-v1`. The initial RAM
boot's automatic Android entry never executed the firmware command and is
not counted as a UFS trial. The subsequent bound console/actual report provide
the accepted evidence. No installed boot, GPT, partition or phone asset was
changed; no physical media SCSI/query command ran. The new decoder requires
`--nop-probe` and the matching prepared manifest profile; it will not mistake
the prior observation-only report for a transport pass. The CPU P0 remains open.

## Consumer-owned capacity and primary-GPT read

The paired firmware's subsequent read profile now passes real READ CAPACITY
and a single LUN0/LBA1/4-KiB read after the standard fDeviceInit completion
sequence. Its first trial without that sequence returned real NOT READY
04/02; the failed result is preserved. The corrected trial reports stages
8191/status 0, last LBA 61,753,343, 4096-byte blocks, header CRC c3ce770c and
full-block CRC 98b00f4e, matching a prior Linux reference read. Exact platform,
NOP and full final stop/attribute restore/release conditions also passed.

RAM image `7f8efa14594224760869b5dfface602a3a9d672e38bab9f1f533465a4fdcbc82`;
firmware Image `eb1f0a2dc433bc21ae9c1ac93cd194f8a21688dbabc69ab779c205f72580ad07`.
Private evidence: `artifacts/ufs-owned-read-stage-20261105-v2`, with the original
report and decoder correction record. A successful response's bounded sense
segment is accepted with actual GOOD status/length/padding checks, consistent
with the existing firmware parser; it is not required to be all zero. The raw
report was re-decoded without another device read. Old reports retain explicit
protocol/profile/nonce distinctions; a failed read does not erase a separately
proven NOP/ownership sub-result.

The consumer exposes no physical disk protocol or Windows storage controller.
No installed boot, GPT, protected partition or phone asset was changed. The
next boundary is restricted disk publication and Windows runtime ownership,
not another NOP-only probe. See sibling Windows-OP8/docs/UFS-OWNED-READ-20261105.md.
