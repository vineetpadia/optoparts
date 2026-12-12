"""optoparts command line.

  optoparts import-thorlabs QUERY [QUERY ...]   import matching listings (polite, cached)
  optoparts stats
  optoparts search --category lens --efl 100 --wavelength 633
  optoparts serve                               run the MCP server on stdio
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter


def cmd_import_thorlabs(args) -> None:
    from . import store
    from .importers import thorlabs as T

    seen: set[str] = set()
    reasons: Counter = Counter()
    ok = 0
    for q in args.queries:
        items = T.search(q, args.first, max_items=args.max_items)
        print(f"[{q}] {len(items)} listings", file=sys.stderr, flush=True)
        for it in items:
            code = it["code"]
            if code in seen:
                continue
            seen.add(code)
            if T.classify(it) is None:
                reasons["not a lens/mirror listing (mount, pack, kit, other)"] += 1
                continue
            try:
                part = T.import_item(it)
            except Exception as e:  # noqa: BLE001 - every skip is reported
                msg = str(e).split("\n")[0][:90]
                reasons[msg] += 1
                if args.verbose:
                    print(f"  skip {code}: {msg}", file=sys.stderr, flush=True)
                continue
            store.save(part)
            ok += 1
            print(f"  ok   {code}  ${part.offer.unit_price}", file=sys.stderr, flush=True)
    print(json.dumps({"imported": ok, "skipped": dict(reasons)}, indent=2))


def cmd_stats(args) -> None:
    from . import store
    print(json.dumps(store.stats(), indent=2))


def cmd_search(args) -> None:
    from . import store
    print(json.dumps(store.search(category=args.category, lens_type=args.lens_type, efl_mm=args.efl,
                                  diameter_mm=args.diameter, wavelength_nm=args.wavelength,
                                  max_price=args.max_price, text=args.text, limit=args.limit), indent=2))


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="optoparts")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("import-thorlabs")
    a.add_argument("queries", nargs="+")
    a.add_argument("--first", type=int, default=100)
    a.add_argument("--max-items", type=int, default=400, help="page through up to this many results per query")
    a.add_argument("-v", "--verbose", action="store_true")
    a.set_defaults(fn=cmd_import_thorlabs)
    sub.add_parser("stats").set_defaults(fn=cmd_stats)
    s = sub.add_parser("search")
    s.add_argument("--category")
    s.add_argument("--lens-type")
    s.add_argument("--efl", type=float)
    s.add_argument("--diameter", type=float)
    s.add_argument("--wavelength", type=float)
    s.add_argument("--max-price", type=float)
    s.add_argument("--text")
    s.add_argument("--limit", type=int, default=20)
    s.set_defaults(fn=cmd_search)
    sub.add_parser("serve").set_defaults(fn=lambda a: __import__("optoparts.mcp_server").mcp_server.main())
    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
