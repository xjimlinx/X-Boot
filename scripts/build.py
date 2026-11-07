#!/usr/bin/env python3
"""Build pinned U-Boot with the X-Boot command. Host operations only."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess

from usb_console import patch_usb_acm, patch_dwc3_qscratch, patch_dwc3_firmware_core, patch_dwc3_firmware_gadget
from menu_patch import patch_bootmenu, patch_menu_loop, firmware_menu_env
from keys_patch import patch_pmic_keys, patch_spmi_single_byte, patch_spmi_read_timeout, patch_spmi_v5_owner, patch_spmi_write_timeout
from phy_patch import patch_snps_resources
from rpmh_patch import patch_pm8150_usb_supplies, patch_rpmh_clock_stub, patch_rpmh_sync, patch_rpmh_rsc
from storage_patch import patch_qcom_ufs, patch_ufs_nop_probe

ROOT = Path(__file__).resolve().parents[1]
LOCK = json.loads((ROOT / "upstream.lock.json").read_text())["u-boot"]


def run(*args, **kwargs):
    return subprocess.run(list(map(str, args)), check=True, **kwargs)


def patch_pmic_gpio(original):
    changes = [
        ("#define REG_STATUS             0x08", "#define REG_STATUS             0x10"),
        ("\t_qcom_gpio_set_direction(dev, offset, input, value);",
         "\tret = _qcom_gpio_set_direction(dev, offset, input, value);\n\tif (ret < 0)\n\t\treturn ret;"),
        ("\t/* Set the right pull (no pull) */\n\tret = pmic_reg_write(plat->pmic, gpio_base + REG_DIG_PULL_CTL,\n\t\t\t     REG_DIG_PULL_NO_PU);\n\tif (ret < 0)\n\t\treturn ret;",
         "\t/* Keep firmware input bias: OP8 volume keys depend on the pull-up. */\n\tif (!input) {\n\t\tret = pmic_reg_write(plat->pmic, gpio_base + REG_DIG_PULL_CTL,\n\t\t\t\t     REG_DIG_PULL_NO_PU);\n\t\tif (ret < 0)\n\t\t\treturn ret;\n\t}"),
    ]
    for before, after in changes:
        if original.count(before) != 1:
            raise ValueError("pinned PMIC GPIO patch anchor changed")
        original = original.replace(before, after)
    return original


def prepare():
    src = ROOT / "external/u-boot"
    if not src.exists():
        run("git", "clone", "--depth", "1", "--branch", LOCK["tag"], LOCK["url"], src)
    actual = subprocess.check_output(["git", "-C", str(src), "rev-parse", "HEAD"], text=True).strip()
    if actual != LOCK["commit"]:
        raise ValueError(f"U-Boot commit mismatch: {actual}")
    generated = {"cmd/xboot.c", "cmd/xboot_bounds.h", "cmd/xboot_ddr.h", "board/qualcomm/xboot.env",
                 "cmd/Makefile", "cmd/Kconfig", "lib/lmb.c", "cmd/bootmenu.c",
                 "arch/arm/mach-snapdragon/board.c", "arch/arm/mach-snapdragon/xboot_runtime.h",
                 "drivers/gpio/qcom_pmic_gpio.c", "drivers/spmi/spmi-msm.c", "arch/arm/mach-snapdragon/xboot_ddr.h",
                 "drivers/usb/gadget/f_acm.c", "drivers/usb/dwc3/gadget.c", "drivers/usb/dwc3/xboot_dwc3_halt.h", "common/menu.c",
                 "cmd/xboot_menu.c", "cmd/xboot_menu.h", "cmd/xboot_menu_canvas.c",
                 "cmd/xboot_menu_canvas.h", "cmd/xboot_menu_font.h", "cmd/xboot_keys.c", "cmd/xboot_keys.h",
                 "cmd/xboot_usb_state.h", "drivers/usb/dwc3/dwc3-generic.c", "drivers/usb/dwc3/core.c",
                 "drivers/phy/qcom/phy-qcom-snps-femto-v2.c",
                 "drivers/clk/clk-stub.c", "drivers/clk/Makefile", "drivers/clk/xboot-rpmh-cxo.c",
                 "drivers/power/regulator/qcom-rpmh-regulator.c",                  "drivers/soc/qcom/rpmh.c",
                 "drivers/soc/qcom/rpmh-rsc.c",
                 "cmd/xboot_theme_generated.h"}
    generated.update({"cmd/xboot_settings.c", "cmd/xboot_settings.h"})
    for name in ("xboot_ufs_api.h", "xboot_ufs_contract.h", "xboot_ufs_handoff.h"):
        generated.update({"cmd/" + name, "drivers/ufs/" + name})

    generated.add("cmd/xboot_firmware.h")
    generated.update({"cmd/xboot_storage.c", "cmd/xboot_storage.h",
                      "cmd/xboot_storage_bounds.h", "drivers/ufs/ufs-qcom.c", "drivers/ufs/ufs-uclass.c",
                      "drivers/ufs/xboot_ufs_stop.h", "drivers/ufs/xboot_ufs_restart_probe.h", "drivers/ufs/xboot_ufs_smmu_observe.h"})
    generated.update({"cmd/xboot_state.c", "cmd/xboot_state.h",
                      "cmd/xboot_state_core.h", "cmd/xboot_state_extent.h"})
    status = subprocess.check_output(["git", "-C", str(src), "status", "--porcelain=v1",
                                      "-z", "--untracked-files=all"]).decode().split("\0")
    unexpected = [record for record in status if record and record[3:] not in generated]
    if unexpected:
        raise ValueError(f"unmanaged changes in pinned U-Boot checkout: {unexpected}")
    for dest, origin in (("cmd/xboot.c", "src/xboot.c"),
                         ("cmd/xboot_firmware.h", "src/xboot_firmware.h"),
                         ("cmd/xboot_state.c", "src/xboot_state.c"),
                         ("cmd/xboot_state.h", "src/xboot_state.h"),
                         ("cmd/xboot_state_core.h", "src/xboot_state_core.h"),
                         ("cmd/xboot_state_extent.h", "src/xboot_state_extent.h"),
                         ("cmd/xboot_storage.c", "src/xboot_storage.c"),
                         ("cmd/xboot_storage.h", "src/xboot_storage.h"),
                         ("cmd/xboot_storage_bounds.h", "src/xboot_storage_bounds.h"),
                         ("drivers/ufs/xboot_ufs_stop.h", "src/xboot_ufs_stop.h"),
                         ("drivers/ufs/xboot_ufs_restart_probe.h", "src/xboot_ufs_restart_probe.h"),
                         ("drivers/ufs/xboot_ufs_smmu_observe.h", "src/xboot_ufs_smmu_observe.h"),
                         ("cmd/xboot_settings.c", "src/xboot_settings.c"),
                         ("cmd/xboot_settings.h", "src/xboot_settings.h"),
                         ("cmd/xboot_keys.c", "src/xboot_keys.c"),
                         ("cmd/xboot_keys.h", "src/xboot_keys.h"),
                         ("cmd/xboot_usb_state.h", "src/xboot_usb_state.h"),
                         ("cmd/xboot_bounds.h", "src/xboot_bounds.h"),
                         ("cmd/xboot_ddr.h", "src/xboot_ddr.h"),
                         ("cmd/xboot_menu.c", "src/xboot_menu.c"),
                         ("cmd/xboot_menu.h", "src/xboot_menu.h"),
                         ("cmd/xboot_menu_canvas.c", "src/xboot_menu_canvas.c"),
                         ("cmd/xboot_menu_canvas.h", "src/xboot_menu_canvas.h"),
                         ("cmd/xboot_menu_font.h", "src/xboot_menu_font.h"),
                         ("arch/arm/mach-snapdragon/xboot_ddr.h", "src/xboot_ddr.h"),
                         ("board/qualcomm/xboot.env", "src/xboot.env")):
        shutil.copyfile(ROOT / origin, src / dest)
    for name in ("xboot_ufs_api.h", "xboot_ufs_contract.h", "xboot_ufs_handoff.h"):
        for folder in ("cmd", "drivers/ufs"):
            shutil.copyfile(ROOT / "src" / name, src / folder / name)
    # Optional design-tool theme (present only after "build image" in the editor).
    theme_header = ROOT / "src" / "xboot_theme_generated.h"
    if theme_header.exists():
        shutil.copyfile(theme_header, src / "cmd" / "xboot_theme_generated.h")
    elif (src / "cmd" / "xboot_theme_generated.h").exists():
        (src / "cmd" / "xboot_theme_generated.h").unlink()
    for dest, addition in (("cmd/Makefile", "\nobj-$(CONFIG_CMD_XBOOT) += xboot.o xboot_menu.o xboot_menu_canvas.o xboot_keys.o xboot_settings.o\nobj-$(CONFIG_XBOOT_STORAGE) += xboot_storage.o\nobj-$(CONFIG_XBOOT_STATE) += xboot_state.o\n"),
                           ("cmd/Kconfig", "\n" + (ROOT / "src/Kconfig").read_text())):
        # Always derive changes from the pinned source, making this idempotent.
        original = subprocess.check_output(["git", "-C", str(src), "show", f"HEAD:{dest}"], text=True)
        (src / dest).write_text(original + addition)
    # Reserve the ABL-carried FIT before board_late_init's LMB allocations.
    # No static addresses and no assumption that ABL emits /memreserve/ entries.
    dest = "lib/lmb.c"
    original = subprocess.check_output(["git", "-C", str(src), "show", f"HEAD:{dest}"], text=True)
    anchor = "\t\tboot_fdt_add_mem_rsv_regions(fdt_blob);\n"
    if original.count(anchor) != 1:
        raise ValueError("pinned LMB patch anchor changed")
    addition = '''
	if (IS_ENABLED(CONFIG_CMD_XBOOT) && fdt_blob) {
		int chosen = fdt_path_offset(fdt_blob, "/chosen"), len;
		const fdt32_t *p;
		u64 start = 0, end = 0;

		p = fdt_getprop(fdt_blob, chosen, "linux,initrd-start", &len);
		if (p && (len == 4 || len == 8))
			start = len == 8 ? ((u64)fdt32_to_cpu(p[0]) << 32) | fdt32_to_cpu(p[1]) : fdt32_to_cpu(p[0]);
		p = fdt_getprop(fdt_blob, chosen, "linux,initrd-end", &len);
		if (p && (len == 4 || len == 8))
			end = len == 8 ? ((u64)fdt32_to_cpu(p[0]) << 32) | fdt32_to_cpu(p[1]) : fdt32_to_cpu(p[0]);
		if (start && end > start && end - start <= 96 * 1024 * 1024)
			lmb_reserve(start, end - start, LMB_NOOVERWRITE);
	}
'''
    (src / dest).write_text(original.replace(anchor, anchor + addition))
    dest = "cmd/bootmenu.c"
    original = subprocess.check_output(["git", "-C", str(src), "show", f"HEAD:{dest}"], text=True)
    (src / dest).write_text(patch_bootmenu(original))
    dest = "common/menu.c"
    original = subprocess.check_output(["git", "-C", str(src), "show", f"HEAD:{dest}"], text=True)
    (src / dest).write_text(patch_menu_loop(original))
    # Keep the original Android DTB table for ABL, using our appended control
    # tree internally. Import only runtime metadata, never downstream drivers.
    dest = "arch/arm/mach-snapdragon/board.c"
    original = subprocess.check_output(["git", "-C", str(src), "show", f"HEAD:{dest}"], text=True)
    anchor = '\t/* Prefer memory information from internal DT if it\'s present */\n'
    if original.count(anchor) != 1:
        raise ValueError("pinned runtime FDT patch anchor changed")
    original = original.replace('#include "qcom-priv.h"',
                                '#include "qcom-priv.h"\n#include "xboot_runtime.h"')
    addition = '''\tif (IS_ENABLED(CONFIG_CMD_XBOOT) && internal_valid && external_valid &&
\t    !fdt_node_check_compatible(internal_fdt, 0, "oneplus,instantnoodle")) {
\t\tret = xb_runtime_merge(internal_fdt, external_fdt);
\t\tif (ret)
\t\t\tpanic("X-Boot runtime FDT import failed: %d\\n", ret);
\t}

'''
    (src / dest).write_text(original.replace(anchor, addition + anchor))
    shutil.copyfile(ROOT / "src/xboot_runtime.h", src / "arch/arm/mach-snapdragon/xboot_runtime.h")
    dest = "drivers/gpio/qcom_pmic_gpio.c"
    original = subprocess.check_output(["git", "-C", str(src), "show", f"HEAD:{dest}"], text=True)
    (src / dest).write_text(patch_pmic_keys(patch_pmic_gpio(original)))
    dest = "drivers/spmi/spmi-msm.c"
    original = subprocess.check_output(["git", "-C", str(src), "show", f"HEAD:{dest}"], text=True)
    (src / dest).write_text(patch_spmi_write_timeout(patch_spmi_v5_owner(patch_spmi_read_timeout(patch_spmi_single_byte(original)))))
    dest = "drivers/phy/qcom/phy-qcom-snps-femto-v2.c"
    original = subprocess.check_output(["git", "-C", str(src), "show", f"HEAD:{dest}"], text=True)
    (src / dest).write_text(patch_snps_resources(original))
    for dest, patch in [("drivers/clk/clk-stub.c", patch_rpmh_clock_stub),
                        ("drivers/power/regulator/qcom-rpmh-regulator.c", patch_pm8150_usb_supplies),
                        ("drivers/soc/qcom/rpmh.c", patch_rpmh_sync),
                        ("drivers/soc/qcom/rpmh-rsc.c", patch_rpmh_rsc)]:
        original = subprocess.check_output(["git", "-C", str(src), "show", f"HEAD:{dest}"], text=True)
        (src / dest).write_text(patch(original))
    shutil.copyfile(ROOT / "src/xboot_rpmh_cxo.c", src / "drivers/clk/xboot-rpmh-cxo.c")
    dest = "drivers/clk/Makefile"
    original = subprocess.check_output(["git", "-C", str(src), "show", f"HEAD:{dest}"], text=True)
    (src / dest).write_text(original + "\nobj-$(CONFIG_QCOM_RPMH) += xboot-rpmh-cxo.o\n")
    dest = "drivers/usb/gadget/f_acm.c"
    original = subprocess.check_output(["git", "-C", str(src), "show", f"HEAD:{dest}"], text=True)
    (src / dest).write_text(patch_usb_acm(original))
    dest = "drivers/usb/dwc3/dwc3-generic.c"
    original = subprocess.check_output(["git", "-C", str(src), "show", f"HEAD:{dest}"], text=True)
    (src / dest).write_text(patch_dwc3_qscratch(original))
    dest = "drivers/usb/dwc3/core.c"
    original = subprocess.check_output(["git", "-C", str(src), "show", f"HEAD:{dest}"], text=True)
    (src / dest).write_text(patch_dwc3_firmware_core(original))
    dest = "drivers/usb/dwc3/gadget.c"
    original = subprocess.check_output(["git", "-C", str(src), "show", f"HEAD:{dest}"], text=True)
    (src / dest).write_text(patch_dwc3_firmware_gadget(original))
    shutil.copyfile(ROOT / "src/xboot_dwc3_halt.h", src / "drivers/usb/dwc3/xboot_dwc3_halt.h")
    dest = "drivers/ufs/ufs-qcom.c"
    original = subprocess.check_output(["git", "-C", str(src), "show", f"HEAD:{dest}"], text=True)
    (src / dest).write_text(patch_qcom_ufs(original))
    dest = "drivers/ufs/ufs-uclass.c"
    original = subprocess.check_output(["git", "-C", str(src), "show", f"HEAD:{dest}"], text=True)
    (src / dest).write_text(patch_ufs_nop_probe(original))
    return src


def main():
    os.environ["SOURCE_DATE_EPOCH"] = "1790956800"
    os.environ["KBUILD_BUILD_USER"] = "xboot"
    os.environ["KBUILD_BUILD_HOST"] = "host"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=("op8", "qemu"))
    parser.add_argument("--jobs", type=int, default=32)
    parser.add_argument("--output", type=Path, help="isolated host build directory inside X-Boot")
    parser.add_argument("--source", type=Path, help="build an existing standalone X-Boot U-Boot fork")
    parser.add_argument("--storage", action="store_true",
                        help="opt in to experimental read-only independent FIT stores")
    parser.add_argument("--state", action="store_true",
                        help="opt in to explicitly bound private persistent settings; implies --storage")
    parser.add_argument("--firmware", action="store_true", help="experimental dedicated firmware command")
    parser.add_argument("--firmware-menu", action="store_true", help="manual WinPE menu entry; preserves settings and implies --firmware --state")
    parser.add_argument("--installed-windows-menu", action="store_true", help="explicit manual installed-Windows menu with stopped-HCE UFS handoff; host build, not deployment")
    parser.add_argument("--firmware-autostart", action="store_true", help="RAM-trial firmware autostart; implies --firmware")
    parser.add_argument("--typec-console", action="store_true", help="RAM-trial console with time to attach; implies --firmware")
    parser.add_argument("--ufs-observe", action="store_true", help="RAM diagnostic: report pre-stop UFSHCI state; implies --storage")
    parser.add_argument("--ufs-smmu-observe", action="store_true", help="RAM diagnostic: read inherited UFS SMMU streams; implies --ufs-observe")
    parser.add_argument("--ufs-warm-probe", action="store_true", help="RAM diagnostic: check queue stop before full UFS shutdown; implies --ufs-observe")
    parser.add_argument("--ufs-generic-restart-probe", action="store_true",
                        help="RAM diagnostic: standard HCE/link restart before final full stop; implies --ufs-warm-probe")
    parser.add_argument("--ufs-qcom-restart-probe", action="store_true",
                        help="RAM diagnostic: upstream QCOM clock/LCC pre-link setup; implies --ufs-generic-restart-probe")
    parser.add_argument("--ufs-nop-restart-probe", action="store_true",
                        help="RAM diagnostic: verify restarted link with original-owner NOP DMA; implies --ufs-qcom-restart-probe")
    parser.add_argument("--ufs-power-handoff", action="store_true",
                        help="explicit stopped-HCE platform transfer to paired firmware; no producer media exposure")
    args = parser.parse_args()
    if args.installed_windows_menu:
        if args.target != 'op8' or args.source or args.firmware_autostart or args.typec_console:
            raise ValueError('Installed Windows menu requires the normal OP8 integration profile')
        args.firmware_menu=True
        args.ufs_power_handoff=True
    if args.ufs_power_handoff:
        if ((args.firmware_menu and not args.installed_windows_menu) or args.ufs_warm_probe or
            args.ufs_generic_restart_probe or args.ufs_qcom_restart_probe or args.ufs_nop_restart_probe):
            raise ValueError("Power handoff requires a standalone trial or explicit installed menu without restart diagnostics")
        args.firmware = True
        args.ufs_smmu_observe = True
    args.ufs_qcom_restart_probe |= args.ufs_nop_restart_probe
    args.ufs_generic_restart_probe |= args.ufs_qcom_restart_probe
    args.ufs_warm_probe |= args.ufs_generic_restart_probe
    args.ufs_observe |= args.ufs_smmu_observe or args.ufs_warm_probe
    if args.ufs_observe:
        if args.target != "op8" or args.source:
            raise ValueError("UFS observation requires the OP8 integration source")
        args.storage = True
    if args.firmware_autostart and args.typec_console:
        raise ValueError("firmware autostart and Type-C console are mutually exclusive")
    if args.firmware_menu:
        if args.firmware_autostart or args.typec_console or args.source or (args.ufs_observe and not args.installed_windows_menu):
            raise ValueError('Firmware menu requires the normal integration menu without diagnostic autostart')
        args.state = True
    args.firmware |= args.firmware_autostart or args.typec_console or args.firmware_menu
    if args.firmware and (args.source or (args.state and not args.firmware_menu)):
        raise ValueError("Firmware trials require integration source and no persistent settings")
    if args.state:
        args.storage = True
    out = (args.output or ROOT / "build" / args.target).resolve()
    if not out.is_relative_to(ROOT):
        raise ValueError("build output must stay inside X-Boot")
    if args.source:
        src = args.source.resolve()
        if not src.is_relative_to(ROOT) or not (src / ".git").exists():
            raise ValueError("fork source must be a Git checkout inside X-Boot")
        run("git", "-C", src, "merge-base", "--is-ancestor", LOCK["commit"], "HEAD")
        if not (src / "configs" / f"xboot_{args.target}_defconfig").is_file():
            raise ValueError("standalone X-Boot target configuration missing")
    else:
        src = prepare()
    if args.firmware_menu:
        path = src / 'board/qualcomm/xboot.env'
        path.write_text(firmware_menu_env(path.read_text(),installed=args.installed_windows_menu))
    if args.firmware_autostart or args.typec_console:
        path = src / "board/qualcomm/xboot.env"
        lines = path.read_text().splitlines()
        command = "menucmd=sleep 8; xboot menu-console" if args.typec_console else "menucmd=sleep 3; xboot firmware"
        lines = [command if line.startswith("menucmd=") else line for line in lines]
        path.write_text("\n".join(lines) + "\n")
    out.mkdir(parents=True, exist_ok=True)
    def make(*targets):
        run("make", "-C", src, f"O={out}", "CROSS_COMPILE=aarch64-linux-gnu-", *targets)
    if args.source:
        make(f"xboot_{args.target}_defconfig")
    else:
        make("qcom_defconfig" if args.target == "op8" else "qemu_arm64_defconfig")
        fragment = ROOT / "configs" / ("instantnoodle.config" if args.target == "op8" else "qemu.config")
        run("bash", src / "scripts/kconfig/merge_config.sh", "-m", "-O", out, out / ".config", fragment,
            cwd=src)
    if args.storage:
        if args.source:
            raise ValueError("--storage requires the current integration source, not an old fork")
        run(src / "scripts/config", "--file", out / ".config", "--enable", "XBOOT_STORAGE")
    if args.state:
        run(src / "scripts/config", "--file", out / ".config", "--enable", "XBOOT_STATE")
    if args.firmware:
        run(src / "scripts/config", "--file", out / ".config", "--enable", "XBOOT_FIRMWARE")
    if args.ufs_observe:
        run(src / "scripts/config", "--file", out / ".config", "--enable", "XBOOT_UFS_OBSERVE")
    if args.ufs_smmu_observe:
        run(src / "scripts/config", "--file", out / ".config", "--enable", "XBOOT_UFS_SMMU_OBSERVE")
    if args.ufs_warm_probe:
        run(src / "scripts/config", "--file", out / ".config", "--enable", "XBOOT_UFS_WARM_PROBE")
    if args.ufs_generic_restart_probe:
        run(src / "scripts/config", "--file", out / ".config", "--enable", "XBOOT_UFS_GENERIC_RESTART_PROBE")
    if args.ufs_qcom_restart_probe:
        run(src / "scripts/config", "--file", out / ".config", "--enable", "XBOOT_UFS_QCOM_RESTART_PROBE")
    if args.ufs_nop_restart_probe:
        run(src / "scripts/config", "--file", out / ".config", "--enable", "XBOOT_UFS_NOP_RESTART_PROBE")
    if args.ufs_power_handoff:
        run(src / "scripts/config", "--file", out / ".config", "--enable", "XBOOT_UFS_POWER_HANDOFF")
    make("olddefconfig")
    if args.storage and "CONFIG_XBOOT_STORAGE=y" not in (out / ".config").read_text():
        raise ValueError("storage loader dependencies are not enabled")
    if args.state and "CONFIG_XBOOT_STATE=y" not in (out / ".config").read_text():
        raise ValueError("private settings dependencies are not enabled")
    if args.firmware and "CONFIG_XBOOT_FIRMWARE=y" not in (out / ".config").read_text():
        raise ValueError("firmware command dependencies are not enabled")
    if args.ufs_observe and "CONFIG_XBOOT_UFS_OBSERVE=y" not in (out / ".config").read_text():
        raise ValueError("UFS observation dependencies are not enabled")
    if args.ufs_smmu_observe and "CONFIG_XBOOT_UFS_SMMU_OBSERVE=y" not in (out / ".config").read_text():
        raise ValueError("UFS SMMU observation dependencies are not enabled")
    if args.ufs_warm_probe and "CONFIG_XBOOT_UFS_WARM_PROBE=y" not in (out / ".config").read_text():
        raise ValueError("UFS warm probe dependencies are not enabled")
    if args.ufs_generic_restart_probe and "CONFIG_XBOOT_UFS_GENERIC_RESTART_PROBE=y" not in (out / ".config").read_text():
        raise ValueError("UFS generic restart probe dependencies are not enabled")
    if args.ufs_qcom_restart_probe and "CONFIG_XBOOT_UFS_QCOM_RESTART_PROBE=y" not in (out / ".config").read_text():
        raise ValueError("UFS QCOM restart probe dependencies are not enabled")
    if args.ufs_nop_restart_probe and "CONFIG_XBOOT_UFS_NOP_RESTART_PROBE=y" not in (out / ".config").read_text():
        raise ValueError("UFS NOP restart probe dependencies are not enabled")
    if args.ufs_power_handoff and "CONFIG_XBOOT_UFS_POWER_HANDOFF=y" not in (out / ".config").read_text():
        raise ValueError("UFS power handoff dependencies are not enabled")
    if (args.firmware_autostart or args.typec_console) and "CONFIG_CMD_SLEEP=y" not in (out / ".config").read_text():
        raise ValueError("firmware autostart requires the explicit console-attach delay")
    make(f"-j{args.jobs}")
    config = (out / ".config").read_text()
    required = ["CONFIG_CMD_XBOOT=y", "CONFIG_ENV_IS_NOWHERE=y", "CONFIG_SHA256=y"]
    if not all(item in config for item in required):
        raise ValueError("required X-Boot settings missing")
    if args.target == "op8" and any(f"CONFIG_{item}=y" in config for item in
            ("XBOOT_QEMU_TEST", "FASTBOOT_FLASH", "USB_FUNCTION_MASS_STORAGE", "DFU",
             "CMD_WRITE", "FAT_WRITE", "CMD_EXT4_WRITE", "CMD_MMC", "CMD_SCSI",
             "CMD_EEPROM", "CMD_I2C", "CMD_USB", "CMD_SAVEENV")):
        raise ValueError("phone config unexpectedly enables a forbidden feature")
    print(f"X-Boot build complete: {out}")


if __name__ == "__main__":
    main()
