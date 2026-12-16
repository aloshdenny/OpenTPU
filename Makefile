# SPDX-License-Identifier: Apache-2.0
# Run inside `nix develop` (or the devcontainer).
#   make check P=01            test your src/
#   make check P=01 IMPL=hw    test the reference solution
P     ?= 00
IMPL  ?= src
SIM   ?= icarus
FLOW  ?=
BENCH ?=
KIND  ?= period
ARGS  ?=

FLOWARG  = $(if $(FLOW),--flow $(FLOW))
BENCHARG = $(if $(BENCH),--bench $(BENCH))

.PHONY: help check check-all waves harden report view sweep slides slides-pdf book clean

help:
	@echo "make check P=NN [IMPL=hw] [SIM=verilator] [BENCH=name]   run a project's tests"
	@echo "make check-all                                           every project against hw/ (what CI runs)"
	@echo "make waves P=NN [BENCH=name]                             run the tests and open the waveform"
	@echo "make harden P=NN [FLOW=name] [IMPL=hw]                   RTL to GDS on sky130, then PPA"
	@echo "make report P=NN [FLOW=name]                             PPA of the latest run"
	@echo "make view P=NN [FLOW=name]                               open the latest GDS in KLayout"
	@echo "make sweep KIND=period|util [ARGS=...] [IMPL=hw]         module 07: harden again and again"
	@echo "make slides | make book                                  render the slides | build the book"

check:
	python3 tools/check.py $(P) --impl $(IMPL) --sim $(SIM) $(BENCHARG)

check-all:
	@set -e; for d in projects/[0-9][0-9]-*; do \
	  n=$$(basename $$d | cut -c1-2); \
	  python3 tools/check.py $$n --impl hw --sim $(SIM); \
	done

waves:
	python3 tools/check.py $(P) --impl $(IMPL) --sim $(SIM) $(BENCHARG) --waves || true
	gtkwave "$$(ls -t build/$(P)-*/$(IMPL)/*/*.fst | head -1)"

harden:
	python3 tools/harden.py $(P) --impl $(IMPL) $(FLOWARG)

report:
	python3 tools/harden.py $(P) --impl $(IMPL) $(FLOWARG) --report

view:
	python3 tools/harden.py $(P) --impl $(IMPL) $(FLOWARG) --view

sweep:
	python3 $(if $(filter hw,$(IMPL)),hw/07-flow,projects/07-flow/src)/sweep.py $(KIND) $(ARGS)

slides:
	marp --html --input-dir slides --output slides/html

slides-pdf:
	marp --pdf --input-dir slides --output slides/pdf

book:
	mdbook build book

clean:
	rm -rf build slides/html book/book
