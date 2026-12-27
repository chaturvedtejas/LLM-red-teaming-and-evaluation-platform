#!/bin/sh
# Mac and Linux: installs Holdfast in this folder the first time, then opens it.
set -e
cd "$(dirname "$0")"
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
  echo "Please install Python 3.10 or newer from https://www.python.org/downloads/ and try again."
  exit 1
fi
if [ ! -f .venv/ready ]; then
  echo "Setting up. This happens once and takes about a minute."
  python3 -m venv .venv
  .venv/bin/python -m pip install --quiet --disable-pip-version-check ".[claude]"
  touch .venv/ready
fi
exec .venv/bin/python -m holdfast serve "$@"
