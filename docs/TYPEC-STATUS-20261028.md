# OP8 Type-C status RAM trial

The Android ACK 6.18 OP8 device tree binds PM8150B Type-C to SPMI SID 2,
peripheral 0x15. Its port driver reads offsets 06, 08, 0a and 0b to assess
connection, CC and power state. Windows WinPE previously started the
Synopsys controller, but the user's unpowered dock did not enumerate. That
does not by itself identify whether CC, role, VBUS or another dependency failed.

For an explicit firmware-enabled RAM trial, `xboot typec-status` checks the
OP8 root compatible and the control tree's SPMI bus path, compatible and EE0,
then uses U-Boot's SPMI read interface for exactly those four bytes. Samples
are sequential, not atomic. The bus driver sends an observer read by writing
the controller's CONFIG and CMD registers; it does not issue an SPMI PMIC
write. It neither configures charging nor switches role or VBUS. The preceding
SPMI polling change bounds status polling, but cannot prevent a stuck MMIO
transaction. Reading while attached to the PC describes the PC connection,
not a dock connection.

Host validation: `python3 -m unittest tests.test_typec_status
tests.test_spmi_timeout tests.test_keys`, seven tests passed. OP8 firmware +
storage candidate built with 32 jobs. Temporary image prepared from the
verified installed boot backup with unchanged OS payloads and DTBs. No flash.
Image SHA-256: `96295b79b7263e480ba402a5225577ce5fccdb048befe548e17f1f2583ea5f6c`.
Hardware status: pending; the installed selector's software request to enter
fastboot disconnected USB and subsequently enumerated as Qualcomm 900e. Seven
bounded crash records were captured before one Sahara reset request; this
happened before the new candidate ran and is not a Type-C diagnostic result.
No result is inferred from the host build. The CPU hard-lockup P0 remains open.
