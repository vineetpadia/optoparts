#!/bin/sh
# Full import of Thorlabs spherical singlets, cemented achromats and flat/spherical mirrors
# (polite: 30 s between storefront requests, 5 s between drawing/Zemax CDN requests, shared
# across processes; everything is cached in .cache/http). Never run two of these at once.
# Query prefixes were derived from the product sitemap; non-optic matches (mounts, kits, ...)
# are classified out of scope without fetching anything else.
cd "$(dirname "$0")/.."
exec .venv/bin/optoparts import thorlabs -v --max-items 1000 "$@" \
  LA0 LA1 LA2 LA4 LA5 LA6 LA7 LA8 LA9 \
  LB1 LB4 LB5 LB7 \
  LC1 LC2 LC4 LC5 LC7 \
  LD1 LD2 LD4 LD5 LD7 \
  LE1 LE4 LE5 LE7 \
  LF1 LF4 LF5 LF7 \
  AC020 AC050 AC060 AC064 AC080 AC127 AC254 AC300 AC508 ACA254 ACN127 ACN254 ACT508 \
  ME05 ME1 ME2 ME8 \
  PF03 PF05 PF07 PF10 PF15 PF20 PF30 PF40 PF0511 PF1011 PF2011 PFR10 PFR14 PFSQ05 PFSQ10 PFSQ20 \
  BB03 BB05 BB07 BB1 BB2 BB3 BB4 BB0511 BB111 BB211 BBSQ05 BBSQ1 BBSQ2 \
  CM05 CM127 CM254 CM508 CM750 \
  NB05 NB07 NB1 NB2
