#!/bin/bash
set -e
exec uv run python -m tests.run_browser_tests "$@"
