/* SPDX-License-Identifier: GPL-2.0-or-later */
#define XBOOT_RUNTIME_HOST
#include <stdlib.h>
#include "xboot_runtime.h"

static void *read_tree(const char *name)
{
	FILE *file = fopen(name, "rb");
	long length;
	void *buffer;
	if (!file || fseek(file, 0, SEEK_END) || (length = ftell(file)) < 40 ||
	    length > 4 * 1024 * 1024 || fseek(file, 0, SEEK_SET))
		exit(2);
	buffer = malloc(length);
	if (!buffer || fread(buffer, 1, length, file) != (size_t)length)
		exit(2);
	fclose(file);
	if (fdt_check_header(buffer) || fdt_totalsize(buffer) != (size_t)length)
		exit(2);
	return buffer;
}

int main(int argc, char **argv)
{
	void *control, *firmware;
	int result;
	if (argc != 3)
		return 2;
	control = read_tree(argv[1]);
	firmware = read_tree(argv[2]);
	result = xb_runtime_merge(control, firmware);
	if (!result && fwrite(control, 1, fdt_totalsize(control), stdout) != fdt_totalsize(control))
		result = -1;
	free(control);
	free(firmware);
	return result ? 1 : 0;
}
