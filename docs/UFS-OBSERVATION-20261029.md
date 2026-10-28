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
