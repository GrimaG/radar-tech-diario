#!/usr/bin/env bash
set -euo pipefail
# Testar a policy em container, com arquivos de teste temporários e isolados.
docker compose run --rm -T tester python -m unittest discover -v
