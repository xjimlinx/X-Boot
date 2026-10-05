/*
 * Copyright (C) 2026 XeinOS contributors
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *      http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */
/* Diagnostic profile only: zero models, zero microphones, zero hardware I/O.
 * This does not repair the real codec's SoundWire/EPROBE_DEFER failure. */
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <hardware/sound_trigger.h>

/* Compile-time verification against the ARM32 HIDL wrapper's actual C ABI. */
#if __SIZEOF_POINTER__ == 4
_Static_assert(sizeof(struct hw_module_t) == 128, "ARM32 module ABI");
_Static_assert(sizeof(struct hw_device_t) == 64, "ARM32 device ABI");
_Static_assert(sizeof(struct sound_trigger_hw_device) == 112, "SoundTrigger 1.3 ABI");
_Static_assert(offsetof(struct sound_trigger_hw_device, get_properties_extended) == 104,
               "SoundTrigger extended properties slot");
_Static_assert(sizeof(struct sound_trigger_properties_header) == 8, "ARM32 properties header");
_Static_assert(sizeof(struct sound_trigger_properties_extended_1_3) == 256, "Extended properties ABI");
_Static_assert(offsetof(struct sound_trigger_properties_extended_1_3, base) == 8, "Properties base ABI");
#endif

extern struct sound_trigger_module HAL_MODULE_INFO_SYM;

static const struct sound_trigger_properties_extended_1_3 properties = {
    .header = {
        .version = SOUND_TRIGGER_DEVICE_API_VERSION_1_3,
        .size = sizeof(struct sound_trigger_properties_extended_1_3),
    },
    .base = {
        .implementor = "XeinOS",
        .description = "Silent diagnostics: no voice wake-up capability",
        .version = 1,
        .uuid = { 0x3d721652, 0x9bef, 0x4a81, 0x9265, {0x78,0x62,0x6f,0x6f,0x74,0x00} },
        .max_sound_models = 0,
        .max_key_phrases = 0,
        .max_users = 0,
        .recognition_modes = 0,
        .capture_transition = false,
        .max_buffer_ms = 0,
        .concurrent_capture = false,
        .trigger_in_event = false,
        .power_consumption_mw = 0,
    },
    .supported_model_arch = "none: silent diagnostic profile",
    .audio_capabilities = 0,
};

static int get_properties(const struct sound_trigger_hw_device *dev,
                          struct sound_trigger_properties *out)
{
    if (!out) return -EINVAL;
    memset(out, 0, sizeof(*out));
    if (!dev) return -EINVAL;
    *out = properties.base;
    return 0;
}

static const struct sound_trigger_properties_header *get_properties_extended(
        const struct sound_trigger_hw_device *dev)
{
    return dev ? &properties.header : NULL;
}

static int load_sound_model(const struct sound_trigger_hw_device *dev,
        struct sound_trigger_sound_model *model, sound_model_callback_t callback,
        void *cookie, sound_model_handle_t *handle)
{
    (void)dev; (void)model; (void)callback; (void)cookie;
    if (handle) *handle = 0;
    return -ENOSYS;
}

static int unsupported_model(const struct sound_trigger_hw_device *dev,
                             sound_model_handle_t handle)
{
    (void)dev; (void)handle; return -ENOSYS;
}

static int stop_all_recognitions(const struct sound_trigger_hw_device *dev)
{
    (void)dev; return -ENOSYS;
}

static int start_recognition(const struct sound_trigger_hw_device *dev,
        sound_model_handle_t handle, const struct sound_trigger_recognition_config *config,
        recognition_callback_t callback, void *cookie)
{
    (void)dev; (void)handle; (void)config; (void)callback; (void)cookie;
    return -ENOSYS;
}

static int start_recognition_extended(const struct sound_trigger_hw_device *dev,
        sound_model_handle_t handle, const struct sound_trigger_recognition_config_header *header,
        recognition_callback_t callback, void *cookie)
{
    (void)dev; (void)handle; (void)header; (void)callback; (void)cookie;
    return -ENOSYS;
}

static int set_parameter(const struct sound_trigger_hw_device *dev,
        sound_model_handle_t handle, sound_trigger_model_parameter_t parameter, int32_t value)
{
    (void)dev; (void)handle; (void)parameter; (void)value; return -ENOSYS;
}

static int get_parameter(const struct sound_trigger_hw_device *dev,
        sound_model_handle_t handle, sound_trigger_model_parameter_t parameter, int32_t *value)
{
    (void)dev; (void)handle; (void)parameter;
    if (value) *value = 0;
    return -ENOSYS;
}

static int query_parameter(const struct sound_trigger_hw_device *dev,
        sound_model_handle_t handle, sound_trigger_model_parameter_t parameter,
        sound_trigger_model_parameter_range_t *range)
{
    (void)dev; (void)handle; (void)parameter;
    if (range) memset(range, 0, sizeof(*range));
    return -ENOSYS;
}

static int close_device(struct hw_device_t *dev)
{
    if (!dev || dev->tag != HARDWARE_DEVICE_TAG || dev->close != close_device)
        return -EINVAL;
    free(dev);
    return 0;
}

static int open_device(const struct hw_module_t *module, const char *name,
                       struct hw_device_t **out)
{
    struct sound_trigger_hw_device *dev;
    if (!out) return -EINVAL;
    *out = NULL;
    if (module != &HAL_MODULE_INFO_SYM.common || !name ||
        strcmp(name, SOUND_TRIGGER_HARDWARE_INTERFACE)) return -EINVAL;
    dev = calloc(1, sizeof(*dev));
    if (!dev) return -ENOMEM;
    *dev = (struct sound_trigger_hw_device) {
        .common = {
            .tag = HARDWARE_DEVICE_TAG,
            .version = SOUND_TRIGGER_DEVICE_API_VERSION_1_3,
            .module = (struct hw_module_t *)module,
            .close = close_device,
        },
        .get_properties = get_properties,
        .load_sound_model = load_sound_model,
        .unload_sound_model = unsupported_model,
        .start_recognition = start_recognition,
        .stop_recognition = unsupported_model,
        .stop_all_recognitions = stop_all_recognitions,
        .get_model_state = unsupported_model,
        .set_parameter = set_parameter,
        .get_parameter = get_parameter,
        .query_parameter = query_parameter,
        .get_properties_extended = get_properties_extended,
        .start_recognition_extended = start_recognition_extended,
    };
    *out = &dev->common;
    return 0;
}

static struct hw_module_methods_t methods = { .open = open_device };

__attribute__((visibility("default")))
struct sound_trigger_module HAL_MODULE_INFO_SYM = {
    .common = {
        .tag = HARDWARE_MODULE_TAG,
        .module_api_version = SOUND_TRIGGER_MODULE_API_VERSION_1_0,
        .hal_api_version = HARDWARE_HAL_API_VERSION,
        .id = SOUND_TRIGGER_HARDWARE_MODULE_ID,
        .name = "XeinOS silent diagnostic SoundTrigger",
        .author = "XeinOS",
        .methods = &methods,
    },
};
