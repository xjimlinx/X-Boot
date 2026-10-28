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

Subsequently Linux `systemctl reboot --reboot-argument=bootloader` reached
fastboot. The first RAM diagnostic automatically chose Android before the
console attached, and no diagnostic was run. A second RAM build used
`--typec-console` to provide an eight-second attach window and enter the
console instead of selecting an OS. Its boot image SHA-256 is
`a66230d179c9b656cffba410b74534a65fca9bc75ef3545729cfe152544e7b12`.
The first photographed `xboot typec-status` returned
`06=08 08=00 0a=39 0b=2b`. The user later clarified that the dock was
connected for both photographed samples; do not treat the first as a
confirmed PC-cable baseline. This is a sequential firmware-time sample, not
proof of Windows role or actual VBUS output. No PMIC write was issued and no
partition was flashed. Using the ACK status bit definitions, that sample reports attached,
CC2 orientation, debounce done, VBUS detected, sink mode, default Rp and
vSafe5V. These are observed status bits in X-Boot, not measurements of actual
voltage, sustained current or Windows behavior.

The subsequent 60-second delayed read was photographed by the user:
`06=00 08=00 0a=c3 0b=02`. At the read time the
MISC byte indicates CC_ATTACHED=0, VBUS_DETECT=0 and DEBOUNCE_DONE=0; SM has
vSafe0V=1 and vSafe5V=0. Orientation is not meaningful as an attachment
when CC_ATTACHED=0. The user confirmed that the dock was already connected at
the time of the sample. The sample is in X-Boot,
not Windows, and cannot by itself distinguish the cause of the missing attach
or prove that the dock failed to provide power. No role or PMIC writes were
issued by the diagnostic. Linux's working TCPM actively manages dual roles;
this single passive firmware sample does not implement or validate that path.

The pinned U-Boot `msm_spmi_channel_map_v5` reads the v5 owner field at
`cnfg + 4*APID`, whereas ACK 6.18 uses `cnfg + 0x700 + 4*APID`. Both
locations were read in this X-Boot session for APIDs 31, 35, 37 and were zero;
therefore the observed differences do not establish that this bug caused the
dock failure. `patch_spmi_v5_owner` corrects the v5 offset in future builds
and deliberately leaves the existing v7 path unchanged. A host fake-MMIO test
exercises the transformed upstream function with different owners and verifies
its v7 address remains unchanged. This change has not been booted on the phone
and does not change the currently installed bootloader or close the CPU P0.

Additional read-only inspection in the same X-Boot session compared all 512
map entries and both owner-table positions. Of 352 nonzero map entries, 268
had different low-three-bit owner fields. A host replay of the pinned U-Boot
first-match/first-EE0 selection found 337 unique PPIDs, with 238 selected
entries marked EE0 by the old offset but showing another owner at the ACK v5
offset, 15 marked non-EE0 where the ACK offset showed EE0, and five PPIDs
selecting a different APID after correction. These are mapping/permission
classifications, not proof that any PMIC write occurred, was accepted, caused
damage, or caused the CPU P0. The actual controller access policy and the
meaning of other raw values still need independent hardware documentation.
The current live RAM build and installed selector remain unmodified; only
future builds contain the fix. Raw device data is kept outside Git.
