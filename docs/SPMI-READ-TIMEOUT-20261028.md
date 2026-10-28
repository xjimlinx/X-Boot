# SPMI read completion bound

The pinned U-Boot Qualcomm SPMI read routine waits indefinitely while the
observer status register remains zero. This can hang X-Boot when a request
does not complete. The integration patch bounds that status loop to 1000
iterations with 1 us delay and returns `-ETIMEDOUT`; successful and nonzero
error status retain the existing behavior. It changes no PMIC register or
command selection and does not alter the write routine. A stalled MMIO access
itself cannot be interrupted by this software polling bound.

The actual patched read routine passed a host fake-MMIO test covering success,
error and stuck-zero status; existing single-byte SPMI and PMIC key tests also
passed. An OP8 firmware-autostart candidate compiled. No phone has run this
candidate, and there is no evidence that this loop caused any observed phone
lockup. It is not a fix for the separate CPU hard-lockup P0.
