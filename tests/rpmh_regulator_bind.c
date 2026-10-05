/* Actual regulator table and binding code, no fake successful supply lookup. */
#include <assert.h>
#include <stdint.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned long ulong;
typedef int ofnode;
struct udevice { int unused; };
struct driver { int unused; } driver;
struct rpmh_vreg_hw_data { int kind; } pmic5_pldo={1},pmic5_nldo={2},pmic5_pldo_lv={3};
struct rpmh_vreg_init_data { const char *name,*resource_name;const struct rpmh_vreg_hw_data *hw_data;const char *supply_name; };
#define RPMH_VREG(n,r,h,s) {n,r,h,s}
/* ACTUAL_REGULATOR_TABLE */
static const char *names[]={"ldo2","ldo5","ldo12","ldo13","ldo99"};
#define ofnode_for_each_subnode(node,parent) for ((void)(parent),node=0;node<5;++node)
#define dev_ofnode(dev) ((void)(dev),0)
#define dev_err(...) do {} while (0)
static ulong dev_get_driver_data(struct udevice *dev) { (void)dev;return (ulong)pm8150_vreg_data; }
static const char *ofnode_get_name(ofnode n) { return names[n]; }
static const char *ofnode_read_string(ofnode node,const char *prop)
{ (void)node;assert(!strcmp(prop,"qcom,pmic-id"));return "a"; }
static struct driver *lists_driver_lookup_name(const char *name)
{ assert(!strcmp(name,"rpmh_regulator_drm"));return &driver; }
static void *devm_kzalloc(struct udevice *dev,size_t n,int flags)
{ (void)dev;(void)flags;return calloc(1,n); }
#define GFP_KERNEL 0
static const struct rpmh_vreg_init_data *bound[5];
static int device_bind_with_driver_data(struct udevice *dev,struct driver *drv,const char *name,ulong data,ofnode node,void *result)
{
    (void)dev;(void)result;assert(drv==&driver);bound[node]=(const void *)data;
    const char *expected[]={"ldoa2","ldoa5","ldoa12","ldoa13"};
    assert(node<4 && !strcmp(name,expected[node]));free((void *)name);return 0;
}
/* ACTUAL_REGULATOR_BIND */
int main(void)
{
    struct udevice dev={0};assert(!rpmh_regulators_bind(&dev));
    assert(bound[0] && bound[0]->hw_data==&pmic5_pldo && !strcmp(bound[0]->supply_name,"vdd-l2-l10"));
    assert(bound[1] && bound[1]->hw_data==&pmic5_nldo && !strcmp(bound[1]->supply_name,"vdd-l3-l4-l5-l18"));
    assert(bound[2] && bound[2]->hw_data==&pmic5_pldo_lv && !strcmp(bound[2]->supply_name,"vdd-l7-l12-l14-l15"));
    assert(bound[3] && !bound[4]);
    puts("Actual PM8150 regulator table/bind creates ldoa2/5/12 with Linux types/supplies");
    return 0;
}
