# make: extract the code from ../user/mygres and typeset the book.
# figure/powercut-*.pdf come from ../doc/svg/mygres_powercut.svg: figure/powercut.py (needs Chrome)
all:
	python3 extract.py
	tectonic -X compile figure/cover.tex
	tectonic -X compile main.tex

.PHONY: all
