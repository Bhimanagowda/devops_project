#!/usr/bin/env bash
set -euo pipefail

if curl --fail --silent --show-error http://127.0.0.1:5000/api/students >/dev/null; then
  echo "API and database are reachable."
else
  echo "Health check failed."
  exit 1
fi
