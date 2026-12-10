TARGET=rect_block_transpose.py
SIM=rect_block_sim.py
ARGS=

PYTHON=python

.PHONY: all test run check clean

all: test

run:
	$(PYTHON) $(TARGET) $(ARGS)

sim:
	$(PYTHON) $(SIM)

test:
	$(PYTHON) -m pytest -vv

check:
	$(PYTHON) -m pytest -q test_rect_block_transpose.py

clean:
	rm -rf __pycache__ .pytest_cache *.out *.vcd *.vvp *.conf tmp.v
