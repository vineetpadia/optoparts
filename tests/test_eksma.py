"""Eksma Optics importer: network-free tests on small synthetic HTML in the shop's format."""
import pytest

from optoparts import http
from optoparts.importers import eksma as E
from optoparts.importers.base import Skip

FAM_URL = "https://www.eksmaoptics.com/p/bk7-plano-convex-lenses/104"
LENS_COLS = [("Product — Diameter", "Diameter"), ("Product — Focal Length", "Focal Length"),
             ("Product — Material", "Material"), ("Surface 1 — Surface Shape", "Surface Shape S1"),
             ("Surface 1, Wavelength 1 — Coating", "Coating"),
             ("Surface 1, Wavelength 1 — Wavelength", "Wavelength"), ("Surface 2 — Surface Shape", "Surface Shape S2")]


def family_page(cols, rows, title="BK7 Plano-Convex Lenses"):
    th = "".join(f'<th scope="col" data-col="{i}" class="" title="{t}">{n}</th>' for i, (t, n) in enumerate(cols))
    trs = []
    for r in rows:
        sku, vid, cells, price = r["sku"], r.get("vid", 1), r["cells"], r.get("price")
        tds = "".join(f'<td class="spec-col" data-col="{i}">{c}</td>' for i, c in enumerate(cells))
        stock = ('<span class="stock-pill stock-pill--ok">5 in stock</span>' if r.get("stock", True)
                 else '<span class="avail-info__lead">Out of stock</span>')
        price_html = f'<span class="price-info__price">\n ${price}\n</span>' if price else ""
        form = ('<form data-controller="cart-button" action="/cart_items" method="post">'
                f'<input value="{vid}" type="hidden" name="product_variant_id" />'
                f'<button type="submit" aria-label="Add {sku} to cart">Add to cart</button></form>') if r.get("cart", True) else ""
        trs.append(f'<tr class="variants__row" data-variant-sku="{sku}" data-group-id="all">'
                   f'<td class="sku-cell"><span class="sku"><a class="variant-sku-link" href="/v/{sku.lower()}/{vid}">{sku}</a></span></td>'
                   f'{tds}<td class="action-cell"><div class="avail-info">{stock}</div>'
                   f'<div class="price-info">{price_html}</div><div class="variant-actions">{form}</div></td></tr>')
    return (f"<html><head><title>{title} | Eksma Optics</title></head><body><h1>{title}</h1>"
            '<ul class="volume-discount__tiers"><li><span class="volume-discount__qty">5–9 units</span>'
            '<span class="volume-discount__percent">−5%</span></li><li><span class="volume-discount__qty">10+ units</span>'
            '<span class="volume-discount__percent">−10%</span></li></ul>'
            f'<table class="variants"><thead><tr><th scope="col" class="sku-cell">SKU</th>{th}'
            f'<th class="action-cell"></th></tr></thead><tbody>{"".join(trs)}</tbody></table></body></html>')


def variant_page(sku, groups, price=26, currency="USD"):
    tables = []
    for head, rows in groups.items():
        body = "".join(f'<tr><th scope="row">{k}</th><td>{v}</td></tr>' for k, v in rows.items())
        tables.append(f'<table class="variant-specifications"><thead><tr><th scope="col">{head}</th>'
                      f'<th scope="col"><span class="sr-only">Value</span></th></tr></thead><tbody>{body}</tbody></table>')
    return (f'<script type="application/ld+json">{{"priceCurrency":"{currency}"}}</script>'
            f'<div class="variant-purchase__sku">SKU: {sku}</div>'
            f'<div class="variant-purchase__price-block"><span>Unit price</span><strong>${price}</strong></div>'
            + "".join(tables))


PCX_GEOM = {"Product": {"Shape Type": "Round", "Diameter": "25.4 mm", "Center Thickness": "3.5 mm",
                        "Edge Thickness": "1.9 mm", "Focal Length": "100 mm", "Focal Length Wavelength": "546 nm",
                        "Material": "BK7"},
            "Surface 1": {"Surface Shape": "Convex", "Radius": "51.87 mm", "Clear Aperture, %": "> 90 %"},
            "Surface 2": {"Surface Shape": "Plano"}}
