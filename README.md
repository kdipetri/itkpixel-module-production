# ITk pixel module production monitoring

Production-monitoring plots, inventory tables and website for ITk pixel module
assembly, plus scripts for detailed studies (yield, capacity planning, stage comparisons).

## Setup

```bash
pip install -e .            # makes the shared `itkprod` library importable from any script
pip install -e '.[fetch]'   # + requests / browser-cookie3 / itkdb, for downloading data
```

Grading needs a checkout of [module-grading](https://gitlab.cern.ch/atlas-itk/pixel/module/module-grading)
next to this repo (`../module-grading`, or set `MODULE_GRADING_DIR`).

## Reproducing the website

```bash
make data          # download parquet exports to data/ (log in to CERN in Chrome first)
make grade-all     # both gradings in parallel (~8 min):
                   #   module-grading working tree -> data/graded.parquet
                   #   module-grading v1.0.0       -> data/graded_v1.0.0.parquet
                   # (or one at a time: make grade / make grade-v100)
make website       # web/plots/, web/inventory/, inventory tables injected into web/index.html
make publish       # rsync web/ to EOS (needs `kinit kdipetri@CERN.CH`)
```

`make all` = data + grade-all + website. `make pcb-data` refreshes the PCB shipment
cache (`cache/pcb_data.json`) from the ITk PDB for the Flexes page.

## Layout

```
src/itkprod/        shared library
  paths.py            repo-anchored paths (data/, metadata/, web/plots/, output/<study>/)
  io.py               parquet / JSON loading
  clusters.py         institution -> cluster maps, CERN-Japan cluster, module targets
  stages.py           stage-history helpers
  components.py       load + filter module / bare-module / flex parquets
  plotting.py         shared plot helpers
  grading.py          graded-parquet loading, yield tiers, failure classification
monitoring/         everything `make website` runs (writes to web/)
studies/<study>/    one-off and recurring studies (each writes to output/<study>/)
  yield/  stage_comparison/  triplets/  crosschecks/  production/  capacity_planning/
metadata/           configuration (cluster maps, exclusions, targets, delivery plans)
web/                the website: index.html (tracked) + plots/ + inventory/ (generated)
data/  cache/  output/   local data and outputs (not in git)
```

Run a study directly, from any directory:

```bash
python3 studies/yield/plot_problem_backlog.py
python3 studies/capacity_planning/optimize_bm_distribution.py --offline
```

New studies: put the script in `studies/<topic>/`, import shared code from `itkprod`, and
write outputs to `OUTPUT = itkprod.paths.study_output(__file__)`.
