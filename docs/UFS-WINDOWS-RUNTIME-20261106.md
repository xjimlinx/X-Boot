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
