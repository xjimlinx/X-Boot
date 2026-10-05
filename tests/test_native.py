"""Host-only regressions for the actual native policy helpers and FIT gate."""
from pathlib import Path
import subprocess
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build import patch_pmic_gpio

ROOT = Path(__file__).resolve().parents[1]


class NativeTest(unittest.TestCase):
    def test_pmic_gpio_reads_input_and_preserves_bias(self):
        source = subprocess.check_output(["git", "-C", str(ROOT / "external/u-boot"),
                                          "show", "HEAD:drivers/gpio/qcom_pmic_gpio.c"], text=True)
        source = patch_pmic_gpio(source)
        constants = source[source.index("#define REG_OFFSET"):source.index("struct qcom_pmic_gpio_data")]
        direction = source[source.index("static int _qcom_gpio_set_direction("):
                           source.index("static int qcom_gpio_direction_input(")]
        read = source[source.index("static int qcom_gpio_get_value("):
                      source.index("static int qcom_gpio_set_value(")]
        wrapper = (ROOT / "tests/pmic_gpio.c").read_text()
        with tempfile.TemporaryDirectory(prefix="xboot-pmic-") as work:
            harness = Path(work) / "gpio.c"
            harness.write_text(wrapper.replace("/* DRIVER_CONSTANTS */", constants)
                               .replace("/* DRIVER_FUNCTIONS */", direction + read))
            binary = Path(work) / "gpio"
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-no-pie", str(harness),
                            "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_bounds_with_sanitizers(self):
        with tempfile.TemporaryDirectory(prefix="xboot-test-") as work:
            binary = Path(work) / "bounds"
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-g",
                            "-fsanitize=address,undefined", "-fno-omit-frame-pointer", "-no-pie",
                            "-I", str(ROOT / "src"), str(ROOT / "tests/bounds.c"),
                            "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_native_fit_rejects_unrecognized_hash_child(self):
        # Compile xb_part and xb_string verbatim; spy on the upstream verifier.
        # This checks the gate, not SHA-256 itself (covered by the QEMU suite).
        source = (ROOT / "src/xboot.c").read_text()
        string = source[source.index("static const char *xb_string("):source.index("static bool xb_ram(")]
        part = source[source.index("static int xb_part("):source.index("static int xb_entry(")]
        wrapper = (ROOT / "tests/fit_gate.c").read_text()
        with tempfile.TemporaryDirectory(prefix="xboot-fit-test-") as work:
            harness = Path(work) / "gate.c"
            harness.write_text(wrapper.replace("/* NATIVE_FUNCTIONS */", string + part))
            binary = Path(work) / "gate"
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-Wno-sign-compare", "-fsanitize=address,undefined", "-no-pie",
                            str(harness), "-lfdt", "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    unittest.main()
