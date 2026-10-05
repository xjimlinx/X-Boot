# Menu presentation

## Portable rendering contract

`xboot_menu_canvas.c` and its generated font header contain only integer C
geometry and pixel operations. They have no U-Boot, GPIO, PMIC, USB or model
dependencies. A platform supplies a validated `xb_canvas`: writable pixel
storage, dimensions, byte stride, total allocation size and one supported pixel
format. Minimum viewport is 320 × 480; RGB565 and four 32-bit layouts share the
same renderer. The platform adapter owns allocation, input, framebuffer
presentation, cache synchronization and boot commands.

Icons use explicit `xb_menu_role` IDs: XeinOS, Arch, verify, systems, console,
exit and generic. `xb_canvas_icon()` draws a role within a caller-specified
optical box; `xb_canvas_entry_role()` accepts an explicit role for reordered
menus. The existing `xb_canvas_entry()` is a compatibility wrapper mapping the
current menu indices to roles. No icon is inferred from a title, language,
command or hardware name. Each icon uses the same 24-unit vector coordinate
system, round-ended stroke and four-sample integer coverage. Card icons share
one size and center line; single-line labels are centered using font cap height.
Exit uses the same stroke family alongside its centered footer label. Selected
icons brighten against the existing red tile; unselected icons use warm gray.
The icon column preserves the existing title inset and never enlarges a card.

For another platform, reuse the canvas/role APIs and replace only
`xboot_menu.c`'s display, allocation and presentation adapter. Preserve the
offscreen composition and dirty-region contract below; do not add machine
logic to icon selection. Native icons are repository-authored geometric paths,
with no bitmap loader, external icon font or platform resource dependency.

## Presentation and verification

The menu draws into an allocated shadow canvas, then publishes completed pixels
to the existing U-Boot framebuffer. The first menu frame, boot transition and
information result page publish a full frame. Selection changes redraw only the
old and new entry bands, copy both bands, mark both regions as damaged and call
`video_sync()` once. The header, logo and unrelated entries remain untouched.
Long labels can extend outside a rounded card at small resolutions, so the dirty
band covers the display width at that card's height. Each band is cleared in the
shadow before alpha glyph blending; this prevents old highlights or glyph edges
from accumulating. Countdown updates publish only their caption band; identical
selection and countdown values do not redraw or flush.

At 1080 × 2400 with a 32-bit tightly packed framebuffer, the shadow uses
10,368,000 bytes. Framebuffer dimensions, pixel format, rotation, stride and
storage are validated before allocation. Allocation or stdio setup failure
leaves the original text menu and transports available. Menu exit restores
stdout/stderr and frees the shadow; stdin is never changed.

This avoids exposing the previous full-screen clear and all intermediate drawing
operations to panel scanout. It does not provide a hardware page flip or vertical
blank synchronization: the simple framebuffer interface offers neither. Any
remaining scanout tearing during the brief region copy requires device
validation and cannot be ruled out by host tests.

`xb_menu_result(title, line1, line2, success)` renders a matching information
page, starting a graphics session if needed. It returns 1 for graphics or 0 for
text fallback. `xb_menu_result_end()` restores stdio and releases the shadow
without replacing the result page with a console transition. The command owner
waits for input and controls the external menu
loop; the renderer neither reads input nor recursively enters bootmenu.

Run `python3 -m unittest discover -s tests -p test_menu.py -v`. The real renderer
runs under AddressSanitizer/UndefinedBehaviorSanitizer at portrait and landscape
sizes in five supported pixel formats. Incremental entry updates must match a
fresh full render byte for byte. The actual U-Boot adapter is compiled with host
video/env mocks to verify that the live framebuffer remains unchanged until
composition finishes, selection uses two damage calls and one sync, untouched
bands and row padding remain unchanged, countdown updates are local, and failed
allocation/environment setup and repeated begin/end sessions release resources.
Every semantic icon also runs at 8- and 52-pixel sizes in all five pixel formats;
changed pixels must remain inside its specified centered box. Existing canary
and row-padding checks cover clipping and small-view rendering.

Preview generation:

```sh
cc -std=gnu11 -O2 -Isrc src/xboot_menu_canvas.c tests/menu_canvas.c -o /tmp/xboot-menu-preview
/tmp/xboot-menu-preview /tmp/xboot-menu.ppm
/tmp/xboot-menu-preview /tmp/xboot-menu-result.ppm result
python3 -c "from PIL import Image; Image.open('/tmp/xboot-menu.ppm').save('artifacts/menu-preview.png'); Image.open('/tmp/xboot-menu-result.ppm').save('artifacts/menu-result.png')"
```
