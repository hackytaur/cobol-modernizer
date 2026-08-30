.PHONY: help setup corpus stubs run run-all check clean lint test

help:
	@grep -E '^[a-z-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

setup:      ## install GnuCOBOL with ISAM + python deps
	bash scripts/setup_gnucobol.sh
	pip install -e ".[dev]"

corpus:     ## vendor the AWS CardDemo source corpus
	bash scripts/fetch_corpus.sh

run:        ## run one program, e.g. make run PROG=CBACT01C
	python tools/run_program.py $(PROG)

run-all:    ## run every program in corpus/programs.yaml
	python tools/run_program.py --all

grammar:    ## build the tree-sitter COBOL grammar into build/cobol.so
	bash scripts/build_grammar.sh

parse:      ## parse every registered program to build/parsed/
	python tools/parse_program.py --all

check:      ## re-run everything and diff against recorded golden output
	python tools/run_program.py --all --check

lint:
	ruff check src tools tests && ruff format --check src tools tests

test:
	pytest -q

clean:
	rm -rf build cobol/loaders/LOAD*.cbl
