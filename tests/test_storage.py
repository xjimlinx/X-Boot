"""Host regressions compile actual storage/UFS policy with ASAN and UBSAN."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from storage_patch import patch_qcom_ufs, patch_ufs_nop_probe
from bind_stores import bind, properties
from test_repack_xboot import fit
import libfdt


class StorageTest(unittest.TestCase):
    def test_power_handoff_contract_and_irreversible_owner_state(self):
        with tempfile.TemporaryDirectory(prefix="xboot-ufs-power-") as work:
            binary = Path(work) / "power"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-no-pie", "-I", str(ROOT / "src"),
                            str(ROOT / "tests/ufs_power_handoff.c"), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True, stdout=subprocess.DEVNULL)

    def test_generic_restart_never_starts_dma_and_always_fully_stops(self):
        registers = (ROOT / "external/u-boot/drivers/ufs/ufshci.h").read_text()
        registers = registers[registers.index("/* UFSHCI Registers */"):
                              registers.index("/* Controller capability masks */")]
        harness = (ROOT / "tests/ufs_restart_probe.c").read_text().replace("/* UFSHCI_REGISTERS */", registers)
        with tempfile.TemporaryDirectory(prefix="xboot-ufs-restart-") as work:
            source, binary = Path(work) / "restart.c", Path(work) / "restart"
            source.write_text(harness)
            for flags in ([], ["-DCONFIG_XBOOT_UFS_QCOM_RESTART_PROBE"],
                          ["-DCONFIG_XBOOT_UFS_QCOM_RESTART_PROBE", "-DCONFIG_XBOOT_UFS_NOP_RESTART_PROBE"]):
                subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                                "-fsanitize=address,undefined", "-no-pie", "-I", str(ROOT / "src"),
                                *flags, str(source), "-o", str(binary)], check=True)
                subprocess.run([str(binary)], check=True, stdout=subprocess.DEVNULL)

    def test_original_owner_nop_wrapper_never_queries_or_runs_task_queue(self):
        original = subprocess.check_output(["git", "-C", str(ROOT / "external/u-boot"),
            "show", "HEAD:drivers/ufs/ufs-uclass.c"], text=True)
        patched = patch_ufs_nop_probe(original)
        wrapper = patched.split("#ifdef CONFIG_XBOOT_UFS_NOP_RESTART_PROBE", 1)[1].split("#endif", 1)[0]
        registers = (ROOT / "external/u-boot/drivers/ufs/ufshci.h").read_text()
        registers = registers[registers.index("/* UFSHCI Registers */"):
                              registers.index("/* Controller capability masks */")]
        harness = (ROOT / "tests/ufs_restart_nop.c").read_text().replace("/* UFSHCI_REGISTERS */", registers).replace("/* ACTUAL_NOP_WRAPPER */", wrapper)
        with tempfile.TemporaryDirectory(prefix="xboot-ufs-nop-") as work:
            source, binary = Path(work) / "nop.c", Path(work) / "nop"
            source.write_text(harness)
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-no-pie",
                            str(source), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True, stdout=subprocess.DEVNULL)
        for bad in ("", patched):
            with self.assertRaises(ValueError):
                patch_ufs_nop_probe(bad)

    def test_warm_probe_preserves_hce_and_falls_back_to_cold_stop(self):
        registers = (ROOT / "external/u-boot/drivers/ufs/ufshci.h").read_text()
        registers = registers[registers.index("/* UFSHCI Registers */"):
                              registers.index("/* Controller capability masks */")]
        harness = (ROOT / "tests/ufs_warm_probe.c").read_text().replace("/* UFSHCI_REGISTERS */", registers)
        with tempfile.TemporaryDirectory(prefix="xboot-ufs-warm-") as work:
            source, binary = Path(work) / "warm.c", Path(work) / "warm"
            source.write_text(harness)
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-no-pie", "-I", str(ROOT / "src"),
                            str(source), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True, stdout=subprocess.DEVNULL)

    def test_smmu_snapshot_bounded_fake_mmio(self):
        with tempfile.TemporaryDirectory(prefix="xboot-ufs-smmu-") as work:
            binary = Path(work) / "snapshot"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-no-pie", "-I", str(ROOT / "src"),
                            str(ROOT / "tests/ufs_smmu_observe.c"), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True, stdout=subprocess.DEVNULL)

    def test_actual_close_failure_stays_latched(self):
        source = (ROOT / "src/xboot_storage.c").read_text()
        functions = source[source.index("static bool xb_storage_opened"):
                           source.index("static int xb_storage_open(void)")]
        harness = (ROOT / "tests/storage_close.c").read_text().replace("/* STORAGE_CLOSE */", functions)
        with tempfile.TemporaryDirectory(prefix="xboot-storage-close-") as work:
            source, binary = Path(work) / "close.c", Path(work) / "close"
            source.write_text(harness)
            subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-no-pie", str(source),
                            "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_bind_preserves_fallback_and_rejects_ambiguous_input(self):
        blob = fit()
        values = {"android": "11111111-2222-4333-8444-555555555555",
                  "linux": "66666666-7777-4888-8999-AAAAAAAAAAAA"}
        out = bind(blob, values)
        before, after = libfdt.Fdt(blob), libfdt.Fdt(out)
        for name in ("images", "configurations"):
            self.assertEqual(properties(before, before.path_offset('/' + name)),
                             properties(after, after.path_offset('/' + name)))
        self.assertEqual(after.getprop(after.path_offset('/xboot-stores/linux'),
                                       'partuuid').as_str(), values['linux'].lower())
        for bad in ({}, {"other": values['linux']}, {"linux": "bad"},
                    {"linux": values['linux'] + "0"},
                    {"android": values['linux'], "linux": values['linux'].lower()}):
            with self.assertRaises(ValueError):
                bind(blob, bad)
        with self.assertRaises(ValueError):
            bind(out, values)

    def test_file_bindings_share_partition_but_not_image_path(self):
        uuid = '11111111-2222-4333-8444-555555555555'
        values = {role: {'partuuid': uuid, 'partition-label': 'linux_root',
                         'path': '/boot/xboot-store/' + role + '.itb'}
                  for role in ('android', 'linux')}
        output = libfdt.Fdt(bind(fit(), values))
        for role in values:
            node = output.path_offset('/xboot-stores/' + role)
            self.assertEqual(output.getprop(node, 'path').as_str(), values[role]['path'])
        for path in ('relative', '/', '/boot/../linux.itb', '/boot//linux.itb', '/boot/file;reset'):
            with self.assertRaises(ValueError):
                bind(fit(), {'linux': {**values['linux'], 'path': path}})
        with self.assertRaises(ValueError):
            bind(fit(), {'android': values['android'], 'linux': values['android']})

    def test_native_bounds_and_ufs_quiescence(self):
        registers = (ROOT / "external/u-boot/drivers/ufs/ufshci.h").read_text()
        registers = registers[registers.index("/* UFSHCI Registers */"):
                              registers.index("/* Controller capability masks */")]
        harness = (ROOT / "tests/storage.c").read_text().replace("/* UFSHCI_REGISTERS */", registers)
        with tempfile.TemporaryDirectory(prefix="xboot-storage-") as work:
            source, binary = Path(work) / "storage.c", Path(work) / "storage"
            source.write_text(harness)
            for flags in ([], ["-DCONFIG_XBOOT_UFS_OBSERVE"]):
                subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                                "-fsanitize=address,undefined", "-no-pie", "-I", str(ROOT / "src"),
                                *flags, str(source), "-o", str(binary)], check=True)
                subprocess.run([str(binary)], check=True, stdout=subprocess.DEVNULL)

    def test_patch_refuses_a_different_driver(self):
        original = subprocess.check_output(["git", "-C", str(ROOT / "external/u-boot"),
            "show", "HEAD:drivers/ufs/ufs-qcom.c"], text=True)
        patched = patch_qcom_ufs(original)
        self.assertIn(".remove\t\t= xboot_qcom_ufs_remove", patched)
        for bad in ("", patched, original.replace("ufs_qcom_probe,", "other_probe,")):
            with self.assertRaises(ValueError):
                patch_qcom_ufs(bad)


if __name__ == "__main__":
    unittest.main()
