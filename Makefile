# knowledge-factory — atajos de operacion (multitenant)
# Todo se puede override desde el entorno: PY, HERMES, PLUGIN, KF_*.
PY ?= python
HERMES ?= hermes
PLUGIN ?= $(CURDIR)/plugin

.PHONY: install doctor test validate curaduria disparo

install:            ## instala (idempotente)
	$(PY) scripts/install.py

doctor:             ## chequeo de salud
	$(PY) scripts/doctor.py

test:               ## suite de tests (apunta KF_* a directorios temporales)
	$(PY) -m unittest discover -s tests -v

validate:           ## valida el plugin contra Hermes
	$(HERMES) plugins validate $(PLUGIN)

curaduria:          ## plan + aplicacion de la curaduria (backend configurable)
	$(PY) tools/curator.py --plan
	$(PY) tools/curator.py --apply --dry-run

disparo:            ## que receta corresponde a un texto (uso: make disparo T="...")
	$(PY) tools/recipe_tool.py --match "$(T)"
