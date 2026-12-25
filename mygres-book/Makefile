# make: extract the code from ../user/mygres and typeset the book.
# figure/powercut-*.pdf and lsn-*.pdf come from ../doc/svg: figure/fromsvg.py (needs Chrome)
all:
	python3 extract.py
	tectonic -X compile figure/cover.tex
	tectonic -X compile main.tex

.PHONY: all
