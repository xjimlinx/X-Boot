/* Execute the actual patched PMIC driver with mixed per-pin subtypes. */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#ifndef ENOTSUPP
#define ENOTSUPP 524
#endif
typedef uint32_t u32;
#define PIN_CONFIG_POWER_SOURCE 18
#define PIN_CONFIG_BIAS_PULL_UP 5
#define PIN_CONFIG_INPUT_ENABLE 12
#define PIN_CONFIG_OUTPUT 17
#define PIN_CONFIG_OUTPUT_ENABLE 16
#define GPIOF_INPUT 0
#define GPIOF_OUTPUT 1
#define GPIOF_UNKNOWN 2
struct udevice { struct udevice *parent; void *plat; };
struct qcom_pmic_gpio_data {
    uint32_t pid; bool lv_mv_type; u32 pin_count; struct udevice *pmic;
};
static unsigned char registers[65536];
static int fail_address=-1, fail_read=-1;
static unsigned writes;
static bool ignore_enabled_vin;
typedef int ofnode;
#define dev_ofnode(dev) ((void)(dev),0)
#define ofnode_for_each_subnode(state,parent) for ((void)(parent),state=1;state<=2;++state)
static int ofnode_stringlist_search(ofnode state,const char *prop,const char *name) {
    assert(!strcmp(prop,"pins"));
    return !strcmp(name,state==1?"gpio6":"gpio7") ? 0 : -ENOENT;
}
static bool ofnode_read_bool(ofnode state,const char *prop) {
    (void)state; return !strcmp(prop,"input-enable") || !strcmp(prop,"bias-pull-up");
}
static int ofnode_read_u32(ofnode state,const char *prop,u32 *value) {
    (void)state; assert(!strcmp(prop,"power-source")); *value=1; return 0;
}
static void *dev_get_plat(struct udevice *d) { return d->plat; }
static int pmic_reg_read(struct udevice *d, unsigned a) {
    (void)d; assert(a<sizeof(registers)); return (int)a==fail_read ? -EIO : registers[a];
}
static int pmic_reg_write(struct udevice *d,unsigned a,unsigned v) {
    (void)d; assert(a<sizeof(registers));
    if ((int)a==fail_address) return -EIO;
    ++writes;
    if (ignore_enabled_vin && (a & 0xff)==0x41 && (registers[(a & ~0xff)+0x46]&0x80))
        return 0; /* Model a supply switch that cannot be changed while enabled. */
    registers[a]=v; return 0;
}
static int pmic_clrsetbits(struct udevice *d,unsigned a,unsigned clear,unsigned set) {
    return pmic_reg_write(d,a,(registers[a]&~clear)|set);
}
/* DRIVER_CONSTANTS */
/* DRIVER_FUNCTIONS */
int main(void) {
    struct udevice pmic={0};
    /* Deliberately wrong global classification: helpers must read each pad. */
    struct qcom_pmic_gpio_data plat={.pid=0xc000,.lv_mv_type=false,.pin_count=10,.pmic=&pmic};
    struct udevice gpio={.parent=&pmic,.plat=&plat};
    registers[0xc005]=0x10; /* GPIO1 LV: one VIN. */
    registers[0xc505]=registers[0xc605]=0x11; /* GPIO6/7 MV: two VINs. */
    registers[0xc705]=0x01; /* Legacy GPIO8 checks mixed bank behavior. */
    assert(qcom_gpio_power_sources(&gpio,0)==1);
    unsigned before=writes;
    assert(qcom_pmic_pinctrl_pinconf_set(&gpio,0,PIN_CONFIG_POWER_SOURCE,1)==-EINVAL);
    assert(writes==before); /* Never try GPIO6 supply selection on GPIO1. */
    for(unsigned pin=5;pin<=6;++pin) {
        unsigned base=0xc000+pin*0x100;
        /* Exact hardware failure: VIN0, GPIO7 pulldown4, RT_STS0. */
        registers[base+0x41]=0; registers[base+0x42]=pin==6?4:0;
        registers[base+0x43]=0x80; registers[base+0x44]=0x0f;
        assert(qcom_pmic_pinctrl_generic_pinmux_set_mux(&gpio,pin,0)==0);
        registers[base+0x46]=0x80; ignore_enabled_vin=true;
        assert(qcom_pmic_pinctrl_pinconf_set(&gpio,pin,PIN_CONFIG_POWER_SOURCE,1)==0);
        assert(registers[base+0x41]==0); /* Early pinctrl may not actually apply. */
        assert(qcom_pmic_pinctrl_pinconf_set(&gpio,pin,PIN_CONFIG_BIAS_PULL_UP,1)==0);
        assert(qcom_pmic_pinctrl_pinconf_set(&gpio,pin,PIN_CONFIG_INPUT_ENABLE,1)==0);
        assert(qcom_gpio_set_direction(&gpio,pin,true,0)==0);
        ignore_enabled_vin=false;
        assert(registers[base+0x40]==0 && registers[base+0x41]==1);
        assert(registers[base+0x42]==0 && registers[base+0x43]==0);
        assert((registers[base+0x44]&0x0f)==0 && (registers[base+0x46]&0x80));
        registers[base+0x10]=1; assert(qcom_gpio_get_value(&gpio,pin)==1);
        registers[base+0x10]=0; assert(qcom_gpio_get_value(&gpio,pin)==0);
        /* Correct LV/MV output register despite a false bank-wide flag. */
        assert(qcom_gpio_set_value(&gpio,pin,1)==0);
        assert(registers[base+0x44]&0x80);
        assert(_qcom_gpio_set_direction(&gpio,pin,false,1)==0);
        assert(registers[base+0x40]==2);
        assert(qcom_gpio_get_function(&gpio,pin)==GPIOF_OUTPUT);
        fail_address=base+0x41;
        assert(qcom_pmic_pinctrl_pinconf_set(&gpio,pin,PIN_CONFIG_POWER_SOURCE,1)==-EIO);
        fail_address=-1;
        fail_read=base+0x05;
        assert(qcom_pmic_pinctrl_pinconf_set(&gpio,pin,PIN_CONFIG_POWER_SOURCE,1)==-EIO);
        assert(_qcom_gpio_set_direction(&gpio,pin,true,0)==-EIO);
        fail_read=-1;
    }
    /* A legacy pad must still use its shifted mode and normal function bits. */
    plat.lv_mv_type=true;
    assert(_qcom_gpio_set_direction(&gpio,7,false,1)==0);
    assert(registers[0xc740]==0x21);
    assert(qcom_gpio_get_function(&gpio,7)==GPIOF_OUTPUT);
    assert(qcom_pmic_pinctrl_generic_pinmux_set_mux(&gpio,7,0)==0);
    assert(qcom_gpio_set_value(&gpio,7,0)==0);
    assert(registers[0xc740]==0x20);
    assert(qcom_gpio_power_sources(&gpio,7)==4);
    assert(qcom_pmic_pinctrl_pinconf_set(&gpio,7,PIN_CONFIG_POWER_SOURCE,4)==-EINVAL);
    puts("PMIC per-pin subtype/VIN/bias/normal-input/error tests passed");
    return 0;
}
