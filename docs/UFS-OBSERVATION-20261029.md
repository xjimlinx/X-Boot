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
