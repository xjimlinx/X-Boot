/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
typedef uint32_t u32;
struct udevice { struct udevice *parent; void *plat; };
struct qcom_pmic_gpio_data {
    uint32_t pid;
    bool lv_mv_type;
    u32 pin_count;
    struct udevice *pmic;
};
static unsigned char registers[65536];
static int fail_address = -1;
static void *dev_get_plat(struct udevice *dev) { return dev->plat; }
static int pmic_reg_read(struct udevice *dev, unsigned address)
{ (void)dev; assert(address < sizeof(registers)); return registers[address]; }
static int pmic_reg_write(struct udevice *dev, unsigned address, unsigned value)
{
    (void)dev; assert(address < sizeof(registers));
    if ((int)address == fail_address) return -EIO;
    registers[address] = value; return 0;
}
static int pmic_clrsetbits(struct udevice *dev, unsigned address, unsigned clear, unsigned set)
{ return pmic_reg_write(dev, address, (registers[address] & ~clear) | set); }
/* DRIVER_CONSTANTS */
/* DRIVER_FUNCTIONS */
int main(void)
{
    struct udevice pmic = {0};
    struct qcom_pmic_gpio_data plat = {.pid = 0xc000, .lv_mv_type = true, .pmic = &pmic};
    struct udevice gpio = {.parent = &pmic, .plat = &plat};
    for (unsigned offset = 5; offset <= 6; ++offset) {
        unsigned base = plat.pid + offset * 0x100;
        registers[base + 0x08] = 0;  /* unrelated status stays constant */
        registers[base + 0x10] = 1;
        assert(qcom_gpio_get_value(&gpio, offset) == 1);
        registers[base + 0x10] = 0;
        assert(qcom_gpio_get_value(&gpio, offset) == 0);
        registers[base + 0x42] = 0;  /* firmware pull-up */
        assert(qcom_gpio_set_direction(&gpio, offset, true, 0) == 0);
        assert(registers[base + 0x42] == 0);
        assert(registers[base + 0x46] & 0x80);
        fail_address = base + 0x40;
        assert(qcom_gpio_set_direction(&gpio, offset, true, 0) == -EIO);
        assert(!(registers[base + 0x46] & 0x80));
        fail_address = -1;
        assert(qcom_gpio_set_direction(&gpio, offset, false, 1) == 0);
        assert(registers[base + 0x42] == 5);
    }
    return 0;
}
