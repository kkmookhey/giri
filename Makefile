PYTHON ?= python3.12
OFFLINE = ./scripts/offline $(PYTHON) -IS -c
.PHONY: gate test
gate:
	$(OFFLINE) 'import runpy,sys; sys.path[:0]=[".","build/deps"]; runpy.run_module("testpack.gate",run_name="__main__")'

test:
	$(OFFLINE) 'import sys,unittest; sys.path[:0]=[".","build/deps"]; from testpack.offline import install; install(); unittest.main(module=None,argv=["unittest","discover","-s","tests","-v"])'

.PHONY: bundle
bundle:
	./scripts/offline $(PYTHON) -IS scripts/bundle.py

.PHONY: setup
setup:
	$(PYTHON) -I scripts/setup.py

.PHONY: smoke
smoke:
	PYTHON="$(PYTHON)" ./scripts/offline /bin/sh scripts/smoke.sh
