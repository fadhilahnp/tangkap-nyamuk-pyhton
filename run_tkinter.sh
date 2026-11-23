#!/bin/bash
# Tangkap Nyamuk - Tkinter Edition Launcher

cd "$(dirname "$0")"

if [ -f "./venv/bin/python" ]; then
    PYTHON_BIN="./venv/bin/python"
else
    PYTHON_BIN="python3"
fi

echo "🚀 Menjalankan Tangkap Nyamuk (Tkinter Edition)..."
$PYTHON_BIN app_tkinter.py

