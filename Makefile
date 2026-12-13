# ITk pixel module production monitoring.
#
#   make website    plots + inventory + yield plots into web/   (uses existing data/)
#   make all        data -> grade-all (both gradings in parallel) -> website
#   make publish    sync web/ to the CERN EOS website (direct copy if /eos/user is mounted,
#                   else rsync over ssh to lxplus: needs `kinit kdipetri@CERN.CH`)
#
# Studies are run individually, e.g.  python3 studies/yield/plot_problem_backlog.py
# (outputs go to output/<study>/).

PYTHON ?= python3
# Lets scripts import itkprod without `pip install -e .`
export PYTHONPATH := $(CURDIR)/src$(if $(PYTHONPATH),:$(PYTHONPATH))
export MPLBACKEND := Agg

M := monitoring

.PHONY: help all data data-eos data-web grade grade-v100 grade-all pcb-data website plots inventory yield publish clean-web

help:
	@echo "make data        data-eos if /eos is mounted, else data-web"
	@echo "make data-eos    copy the latest parquet export from EOS to data/ (lxplus / UChicago AF)"
	@echo "make data-web    download parquet exports to data/ (needs CERN SSO login in Chrome)"
	@echo "make grade       grade modules with ../module-grading -> data/graded.parquet"
	@echo "make grade-v100  grade with module-grading v1.0.0 -> data/graded_v1.0.0.parquet"
	@echo "make grade-all   grade + grade-v100 in parallel (~8 min, ~1 GB each)"
	@echo "make pcb-data    optional PDB cross-check: cache/pcb_data.json via itkdb (plots use the flex parquet)"
	@echo "make plots       production plots -> web/plots/"
	@echo "make inventory   inventory tables -> web/index.html, web/inventory/"
	@echo "make yield       yield plots from the graded parquet -> web/plots/"
	@echo "make website     plots + inventory + yield"
	@echo "make all         data + grade-all + website"
	@echo "make publish     sync web/ to EOS"

all: data grade-all website

# ── inputs ───────────────────────────────────────────────────────────────────
EOS_EXPORT := /eos/atlas/atlascerngroupdisk/det-itk/general/pixels/modules_reporting/parquets_archive/latest_preproc

data: $(if $(wildcard $(EOS_EXPORT)/index.html),data-eos,data-web)

data-eos:
	$(PYTHON) $(M)/copy_parquets_eos.py $(if $(EOS_DIR),--eos-dir $(EOS_DIR))

data-web:
	$(PYTHON) $(M)/download_parquets.py

grade:
	$(PYTHON) $(M)/grade.py

grade-v100:
	$(PYTHON) $(M)/grade.py --ref v1.0.0

# Both gradings at once: fine on a laptop; peaks at ~15 GB, so on the AF (16 GB/user) run grade and
# grade-v100 one after the other, as monitoring/daily_update.sh does
grade-all:
	$(MAKE) -j2 grade grade-v100

pcb-data:
	$(PYTHON) $(M)/preprocess_pcb.py

# ── website ──────────────────────────────────────────────────────────────────
website: plots inventory yield

plots:
	$(PYTHON) $(M)/moduleProductionPlots.py
	$(PYTHON) $(M)/plot_triplet_cumulative.py
	$(PYTHON) $(M)/plot_flex_status.py
	$(PYTHON) $(M)/analysis_pcb.py
	$(PYTHON) $(M)/plot_flex_yield.py
	$(PYTHON) $(M)/plot_flex_time.py

inventory:
	$(PYTHON) $(M)/make_inventory.py

yield:
	$(PYTHON) $(M)/analyze_quad_yield.py
	$(PYTHON) $(M)/plot_completed_module_breakdowns.py
	$(PYTHON) $(M)/plot_yield_evolution.py
	$(PYTHON) $(M)/plot_yield_drivers.py
	$(PYTHON) $(M)/plot_problem_backlog.py
	$(PYTHON) $(M)/plot_time_to_completion.py
	$(PYTHON) $(M)/plot_quad_cluster_progress.py
	$(PYTHON) $(M)/plot_triplet_monitoring.py

publish:
	bash web/publish.sh

clean-web:
	rm -rf web/plots web/inventory
