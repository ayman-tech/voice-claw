.PHONY: run build

run:
	uv run --locked main.pyw

build:
	bash scripts/build_macos_release.sh
