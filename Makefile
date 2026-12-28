# NixConfig Studio — common tasks
PYTHON ?= python3
APP    := nixconfig-studio
PYINSTALLER ?= pyinstaller
DIST   := dist

.PHONY: help shell run check test zip binary clean

help:
	@echo "make shell   - enter the nix-shell environment"
	@echo "make run     - start the GUI inside nix-shell"
	@echo "make check   - byte-compile all modules"
	@echo "make test    - run the test suite (no display needed)"
	@echo "make zip     - build $(DIST)/$(APP).zip"
	@echo "make binary  - build a single-file executable $(DIST)/$(APP)"
	@echo "make clean   - remove caches and $(DIST)/"

shell:
	nix-shell

run:
	nix-shell --run "python main.py"

check:
	$(PYTHON) -m py_compile *.py tests/*.py

test: check
	$(PYTHON) -m unittest discover -s tests -v

zip:
	mkdir -p $(DIST)
	rm -f $(DIST)/$(APP).zip
	cd .. && zip -qr "$(CURDIR)/$(DIST)/$(APP).zip" "$(notdir $(CURDIR))" \
		-x "*/__pycache__/*" -x "*/$(DIST)/*" -x "*/build/*" -x "*/.git/*"
	@echo "Built $(DIST)/$(APP).zip"

binary:
	$(PYINSTALLER) --onefile --noconfirm --clean \
		--name $(APP) \
		--collect-all customtkinter \
		--distpath $(DIST) --workpath build --specpath build \
		main.py
	@echo "Built $(DIST)/$(APP)"

clean:
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
	rm -rf $(DIST) build
