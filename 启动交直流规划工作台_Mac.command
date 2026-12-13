#!/bin/sh
cd "$(dirname "$0")" || exit 1

workbench_python=python3
if [ -x .venv/bin/python ]; then
    workbench_python=./.venv/bin/python
fi
if ! "$workbench_python" --version >/dev/null 2>&1; then
    printf '%s\n' '找不到 Python。请准备 .venv 或将 Python 3.11+ 加入 PATH。' >&2
    exit 1
fi
exec "$workbench_python" scripts/launch_workbench.py
