#!/usr/bin/env bash
# Everything CI checks, in order: format, lint, types, tests, build. Stops at the first failure.
set -euo pipefail
cd "$(dirname "$0")/.."
etape() { printf '\n== %s\n' "$1"; }
a_script() { [ -f package.json ] && node -e "process.exit(require('./package.json').scripts && require('./package.json').scripts['$1'] ? 0 : 1)" 2>/dev/null; }
fait=0
if [ -f package.json ]; then
  [ -d node_modules ] || { etape "installation"; npm ci --no-audit --no-fund 2>/dev/null || npm install --no-audit --no-fund; }
  if a_script format:check; then etape "formatage"; npm run -s format:check; fait=1; fi
  if a_script lint; then etape "lint"; npm run -s lint; fait=1; fi
  if a_script typecheck; then etape "types"; npm run -s typecheck; fait=1; elif [ -f tsconfig.json ]; then etape "types"; npx --no-install tsc --noEmit; fait=1; fi
  if a_script test; then etape "tests"; npm run -s test; fait=1; fi
  if a_script build; then etape "build"; npm run -s build; fait=1; fi
fi
if [ -f pyproject.toml ] || [ -f requirements.txt ]; then
  if command -v ruff >/dev/null 2>&1; then etape "formatage (ruff)"; ruff format --check .; etape "lint (ruff)"; ruff check .; fait=1; fi
  if command -v pyright >/dev/null 2>&1; then etape "types (pyright)"; pyright; fait=1; fi
  if command -v pytest >/dev/null 2>&1 && { [ -d tests ] || ls test_*.py >/dev/null 2>&1; }; then etape "tests (pytest)"; pytest -q; fait=1; fi
fi
if [ "$fait" = 0 ]; then
  echo "Rien à vérifier pour l'instant : ajoute des scripts lint, typecheck, test et build (package.json), ou ruff et pytest (Python)."
  exit 0
fi
printf '\nTout est au vert.\n'
