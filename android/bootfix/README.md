# Android theme boot barrier repair

Current deployment (2026-10-04): the theme observer is installed and real
Android audio is enabled again at the user's request. The diagnostic primary
audio override and SoundTrigger selector are no longer in the boot ramdisk.
The inactive diagnostic HAL file is retained for rollback, but is not loaded.
The separate native-audio root cause and reproducible kernel repair are in
`lpi-clock-defer/`; the repaired LPI driver propagates `-EPROBE_DEFER` instead
of permanently caching missing clocks. Native Kona soundcard/HAL startup and
ordinary persistent X-Boot boot were verified, kernel-to-boot-completion
16.233 seconds. Speaker backend XML has its own minimal F74 vendor build in
`scripts/build_f74_speaker_vendor.py`. See the deployment record for exact
device hashes and remaining listening/Linux validation.

The 2026-10-04 boot log demonstrates a ThemeManager boot dependency cycle:

- 12.142: ThemeInitializationObserver installs the WindowManager theme blocker.
- 47.464: it begins waiting for an initial wallpaper color-change event.
- 48.232: WindowManager starts its normal screen-enabling/30-second timeout path.
- 78.239: WindowManager forces display enabled after the timeout.
- 78.351: only after boot animation completion, PHASE_BOOT_COMPLETED forces theme initialization.
- 78.360: normal initialization reports ready and finally removes the theme blocker.

`DisplayContent.shouldWaitForSystemDecorWindowsOnBoot()` explicitly waits for
`mThemeReady`. The timeout bypasses that predicate, which allows the event used
by the original observer's fallback to occur. The log proves this outstanding
condition, but does not prove it is the only outstanding window predicate.

`WallpaperManagerService.LocalService.addOnColorsChangedListener()` does not
replay colors. `getWallpaperColors()` reads existing primaryColors; it does not
extract a default image. Wallpaper attachment requests colors only if those
colors are null. Thus an existing/persisted color can produce no new event.
Registration happens at phase500, whereas wallpaper data is loaded at550 and
initial-user binding at600. A registration-time snapshot alone is insufficient.

The patched production Java in this directory:

1. Registers the listener before posting a cached-state read.
2. Re-reads current-user colors on the background handler at phase600, after
   WallpaperManager's same phase (verified service order and log at47.769).
3. If no colors exist then, runs normal initialization with the existing
   user/device fallback seeds. ThemeManagerImpl already supports this path in
   getEffectiveSeedColors; it is the same real initialization used by the old
   post-BOOT_COMPLETED fallback, moved before its circular dependency.
4. Retains checkAndSignalReady and overlay-change confirmation. It does not
   force mThemeReady, shorten the timeout, disable wallpaper checks, or mutate
   wallpaper/theme preferences. Steady-state listeners registered by normal
   initialization still apply real wallpaper colors when subsequently received.
5. Claims initialization using AtomicBoolean.compareAndSet, so queued state
   reads, callbacks and boot-phase fallback cannot initialize twice.

ImageWallpaper has DEBUG=false in the reference; absence of its draw debug
messages is not proof of no drawing. The framework has a valid PNG default
wallpaper resource, and absence of `/data/.../wallpaper` is a valid default
fallback state. The initial log's WallpaperCropper invalid-data message alone
is not enough to prove the default drawable was missing. Rendering or another
undrawn window may need separate diagnosis if boot remains blocked after this
repair.

Only files in X-Boot were edited. `source.patch` and `tests.patch` target the
read-only AOSP reference paths for the parent owner's independent compilation.
`review.json` locks original/patched source hashes. This agent did not compile
Android outputs or contact a phone.

Host verification:

```sh
python3 tests/test_android_theme_bootfix.py
```

This compiles the actual patched production observer with javac and host
Android-boundary stubs, then runs eight cases: cached, late-loaded, missing
colors, duplicate sources, overlay confirmation, stale user, twelve concurrent
callbacks, and no wallpaper service. All passed. It does not simulate palette
production, Android Binder/rendering, or hardware boot. The corresponding
AOSP test patch adds five regression cases; instrumentation was not run.

Device acceptance belongs to the parent: verify installed class/artifact,
normal initialized theme and wallpaper, no BOOT_TIMEOUT, no forced display,
ordinary input/keyguard readiness, then a subsequent boot with cached colors.
Do not remove the startup barriers to manufacture a faster result.


## Reproducible service binary replacement

`scripts/build_android_bootfix.py` compiles only the observer against the exact
local service/framework class inputs. D8 produces five observer-owned classes;
`MergeThemeDex.java` replaces those definitions in the device-matching original
three-DEX services.jar. It does not rerun shrinking or rebuild unrelated services.
Every other original class is reserialized canonically before and after merging;
18,690 untouched class definitions, including instructions, annotations and debug
items, have identical canonical bytes. Original non-DEX resources are retained.
The new wallpaper query's signature also exists in the unchanged installed class.
Inputs and tools are SHA-256 locked in `artifacts/android-bootfix/services-manifest.json`.

The external dexlib2 2.5.2 JAR is required only as a host build dependency (Apache
2.0, https://github.com/JesusFreke/smali). It is downloaded under ignored artifacts,
SHA-256 `5a5c8982d8bd7d6e3bb1a0713049e3c78b719ec32b20f6b619885cec30a0dd61`.
No dependency or generated Android binary is committed or redistributed.

```sh
mkdir -p artifacts/android-bootfix/tools
curl -fL -o artifacts/android-bootfix/tools/dexlib2-2.5.2.jar \
  https://repo.maven.apache.org/maven2/org/smali/dexlib2/2.5.2/dexlib2-2.5.2.jar
python3 scripts/build_android_bootfix.py
python3 tests/test_android_theme_bootfix.py
python3 scripts/build_silent_soundtrigger.py
python3 -m unittest discover -s tests -p 'test_silent_soundtrigger.py' -v
```

The sound-trigger module is explicitly diagnostic-only: real AOSP HAL 1.3 ABI,
successful properties queries, zero wakeup/model/capture capabilities, and ENOSYS
for model operations. It never accesses sound cards, microphones or sockets. The
separate boot profile chooses `ro.hardware.sound_trigger.primary=xboot_silent`
and retains `ro.hardware.audio.primary=default`, as documented in RAMDISK.md.
It addresses the wait in this required silent configuration; it does not repair
the physical WCD938x/SoundWire codec's deferred probe or restore sound/voice wakeup.

The partition builder operates only on exact hashed backup copies. Partition
sizes, existing AVB hashtrees/FEC, userdata, Linux root and calibration persist are
preserved. A complete EROFS inventory comparison is mandatory before deployment.
Installers default to a host plan; authorized `--apply` is for this serial only.
Boot-time acceptance still requires real-device logs from ordinary persistent
X-Boot startup, correct patch hashes/properties, initialized theme, no 30-second
BOOT_TIMEOUT, and a second boot to distinguish ART cache work from persistent
startup delays. Host tests alone are not device acceptance.
