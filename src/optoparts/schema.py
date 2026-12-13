"""Open schema for purchasable optical parts.

Conventions
-----------
* Lengths in mm, wavelengths in nm, prices in the stated ISO currency.
* Lens surfaces are listed in the order light meets them in the part's reference
  orientation (for plano-convex: curved side first, i.e. the orientation that focuses
  a collimated beam with least spherical aberration). Radius sign: positive when the
  centre of curvature lies after the surface (+z). ``None`` = flat.
* Offers require positive prices. Spec-only catalog components have no offer.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

SCHEMA_VERSION = 1


class Source(BaseModel):
    kind: Literal["storefront-api", "storefront-html", "drawing-pdf", "zemax", "catalog-pdf", "catalog-json", "manual"]
    note: str | None = None
    url: str
    retrieved_at: datetime


class PriceTier(BaseModel):
    min_quantity: int = Field(ge=1)
    unit_price: float = Field(gt=0)


class Offer(BaseModel):
    """A real, purchasable listing. Construction fails for quote-only items."""
    vendor: str
    sku: str
    url: str
    currency: str = Field(min_length=3, max_length=3)
    unit_price: float = Field(gt=0, description="Price for quantity 1 (or min quantity)")
    tiers: list[PriceTier] = []
    buyable: bool
    in_stock: bool | None = None
    retrieved_at: datetime

    @field_validator("buyable")
    @classmethod
    def _must_be_buyable(cls, v: bool) -> bool:
        if not v:
            raise ValueError("item is not purchasable online (quote-only items are excluded)")
        return v


class CoatingBand(BaseModel):
    min_nm: float
    max_nm: float
    spec: str = Field(description="e.g. 'Ravg>97%', 'Ravg<0.5%'")


class Coating(BaseModel):
    kind: str = Field(description="uncoated | broadband-AR | V-coat | protected-silver | protected-aluminum | ...")
    bands: list[CoatingBand] = []
    aoi_deg: tuple[float, float] | None = None
    text: str | None = None


class Surface(BaseModel):
    radius_mm: float | None = Field(description="None = flat")
    thickness_mm: float = Field(ge=0, description="Axial distance to next surface of this part (0 for last)")
    material: str = Field(description="Medium after this surface, 'AIR' after the last")


class LensSpec(BaseModel):
    lens_type: str = Field(description="plano-convex | plano-concave | bi-convex | bi-concave | "
                                       "positive-meniscus | negative-meniscus | achromatic-doublet")
    diameter_mm: float = Field(gt=0)
    efl_mm: float = Field(description="Stated effective focal length at design wavelength")
    bfl_mm: float | None = None
    design_wavelength_nm: float
    surfaces: list[Surface]
    clear_aperture_mm: float | None = None
    edge_thickness_mm: float | None = None
    materials: list[str] = []

    @model_validator(mode="after")
    def _surfaces_ok(self):
        if len(self.surfaces) < 2:
            raise ValueError("a lens needs at least two surfaces")
        if self.surfaces[-1].material.upper() != "AIR":
            raise ValueError("last surface must exit into AIR")
        return self


class MirrorSpec(BaseModel):
    shape: Literal["flat", "concave", "convex"]
    diameter_mm: float = Field(gt=0, description="Diameter; for rectangular mirrors the diagonal")
    outline: Literal["round", "rectangular"] = "round"
    width_mm: float | None = Field(None, gt=0, description="Rectangular mirrors only")
    height_mm: float | None = Field(None, gt=0, description="Rectangular mirrors only")
    roc_mm: float | None = Field(None, gt=0, description="Radius of curvature magnitude; None for flat")
    efl_mm: float | None = Field(None, description="ROC/2 for spherical mirrors")
    thickness_mm: float | None = None
    substrate: str | None = None
    surface_accuracy: str | None = None
    clear_aperture_mm: float | None = None


class WaveplateSpec(BaseModel):
    kind: Literal["zero-order", "low-order", "multiple-order", "achromatic", "air-spaced"] = "zero-order"
    wavelength_range_nm: tuple[float, float] | None = Field(None, description="Achromatic plates: operating range")
    retardation: Literal["lambda/2", "lambda/4"]
    design_wavelength_nm: float = Field(gt=0)
    material: str = "crystalline quartz"
    diameter_mm: float = Field(gt=0, description="Outer diameter of the plate or mount")
    clear_aperture_mm: float | None = None
    mounted: bool = False
    wavefront_distortion: str | None = None
    retardation_tolerance: str | None = None


# Catalogue-only component categories (searchable / BOM-able, not ray traced).
COMPONENT_CATEGORIES = (
    "catalog-waveplate",
    "filter", "beamsplitter", "polarizer", "window", "prism", "asphere", "cylindrical-lens",
    "oap-mirror", "grating", "objective", "fiber-collimator", "optomechanics", "imaging-lens", "detector", "catalog-lens", "catalog-mirror",
)
ComponentCategory = Literal[
    "catalog-waveplate",
    "filter", "beamsplitter", "polarizer", "window", "prism", "asphere", "cylindrical-lens",
    "oap-mirror", "grating", "objective", "fiber-collimator", "optomechanics", "imaging-lens", "detector", "catalog-lens", "catalog-mirror",
]


class ComponentSpec(BaseModel):
    """Generic spec for catalogue components that the ray tracer does not model.

    Put the fields that people filter on into the typed slots; everything else that the
    catalogue table states goes into ``attributes`` (string keys, catalogue units in the key,
    e.g. ``"OD": 4``, ``"transmission_%": ">90"``, ``"thread": "SM1"``).
    """
    subtype: str = Field(description="e.g. bandpass, longpass, ND-absorptive, cube-nonpolarizing, "
                                     "right-angle, plano-convex-asphere, kinematic-mount, lens-tube")
    diameter_mm: float | None = Field(None, gt=0)
    width_mm: float | None = Field(None, gt=0)
    height_mm: float | None = Field(None, gt=0)
    length_mm: float | None = Field(None, gt=0)
    thickness_mm: float | None = Field(None, gt=0)
    clear_aperture_mm: float | None = Field(None, gt=0)
    material: str | None = None
    wavelength_range_nm: tuple[float, float] | None = None
    center_wavelength_nm: float | None = Field(None, gt=0)
    bandwidth_nm: float | None = Field(None, gt=0, description="FWHM for bandpass filters")
    cut_wavelength_nm: float | None = Field(None, gt=0, description="Edge filters / dichroics")
    optical_density: float | None = None
    efl_mm: float | None = None
    attributes: dict[str, str | float | int | bool | None] = Field(default_factory=dict)


class Part(BaseModel):
    schema_version: int = SCHEMA_VERSION
    id: str = Field(description="'<vendor>:<part number>'")
    vendor: str
    part_number: str
    title: str
    category: Literal["lens", "mirror", "waveplate"] | ComponentCategory
    family: str | None = None
    offer: Offer | None
    coating: Coating | None = None
    lens: LensSpec | None = None
    mirror: MirrorSpec | None = None
    waveplate: WaveplateSpec | None = None
    component: ComponentSpec | None = None
    sources: list[Source]
    checks: dict = Field(default_factory=dict, description="Automated consistency checks performed at import")

    @model_validator(mode="after")
    def _spec_matches_category(self):
        if self.offer is None and (self.category not in COMPONENT_CATEGORIES or not any(
                s.kind in ('catalog-pdf', 'catalog-json', 'zemax') and s.url for s in self.sources)):
            raise ValueError('spec-only parts require a component category and PDF, catalog JSON or Zemax source')
        if self.category == "lens" and self.lens is None:
            raise ValueError("lens part without lens spec")
        if self.category == "mirror" and self.mirror is None:
            raise ValueError("mirror part without mirror spec")
        if self.category == "waveplate" and self.waveplate is None:
            raise ValueError("waveplate part without waveplate spec")
        if self.category in COMPONENT_CATEGORIES and self.component is None:
            raise ValueError(f"{self.category} part without component spec")
        return self
