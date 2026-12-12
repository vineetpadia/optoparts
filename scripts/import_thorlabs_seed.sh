#!/bin/sh
# Seed import of Thorlabs lenses and mirrors (polite: ~30 s between storefront requests).
cd "$(dirname "$0")/.."
exec .venv/bin/optoparts import thorlabs -v --max-items 300 \
  LA1 LA4 LC1 LC2 LC4 LB1 LB4 LD1 LD2 LD4 LE1 LF1 AC127 AC254 AC508 \
  PF05 PF10 PF20 BB05 BB1 BB2 CM127 CM254 CM508
