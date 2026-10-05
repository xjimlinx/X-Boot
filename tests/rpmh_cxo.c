/* Actual CXO provider code, command DB and RPMh transport mocked at edges. */
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
typedef uint32_t u32;
typedef unsigned long ulong;
#define ENOTSUPP 524
#define RPMH_CXO_CLK 0
#define RPMH_CXO_CLK_A 1
#define RPMH_ACTIVE_ONLY_STATE 2
#define IS_ERR_VALUE(v) ((ulong)(v)>=(ulong)-4095)
struct udevice { void *priv; };
struct clk { struct udevice *dev; ulong id; };
struct tcs_cmd { u32 addr,data,wait; };
static u32 db_address=0x12340;
static ulong parent_rate=38400000;
static int transport_error, parent_error, calls;
static struct tcs_cmd last;
static void *dev_get_priv(struct udevice *dev) { return dev->priv; }
static u32 cmd_db_read_addr(const char *name) { assert(!strcmp(name,"xo.lvl"));return db_address; }
static int clk_get_by_name(struct udevice *dev,const char *name,struct clk *clk)
{ assert(!strcmp(name,"xo"));clk->dev=dev;return parent_error; }
static ulong clk_get_rate(struct clk *clk) { (void)clk;return parent_rate; }
static int rpmh_write(struct udevice *dev,int state,struct tcs_cmd *cmd,u32 count)
{ (void)dev;assert(state==RPMH_ACTIVE_ONLY_STATE && count==1);last=*cmd;calls++;return transport_error; }
/* ACTUAL_CXO_PROVIDER */
int main(void)
{
    struct xb_rpmh_cxo priv={0};struct udevice dev={.priv=&priv};
    struct clk clk={.dev=&dev,.id=0};
    assert(!xb_cxo_probe(&dev) && priv.address==db_address);
    assert(xb_cxo_get_rate(&clk)==19200000 && !xb_cxo_request(&clk));
    transport_error=-ETIMEDOUT;
    assert(xb_cxo_enable(&clk)==-ETIMEDOUT && !priv.voted && !priv.users[0]);
    transport_error=0;
    assert(!xb_cxo_enable(&clk) && priv.voted && priv.users[0]==1);
    assert(last.addr==db_address && last.data==3 && last.wait==1 && calls==2);
    clk.id=1;assert(!xb_cxo_enable(&clk) && priv.users[1]==1 && calls==2);
    assert(!xb_cxo_disable(&clk) && calls==2);clk.id=0;
    assert(!xb_cxo_disable(&clk) && !priv.users[0] && calls==2);
    assert(priv.voted); /* Do not blindly overwrite ABL's shared XO vote with OFF. */
    clk.id=2;assert(xb_cxo_request(&clk)==-ENOTSUPP && xb_cxo_enable(&clk)==-ENOTSUPP);
    assert(xb_cxo_disable(&clk)==-ENOTSUPP && IS_ERR_VALUE(xb_cxo_get_rate(&clk)));
    clk.id=0;priv.users[0]=~0u;assert(xb_cxo_enable(&clk)==-EOVERFLOW);
    db_address=0;assert(xb_cxo_probe(&dev)==-ENODEV);db_address=0x12340;
    parent_error=-ENODEV;assert(xb_cxo_probe(&dev)==-ENODEV);parent_error=0;
    parent_rate=(ulong)-EIO;assert(xb_cxo_probe(&dev)==-EIO);parent_rate=0;
    assert(xb_cxo_probe(&dev)==-EINVAL);
    puts("Actual RPMh CXO vote3/ACK/error/id/rate/shared-vote retention tests passed");
    return 0;
}
