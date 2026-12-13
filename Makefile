PYTHON ?= python3.12
OFFLINE = ./scripts/offline $(PYTHON) -IS -c
.PHONY: gate test
gate:
	$(OFFLINE) 'import runpy,sys; sys.path.insert(0,"."); runpy.run_module("testpack.gate",run_name="__main__")'

test:
	$(OFFLINE) 'import sys,unittest; sys.path.insert(0,"."); from testpack.offline import install; install(); unittest.main(module=None,argv=["unittest","discover","-s","tests","-v"])'

.PHONY: bundle
bundle:
	./scripts/offline $(PYTHON) -IS scripts/bundle.py
