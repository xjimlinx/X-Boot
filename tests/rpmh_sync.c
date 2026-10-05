/* Actual RPMh API constructs a synchronous request for the RSC transport. */
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
typedef uint32_t u32;
#define MAX_RPMH_PAYLOAD 16
#define EXPORT_SYMBOL_GPL(symbol)
#define container_of(p,type,field) ((type*)((char*)(p)-offsetof(type,field)))
#define BUG() assert(0)
#define debug(...) do {} while (0)
#define log_err printf
enum rpmh_state { RPMH_SLEEP_STATE,RPMH_WAKE_ONLY_STATE,RPMH_ACTIVE_ONLY_STATE };
struct tcs_cmd { u32 addr,data,wait; };
struct tcs_request { enum rpmh_state state;u32 wait_for_compl,num_cmds;struct tcs_cmd *cmds; };
struct udevice { const char *name;struct udevice *parent;void *priv; };
struct rpmh_request { struct tcs_request msg;struct tcs_cmd cmd[16];const struct udevice *dev;bool needs_free; };
struct rpmh_ctrlr { int unused; };
struct rsc_drv { struct rpmh_ctrlr client; };
static void *dev_get_priv(struct udevice *dev) { return dev->priv; }
static int calls,transport_error;
static int rpmh_rsc_send_data(struct rsc_drv *drv,const struct tcs_request *msg)
{
    (void)drv;calls++;
    assert(msg->state==RPMH_ACTIVE_ONLY_STATE && msg->wait_for_compl==1);
    assert(msg->num_cmds==1 && msg->cmds[0].addr==0x12340 && msg->cmds[0].data==3);
    return transport_error;
}
/* ACTUAL_RPMH_API */
int main(void)
{
    struct rsc_drv drv={0};struct udevice rsc={.name="rsc",.priv=&drv};
    struct udevice provider={.name="cxo-provider",.parent=&rsc};
    struct tcs_cmd command={.addr=0x12340,.data=3};
    assert(!rpmh_write(&provider,RPMH_ACTIVE_ONLY_STATE,&command,1) && calls==1);
    transport_error=-ETIMEDOUT;
    assert(rpmh_write(&provider,RPMH_ACTIVE_ONLY_STATE,&command,1)==-ETIMEDOUT && calls==2);
    assert(rpmh_write(&provider,RPMH_ACTIVE_ONLY_STATE,&command,17)==-EINVAL && calls==2);
    assert(rpmh_write(&provider,RPMH_SLEEP_STATE,&command,1)==-EINVAL && calls==2);
    puts("Actual RPMh API synchronous ACK/parent RSC/error propagation tests passed");
    return 0;
}
