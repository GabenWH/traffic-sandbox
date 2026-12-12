#!/bin/sh
set -eu
cd "$(dirname "$0")"
exec sh render-nyc.sh --transit --output "results/live-$(date +%Y%m%d-%H%M%S)"
