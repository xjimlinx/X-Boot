/* Execute the real generic parser; mock only property access and driver calls. */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include <string.h>
typedef uint32_t u32;
typedef uint32_t fdt32_t;
struct udevice { int unused; };
struct ofprop { unsigned index; };
enum pinmux_subnode_type { PST_NONE, PST_PIN, PST_GROUP, PST_PINMUX };
static struct { const char *name; const void *value; int length; } properties[] = {
    {"pins", "gpio6", 6}, {"function", "normal", 7},
    {"power-source", 0, 4}, {"bias-pull-up", "", 0}, {"input-enable", "", 0}
};
#define dev_for_each_property(p, d) \
    for ((void)(d), (p).index=0; (p).index<5; (p).index++)
#define fdt32_to_cpu(n) __builtin_bswap32(n)
static const char *alloc_name_with_prefix(const char *name, const char *prefix)
{ assert(!prefix); return name; }
static void free_name_with_prefix(const char *name, const char *prefix)
{ (void)name; assert(!prefix); }
static const void *dev_read_prop_by_prop(struct ofprop *p, const char **name, int *length)
{ *name=properties[p->index].name; *length=properties[p->index].length; return properties[p->index].value; }
static int pinmux_func_name_to_selector(struct udevice *d, const char *name)
{ (void)d; assert(!strcmp(name,"normal")); return 0; }
static int pinmux_enable_setting(struct udevice *d, bool group, unsigned pin, int function)
{ (void)d; assert(!group && pin==5 && function==0); return 0; }
static int pinconf_prop_name_to_param(struct udevice *d, const char *name, u32 *default_value)
{
    (void)d;
    if (!strcmp(name,"power-source")) { *default_value=0; return 0; }
    if (!strcmp(name,"bias-pull-up")) { *default_value=1; return 1; }
    if (!strcmp(name,"input-enable")) { *default_value=1; return 2; }
    return -ENOENT;
}
static u32 received[3];
static int pinconf_enable_setting(struct udevice *d, bool group, unsigned pin, int param, u32 arg)
{ (void)d; assert(!group && pin==5 && param>=0 && param<3); received[param]=arg; return 0; }
/* ACTUAL_GENERIC_PARSER */
int main(void)
{
    struct udevice dev={0}, config={0};
    fdt32_t vin=__builtin_bswap32(1);
    properties[2].value=&vin;
    assert(!pinctrl_generic_set_state_one(&dev,&config,0,PST_PIN,5));
    assert(received[0]==1 && received[1]==1 && received[2]==1);
    vin=__builtin_bswap32(2);
    assert(!pinctrl_generic_set_state_one(&dev,&config,0,PST_PIN,5));
    assert(received[0]==2);
    properties[2].length=0;
    assert(!pinctrl_generic_set_state_one(&dev,&config,0,PST_PIN,5));
    assert(received[0]==0);
    return 0;
}
