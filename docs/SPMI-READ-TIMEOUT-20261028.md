# SPMI read completion bound

The pinned U-Boot Qualcomm SPMI read routine waits indefinitely while the
observer status register remains zero. This can hang X-Boot when a request
does not complete. The integration patch bounds that status loop to 1000
iterations with 1 us delay and returns `-ETIMEDOUT`; successful and nonzero
error status retain the existing behavior. The initial read-only patch changed
no PMIC register or command selection; the later write change is described
below. A stalled MMIO access
itself cannot be interrupted by this software polling bound.

The actual patched read routine passed a host fake-MMIO test covering success,
error and stuck-zero status; existing single-byte SPMI and PMIC key tests also
passed. An OP8 firmware-autostart candidate compiled. No phone has run this
candidate, and there is no evidence that this loop caused any observed phone
lockup. It is not a fix for the separate CPU hard-lockup P0.

## Write-channel follow-up

The pinned U-Boot write path also waited indefinitely for a nonzero SPMI
status. The build patch now bounds that poll to 1000 one-microsecond delays;
the ACK 6.18 driver uses a 1000 us PMIC-arbiter timeout. If the write has not
completed, its actual PMIC outcome is uncertain. The patched U-Boot driver
therefore latches a bus-wide `bus_stuck` flag and rejects later reads and
writes on the same driver instance instead of issuing more commands. No
controller recovery is implemented by this patch. A software poll limit cannot
bound a single MMIO operation that itself hangs, nor prove device state after a
timeout. A host fake-MMIO test exercises the transformed upstream write path,
success, error, timeout and subsequent bus lockout. This does not establish a
real-phone timeout or fix the CPU P0; the changed build is not yet phone-tested.

The same bus lockout now applies to read completion timeouts as well: a
pending observer command also has an uncertain completion state. The host
model verifies that neither a later read nor write is sent after such a
timeout. This is intentionally conservative and has no automatic recovery.
