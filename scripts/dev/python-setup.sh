#!/bin/bash
# Creates .tools/venv in this checkout with pinned backend packages. Nothing is written outside the checkout.
set -euo pipefail
cd "$(dirname "$0")/../.."; mkdir -p .tools/cache
wheel=.tools/cache/pip-26.3.1-py3-none-any.whl
export PIP_CACHE_DIR="$PWD/.tools/cache/pip" PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_CONFIG_FILE=/dev/null
[ -e "$wheel" ] || curl -fsS -o "$wheel" https://files.pythonhosted.org/packages/81/58/267b69da183283de67d6f1567dca30b7725f556a5a96451a096e426097e4/pip-26.3.1-py3-none-any.whl
echo "5a08f47025d7d2502ca1434017098ba9ad26ab253cbfde8065aa4accc0d22afb  $wheel" | sha256sum -c --quiet -
[ -x .tools/venv/bin/python ] || python3 -m venv --without-pip .tools/venv
.tools/venv/bin/python "$wheel/pip" install -q -r backend/requirements.txt
echo "Ready: .tools/venv/bin/python"
