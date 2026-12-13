"""optoparts command line.

  optoparts import <vendor> [vendor args...]   run a vendor importer (see src/optoparts/importers/)
  optoparts stats
  optoparts search --category lens --efl 100 --wavelength 633
  optoparts serve                               run the MCP server on stdio
"""
from __future__ import annotations

import argparse
import importlib
import json
import pkgutil
import sys


def vendors() -> list[str]:
    from . import importers
    return sorted(m.name for m in pkgutil.iter_modules(importers.__path__) if m.name != "base" and not m.name.startswith('_'))


def main(argv=None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["import"]:
        if len(argv) < 2 or argv[1] not in vendors():
            sys.exit(f"usage: optoparts import <vendor> ...   vendors: {', '.join(vendors())}")
        importlib.import_module(f"optoparts.importers.{argv[1]}").cli(argv[2:])
        return
    if argv[:1] == ["import-thorlabs"]:  # backwards compatibility
        importlib.import_module("optoparts.importers.thorlabs").cli(argv[1:])
        return
    p = argparse.ArgumentParser(prog="optoparts")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("import", help="optoparts import <vendor> ...")
    sub.add_parser("stats")
    curve = sub.add_parser('spectrum', help='Read vendor or digitized transmission samples')
    curve.add_argument('part_id')
    curve.add_argument('--min-nm', type=float, default=0)
    curve.add_argument('--max-nm', type=float, default=float('inf'))
    s = sub.add_parser("search")
    s.add_argument("--category")
    s.add_argument('--vendor')
    s.add_argument('--priced-only', action='store_true')
    s.add_argument('--with-spectrum', action='store_true')
    s.add_argument("--subtype")
    s.add_argument("--mount")
    s.add_argument("--magnification", type=float)
    s.add_argument("--lens-type")
    s.add_argument("--efl", type=float)
    s.add_argument("--diameter", type=float)
    s.add_argument("--wavelength", type=float)
    s.add_argument("--max-price", type=float)
    s.add_argument("--text")
    s.add_argument("--limit", type=int, default=20)
    sub.add_parser("serve")
    a = p.parse_args(argv)
    from . import store
    if a.cmd == "stats":
        print(json.dumps(store.stats(), indent=2))
    elif a.cmd == 'spectrum':
        if not 0 <= a.min_nm <= a.max_nm:
            p.error('Expected 0 <= min-nm <= max-nm')
        record = store.spectrum(a.part_id, a.min_nm, a.max_nm)
        if not record:
            p.error(f'no spectrum for {a.part_id}')
        print(json.dumps(record))
    elif a.cmd == "search":
        print(json.dumps(store.search(category=a.category, subtype=a.subtype, lens_type=a.lens_type, efl_mm=a.efl,
                                      diameter_mm=a.diameter, wavelength_nm=a.wavelength,
                                      mount=a.mount, magnification_x=a.magnification,
                                      priced_only=a.priced_only, vendor=a.vendor, with_spectrum=a.with_spectrum,
                                      max_price=a.max_price, text=a.text, limit=a.limit), indent=2))
    elif a.cmd == "serve":
        from .mcp_server import main as serve
        serve()


if __name__ == "__main__":
    main()
