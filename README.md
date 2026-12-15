# optoparts

**[Open the parametric parts catalog](https://vineetpadia.github.io/optoparts/)** · [Lenses](https://vineetpadia.github.io/optoparts/?category=lens) · [Filters with spectra](https://vineetpadia.github.io/optoparts/?category=filter&curve=1) · [Optomechanics](https://vineetpadia.github.io/optoparts/?category=optomechanics)

An open, agent-friendly database of optical parts and detector specifications, with verified optical
prescriptions, real prices, an MCP server and a built-in ray tracer, so AI agents can find
parts, design a system out of them, simulate it, and produce a bill of materials.

```
agent ──MCP──▶ search_parts ─▶ get_part ─▶ simulate_system ─▶ iterate ─▶ BOM with prices
```

## Principles

1. **No invented prices.** Offers have a positive unit price. Specification-only components
   have `offer: null` and PDF or Zemax provenance. Search returns these after priced matches by default;
   use `--priced-only` or a maximum price to exclude them. A separate `historical_price` is
   a dated reference, not an active offer. Check source and availability before ordering.
2. **Prescriptions are verified, not trusted.** Geometry parsed from vendor drawings is
   accepted only if a ray trace reproduces the focal length *and* back focal length printed
   on the same drawing. Ambiguous parses are refused.
3. **Provenance on every record**: source URLs and retrieval timestamps for price and geometry.
4. **Polite collection**: honours robots.txt crawl delays (30 s for thorlabs.com), identifies
   itself, caches everything, and never touches paths disallowed by robots.txt.
5. **Open**: code Apache-2.0, data CC-BY-4.0, glass data CC0 (refractiveindex.info).

## Component symbols

[Explore 40 examples](https://vineetpadia.github.io/optoparts/samples.html) or [open the vector sheet](https://vineetpadia.github.io/optoparts/samples.svg). Part details and comparisons use inline SVGs. Choose **SVG** beside a part number to download the editable drawing. If the record lacks suitable specifications, the download is labeled as a generic illustration instead of a part-specific symbol.

- Spherical lens profiles use prescription radii, center thicknesses and diameter at equal axial and transverse scales. Dashed lens sections are schematic. Dimensions and signed effective focal lengths are in mm.
- Beam paths illustrate behavior, not ray traces. Color indicates listed wavelengths, with false color for UV/IR. Splitter branch widths encode a ratio only when R and T are both specified.
- Filter plots use public vendor reference samples or digitized estimates (marked **Est.**), not lot measurements. Without a curve, nominal filter symbols show specifications rather than guessed transmission.
- Mechanical silhouettes show selected dimensions, interfaces or travel, not verified fit.

## Current coverage

In addition to lenses and mirrors, search covers waveplates, filters, beamsplitters,
polarizers, windows, prisms, aspheres, cylindrical lenses, off-axis parabolic mirrors,
gratings, objectives, fiber collimators, optomechanics and machine-vision imaging lenses. These additional categories
are catalog listings, not ray-trace models. Coverage is partial.

```sh
optoparts search --category optomechanics --subtype translation-stage
optoparts search --category grating --wavelength 800
optoparts search --category imaging-lens --mount C-Mount --magnification 0.5
optoparts search --category imaging-lens --mount S-Mount --efl 12.5
```

Use `optoparts search --category filter --with-spectrum` to find filter curves.
`optoparts spectrum 'midopt:BP470'` or MCP `get_spectrum` returns wavelength (nm),
transmission (%), source and warnings. MidOpt Curve Compare numerical reference curves
in `data/vendor_spectra/` take priority over digitized plots in `data/spectra/`.
Reference values outside 0–100% are flagged and preserved. Neither source is a guaranteed
lot measurement. Do not infer blocking OD or interpolate missing data.

`python scripts/midopt_curves.py` reads the cached comparison index and linked JSON files,
writing normalized records and `.cache/catalogs/midopt/curves.csv`. `--download` fetches
missing files with a per-host delay. `python scripts/semrock_essential.py` enriches existing
Semrock filters from the pinned Essential Performance PDF and associates the filter sets.

### Local Semrock SearchLight references

`python scripts/searchlight.py --download --csv` fetches the public SearchLight filter
and filter-set lists and plotting data in small sequential batches. Cached batches are
reused; HTTP errors halt the run. Omit `--download` to rebuild offline from a complete
cache. Do not mix snapshots: move `.cache/catalogs/searchlight/` before a fresh download.
The local SQLite database and optional `curves.csv.gz`, `matches.csv`, and `filtersets.csv`
are not committed. `curves` gives design, wavelength in nm, and transmission in percent;
`matches` maps design IDs to existing products. No SKUs are created from design names.
Only known size suffixes are removed for matching, not revision or thickness codes.

Restart any running MCP server after building the database. SearchLight curves take
precedence over PDF artwork for matched parts. To limit output, use for example:

```sh
optoparts search --vendor semrock --with-spectrum
optoparts spectrum 'semrock:AF01-504/24-25' --min-nm 503 --max-nm 505
```

Bounds are inclusive, with no interpolation. Treat the plotted curves as design references,
not measured lot data or guaranteed blocking specifications.

### Edmund PDFs

For offline imports, place the Edmund 2026 PDFs under `.cache/catalogs/edmund/`.
For the main catalog, generate the matching layout text:

```sh
mkdir -p .cache/catalogs/edmund/txt
pdftotext -layout .cache/catalogs/edmund/edmund-2026-main-catalog.pdf .cache/catalogs/edmund/txt/main-catalog.txt
optoparts import edmund_mechanics --dry-run
optoparts import edmund_specialty --dry-run
```

For machine-vision lenses and filters, place `edmund-2026-imaging-optics-V263.pdf`
in the same catalog directory and run `optoparts import edmund_imaging --dry-run`
and `optoparts import edmund_telecentric --dry-run`.

Remove `--dry-run` to write records. Other catalog importers: `edmund_filters`,
`edmund_aspheres`, `edmund_polarization`, `edmund_windows_prisms` (see `--help`).

Run `optoparts stats` for live counts.

### Roadmap (vendors ranked by feasibility of *polite, legal, priced* access)

1. **Newport/MKS**: public commerce API with prices, prescriptions and per-item Zemax files
2. **Thorlabs**: cross-check every drawing parse against the per-item Zemax file
3. **OptoSigma US**: family tables with price + f, f_b, r, t_c, t_e
4. **Edmund Optics**: pending permission or a data feed (bot protection on .com)
5. **Eksma, Lambda Research, Knight Optical**
6. Broaden catalog coverage and add simulation models for additional optical categories.

### Specification-only imports

Place the original PDFs in `.cache/catalogs/<vendor>/` with the source URL in
`<filename>.pdf.url` and `pdftotext -layout` output in `<filename>.pdf.txt`.
Run from the repository root. Use `--dry-run` to validate without writing.

```sh
optoparts import filter_catalogs     # chroma, semrock, midopt
optoparts import hamamatsu_catalog  # detector guides
optoparts import motion_catalogs    # pi, standa
optoparts import knight_catalog     # Knight Optical 2022/2023
optoparts import knight_optics      # catalog-lens, catalog-mirror and specialty lenses
optoparts import standa_catalog     # 2016/2017 optomechanics, after motion_catalogs
python scripts/ocr_optosigma.py     # Poppler + Tesseract with English data; OCR is for review
optoparts import optosigma_catalog  # only visually checked, hash-pinned tables
optoparts import thorlabs_zmf       # .cache/catalogs/thorlabs/zemaxcatalog.zip (May 2026)
optoparts search --category detector --vendor hamamatsu --wavelength 850
```

[Discovery batch 05](data/reports/catalog-discovery-05.json) indexes 64 new PDFs and 2,935 pages by URL, SHA-256 and local path. It distinguishes the 25 documents used for 2,523 records from the remaining source material. The PDFs are not redistributed. Use the exact cache paths in the manifest, including `omega-new/` for Omega Optical.

```sh
python scripts/import_optometrics.py --dry-run   # gratings, dividers and beamsplitters
python scripts/import_suruga.py --dry-run        # Suruga Seiki stages
python scripts/import_omega.py --dry-run         # filters and fluorescence sets
python scripts/import_union_optic.py --dry-run   # beamsplitters and prisms
python scripts/import_daheng.py --dry-run        # polarization, beamsplitters and mechanics
python scripts/import_asahi.py --dry-run         # Asahi Spectra XBPA bandpass filters
```

[Discovery batch 06](data/reports/catalog-discovery-06.json) adds seven PDFs (1,804 pages). Six catalogs yielded 6,872 new records, including additional tables from the previously indexed CHUO and Daheng PDFs. The manifest separates new downloads from previously indexed documents and lists primary PDF pages for each import. The two GMT catalogs and Wavelength Opto-Electronic catalog have no records in this batch.

```sh
python scripts/import_linos_lenses.py --dry-run      # LINOS 105976.pdf, lens tables
python scripts/import_linos_optics.py --dry-run      # other optics in the same volume
python scripts/import_linos_mechanics.py --dry-run   # mechanical systems in the same volume
python scripts/import_rainbow.py --dry-run          # Rainbow Research Optics
python scripts/import_chuo.py --dry-run             # THK CHUO stage models
python scripts/import_daheng.py --dry-run           # expanded tables, includes batch 05
python scripts/import_scientificcomponents.py --dry-run
python scripts/import_optosigma_manual.py --dry-run # reviewed manual-stage tables
```

Rainbow mirror blanks are catalog-mirror records, not coated mirrors with known reflectivity. Nominal focal length is not automatically an effective focal length. OptoSigma manual-stage codes come from reviewed tables rather than unverified OCR output.

Grating groove density, blaze angle and blaze wavelength are separate search parameters. A dispersion reference wavelength is not a blaze wavelength. Stage platform dimensions are not housing dimensions; supplied screws do not establish a mating interface. Filter-glass grades in the HOYA and SCHOTT documents are material references, not finished filter SKUs.

These parsers cover selected tables and model designations, not every variant or accessory.
MidOpt listings use base numbers. Confirm configuration with the supplier.
Zemax records are stock model identifiers, not proof of availability. The reader verifies
record boundaries, model versions, units and surface structure. It does not certify the
prescription for simulation. A model pupil is not a mechanical diameter. The source URN
identifies the ZMF by SHA-256; no model payloads are redistributed.

Regenerate digitized spectra from the pinned PDFs with `python scripts/extract_spectra.py`
using the `catalogs` extra. To build an offline SQLite index from the JSON alone, use
`python scripts/extract_spectra.py --sqlite .cache/spectra.sqlite3` with a new output path.

## Contributing

* New vendor = new module in `src/optoparts/importers/` producing validated `Part` records.
  Respect robots.txt, use `optoparts.http.fetch` (rate limiting + cache), never bypass bot
  protection, and verify geometry against an independent stated quantity.
* Don't commit vendor files (PDF/ZMX); store only derived facts plus source URLs.

## Browser catalog

Select a product family to load its standard columns and parameters. Checked values in a single list are alternatives; separate lists and numeric bounds are applied together. Missing specifications do not match a required value. Wavelength screening uses reported intervals, exact center wavelengths or stated design wavelengths—not a guarantee of optical performance. Prices sort within currency groups, without exchange-rate conversions.

Choose **Columns** to change the table or **Add parameter** to filter other specifications. Open a part number for the source records, lens surfaces or available spectral data. Select up to four rows to compare, bookmark parts in this browser, or export the entire filtered result set as CSV. The URL records the current filters; bookmarks and comparison selections stay local.

### Mounting links

Select **Mounting links** in the filters, then click the chain icon next to a part number. Start with [a 25 mm lens](https://vineetpadia.github.io/optoparts/?chain=optosigma%3ASLB-25-100P) or [an M4 post](https://vineetpadia.github.io/optoparts/?chain=edmund%3A72-761). Add parts at either end, search within candidates, and use **Links to posts** to find holders with a documented onward connection. **Review BOM** shows recorded prices by currency and flags missing prices. Copy the link to share a draft or export its evidence as CSV. The **Chain** button resumes the last multi-part draft on this device.

The builder screens neighboring parts only: lens diameter and edge thickness against holder limits, thread designation and gender, or post diameter against the accepted bore. **Partial evidence** means a relevant dimension or thread family agrees but a required bound, pitch or gender is missing. Known conflicts are excluded. No link means there is insufficient evidence for a suggestion, not necessarily that two parts cannot fit. Check fasteners, retention, clearance, actual installed height and supplier drawings before ordering. A chain is not a certified assembly.

### [Optical bench planner](https://vineetpadia.github.io/optoparts/?bench=demo)

Open **Bench** to add up to 16 lens stations, or choose **Auto-build on bench** from a lens's mounting links. An existing chain can be added as a fixed prefix. The planner follows actual catalog links to a mount, post and post holder; **Seek bases** adds a base when a direct candidate exists. Short paths are marked incomplete. Pin a path or choose an alternative to keep it when dimensions change. A copied link preserves the displayed part selections; editing a shared draft saves it to this browser.

- Set a common target axis height in mm. For reviewed mounts and Edmund posts and post holders, the required insertion is `lift + holder length + post length − (target − mount axis offset)`. The chosen stud determines the applicable face on dual-face OptoSigma holders. A **conditional** result puts the post past the locking screw axis but short of the bore bottom and the full post length. This is not a rated range. Without a base the screen assumes direct seating at zero lift; with a base, measure lift from board to holder bottom. A missing datum remains unknown.
- Choose an optional breadboard and set each **X** coordinate from its left edge. The plan view screens projected post-holder body and documented mount extents on a common centerline, not lens vertex spacing, optical performance, a tapped-hole grid, or full 3D collisions. Check actual clamp, knob, base and cable clearance separately.
- **Hardware** lists optional screw, stud and retaining-ring candidates. Ring threads are compared to the same vendor's catalog OD and pitch, not matched by lens diameter. Confirm the actual SKU, washer, engagement and included parts. **BOM** combines repeated SKUs, reports recorded prices separately by currency, and flags unpriced items. Export CSV includes the evidence and missing checks.

### Local preview

To preview after installing the project, run from a Git checkout:

```bash
python scripts/build_explorer.py
node scripts/check_symbols.js  # audit all thumbnails and generate _site/samples.svg
python -m http.server 8000 --directory _site
```

GitHub Actions builds and publishes the static site from `master`. The build validates all part records, uses committed public spectra only, and excludes local vendor downloads and generated databases. No application server or API key is required.

## Install

```bash
python -m venv .venv && .venv/bin/pip install -e '.[dev]'
```

Requires `pdftotext` (poppler-utils) for importing drawings.

## Design a prototype

Screen a 4× Galilean expander for a circular 2 mm **1/e² waist diameter** at the first
vertex, 532 nm, M² = 1, with at most 150 mm between the outer vertices:

```bash
optoparts expander --wavelength 532 --diameter 2 --magnification 4 \
  --max-length 150 --budget 300 --output-dir ./my-expander
```

The directory must not already exist. `design.json` contains the shortlist; `system.zmx`,
`optiland_model.py`, `layout.svg` (schematic), `lens_bom.csv` and `spacing.csv` describe
its first result. The spacing sweep changes only the vertex gap and predicts the beam
1 m beyond the moving output lens. It is not a general tolerance analysis.

The search uses wavelength-dependent surface matrices, **not** nominal thin-lens spacing.
It solves for zero paraxial output angle for collimated input, screens the Gaussian
beam envelope and checks a bounded shortlist with the geometric ray tracer. Both
output diameters must satisfy `--tolerance-pct` (default 2). The Gaussian model does
not propagate truncation or aberrations; geometric RMS divergence and Gaussian
far-field half-angle describe different effects. Inspect both. No result does not prove
infeasibility. Verify coating performance, physical clearance and retention separately.

`--inventory '{"eksma:112-0105E":1,"eksma:111-0218E":1}' --inventory-only` restricts
selection to owned lenses. Without `--inventory-only`, purchases can fill shortfalls.
The expander budget covers **lenses only**, not suggested holders, taxes or shipping.
Prices and stock are snapshots. To estimate a complete purchase, explicitly add each
chosen mount, post and other hardware to `bom`. Repeat IDs for quantity.

```bash
optoparts fields
optoparts search-specs --vendor zaber --constraints '{"travel_mm":{"min":25},"repeatability_upper_um":{"max":1}}'
optoparts mounts eksma:112-0105E
optoparts check-mount eksma:112-0105E optosigma:LHCM-12.7
optoparts bom eksma:112-0105E eksma:111-0218E optosigma:LHCM-12.7 --inventory '{"eksma:112-0105E":1}'
optoparts equivalents thorlabs:LA1509-A --wavelength 532
optoparts gaussian --wavelength 532 --waist-radius 1 --elements '[{"z_mm":0,"efl_mm":50}]' --output-z 50
optoparts throughput midopt:BP470 midopt:BP500 --wavelengths 469 470 471
```

`dimensions_match` checks diameter and edge thickness only. Missing data stays unknown;
substitutes are approximate, never certified drop-ins. Throughput multiplies single-pass
transmission fractions from numerical vendor curves, not digitized plots. Gaps larger
than `--max-gap-nm` (default 1 nm) yield unknown; use 0 for exact samples only.

### Other prototype workflows

```bash
optoparts expander --architecture keplerian --wavelength 532 --diameter 2 --magnification 4 --max-length 150
optoparts focus --wavelength 532 --diameter 5 --working-distance 100 --budget 100
optoparts relay --wavelength 532 --magnification 1 --input-na 0.02 --max-length 500
optoparts imaging --sensor-width 8 --sensor-height 6 --pixels-x 1600 --pixels-y 1200 --field-width 16 --feature-um 20 --mount C
optoparts mount-chain eksma:112-0105E optosigma:LHCM-12.7 --beam-height 75
optoparts assembly optosigma:SLB-25-100P thorlabs:AC254-050-A --beam-height 76.2 \
  --inventory '{"optosigma:SLB-25-100P":1}' --limit 3
```

- Keplerian expanders use two positive lenses, invert the pupil, and have a real intermediate focus. The reported focus is paraxial, measured from the first lens's rear vertex. Irradiance and damage limits are not assessed.
- `focus` uses a hard-edged collimated pupil. Working distance is from the rear vertex to the minimum geometric RMS spot, not the effective focal length.
- `relay` accepts a positive magnification magnitude and reports signed, inverted magnification. Maximum length runs from object to image. For both `focus` and `relay`, pass `image_distance_mm` along with `elements`, `source` and `wavelength_nm` to simulation/export to preserve the evaluated plane.
- `imaging` screens fixed-magnification lenses for your sensor geometry. Pixel sampling alone cannot establish optical resolution. Unknown image-circle coverage is flagged.
- `assembly` ranks draft mounting paths for 1–16 lens IDs (repeat IDs for multiple stations). `--include-base` requires direct base links, `--limit` sets the bounded search width and result count (1–8). The grouped BOM applies inventory across all stations. Budget annotates drafts rather than filtering them. Missing stations remain explicit. The browser additionally supports layout, selecting a board and adding optional hardware.
- `mount-chain` checks two to six adjacent components in this order: optic, holder, post, post holder, base, breadboard. An explicit mismatch rules out direct attachment. The report includes source pages, thread designations and genders. Two tapped holes cannot directly engage: `stud_candidates` may list separate double-ended adapters, not verified fits. Metric thread names without pitch, missing hardware and installed height remain unresolved.

```bash
# Check a 12.7 mm post against a holder accepting 12 mm, regardless of its body diameter.
optoparts mount-chain edmund:72-761 standa:3PH-100
# Check two tapped holes and review possible adapter studs.
optoparts mount-chain edmund:13-787 holmarc:P16D-50
# Find post bores by accepted post diameter (not holder diameter).
optoparts search-specs --constraints '{"post_diameter_mm":{"min":12.7,"max":12.7}}'
```

To replay reviewed catalog interface updates offline with the cached PDFs, run
`scripts/enrich_edmund_mounts.py`, `scripts/enrich_standa_mounts.py` and
`scripts/import_holmarc_motion.py --enrich` with the project Python environment.

## Use from an agent (MCP)

```json
{
  "mcpServers": {
    "optoparts": { "command": "/path/to/optoparts/.venv/bin/optoparts-mcp" }
  }
}
```

Tools:

| tool | purpose |
|------|---------|
| `search_parts` | filter by category, lens type, focal length ± %, diameter, wavelength coverage, material, max price, text |
| `get_part` | full record: prescription, coating bands, offer, sources, verification checks |
| `spec_fields`, `search_specs` | numeric engineering bounds; missing constrained values are excluded |
| `find_equivalents` | compare other suppliers' rotational lenses |
| `find_mounts`, `check_mount` | screen lens holders and explain missing fit evidence |
| `build_bom` | inventory-aware quantity tiers, price completeness and budget |
| `propagate_gaussian` | circular Gaussian envelope through thin lenses |
| `get_spectrum`, `spectral_stack` | retrieve samples or estimate serial filter transmission |
| `design_expander` | screen Galilean or Keplerian systems; pass `elements`, `wavelength_nm` and `source` to simulation or export |
| `select_focusing_lens`, `design_relay` | select a focusing lens or an inverted 4f relay and report the evaluated image plane |
| `select_imaging_lens` | screen machine-vision lenses by sensor, field, feature size and mount |
| `check_mounting_chain` | inspect adjacent mechanical interfaces and missing assembly evidence |
| `plan_assembly` | rank multi-lens mounting drafts with conditional beam-height screening and an inventory-aware BOM |
| `simulate_system` | sequential real ray trace of parts + gaps: EFL, image distance, RMS/max spot, Airy radius, vignetting, afocal beam output, BOM and total price |
| `export_system` | export a system to Zemax `.zmx` or a runnable Optiland script (verified against Optiland to <1e-6) |
| `refractive_index` | n(λ) for ~1250 glasses and crystals |
| `database_stats` | coverage and price-snapshot age |

Example `simulate_system` call (a 1:1 relay of two achromats):

```json
{"elements": [{"part_id": "thorlabs:AC254-050-A"},
              {"part_id": "thorlabs:AC254-050-A", "flipped": true, "gap_before_mm": 86.8}],
 "wavelength_nm": 587.6,
 "source": {"type": "collimated", "beam_diameter_mm": 10}}
```

## CLI

```bash
optoparts import-thorlabs LA1 AC254 CM254      # import listings matching storefront queries
optoparts stats
optoparts search --category lens --efl 100 --wavelength 633 --max-price 60
optoparts serve                                # MCP over stdio
```

## Data model

One JSON file per part in `data/parts/<vendor>/<part>.json`, validated by
`src/optoparts/schema.py`. Conventions: mm, nm, ISO currency; lens surfaces in light order
for the reference orientation; radius > 0 when the centre of curvature is after the
surface; `null` radius = flat.

## Ray tracer scope

Rotationally symmetric, sequential, spherical surfaces, real (non-paraxial) 3D rays,
refraction with full dispersion and reflection. Fold mirrors are unfolded (no tilt
aberrations). It's meant for fast screening by agents; export to Optiland/rayoptics/Zemax
for detailed analysis.

## Licences

* Code: Apache-2.0 (`LICENSE`)
* Part records in `data/parts`: CC-BY-4.0 (`DATA_LICENSE`). They contain factual
  specifications and prices, each linked to its vendor source.
* `data/materials`: refractiveindex.info database, CC0.
