PYTHON ?= python

.PHONY: convert test clean

convert:
	$(PYTHON) convert_frame_sync.py

test:
	$(PYTHON) -m pytest -q test_frame_sync.py

clean:
	-rm -f frame_sync.v sim.vvp
