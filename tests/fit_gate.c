/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <errno.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <libfdt.h>

#define IH_PHASE_NONE 0
#define FIT_HASH_NODENAME "hash"
static int verifier_calls;

static int fit_conf_get_prop_node(const void *fit, int conf, const char *key, int phase)
{
	const char *name = fdt_getprop(fit, conf, key, NULL);
	(void)phase;
	return name ? fdt_subnode_offset(fit, fdt_path_offset(fit, "/images"), name) : -1;
}

static int fit_image_get_data(const void *fit, int node, const void **data, size_t *len)
{
	int n;
	*data = fdt_getprop(fit, node, "data", &n);
	if (!*data || n < 0)
		return -1;
	*len = n;
	return 0;
}

static int fit_image_verify(const void *fit, int node)
{
	(void)fit;
	(void)node;
	verifier_calls++;
	return 1; /* A non-hash child is silently skipped by upstream verification. */
}

/* NATIVE_FUNCTIONS */

static void test_child(const char *child, int accepted)
{
	unsigned char fit[2048] __attribute__((aligned(8)));
	unsigned char hash[32] = {0};
	int images, image, conf, node, result;
	const void *data;
	size_t len;

	assert(!fdt_create_empty_tree(fit, sizeof(fit)));
	images = fdt_add_subnode(fit, 0, "images");
	assert(images >= 0);
	image = fdt_add_subnode(fit, images, "kernel");
	assert(image >= 0);
	assert(!fdt_setprop_string(fit, image, "type", "kernel"));
	assert(!fdt_setprop(fit, image, "data", "payload", 7));
	node = fdt_add_subnode(fit, image, child);
	assert(node >= 0);
	assert(!fdt_setprop_string(fit, node, "algo", "sha256"));
	assert(!fdt_setprop(fit, node, "value", hash, sizeof(hash)));
	conf = fdt_add_subnode(fit, 0, "linux");
	assert(conf >= 0);
	assert(!fdt_setprop_string(fit, conf, "kernel", "kernel"));
	verifier_calls = 0;
	result = xb_part(fit, conf, "kernel", "kernel", &data, &len);
	assert((result >= 0) == accepted);
	assert(verifier_calls == accepted);
}

int main(void)
{
	test_child("digest", 0);
	test_child("signature-1", 0);
	test_child("hash", 1);
	test_child("hash-1", 1);
	puts("native FIT hash-node gate regressions passed");
	return 0;
}
