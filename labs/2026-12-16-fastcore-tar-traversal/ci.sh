#!/usr/bin/env bash
set -euo pipefail
# O runner Docker usa apenas Python stdlib e não expõe portas.
docker compose run --rm -T tester python -m unittest discover -v
