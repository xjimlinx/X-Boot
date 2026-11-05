/* Compile the actual patched ACM lifecycle/stdio code against a fake UDC. */
#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#define REQ_SIZE_MAX 512
#define ACM_CTRL_DTR 1
typedef unsigned long ulong;
typedef unsigned short u16;
struct udevice { int ignored; } udc;
struct usb_request { char *buf; unsigned length, actual; int status; void *context; } req;
struct usb_ep { int ignored; } ep;
struct buf { unsigned size; char data[2048]; };
struct f_acm {
    struct udevice *udc;
    struct usb_request *req_in;
    struct usb_ep *ep_in;
    bool connected, tx_on;
    unsigned handshake_bits;
    ulong dtr_raised_at;
    struct buf tx_buf, rx_buf;
};
struct stdio_dev { void *priv; };
static struct f_acm fake;
static struct f_acm *default_acm_function;
static int interrupts, queues, removes, unregisters, get_error, register_error;
static int fail_queue;
static ulong now;
static ulong get_timer(ulong base) { return now-base; }
static inline struct f_acm *stdio_to_acm(struct stdio_dev *d) { return d->priv; }
static int dm_usb_gadget_handle_interrupts(struct udevice *d) { assert(d == &udc); return ++interrupts; }
static int buf_pop(struct buf *b, char *d, unsigned n) {
    if (n > b->size) n = b->size;
    memcpy(d,b->data,n); memmove(b->data,b->data+n,b->size-n); b->size-=n; return n;
}
static int buf_push(struct buf *b, const char *d, unsigned n) {
    if (n > sizeof(b->data)-b->size) n=sizeof(b->data)-b->size;
    memcpy(b->data+b->size,d,n); b->size+=n; return n;
}
static int usb_ep_queue(struct usb_ep *e, struct usb_request *r, int flags) {
    assert(e==&ep && r==&req && !flags); queues++; return fail_queue ? -EIO : 0;
}
static int udc_device_get_by_index(int index, struct udevice **d) {
    assert(index==0); *d=&udc; return get_error;
}
static int udc_device_put(struct udevice *d) { assert(d==&udc); removes++; return 0; }
static void g_dnl_clear_detach(void) {}
static void g_dnl_set_product(const char *s) { assert(strstr(s,"X-Boot")); }
static int g_dnl_register(const char *s) {
    assert(!strcmp(s,"usb_serial_acm"));
    if (!register_error) default_acm_function=&fake;
    return register_error;
}
static void g_dnl_unregister(void) { unregisters++; default_acm_function=NULL; }
static void pr_err(const char *s, int r) { (void)s; (void)r; }
static void schedule(void) { assert(0 && "start/tx must never wait for host"); }
static bool firmware_owns_usb;
static bool xboot_usb_fw_handoff_active(void) { return firmware_owns_usb; }
/* ACTUAL_ACM_CODE */
int main(void) {
    struct stdio_dev dev={0}; char data[512];
    fake.udc=&udc; fake.ep_in=&ep; req.buf=data;
    /* No cable/host connection: registration returns immediately. */
    assert(acm_stdio_start(&dev)==0 && dev.priv==&fake);
    int polls=interrupts;
    assert(acm_stdio_start(&dev)==0 && interrupts==polls);
    acm_stdio_puts(&dev,"hello\n"); acm_stdio_putc(&dev,'x');
    assert(!queues && fake.tx_buf.size==8);
    /* Host enumerates but never completes TX: no spin/wait. */
    fake.connected=true; now=1000; xboot_acm_set_handshake(&fake, ACM_CTRL_DTR);
    fake.req_in=&req; fake.tx_on=true;
    /* Preserve all pending output during the host open/raw-mode race. */
    unsigned pending=fake.tx_buf.size;
    assert(acm_stdio_tstc(&dev)==0 && queues==0 && fake.tx_buf.size==pending);
    now=1049;
    assert(acm_stdio_tstc(&dev)==0 && queues==0 && fake.tx_buf.size==pending);
    /* Repeated DTR=1 / RTS changes must not restart the grace period. */
    xboot_acm_set_handshake(&fake, ACM_CTRL_DTR | 2);
    assert(fake.dtr_raised_at==1000);
    now=1050;
    assert(acm_stdio_tstc(&dev)==0 && queues==1 && !fake.tx_on);
    assert(acm_stdio_tstc(&dev)==0 && queues==1);
    buf_push(&fake.rx_buf,"Z",1);
    assert(acm_stdio_getc(&dev)=='Z');
    /* Busy host plus unplug/DTR loss does not dereference a stale request. */
    fake.tx_on=true; fake.req_in=NULL;
    assert(acm_stdio_tstc(&dev)==0 && queues==1);
    fake.req_in=&req; fake.handshake_bits=0;
    acm_stdio_puts(&dev,"not delivered"); assert(queues==1);
    /* A new open gets its own grace period; timer subtraction wraps safely. */
    now=~(ulong)0-20; xboot_acm_set_handshake(&fake, ACM_CTRL_DTR);
    now=28; assert(acm_stdio_tstc(&dev)==0 && queues==1);
    now=29; assert(acm_stdio_tstc(&dev)==0 && queues==2);
    /* Firmware owns a halted controller: even polling must not refill it. */
    int before_interrupts=interrupts, before_queues=queues;
    firmware_owns_usb=true;fake.tx_on=true;
    acm_stdio_puts(&dev,"held");acm_stdio_tstc(&dev);
    assert(interrupts==before_interrupts && queues==before_queues);
    firmware_owns_usb=false;
    /* Stop releases DMA-owning UDC exactly once and invalidates console. */
    assert(acm_stdio_stop(&dev)==0 && !dev.priv && removes==1 && unregisters==1);
    assert(acm_stdio_stop(&dev)==0 && removes==1);
    assert(acm_stdio_tstc(&dev)==0 && acm_stdio_getc(&dev)==-ENODEV);
    acm_stdio_puts(&dev,"safe"); acm_stdio_putc(&dev,'s');
    register_error=-EIO;
    assert(acm_stdio_start(&dev)==0 && removes==2 && !dev.priv);
    assert(xboot_usb_acm_last_start()==-EIO);
    /* Inactive ACM remains a harmless mux member; keys/video can stay live. */
    assert(acm_stdio_tstc(&dev)==0 && acm_stdio_getc(&dev)==-ENODEV);
    acm_stdio_puts(&dev,"safe optional USB failure");acm_stdio_putc(&dev,'x');
    assert(acm_stdio_start(&dev)==0 && removes==2); /* Failed device stays latched. */
    xboot_usb_acm_retry();
    register_error=0; get_error=-ENODEV;
    assert(acm_stdio_start(&dev)==0 && removes==2 && !dev.priv);
    assert(xboot_usb_acm_last_start()==-ENODEV);
    /* Actual completion callbacks must never refill a drain/shutdown list. */
    req.context=&fake; fake.connected=true;
    for (int status=-1; status>=-108; --status) {
        req.status=status; req.actual=1; data[0]='Q';
        unsigned rx_before=fake.rx_buf.size; int queued_before=queues;
        acm_rx_complete(&ep,&req);
        assert(fake.rx_buf.size==rx_before && queues==queued_before);
        fake.tx_on=true; acm_tx_complete(&ep,&req);
        assert(!fake.tx_on);
    }
    req.status=0; fake.connected=false;
    int queued_before=queues;
    acm_rx_complete(&ep,&req); assert(queues==queued_before);
    fake.tx_on=true; acm_tx_complete(&ep,&req); assert(!fake.tx_on);
    fake.connected=true; firmware_owns_usb=true;
    unsigned frozen_rx=fake.rx_buf.size;
    acm_rx_complete(&ep,&req);
    assert(queues==queued_before && fake.rx_buf.size==frozen_rx);
    firmware_owns_usb=false;
    /* Live successful receives continue requeueing exactly once. */
    fake.connected=true; req.actual=1; unsigned before=fake.rx_buf.size;
    acm_rx_complete(&ep,&req);
    assert(queues==queued_before+1 && fake.rx_buf.size==before+1 && req.actual==0);
    acm_tx_complete(&ep,&req); assert(fake.tx_on);
    puts("USB ACM nonblocking/lifecycle/shutdown callback tests passed");
    return 0;
}
