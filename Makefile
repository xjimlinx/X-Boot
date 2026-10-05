.PHONY: op8 qemu bundle test smoke linux-smoke check static-check preview
op8:
	python3 scripts/build.py op8
qemu:
	python3 scripts/build.py qemu
bundle: op8
	python3 scripts/package.py --profile configs/local-op8.json
test:
	python3 -m unittest discover -s tests -v
smoke: qemu
	python3 scripts/qemu_smoke.py
linux-smoke: bundle qemu
	python3 scripts/linux_smoke.py
check:
	python3 -m compileall -q scripts tests
	bash -n initramfs/init
static-check: test check
	python3 scripts/static_check.py --target op8
preview:
	python3 tools/menu_preview.py --open
