"""Actual provider/RSC regression checks for the OP8 USB resources."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from rpmh_patch import patch_pm8150_usb_supplies,patch_rpmh_rsc,patch_rpmh_sync,patch_rpmh_clock_stub


def original(path):
    return subprocess.check_output(['git','-C',ROOT/'external/u-boot','show','HEAD:'+path],text=True)


def native(name,replacements):
    with tempfile.TemporaryDirectory(prefix='xboot-rpmh-') as temp:
        c=Path(temp)/'test.c';binary=Path(temp)/'test'
        wrapper=(ROOT/'tests'/name).read_text()
        for key,value in replacements.items():wrapper=wrapper.replace(key,value)
        c.write_text(wrapper)
        subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-Wno-sign-compare','-fsanitize=address,undefined',
                        '-no-pie',str(c),'-o',str(binary)],check=True)
        subprocess.run([str(binary)],check=True,timeout=10)


class RpmhTest(unittest.TestCase):
    def test_actual_rpmh_api_sets_synchronous_ack_and_propagates_error(self):
        source=patch_rpmh_sync(original('drivers/soc/qcom/rpmh.c'))
        native('rpmh_sync.c',{'/* ACTUAL_RPMH_API */':source[source.index('#define DEFINE_RPMH_MSG_ONSTACK'): ]})

    def test_actual_rsc_polls_completion_for_correct_tcs_and_has_bounds(self):
        source=patch_rpmh_rsc(original('drivers/soc/qcom/rpmh-rsc.c'))
        constants=source[source.index('enum {'):source.index('static inline void __iomem *')]
        constants=constants[:constants.index('static u32 rpmh_rsc_reg_offset_ver_3_0[]')]
        functions=source[source.index('static inline void __iomem *'):source.index('static int rpmh_probe_tcs_config(')]
        bitops=original('include/linux/bitops.h')
        parts=[]
        for name in ['generic_set_bit','generic_clear_bit']:
            start=bitops.index('static inline void '+name+'(')
            parts.append(bitops[start:bitops.index('\n}',start)+2])
        native('rpmh_rsc.c',{'/* ACTUAL_RSC_CONSTANTS */':constants,'/* ACTUAL_RSC_FUNCTIONS */':functions,
                              '/* ACTUAL_UBOOT_GENERIC_BITOPS */':'\n'.join(parts)})

    def test_real_cxo_provider_votes_and_rejects_unsupported_ids(self):
        source=(ROOT/'src/xboot_rpmh_cxo.c').read_text()
        native('rpmh_cxo.c',{'/* ACTUAL_CXO_PROVIDER */':source[source.index('struct xb_rpmh_cxo {'):source.index('static const struct clk_ops xb_cxo_ops')]})
        self.assertNotIn('qcom,sm8250-rpmh-clk',patch_rpmh_clock_stub(original('drivers/clk/clk-stub.c')))

    def test_actual_pm8150_table_and_binding_create_phy_supplies(self):
        source=patch_pm8150_usb_supplies(original('drivers/power/regulator/qcom-rpmh-regulator.c'))
        start=source.index('static const struct rpmh_vreg_init_data pm8150_vreg_data[]')
        table=source[start:source.index('};',start)+2]
        start=source.index('static const struct rpmh_vreg_init_data *\nvreg_get_init_data(')
        body=source[start:source.index('static const struct udevice_id rpmh_regulator_ids',start)]
        native('rpmh_regulator_bind.c',{'/* ACTUAL_REGULATOR_TABLE */':table,'/* ACTUAL_REGULATOR_BIND */':body})


if __name__=='__main__':unittest.main()
