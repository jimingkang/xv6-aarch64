# make: extract the code from ../user/mygres and typeset the book.
all:
	python3 extract.py
	tectonic -X compile figure/cover.tex
	tectonic -X compile main.tex

.PHONY: all