PCX_CELLS = ["25.4 mm", "100 mm", "BK7", "Convex", "Uncoated", "—", "Plano"]
AR_CELLS = ["25.4 mm", "100 mm", "BK7", "Convex", "AR", "500 nm - 530 nm", "Plano"]
V_URL = "https://www.eksmaoptics.com/v/110-0219e/1"


def _setup(geom=PCX_GEOM, rows=None):
    rows = rows or [{"sku": "110-0219E", "cells": PCX_CELLS, "price": 26},
                    {"sku": "110-0219E+AR515HT", "vid": 2, "cells": AR_CELLS, "price": 149, "stock": False}]
    html = family_page(LENS_COLS, rows)
    E._GEOM[V_URL] = E.parse_variant(variant_page("110-0219E", geom))
    return html


def test_parse_family_columns_rows_and_tiers():
    d = E.parse_family(_setup())
    assert d["columns"] == ["diameter", "focal length", "material", "s1 surface shape", "s1w1 coating",
                            "s1w1 wavelength", "s2 surface shape"]
    assert d["tiers"] == [(5, 5.0), (10, 10.0)]
    r0, r1 = d["rows"]
    assert r0["sku"] == "110-0219E" and r0["url"] == V_URL and r0["price"] == 26 and r0["cart"] and r0["in_stock"]
    assert r1["price"] == 149 and r1["in_stock"] is False and r1["cells"]["s1w1 wavelength"] == "500 nm - 530 nm"


def items(html):
    from unittest import mock
    with mock.patch.object(E, "get", return_value=html):
        return list(E.family_items(FAM_URL, "lens"))


def test_plano_convex_verified_by_stated_radius_and_edge_thickness():
    out = dict(items(_setup()))
    p = out["110-0219E"]()
    assert p.id == "eksma:110-0219E" and p.offer.currency == "USD" and p.offer.unit_price == 26
    assert [t.min_quantity for t in p.offer.tiers] == [5, 10] and p.offer.tiers[1].unit_price == 23.4
    L = p.lens
    assert L.lens_type == "plano-convex" and L.surfaces[0].radius_mm == 51.87 and L.surfaces[1].radius_mm is None
    assert L.surfaces[0].material == "N-BK7" and L.design_wavelength_nm == 546
    ch = p.checks["prescription"]
    assert ch["passed"] and abs(ch["efl_traced_mm"] - 100) < 0.5 and ch["independent_checks"] == ["edge thickness"]
    assert "N-BK7" in ch["material_note"]
    # the coated variant shares the base SKU's geometry but has its own price and coating
    q = out["110-0219E+AR515HT"]()
    assert q.offer.unit_price == 149 and q.offer.in_stock is False
    assert q.coating.kind == "broadband-AR" and q.coating.bands[0].min_nm == 500
    assert q.lens.surfaces == L.surfaces


def test_wrong_focal_length_or_edge_thickness_refused():
    bad = {**PCX_GEOM, "Product": {**PCX_GEOM["Product"], "Edge Thickness": "2.8 mm"}}
    with pytest.raises(Skip, match="edge thickness"):
        dict(items(_setup(bad)))["110-0219E"]()
    bad = {**PCX_GEOM, "Surface 1": {"Surface Shape": "Convex", "Radius": "60 mm"}}
    with pytest.raises(Skip, match="EFL"):
        dict(items(_setup(bad)))["110-0219E"]()


def test_missing_thickness_or_radius_refused():
    g = {**PCX_GEOM, "Product": {k: v for k, v in PCX_GEOM["Product"].items() if k != "Center Thickness"}}
    with pytest.raises(Skip, match="unverifiable prescription"):
        dict(items(_setup(g)))["110-0219E"]()
    g = {**PCX_GEOM, "Surface 1": {"Surface Shape": "Convex"}}
    with pytest.raises(Skip, match="radius"):
        dict(items(_setup(g)))["110-0219E"]()


def test_not_orderable_rows_refused():
    rows = [{"sku": "110-0219E", "cells": PCX_CELLS, "price": None},
            {"sku": "110-0219E+X", "vid": 3, "cells": PCX_CELLS, "price": 30, "cart": False}]
    out = dict(items(_setup(rows=rows)))
    for k in out:
        with pytest.raises(Skip, match="no online price"):
            out[k]()


