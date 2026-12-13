"""optoparts command line.

  optoparts import <vendor> [vendor args...]   run a vendor importer (see src/optoparts/importers/)
  optoparts stats
  optoparts search --category lens --efl 100 --wavelength 633
  optoparts expander --wavelength 532 --diameter 2 --magnification 3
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


def _purchasing_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--inventory", type=json.loads, metavar="JSON",
                        help='on-hand counts by part ID, e.g. \'{"thorlabs:AC254-050-A": 2}\'')
    parser.add_argument("--budget", type=float, help="purchase budget after applying inventory")
    parser.add_argument("--currency", default="USD", help="three-letter budget currency (default: USD; no conversion)")


def _beam_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--wavelength", dest="wavelength_nm", type=float, required=True, help="wavelength in nm")
    parser.add_argument("--m2", type=float, default=1.0, help="beam quality M² (default: 1)")


def _design_commands(sub) -> None:
    from . import (assembly, bom, compatibility, engineering, equivalents, focusing, gaussian,
                   imaging, mounting, relay, store, throughput)

    def command(name, handler, help_text):
        parser = sub.add_parser(name, help=help_text, description=help_text)
        parser.set_defaults(handler=handler)
        return parser

    def check_mount(optic_id, mount_id):
        optic, mount = store.get(optic_id), store.get(mount_id)
        if optic is None or mount is None:
            raise ValueError(f"unknown part {optic_id if optic is None else mount_id!r}")
        return compatibility.check(optic, mount)

    def design_expander(output_dir=None, **kwargs):
        from . import prototype
        report = prototype.design_expander(**kwargs)
        if output_dir is not None:
            from .design_pack import write_pack
            try:
                write_pack(output_dir, report)
            except OSError as exc:
                raise ValueError(f'cannot write design pack: {exc}') from exc
        return report

    command("fields", engineering.fields, "List search-specs fields and units")
    specs = command("search-specs", engineering.search_specs, "Search inclusive numeric specification ranges")
    specs.add_argument("--constraints", required=True, type=json.loads, metavar="JSON",
                       help='min and/or max per field, e.g. \'{"travel_mm":{"min":10}}\' (see fields)')
    specs.add_argument("--category")
    specs.add_argument("--vendor")
    specs.add_argument("--limit", type=int, default=20)

    mounts = command("mounts", compatibility.find_mounts, "Find candidate holders for a round lens ID")
    mounts.add_argument("part_id")
    mounts.add_argument("--limit", type=int, default=10)
    check = command("check-mount", check_mount, "Check lens and mount dimensions by part ID")
    check.add_argument("optic_id")
    check.add_argument("mount_id")

    bill = command("bom", bom.build_bom, "Estimate a bill of materials from catalog offers")
    bill.add_argument("part_ids", nargs="+", help="repeat IDs for multiple units")
    _purchasing_options(bill)

    beam = command("gaussian", gaussian.propagate, "Propagate a Gaussian beam through thin lenses in air")
    _beam_options(beam)
    beam.add_argument("--waist-radius", dest="waist_radius_mm", type=float, required=True,
                      help="incident 1/e² intensity radius in mm")
    beam.add_argument("--waist-z", dest="waist_z_mm", type=float, default=0.0, help="incident waist z in mm")
    beam.add_argument("--output-z", dest="output_z_mm", type=float, help="absolute output z in mm")
    beam.add_argument("--elements", type=json.loads, default=[], metavar="JSON",
                      help='ordered lenses, e.g. \'[{"z_mm":0,"efl_mm":50,"clear_aperture_mm":20}]\' (default: [])')

    equiv = command("equivalents", equivalents.find_equivalents, "Screen other vendors' lenses for approximate matches")
    equiv.add_argument("part_id")
    equiv.add_argument("--efl-tolerance-pct", type=float, default=5.0, help="allowed EFL error in percent (default: 5)")
    equiv.add_argument("--diameter-tolerance-mm", type=float, default=0.0, help="allowed diameter error in mm (default: 0)")
    equiv.add_argument("--wavelength", dest="wavelength_nm", type=float, help="require listed coverage at this nm")
    equiv.add_argument("--limit", type=int, default=10)

    stack = command("throughput", throughput.spectral_stack, "Estimate filter stack transmission from vendor curves")
    stack.add_argument("part_ids", nargs="+", help="filter IDs, including repeats; put before --wavelengths")
    stack.add_argument("--wavelengths", dest="wavelengths_nm", type=float, nargs="+", required=True, help="nm")
    stack.add_argument("--max-gap-nm", type=float, default=1.0, help="maximum interpolation interval (default: 1 nm)")

    plan = command('assembly', assembly.plan_assembly, 'Rank draft round-lens mounting systems with grouped BOMs')
    plan.add_argument('optic_ids', nargs='+', help='1–16 round lens IDs, repeat for separate stations')
    plan.add_argument('--beam-height', dest='beam_height_mm', type=float, help='conditional target in mm, not verified')
    plan.add_argument('--include-base', action='store_true', help='require a direct base candidate per station')
    plan.add_argument('--limit', type=int, default=3, help='search width and maximum systems (1–8, default 3)')
    _purchasing_options(plan)

    chain = command('mount-chain', mounting.check_mounting_chain, 'Check an ordered mounting chain or adjacent subset')
    chain.add_argument('part_ids', nargs='+', help='optic, holder, post, post holder, base, breadboard')
    chain.add_argument('--beam-height', dest='beam_height_mm', type=float, help='required beam height in mm')

    camera = command('imaging', imaging.select_imaging_lens, 'Screen fixed-magnification lenses against active sensor geometry')
    for dimension in ('sensor-width', 'sensor-height', 'field-width'):
        camera.add_argument('--' + dimension, dest=dimension.replace('-', '_') + '_mm', type=float,
                            required=True, help='mm')
    camera.add_argument('--pixels-x', type=int, required=True)
    camera.add_argument('--pixels-y', type=int, required=True)
    camera.add_argument('--feature-um', type=float, help='minimum feature size in micrometres')
    camera.add_argument('--min-pixels', type=float, default=2., help='sampling requirement, not optical resolution')
    camera.add_argument('--mount')
    camera.add_argument('--limit', type=int, default=5)

    focus = command('focus', focusing.select_focusing_lens, 'Select a focusing lens for a collimated pupil')
    focus.add_argument('--diameter', dest='input_diameter_mm', required=True, type=float, help='hard-edged pupil diameter in mm')
    focus.add_argument('--working-distance', dest='working_distance_mm', required=True, type=float, help='mm from rear vertex')
    relay_cmd = command('relay', relay.design_relay, 'Design an inverted 4f relay')
    relay_cmd.add_argument('--magnification', required=True, type=float, help='positive magnitude of lateral magnification')
    relay_cmd.add_argument('--input-na', required=True, type=float, help='object-side numerical aperture')
    relay_cmd.add_argument('--max-length', dest='max_length_mm', type=float, default=500., help='object to image in mm')
    for cmd, tolerance, count in ((focus, 5., 5), (relay_cmd, 2., 3)):
        cmd.add_argument('--wavelength', dest='wavelength_nm', required=True, type=float, help='nm')
        cmd.add_argument('--budget', type=float, help='maximum lens cost')
        cmd.add_argument('--currency', default='USD')
        cmd.add_argument('--tolerance-pct', type=float, default=tolerance)
        cmd.add_argument('--limit', type=int, default=count)

    expander = command("expander", design_expander, "Design a catalog beam expander")
    expander.add_argument('--architecture', choices=('galilean','keplerian'), default='galilean',
                          help='Keplerian uses two positive lenses with a real intermediate focus')
    _beam_options(expander)
    expander.add_argument("--diameter", dest="input_diameter_mm", type=float, required=True,
                          help="1/e² waist diameter at the first lens vertex in mm")
    expander.add_argument("--output-dir", help="new directory for the first design's optical models, schematic and CSVs")
    expander.add_argument("--magnification", type=float, required=True, help="target beam expansion ratio")
    expander.add_argument("--tolerance-pct", type=float, default=2.0, help="magnification tolerance in percent (default: 2)")
    expander.add_argument("--max-length", "--max-length-mm", dest="max_length_mm", type=float, default=300.0,
                          help="maximum length in mm (default: 300)")
    _purchasing_options(expander)
    expander.add_argument("--inventory-only", action="store_true", help="use only parts on hand")
    expander.add_argument("--limit", type=int, default=3, help="maximum designs to return (default: 3)")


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
    _design_commands(sub)
    sub.add_parser("serve")
    a = p.parse_args(argv)
    from . import store
    if hasattr(a, "handler"):
        options = {k: v for k, v in vars(a).items() if k not in {"handler", "cmd"}}
        try:
            result = a.handler(**options)
        except ValueError as exc:
            p.error(str(exc))
        print(json.dumps(result, indent=2))
    elif a.cmd == "stats":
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
