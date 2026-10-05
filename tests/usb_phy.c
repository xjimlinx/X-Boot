/* Actual SNPS PHY register and resource sequence with fake DT providers. */
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
typedef uint32_t u32;
#define __iomem
#define BIT(n) (1u << (n))
#define GENMASK(h,l) ((~0u >> (31-(h))) & (~0u << (l)))
#define IS_ERR(p) ((uintptr_t)(p)>(uintptr_t)-4096)
#define PTR_ERR(p) ((int)(intptr_t)(p))
struct clk { int id; } clocks[]={{0},{1}};
struct clk_bulk { int count; struct clk *clks; };
struct reset_ctl_bulk { int unused; };
struct udevice { void *priv; int id; } supplies[]={{0,0},{0,1},{0,2}};
struct phy { struct udevice *dev; };
struct dm_regulator_uclass_plat { int min_uV, max_uV; } constraint={880000,880000};
/* ACTUAL_PHY_TYPES */
static unsigned registers[256];
static char events[256];
static unsigned event_count, mmio;
static int supply_fail=-1, clock_fail=-1, reset_assert_error, reset_deassert_error;
static bool present=true, supply_on[3];
static int lookup_error;
static struct qcom_snps_hsphy priv;
static void event(char c) { assert(event_count<sizeof(events)-1); events[event_count++]=c; events[event_count]=0; }
static void *dev_get_priv(struct udevice *dev) { return dev->priv; }
static void *dev_get_uclass_plat(struct udevice *dev) { (void)dev; return &constraint; }
static void *dev_read_addr_ptr(struct udevice *dev) { (void)dev; return registers; }
static bool dev_read_bool(struct udevice *dev,const char *name)
{ (void)dev; assert(strstr(name,"supply")); return present; }
static int reset_get_bulk(struct udevice *dev,struct reset_ctl_bulk *r)
{ (void)dev;(void)r;return 0; }
static int clk_get_bulk(struct udevice *dev,struct clk_bulk *c)
{ (void)dev;c->clks=clocks;c->count=present?2:0;return 0; }
static int device_get_supply_regulator(struct udevice *dev,const char *name,struct udevice **result)
{ (void)dev;int id=strstr(name,"pll")?0:strstr(name,"33")?1:2; *result=&supplies[id];return lookup_error; }
static int regulator_get_enable(struct udevice *dev) { return supply_on[dev->id]; }
static int regulator_set_value(struct udevice *dev,int uv)
{ (void)dev;assert(uv==880000);event('V');return 0; }
static int regulator_set_enable_if_allowed(struct udevice *dev,bool enable)
{
    int id=dev->id;
    if (enable && id==supply_fail) return -EIO;
    supply_on[id]=enable;event(enable?'E':'0'+id);return 0;
}
static int clk_enable(struct clk *c)
{ if (c->id==clock_fail) return -EIO;event('C');return 0; }
static int clk_disable(struct clk *c) { (void)c;event('c');return 0; }
static int reset_assert_bulk(struct reset_ctl_bulk *r)
{ (void)r;event('A');return reset_assert_error; }
static int reset_deassert_bulk(struct reset_ctl_bulk *r)
{ (void)r;event('D');return reset_deassert_error; }
static void udelay(unsigned us) { assert(us==100);event('T'); }
static u32 readl_relaxed(void *address) { return *(u32*)address; }
static void writel_relaxed(u32 value,void *address)
{
    assert(strstr(events,"CCATDT") || !present);
    *(u32*)address=value;mmio++;event('M');
}
/* ACTUAL_PHY_FUNCTIONS */
static void fresh(void)
{
    memset(&priv,0,sizeof(priv));memset(registers,0,sizeof(registers));
    memset(events,0,sizeof(events));event_count=mmio=0;
    memset(supply_on,0,sizeof(supply_on));
    supply_fail=clock_fail=-1;reset_assert_error=reset_deassert_error=lookup_error=0;
    present=true;
}
int main(void)
{
    struct udevice device={.priv=&priv};struct phy phy={.dev=&device};
    fresh();assert(qcom_snps_hsphy_phy_probe(&device)==0 && !event_count);
    registers[USB2_PHY_USB_PHY_REFCLK_CTRL/4]=0x81;
    assert(qcom_snps_hsphy_power_on(&phy)==0 && priv.resources_on);
    assert(xboot_usb_phy_last_stage()==9 && !xboot_usb_phy_last_error());
    assert(!strncmp(events,"VEVEVECCATDT",12));
    assert(registers[USB2_PHY_USB_PHY_REFCLK_CTRL/4]==0x82);
    unsigned before=event_count;
    assert(qcom_snps_hsphy_power_on(&phy)==0 && event_count==before);
    assert(qcom_snps_hsphy_power_off(&phy)==0 && !priv.resources_on);
    assert(!strcmp(events+before,"Acc210"));
    before=event_count;
    assert(!qcom_snps_hsphy_power_on(&phy) && priv.resources_on);
    assert(!strncmp(events+before,"VEVEVECCATDT",12));
    reset_assert_error=-EIO;before=event_count;
    assert(qcom_snps_hsphy_power_off(&phy)==-EIO && priv.resources_on);
    assert(!strcmp(events+before,"A") && priv.clocks_enabled==2);
    fresh();assert(!qcom_snps_hsphy_phy_probe(&device));supply_on[1]=true;
    assert(!qcom_snps_hsphy_power_on(&phy));before=event_count;
    assert(!qcom_snps_hsphy_power_off(&phy) && supply_on[1]);
    assert(!strcmp(events+before,"Acc20"));
    fresh();assert(!qcom_snps_hsphy_phy_probe(&device));supply_fail=1;
    assert(qcom_snps_hsphy_power_on(&phy)==-EIO && !mmio && !supply_on[0]);
    assert(xboot_usb_phy_last_stage()==4 && xboot_usb_phy_last_error()==-EIO);
    assert(!strcmp(events,"VEV0"));
    fresh();assert(!qcom_snps_hsphy_phy_probe(&device));clock_fail=1;
    assert(qcom_snps_hsphy_power_on(&phy)==-EIO && !mmio);
    assert(!strcmp(events,"VEVEVECc210"));
    fresh();assert(!qcom_snps_hsphy_phy_probe(&device));reset_assert_error=-EIO;
    assert(qcom_snps_hsphy_power_on(&phy)==-EIO && !mmio);
    assert(!strcmp(events,"VEVEVECCAcc210"));
    fresh();assert(!qcom_snps_hsphy_phy_probe(&device));reset_deassert_error=-EIO;
    assert(qcom_snps_hsphy_power_on(&phy)==-EIO && !mmio);
    assert(!strcmp(events,"VEVEVECCATDcc210"));
    fresh();present=false;assert(!qcom_snps_hsphy_phy_probe(&device));
    assert(!qcom_snps_hsphy_power_on(&phy) && !strncmp(events,"ATDT",4));
    fresh();lookup_error=-ENODEV;
    assert(qcom_snps_hsphy_phy_probe(&device)==-ENODEV && !event_count);
    assert(xboot_usb_phy_last_stage()==3 && xboot_usb_phy_last_error()==-ENODEV);
    puts("SNPS actual PHY cold-init/resource sequence/unwind/refclock-mask tests passed");
    return 0;
}