def test_barium_fluoride_refused_not_mistaken_for_glass():
    g = {**PCX_GEOM, "Product": {**PCX_GEOM["Product"], "Material": "BaF2"}}
    with pytest.raises(Skip, match="BaF2"):
        dict(items(_setup(g)))["110-0219E"]()


MIRROR_COLS = [("Product — Shape Type", "Shape Type"), ("Product — Diameter", "Diameter"),
               ("Product — Width", "Width"), ("Product — Height", "Height"), ("Product — Material", "Material"),
               ("Surface 1 — Surface Shape", "Surface Shape"), ("Surface 1 — Radius", "Radius"),
               ("Surface 1, Wavelength 1 — Coating", "Coating"), ("Surface 1, Wavelength 1 — Wavelength", "Wavelength"),
               ("Surface 1, Wavelength 1 — Reflectivity, %", "Reflectivity, %"),
               ("Surface 1, Wavelength 1 — AOI (angle of incidence)", "AOI")]


def test_mirrors_round_rectangular_and_spherical():
    rows = [{"sku": "M-1", "cells": ["Round", "25.4 mm", "—", "—", "UVFS", "Plano", "—", "Protected Silver",
                                     "600 nm - 1100 nm", "> 98.5 %", "0 deg"], "price": 113},
            {"sku": "M-2", "vid": 2, "cells": ["Rectangular", "—", "15 mm", "20 mm", "UVFS", "Plano", "—",
                                               "HR", "1064 nm", "> 99.5 %", "45 deg"], "price": 93},
            {"sku": "M-3", "vid": 3, "cells": ["Round", "12.7 mm", "—", "—", "UVFS", "Concave", "-100 mm",
                                               "Protected Silver", "600 nm - 1100 nm", "> 98 %", "0 deg"], "price": 114},
            {"sku": "M-4", "vid": 4, "cells": ["Round", "12.7 mm", "—", "—", "UVFS", "Concave", "—",
                                               "Protected Silver", "600 nm - 1100 nm", "> 98 %", "0 deg"], "price": 114}]
    from unittest import mock
    with mock.patch.object(E, "get", return_value=family_page(MIRROR_COLS, rows, "Silver Mirrors")):
        out = dict(E.family_items("https://www.eksmaoptics.com/p/x-mirrors/1", "mirror"))
    a, b, c = out["M-1"](), out["M-2"](), out["M-3"]()
    assert a.mirror.shape == "flat" and a.mirror.diameter_mm == 25.4 and a.mirror.substrate == "FUSED_SILICA"
    assert a.coating.kind == "protected-silver" and a.coating.bands[0].spec == "R>98.5%"
    assert b.mirror.outline == "rectangular" and (b.mirror.width_mm, b.mirror.height_mm) == (15, 20)
    assert b.mirror.diameter_mm == 25.0 and b.coating.bands[0].min_nm == 1064 and b.coating.aoi_deg == (45, 45)
    assert c.mirror.shape == "concave" and c.mirror.roc_mm == 100 and c.mirror.efl_mm == 50
    with pytest.raises(Skip, match="radius"):
        out["M-4"]()


def test_robots_disallow_is_honoured(monkeypatch):
    E._RULES.clear()
    monkeypatch.setattr(http, "fetch", lambda url, **kw: b"User-agent: *\nDisallow: /p/\n")
    with pytest.raises(Skip, match="robots"):
        E.get("https://www.eksmaoptics.com/p/anything/1")
    with pytest.raises(Skip, match="off-site"):
        E.get("https://example.com/x")
    E._RULES.clear()
    assert http.HOST_DELAYS[E.HOST] >= 10


def test_slug_classification():
    assert E.classify_slug("https://www.eksmaoptics.com/p/bk7-plano-convex-lenses/104") == ("lens", None)
    assert E.classify_slug("https://www.eksmaoptics.com/p/protected-gold-plano-mirrors/550") == ("mirror", None)
    assert E.classify_slug("https://www.eksmaoptics.com/p/dichroic-mirrors/133")[0] == "other"
    assert E.classify_slug("https://www.eksmaoptics.com/p/compact-mirror-mount-840-0090/318")[0] == "other"
    assert E.classify_slug("https://www.eksmaoptics.com/p/plano-convex-cylindrical-lenses/124")[0] == "other"
