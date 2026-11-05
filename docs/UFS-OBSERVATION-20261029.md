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
