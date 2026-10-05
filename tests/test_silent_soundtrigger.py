"""Real AOSP-header functional tests and ARM32/Bionic link verification."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
AOSP = ROOT.parent / "AOSP-OP8"
sys.path.insert(0, str(ROOT / "scripts"))
from build_silent_soundtrigger import build, header_flags


class SilentSoundTriggerTest(unittest.TestCase):
    def test_hmi_native_functions_and_guarded_outputs(self):
        clang = AOSP / "prebuilts/clang/host/linux-x86/clang-r584948/bin/clang"
        with tempfile.TemporaryDirectory(prefix="xboot-silent-st-native-") as work:
            binary = Path(work) / "native"
            command = [str(clang), "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-O1",
                       "-fsanitize=address,undefined", "-fno-omit-frame-pointer", "-no-pie"]
            subprocess.run(command + header_flags(AOSP) +
                           [str(ROOT / "android/bootfix/sound_trigger_silent.c"),
                            str(ROOT / "tests/silent_soundtrigger.c"),
                            "-Wl,--wrap=calloc", "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_arm32_real_headers_bionic_and_no_hardware_imports(self):
        with tempfile.TemporaryDirectory(prefix="xboot-silent-st-arm-") as work:
            out = Path(work)
            report = build(AOSP, out)
            self.assertEqual(report["needed"], ["libc.so"])
            self.assertFalse(report["voice_wakeup_supported"])
            self.assertFalse(report["hardware_io"])
            self.assertFalse(report["codec_fixed"])
            self.assertEqual(report["device_api"], "1.3")
            self.assertEqual(json.loads((out / "build.json").read_text())["output_sha256"], report["output_sha256"])


if __name__ == "__main__":
    unittest.main()
