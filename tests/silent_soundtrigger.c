/* SPDX-License-Identifier: Apache-2.0 */
#include <assert.h>
#include <errno.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <hardware/sound_trigger.h>

extern struct sound_trigger_module HAL_MODULE_INFO_SYM;
void *__real_calloc(size_t, size_t);
static int fail_alloc;
void *__wrap_calloc(size_t n, size_t size)
{
    if (fail_alloc) { fail_alloc = 0; return NULL; }
    return __real_calloc(n, size);
}

static void model_callback(struct sound_trigger_model_event *event, void *cookie)
{ (void)event; (void)cookie; assert(!"unsupported model callback invoked"); }
static void recognition_callback(struct sound_trigger_recognition_event *event, void *cookie)
{ (void)event; (void)cookie; assert(!"unsupported recognition callback invoked"); }

int main(void)
{
    struct hw_module_t *module = &HAL_MODULE_INFO_SYM.common;
    struct sound_trigger_hw_device *dev = (void *)1, *second;
    struct { unsigned char before[16]; struct sound_trigger_properties value; unsigned char after[16]; } p;
    struct { unsigned char before[16]; sound_trigger_model_parameter_range_t value; unsigned char after[16]; } q;
    struct { int before; int32_t value; int after; } v = {0x12345678, -99, 0x12345678};
    struct { int before; sound_model_handle_t value; int after; } h = {0x12345678, -99, 0x12345678};
    assert(module->tag == HARDWARE_MODULE_TAG);
    assert(module->module_api_version == SOUND_TRIGGER_MODULE_API_VERSION_1_0);
    assert(module->hal_api_version == HARDWARE_HAL_API_VERSION);
    assert(!strcmp(module->id, SOUND_TRIGGER_HARDWARE_MODULE_ID));
    assert(module->methods->open(module, "wrong", (struct hw_device_t **)&dev) == -EINVAL && !dev);
    dev = (void *)1;
    assert(module->methods->open(NULL, SOUND_TRIGGER_HARDWARE_INTERFACE, (struct hw_device_t **)&dev) == -EINVAL && !dev);
    assert(module->methods->open(module, NULL, (struct hw_device_t **)&dev) == -EINVAL && !dev);
    assert(module->methods->open(module, SOUND_TRIGGER_HARDWARE_INTERFACE, NULL) == -EINVAL);
    fail_alloc = 1; dev = (void *)1;
    assert(sound_trigger_hw_device_open(module, &dev) == -ENOMEM && !dev);
    assert(sound_trigger_hw_device_open(module, &dev) == 0 && dev);
    assert(sound_trigger_hw_device_open(module, &second) == 0 && second != dev);
    assert(dev->common.tag == HARDWARE_DEVICE_TAG);
    assert(dev->common.version == SOUND_TRIGGER_DEVICE_API_VERSION_1_3);
    assert(dev->common.module == module);
    memset(&p, 0xa5, sizeof(p));
    assert(dev->get_properties(dev, &p.value) == 0);
    assert(!p.value.max_sound_models && !p.value.max_key_phrases && !p.value.max_users);
    assert(!p.value.recognition_modes && !p.value.capture_transition && !p.value.max_buffer_ms);
    assert(!p.value.concurrent_capture && !p.value.trigger_in_event && !p.value.power_consumption_mw);
    assert(strstr(p.value.description, "no voice wake-up"));
    assert(dev->get_properties(dev, NULL) == -EINVAL);
    const struct sound_trigger_properties_header *hdr = dev->get_properties_extended(dev);
    assert(hdr && hdr->version == SOUND_TRIGGER_DEVICE_API_VERSION_1_3);
    assert(hdr->size == sizeof(struct sound_trigger_properties_extended_1_3));
    const struct sound_trigger_properties_extended_1_3 *extended = (const void *)hdr;
    assert(!memcmp(&extended->base, &p.value, sizeof(p.value)));
    assert(!extended->audio_capabilities && !strncmp(extended->supported_model_arch, "none:", 5));
    assert(hdr == second->get_properties_extended(second));
    assert(!dev->get_properties_extended(NULL));
    assert(dev->load_sound_model(dev, NULL, model_callback, NULL, &h.value) == -ENOSYS && !h.value);
    assert(dev->load_sound_model(dev, NULL, model_callback, NULL, NULL) == -ENOSYS);
    assert(dev->unload_sound_model(dev, 1) == -ENOSYS);
    assert(dev->start_recognition(dev, 1, NULL, recognition_callback, NULL) == -ENOSYS);
    assert(dev->start_recognition_extended(dev, 1, NULL, recognition_callback, NULL) == -ENOSYS);
    assert(dev->stop_recognition(dev, 1) == -ENOSYS);
    assert(dev->stop_all_recognitions(dev) == -ENOSYS);
    assert(dev->get_model_state(dev, 1) == -ENOSYS);
    assert(dev->set_parameter(dev, 1, MODEL_PARAMETER_INVALID, 42) == -ENOSYS);
    assert(dev->get_parameter(dev, 1, MODEL_PARAMETER_INVALID, &v.value) == -ENOSYS && !v.value);
    assert(dev->get_parameter(dev, 1, MODEL_PARAMETER_INVALID, NULL) == -ENOSYS);
    memset(&q, 0xa5, sizeof(q));
    assert(dev->query_parameter(dev, 1, MODEL_PARAMETER_INVALID, &q.value) == -ENOSYS);
    unsigned char zero[sizeof(q.value)]; memset(zero, 0, sizeof(zero));
    assert(!memcmp(zero, &q.value, sizeof(q.value)));
    assert(dev->query_parameter(dev, 1, MODEL_PARAMETER_INVALID, NULL) == -ENOSYS);
    for (int i = 0; i < 16; i++) {
        assert(p.before[i] == 0xa5 && p.after[i] == 0xa5);
        assert(q.before[i] == 0xa5 && q.after[i] == 0xa5);
    }
    assert(h.before == 0x12345678 && h.after == 0x12345678);
    assert(v.before == 0x12345678 && v.after == 0x12345678);
    assert(dev->common.close(NULL) == -EINVAL);
    assert(sound_trigger_hw_device_close(dev) == 0);
    assert(!extended->base.max_sound_models); /* Immutable properties survive close. */
    assert(sound_trigger_hw_device_close(second) == 0);
    puts("SoundTrigger HMI 1.3, zero capabilities, ENOSYS, guarded outputs and lifetime: PASS");
    return 0;
}
