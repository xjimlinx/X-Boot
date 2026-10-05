"""Per-pin PMIC input configuration and payload/control DT isolation."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import libfdt

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from build import patch_pmic_gpio
from keys_patch import patch_pmic_keys,patch_spmi_single_byte,set_keys_control_tree,GPIO,PON_RESIN
from package import control_tree


def key_template():
    f=libfdt.Fdt.create_empty_tree(8192)
    f.setprop(0,'compatible',b'oneplus,instantnoodle\0qcom,sm8250\0')
    f.setprop_u32(0,'#address-cells',2);f.setprop_u32(0,'#size-cells',2)
    def add(path):
        parts=path.strip('/').split('/'); parent=0; built=''
        for part in parts:
            built+='/'+part
            node=f.path_offset(built,quiet=(libfdt.NOTFOUND,))
            if node<0: f.add_subnode(parent,part)
            parent=f.path_offset(built)
        return parent
    f.setprop(add('/memory'),'reg',struct.pack('>QQ',0x80000000,0))
    f.setprop_str(add('/chosen/framebuffer@9c000000'),'status','disabled')
    f.setprop_str(add(PON_RESIN),'compatible','qcom,pm8941-resin')
    f.setprop_u32(add(GPIO),'phandle',100)
    for name,pin in [('up',6),('down',7)]:
        f.setprop_str(add(f'{GPIO}/vol-{name}-n-state'),'pins',f'gpio{pin}')
        f.setprop(add(f'/gpio-keys/vol-{name}'),'gpios',struct.pack('>III',100,pin,1))
    f.pack();return bytes(f.as_bytearray())


class KeysTest(unittest.TestCase):
    def test_actual_spmi_transfers_one_byte_and_preserves_adjacent_register(self):
        source=subprocess.check_output(['git','-C',ROOT/'external/u-boot',
                   'show','HEAD:drivers/spmi/spmi-msm.c'],text=True)
        with tempfile.TemporaryDirectory(prefix='xboot-spmi-') as temp:
            for name,actual,flags in [('old',source,['-DEXPECT_EXTRA_BYTE']),
                                      ('fixed',patch_spmi_single_byte(source),[])]:
                types=actual[actual.index('#define PMIC_ARB_VERSION'):actual.index('static u32 pmic_arb_fmt_cmd_v1(')]
                transfers=actual[actual.index('static u32 pmic_arb_fmt_cmd_v1('):actual.index('static struct dm_spmi_ops msm_spmi_ops')]
                c=Path(temp)/(name+'.c'); binary=Path(temp)/name
                c.write_text((ROOT/'tests/spmi_single_byte.c').read_text()
                             .replace('/* ACTUAL_DRIVER_TYPES */',types)
                             .replace('/* ACTUAL_DRIVER_TRANSFERS */',transfers))
                subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror',*flags,
                                '-fsanitize=address,undefined','-no-pie',str(c),'-o',str(binary)],check=True)
                subprocess.run([str(binary)],check=True,timeout=5)

    def test_actual_generic_parser_uses_integer_power_source_not_default(self):
        source=subprocess.check_output(['git','-C',ROOT/'external/u-boot',
                  'show','HEAD:drivers/pinctrl/pinctrl-generic.c'],text=True)
        start=source.index('static int pinctrl_generic_set_state_one(')
        end=source.index('\n}\n',start)+3
        with tempfile.TemporaryDirectory(prefix='xboot-pinconf-') as temp:
            c=Path(temp)/'args.c'; binary=Path(temp)/'args'
            c.write_text((ROOT/'tests/pinctrl_args.c').read_text()
                         .replace('/* ACTUAL_GENERIC_PARSER */',source[start:end]))
            subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-Wno-sign-compare',
                            '-fsanitize=address,undefined','-no-pie',str(c),'-o',str(binary)],check=True)
            subprocess.run([str(binary)],check=True,timeout=5)

    def test_actual_driver_applies_pin_specific_vin_and_bias(self):
        source=subprocess.check_output(['git','-C',ROOT/'external/u-boot',
                   'show','HEAD:drivers/gpio/qcom_pmic_gpio.c'],text=True)
        source=patch_pmic_keys(patch_pmic_gpio(source))
        constants=source[source.index('#define REG_OFFSET'):source.index('struct qcom_pmic_gpio_data')]
        parts=[source[source.index('static int qcom_gpio_is_lv_mv('):source.index('static int qcom_gpio_direction_input(')],
               source[source.index('static int qcom_gpio_get_function('):source.index('static int qcom_gpio_xlate(')],
               source[source.index('static int qcom_pmic_pinctrl_pinconf_set('):source.index('static const char *qcom_pmic_pinctrl_get_function_name(')],
               source[source.index('static int qcom_pmic_pinctrl_generic_pinmux_set_mux('):source.index('struct pinctrl_ops qcom_pmic_pinctrl_ops')]]
        with tempfile.TemporaryDirectory(prefix='xboot-keys-') as temp:
            c=Path(temp)/'keys.c'; binary=Path(temp)/'keys'
            c.write_text((ROOT/'tests/pmic_keys.c').read_text().replace('/* DRIVER_CONSTANTS */',constants)
                         .replace('/* DRIVER_FUNCTIONS */',''.join(parts)))
            subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                            '-no-pie',str(c),'-o',str(binary)],check=True)
            subprocess.run([str(binary)],check=True,timeout=5)

    def test_control_keys_get_exact_states_and_unique_down_source(self):
        original=key_template(); f=libfdt.Fdt(control_tree(original))
        self.assertEqual(f.getprop(f.path_offset(PON_RESIN),'status').as_str(),'disabled')
        handles=[]
        for name,pin in [('up',6),('down',7)]:
            button=f.path_offset(f'/gpio-keys/vol-{name}')
            state=f.path_offset(f'{GPIO}/vol-{name}-n-state')
            h=bytes(f.getprop(state,'phandle'));handles.append(h)
            self.assertEqual(bytes(f.getprop(button,'pinctrl-0')),h)
            self.assertEqual(f.getprop(button,'pinctrl-names').as_str(),'default')
            self.assertEqual(f.getprop(state,'pins').as_str(),f'gpio{pin}')
            self.assertEqual(bytes(f.getprop(state,'power-source')),struct.pack('>I',1))
            self.assertEqual(bytes(f.getprop(state,'input-enable')),b'')
            self.assertEqual(bytes(f.getprop(state,'bias-pull-up')),b'')
            self.assertEqual(bytes(f.getprop(button,'gpios')),struct.pack('>III',100,pin,1))
        self.assertNotEqual(handles[0],handles[1])
        payload=libfdt.Fdt(original)
        self.assertLess(payload.getprop(payload.path_offset(PON_RESIN),'status',quiet=(libfdt.NOTFOUND,)),0)
        self.assertLess(payload.getprop(payload.path_offset('/gpio-keys/vol-up'),'pinctrl-0',quiet=(libfdt.NOTFOUND,)),0)
        self.assertEqual(original,key_template())

    def test_optional_pon_down_removes_gpio_duplicate_and_is_idempotent(self):
        f=libfdt.Fdt(key_template());f.resize(8192)
        set_keys_control_tree(f,use_pon_down=True)
        self.assertEqual(f.getprop(f.path_offset(PON_RESIN),'status').as_str(),'okay')
        self.assertLess(f.path_offset('/gpio-keys/vol-down',quiet=(libfdt.NOTFOUND,)),0)
        self.assertGreater(f.path_offset('/gpio-keys/vol-up'),0)
        # Reapply the normal GPIO configuration without generating new phandles.
        g=libfdt.Fdt(key_template());g.resize(8192)
        set_keys_control_tree(g); first=bytes(g.as_bytearray())
        set_keys_control_tree(g);self.assertEqual(first,bytes(g.as_bytearray()))


if __name__=='__main__':unittest.main()
