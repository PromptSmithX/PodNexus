"""Versioned layer-first contracts. Customer text is rendered, never generated."""

import re
from enum import StrEnum
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import (
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    ValidationInfo,
    field_validator,
    model_validator,
)

from app.schemas.enums import BlockerCode as BlockerCode
from app.schemas.extraction import Contract

Key = Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=48)]
# Task keys join a layer id, an option key and a step suffix, so they may be longer.
TaskKey = Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=120)]


def _clip(limit: int) -> BeforeValidator:
    return BeforeValidator(lambda v: v[:limit] if isinstance(v, str) else v)


def _first(limit: int) -> BeforeValidator:
    return BeforeValidator(lambda v: v[:limit] if isinstance(v, list) else v)


# Review answers are advisory and written freely by the model: clip instead of rejecting
# (and keep length keywords out of the response schema sent to Gemini).
ClippedText = Annotated[str, _clip(600)]
ClippedKey = Annotated[str, _clip(120)]


def to_key(value: str) -> str:
    """Model-written ids/keys like "Navy Blue" or "bg_main" -> "navy-blue" / "bg-main"."""
    key = re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")[:48].strip("-")
    return key or "item"


Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
HexColor = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
Label = Annotated[str, Field(min_length=1, max_length=40)]


class Box(Contract):
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(ge=1)
    h: int = Field(ge=1)

    def contains(self, other: "Box") -> bool:
        return (
            self.x <= other.x
            and self.y <= other.y
            and self.x + self.w >= other.x + other.w
            and self.y + self.h >= other.y + other.h
        )


class NormBox(Contract):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def inside(self) -> Self:
        if self.x + self.w > 1 + 1e-9 or self.y + self.h > 1 + 1e-9:
            raise ValueError("normalized box exceeds canvas")
        return self


class Canvas(Contract):
    width: int = Field(ge=1, le=9000)
    height: int = Field(ge=1, le=9000)


class LayerType(StrEnum):
    IMAGE = "image"
    CHOICE = "choice"
    PHOTO = "photo"
    TEXT = "text"


class Framing(StrEnum):
    CANVAS = "canvas"
    BOX = "box"


class MaskShape(StrEnum):
    RECT = "rect"
    ROUNDED_RECT = "rounded_rect"
    ELLIPSE = "ellipse"


class TextStrokeV1(Contract):
    color: HexColor
    width: int = Field(ge=0, le=64)


class TextWarpV1(Contract):
    """The shape lettering is bent into, so it hugs a round surface (a ball, a helmet).

    The text's top and bottom edges follow ``edge(u) = slope * u + bend * u**2`` across
    its length (u from -1 at the start to 1 at the end), in units of the text's height
    and with y pointing down: both bends positive arch the text up (its ends sit lower),
    top positive with bottom negative bulges it, unequal slopes taper it.
    """

    top: list[float] = Field(min_length=2, max_length=2)
    bottom: list[float] = Field(min_length=2, max_length=2)

    @model_validator(mode="after")
    def bounded(self) -> Self:
        if any(abs(v) > 1.5 for v in [*self.top, *self.bottom]):
            raise ValueError("warp coefficient out of range")
        return self

    def edges(self, u: float) -> tuple[float, float]:
        """Top and bottom offsets (text heights) at position u."""
        return (
            self.top[0] * u + self.top[1] * u * u,
            self.bottom[0] * u + self.bottom[1] * u * u,
        )

    def span(self) -> float:
        """Height of the bent text relative to the straight text (at least ~1)."""
        us = [i / 20 - 1 for i in range(41)]
        tops = [-0.5 + self.edges(u)[0] for u in us]
        bottoms = [0.5 + self.edges(u)[1] for u in us]
        return max(bottoms) - min(tops)


MAX_PRESETS = 12
Preset = Annotated[str, Field(min_length=1, max_length=64)]


def check_presets(layer_type: LayerType, presets: list[str]) -> None:
    if presets and layer_type != LayerType.TEXT:
        raise ValueError("only text layers have presets")
    if len({p.casefold() for p in presets}) != len(presets):
        raise ValueError("presets must be unique")


def clean_presets(raw: object) -> list[str]:
    """Trim, drop blanks and repeats, cap the count (a model slip, not a design choice)."""
    if not isinstance(raw, list):
        return []
    seen: set[str] = set()
    out: list[str] = []
    for item in raw:
        text = " ".join(str(item).split())[:64] if isinstance(item, str | int) else ""
        if text and text.casefold() not in seen:
            seen.add(text.casefold())
            out.append(text)
    return out[:MAX_PRESETS]


class ChoiceOptionV1(Contract):
    key: Key
    label: Label
    color_hex: HexColor | None = None
    derivation: Literal["master", "recolor", "generate"]
    prompt_intent: str | None = Field(None, min_length=1, max_length=600)


def validate_options(options: list[ChoiceOptionV1], default: str | None) -> None:
    keys = [o.key for o in options]
    if not keys or len(keys) != len(set(keys)) or default not in keys:
        raise ValueError("choice requires unique options and a valid default")
    if any(o.derivation == "recolor" for o in options):
        if sum(o.derivation == "master" for o in options) != 1:
            raise ValueError("recolors require exactly one master")


def repair_choice(d: dict[str, Any], *, draft: bool = True) -> None:
    """Owner decision 2026-12-10: fix a choice's small slips in place (duplicate keys, a
    default that is not an option, recolors without exactly one master)."""
    options = d.get("options")
    if not isinstance(options, list):
        return
    seen: set[str] = set()
    unique = []
    for option in options:
        if hasattr(option, "model_dump"):
            option = option.model_dump()
        key = option.get("key") if isinstance(option, dict) else None
        if key and key not in seen:
            seen.add(key)
            unique.append(dict(option))
    for o in unique if draft else []:
        # A recolor needs a target colour; without one the option is generated.
        if o.get("derivation") == "recolor" and not o.get("color_hex"):
            o["derivation"] = "generate"
    if any(o.get("derivation") == "recolor" for o in unique):
        masters = [o for o in unique if o.get("derivation") == "master"]
        if len(masters) != 1:
            for o in unique:
                if o.get("derivation") == "master":
                    o["derivation"] = "recolor"
            unique[0]["derivation"] = "master"
    d["options"] = unique
    if unique and d.get("default") not in seen:
        d["default"] = unique[0]["key"]


class LayerSpecV1(Contract):
    id: Key
    order: int = Field(ge=1)
    type: LayerType
    label: Label
    framing: Framing
    box: Box | None = None
    options: list[ChoiceOptionV1] = Field(default_factory=list)
    default: Key | None = None
    fit: Literal["cover", "contain"] | None = None
    mask_shape: MaskShape | None = None
    corner_radius: int | None = Field(None, ge=0)
    max_length: int | None = Field(None, ge=1, le=64)
    font_id: str | None = None
    color: HexColor | None = None
    strokes: list[TextStrokeV1] = Field(default_factory=list)
    align: Literal["left", "center", "right"] | None = None
    text_transform: Literal["none", "upper", "lower"] | None = None
    curve_radius: int | None = Field(None, gt=0)
    # Largest font size in px; set when text is placed on the finished art.
    max_font_px: int | None = Field(None, ge=1)
    # Degrees counter-clockwise around the box centre, so text follows a tilted surface.
    rotation: float | None = Field(None, ge=-45, le=45)
    # Arc bend: 1 = the text spans a quarter circle arching up, -1 sagging down; None level.
    curve: float | None = Field(None, ge=-1, le=1)
    # Bent into the shape of a round surface (measured from drawn lettering).
    warp: TextWarpV1 | None = None
    # The text may break at spaces into up to this many lines (the layout giving the
    # largest letters wins); None or 1 keeps one line.
    max_lines: int | None = Field(None, ge=1, le=3)
    # Extra space between letters, as a share of the font size.
    letter_spacing: float | None = Field(None, ge=0, le=0.5)
    # Thickening of every letter in its own colour, as a share of the font size (bolder).
    letter_weight: float | None = Field(None, ge=0, le=0.1)
    # A realistic sample for previews (e.g. "Warriors" for a team name), set with placement.
    sample_text: str | None = Field(None, min_length=1, max_length=64)
    # Text the buyer picks from instead of typing (quotes, titles); the first is the default.
    presets: list[Preset] = Field(default_factory=list, max_length=MAX_PRESETS)
    role: str
    # Member type this layer belongs to (a family-style product); for a text layer, the id
    # of the member_slot layer it names. None = not part of any member group.
    group: Key | None = None

    @model_validator(mode="before")
    @classmethod
    def repair_choice_slips(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("type") in ("choice", LayerType.CHOICE):
            data = dict(data)
            repair_choice(data, draft=False)
        return data

    @model_validator(mode="after")
    def layer_rules(self) -> Self:
        if self.framing == Framing.BOX and self.box is None:
            raise ValueError("box framing requires box")
        if self.type == LayerType.CHOICE:
            validate_options(self.options, self.default)
        elif self.options:
            raise ValueError("only choice layers have options")
        if self.type == LayerType.PHOTO and any(
            v is None for v in (self.box, self.fit, self.mask_shape)
        ):
            raise ValueError("photo requires box, fit, mask_shape")
        if self.type == LayerType.TEXT and (
            self.box is None or self.max_length is None or not self.font_id or not self.color
        ):
            raise ValueError("text requires box, max_length, font_id, color")
        check_presets(self.type, self.presets)
        return self


class ReservedRegionV1(Contract):
    id: Key
    kind: Literal["photo", "text", "safe"]
    box: Box


class SupplierPinV1(Contract):
    blank_revision_id: UUID
    print_template_id: UUID | None = None
    supplier_match_id: UUID | None = None
    external_ids: dict[str, str] = Field(default_factory=dict)
    product_url: str | None = None
    url_kind: Literal["product_detail", "catalog_fallback", "candidate_unverified", "unknown"] = (
        "unknown"
    )
    geometry_status: Literal["verified", "partial", "unknown"] = "unknown"


class PrintSpecV1(Contract):
    width_mm: float | None = Field(None, gt=0, allow_inf_nan=False)
    height_mm: float | None = Field(None, gt=0, allow_inf_nan=False)
    dpi: int | None = Field(None, gt=0)
    source: str


class ArtDirectionV1(Contract):
    style: str
    palette: list[HexColor] = Field(min_length=1, max_length=8)
    lighting: str
    motifs: list[str]
    forbid_baked_personalization: Literal[True] = True


class MockupSpecV1(Contract):
    strategy: Literal["licensed_blank", "flat_artwork_only"]
    width: int | None = Field(None, ge=1)
    height: int | None = Field(None, ge=1)
    print_box: Box | None = None
    rotation_deg: float | None = Field(None, allow_inf_nan=False)
    blocker: str | None = None


class MockupBoxV1(Contract):
    x: int = Field(ge=0, le=1000)
    y: int = Field(ge=0, le=1000)
    w: int = Field(ge=1, le=1000)
    h: int = Field(ge=1, le=1000)

    @model_validator(mode="after")
    def inside(self) -> Self:
        if self.x + self.w > 1000 or self.y + self.h > 1000:
            raise ValueError("mockup box exceeds photo")
        return self


class ProductMockupSpecV1(Contract):
    """Where the source product shows its own personalised design, for realistic mockups.

    Written by Gemini from the crawled product photos; advisory (a plan never needs it).
    Box values are integers on a 0-1000 scale of the photo's width and height.
    """

    usable: bool
    photo_number: int = Field(1, ge=1, le=40)  # 1-based, among the product photos shown
    # False when the photo also shows other products (a group, set or lifestyle scene).
    single_product: bool = True
    box: MockupBoxV1 | None = None
    technique: Literal["printed", "engraved", "embroidered", "embossed", "other"] = "printed"
    color_hex: HexColor = "#303030"
    # The print area's outline, so a design fills a round ornament instead of a square.
    shape: Literal["rectangle", "rounded_rectangle", "ellipse", "contour"] = "rectangle"
    corner_radius: float = Field(0.12, ge=0, le=0.5)  # share of the short side
    # full_face: the art covers the whole printable face; mark: a design on a larger surface;
    # outline: the product is cut along the art's own outline (the art is the object).
    coverage: Literal["full_face", "mark", "outline"] = "full_face"
    # Corners on the 0-1000 scale (tl, tr, br, bl as x, y pairs) for perspective; code checks.
    quad: list[int] | None = Field(None, min_length=8, max_length=8)
    # What Gemini sees of the physical item, for cut-out products: does it hang from a hole
    # in the item itself, how its cut edge looks, and how glossy its face is.
    hangs_from_hole: bool = False
    edge_hex: HexColor | None = None
    gloss: Literal["glossy", "satin", "matte"] = "satin"

    @model_validator(mode="after")
    def box_when_usable(self) -> Self:
        if self.usable and self.box is None:
            raise ValueError("usable mockup requires a box")
        return self


class MockupPhotoV1(Contract):
    """One photo in Gemini's survey. Deliberately unbounded: a list of bounded integer boxes
    is too complex for Gemini's constrained decoding, so code validates each entry by
    turning it into a ProductMockupSpecV1 (see to_spec)."""

    photo_number: int
    usable: bool
    single_product: bool = True
    x: int = 0
    y: int = 0
    w: int = 0
    h: int = 0
    technique: Literal["printed", "engraved", "embroidered", "embossed", "other"] = "printed"
    color_hex: str = "#303030"
    shape: Literal["rectangle", "rounded_rectangle", "ellipse", "contour"] = "rectangle"
    corner_radius: float = 0.12
    coverage: Literal["full_face", "mark", "outline"] = "full_face"
    hangs_from_hole: bool = False
    edge_hex: str = ""
    gloss: Literal["glossy", "satin", "matte"] = "satin"
    tl_x: int = 0
    tl_y: int = 0
    tr_x: int = 0
    tr_y: int = 0
    br_x: int = 0
    br_y: int = 0
    bl_x: int = 0
    bl_y: int = 0

    def to_spec(self) -> ProductMockupSpecV1 | None:
        """The validated spec, or None when the entry is unusable or out of range."""
        if not self.usable:
            return None
        try:
            return ProductMockupSpecV1(
                usable=True,
                photo_number=self.photo_number,
                single_product=self.single_product,
                box=MockupBoxV1(x=self.x, y=self.y, w=self.w, h=self.h),
                technique=self.technique,
                color_hex=self.color_hex,
                shape=self.shape,
                corner_radius=min(max(self.corner_radius, 0.0), 0.5),
                coverage=self.coverage,
                quad=self._quad(),
                hangs_from_hole=self.hangs_from_hole,
                edge_hex=self.edge_hex
                if re.fullmatch(r"#[0-9A-Fa-f]{6}", self.edge_hex or "")
                else None,
                gloss=self.gloss,
            )
        except ValueError:
            return None

    def _quad(self) -> list[int] | None:
        points = [
            self.tl_x,
            self.tl_y,
            self.tr_x,
            self.tr_y,
            self.br_x,
            self.br_y,
            self.bl_x,
            self.bl_y,
        ]
        return points if any(points) and all(0 <= v <= 1000 for v in points) else None


class ProductMockupSurveyV1(Contract):
    """Gemini's answer: the personalised design located on every product photo.

    Code, not the model, then picks the photo to mock up (see layer_planner).
    """

    photos: list[MockupPhotoV1] = Field(default_factory=list)

    @field_validator("photos")
    @classmethod
    def clip(cls, photos: list[MockupPhotoV1]) -> list[MockupPhotoV1]:
        return photos[:40]


class ArtworkPlanV1(Contract):
    schema_version: Literal["artwork-plan.v1"] = "artwork-plan.v1"
    idea_revision_id: UUID
    supplier: SupplierPinV1
    canvas: Canvas
    print: PrintSpecV1
    art_direction: ArtDirectionV1
    layers: list[LayerSpecV1] = Field(min_length=1)
    reserved_regions: list[ReservedRegionV1] = Field(default_factory=list)
    mockup: MockupSpecV1
    # Realistic product mockups on a source photo (advisory; None = flat preview only).
    product_mockup: ProductMockupSpecV1 | None = None
    package_grade: Literal["production", "draft"]
    blockers: list[BlockerCode] = Field(default_factory=list)
    prompt_version: str
    planner_model: str | None = None
    # How the product is produced (from the personalization profile); later steps adapt.
    print_method: (
        Literal["flat_print", "all_over_print", "wrap_print", "shaped_cutout", "mono_engraving"]
        | None
    ) = None
    # A cut-to-shape item that hangs (ornament, keychain): code adds a smooth tab with a
    # hole on top of the art's outline instead of trusting the image model to draw one.
    hanging_hole: bool = False

    @model_validator(mode="after")
    def plan_rules(self) -> Self:
        if len({layer.id for layer in self.layers}) != len(self.layers):
            raise ValueError("duplicate layer ids")
        if [layer.order for layer in self.layers] != list(range(1, len(self.layers) + 1)):
            raise ValueError("layers must have contiguous bottom-to-top order")
        canvas = Box(x=0, y=0, w=self.canvas.width, h=self.canvas.height)
        boxes = [layer.box for layer in self.layers] + [r.box for r in self.reserved_regions]
        if any(box is not None and not canvas.contains(box) for box in boxes):
            raise ValueError("box exceeds canvas")
        for layer in self.layers:
            if layer.type in (LayerType.PHOTO, LayerType.TEXT) and layer.box is not None:
                if not any(
                    r.kind == layer.type.value and r.box.contains(layer.box)
                    for r in self.reserved_regions
                ):
                    raise ValueError("photo/text requires matching reserved region")
        if self.package_grade == "production":
            p = self.print
            if self.supplier.geometry_status != "verified":
                raise ValueError("production requires verified geometry")
            if p.width_mm is not None and p.height_mm is not None and p.dpi is not None:
                for mm, px in ((p.width_mm, self.canvas.width), (p.height_mm, self.canvas.height)):
                    if abs(round(mm / 25.4 * p.dpi) - px) / px > 0.01:
                        raise ValueError("px/mm/dpi disagree by more than 1%")
        return self


def _options_required(schema: dict[str, Any]) -> None:
    # The model must state a choice's options (an empty list for other layers): an optional
    # array is often left out by structured output, which leaves a choice with nothing.
    required = schema.setdefault("required", [])
    if "options" not in required:
        required.append("options")


class DraftLayerV1(Contract):
    model_config = ConfigDict(json_schema_extra=_options_required)

    id: Key
    type: LayerType
    label: Label
    role: str
    framing: Framing
    box: NormBox | None = None
    options: list[ChoiceOptionV1] = Field(default_factory=list)
    default: Key | None = None
    fit: Literal["cover", "contain"] | None = None
    mask_shape: MaskShape | None = None
    max_length: int | None = Field(None, ge=1, le=64)
    color: HexColor | None = None
    align: Literal["left", "center", "right"] | None = None
    font_id: str | None = None
    text_transform: Literal["none", "upper", "lower"] | None = None
    # A realistic example a buyer would type (text layers): lettered into the mock-up art.
    sample_text: str | None = Field(None, min_length=1, max_length=64)
    # Text layers only: phrases the buyer picks from instead of typing (our own wording).
    presets: list[Preset] = Field(default_factory=list, max_length=MAX_PRESETS)
    prompt_intent: str | None = Field(None, min_length=1, max_length=600)
    # The idea personalization field key this layer renders (planning only, not exported).
    source_field: str | None = Field(None, max_length=80)
    # Member type a layer belongs to (text name layer: the member_slot layer id it names).
    group: Key | None = None

    @model_validator(mode="before")
    @classmethod
    def repair_model_draft(cls, data: Any) -> Any:
        """Owner decision 2026-12-10: fix small model slips instead of dropping the whole plan."""
        if not isinstance(data, dict):
            return data
        d = dict(data)
        if isinstance(d.get("id"), str):
            d["id"] = to_key(d["id"])
        if isinstance(d.get("default"), str):
            d["default"] = to_key(d["default"])
        if isinstance(d.get("group"), str) and d["group"].strip():
            d["group"] = to_key(d["group"])
        else:
            d.pop("group", None)
        if isinstance(d.get("options"), list):
            d["options"] = [
                {**o, "key": to_key(o["key"])}
                if isinstance(o, dict) and isinstance(o.get("key"), str)
                else o
                for o in d["options"]
            ]
        box = d.get("box")
        if isinstance(box, dict) and all(isinstance(box.get(k), int | float) for k in "xywh"):
            x = min(max(float(box["x"]), 0.0), 0.99)
            y = min(max(float(box["y"]), 0.0), 0.99)
            w = min(max(float(box["w"]), 0.01), 1.0 - x)
            h = min(max(float(box["h"]), 0.01), 1.0 - y)
            d["box"] = {**box, "x": x, "y": y, "w": w, "h": h}
        if d.get("framing") == "box" and not d.get("box"):
            d["framing"] = "canvas"
        if d.get("type") in ("image", "choice") and not d.get("prompt_intent"):
            d["prompt_intent"] = str(d.get("label") or d.get("id") or "artwork layer")[:600]
        if isinstance(d.get("prompt_intent"), str):
            d["prompt_intent"] = d["prompt_intent"][:600]
        presets = clean_presets(d.get("presets")) if d.get("type") == "text" else []
        d["presets"] = presets
        if presets:
            # The buyer's default is the first phrase; every phrase must fit the field.
            d["sample_text"] = presets[0]
            longest = max(len(p) for p in presets)
            if not isinstance(d.get("max_length"), int) or d["max_length"] < longest:
                d["max_length"] = longest
        if d.get("type") != "choice":
            d["options"] = []
        else:
            repair_choice(d)
        return d

    @model_validator(mode="after")
    def draft_rules(self) -> Self:
        if self.type in (LayerType.IMAGE, LayerType.CHOICE) and not self.prompt_intent:
            raise ValueError("generated masters require prompt_intent")
        if self.type == LayerType.CHOICE:
            validate_options(self.options, self.default)
        elif self.options:
            raise ValueError("only choices have options")
        if self.framing == Framing.BOX and self.box is None:
            raise ValueError("box framing requires normalized box")
        return self


class MemberTypeV1(Contract):
    """One kind of member the buyer can pick (a person type or an animal type)."""

    key: Key
    label: Label
    kind: Literal["person", "animal"]
    # The source form's fields that choose this type's parts or look (each in exactly one type).
    source_fields: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def repair_key(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("key"), str):
            return {**data, "key": to_key(data["key"])}
        return data


class MemberGroupDraftV1(Contract):
    """The layers of one member type, planned in a call of their own."""

    layers: list[DraftLayerV1] = Field(min_length=1)


class LayerPlanDraftV1(Contract):
    concept_title: str
    art_direction: ArtDirectionV1
    layers: list[DraftLayerV1] = Field(min_length=1)
    # Idea fields that choose the physical item itself (material, base colour, size, model):
    # product variants made by the supplier, so no layer renders them.
    product_variant_fields: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    # How many people (or animals) the base_character layer draws; each gets its own parts.
    # 0 when the design draws no people or animals (objects, scenery, lettering).
    characters_in_base: int = Field(1, ge=0, le=12)
    # Member types of a family-style design (planned layer by layer per type).
    member_types: list[MemberTypeV1] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def fill_slot_options(cls, data: Any) -> Any:
        """A member slot offers exactly the member types the model chose; code writes that
        list (and a valid default) instead of failing on a slot the model left half-filled."""
        if not isinstance(data, dict) or not isinstance(data.get("layers"), list):
            return data
        types = [
            (to_key(m["key"]), str(m.get("label") or m["key"])[:40])
            for m in data.get("member_types") or []
            if isinstance(m, dict) and isinstance(m.get("key"), str) and m["key"].strip()
        ]
        types = list(dict(types).items())
        if not types:
            return data
        keys = [k for k, _ in types]
        layers = []
        for layer in data["layers"]:
            if isinstance(layer, dict) and layer.get("role") == "member_slot":
                default = layer.get("default")
                default = to_key(default) if isinstance(default, str) else None
                layer = {
                    **layer,
                    "type": "choice",
                    "options": [
                        {"key": k, "label": label, "derivation": "master" if i == 0 else "generate"}
                        for i, (k, label) in enumerate(types)
                    ],
                    "default": default if default in keys else keys[0],
                }
            layers.append(layer)
        return {**data, "layers": layers}


class TaskPromptDraftV1(Contract):
    task_key: TaskKey
    # Over-long answers are clipped, never rejected (one long list must not drop every prompt).
    prompt: Annotated[str, _clip(1800), Field(min_length=1, max_length=1800)]
    negative_constraints: Annotated[list[str], _first(12), Field(max_length=12)] = Field(
        default_factory=list
    )
    qa_expectations: list[str] = Field(default_factory=list)


class PromptSetDraftV1(Contract):
    prompts: list[TaskPromptDraftV1]


class CriterionCheckV1(Contract):
    criterion: Annotated[str, _clip(60)] = Field(min_length=1)
    passed: bool
    evidence: ClippedText = ""


class TaskReviewV1(Contract):
    task_key: ClippedKey
    checks: Annotated[list[CriterionCheckV1], _first(20)] = Field(default_factory=list)
    issues: Annotated[list[ClippedText], _first(12)] = Field(default_factory=list)
    ok: bool = False

    @model_validator(mode="after")
    def _derive_ok(self) -> "TaskReviewV1":
        # Never trust a stated verdict: a task is ok only when every listed check passed.
        self.ok = bool(self.checks) and all(check.passed for check in self.checks)
        return self

    @property
    def failed_checks(self) -> list[CriterionCheckV1]:
        return [check for check in self.checks if not check.passed]


class PromptReviewV1(Contract):
    example_patterns: Annotated[list[ClippedText], _first(40)] = Field(default_factory=list)
    reviews: list[TaskReviewV1]


class OptionCheckV1(Contract):
    layer_key: ClippedKey
    option_key: ClippedKey
    passed: bool
    evidence: ClippedText = ""
    issue: ClippedText = ""


class OptionReviewV1(Contract):
    example_patterns: Annotated[list[ClippedText], _first(60)] = Field(default_factory=list)
    options: Annotated[list[OptionCheckV1], _first(400)] = Field(default_factory=list)


class OptionReplacementV1(Contract):
    """A new original concept for one flagged option (or for a fixed layer as `_design`)."""

    layer_key: ClippedKey
    option_key: ClippedKey
    new_key: ClippedKey
    label: ClippedText
    prompt_intent: ClippedText


class OptionReplacementsV1(Contract):
    replacements: Annotated[list[OptionReplacementV1], _first(400)] = Field(default_factory=list)


class TaskOperation(StrEnum):
    REGION_LAYER = "region_layer"
    GENERATE = "generate"
    NORMALIZE = "normalize"
    RECOLOR = "recolor"
    MASK = "mask"
    PHOTO_GUIDE = "photo_guide"
    SOURCE_REFERENCE = "source_reference"
    FIT_GUIDE = "fit_guide"
    REMOVE_BG = "remove_bg"
    SEPARATE_LAYER = "separate_layer"
    ALIGN = "align"
    LAYOUT_ONLY = "layout_only"
    RESOLVE_MOCKUP = "resolve_mockup"
    MOCKUP_CROP = "mockup_crop"
    MOCKUP_COMPOSE = "mockup_compose"
    COMPOSE = "compose"
    INSPECT = "inspect"
    PACKAGE = "package"


class TaskProvider(StrEnum):
    MUSE = "muse"
    CPU = "cpu"
    GEMINI = "gemini"
    STORAGE = "storage"


class GenerationPromptV1(Contract):
    prompt: str = Field(min_length=1, max_length=3800)
    negative_constraints: list[str] = Field(default_factory=list, max_length=12)
    prompt_version: str
    art_direction_hash: Hash


class TaskSpecV1(Contract):
    task_key: TaskKey
    operation: TaskOperation
    provider: TaskProvider
    layer_id: Key | None = None
    option_key: Key | None = None
    depends_on: list[TaskKey] = Field(default_factory=list)
    input_task_keys: list[TaskKey] = Field(default_factory=list)
    reference_task_keys: list[TaskKey] = Field(default_factory=list)
    params: dict[str, JsonValue] = Field(default_factory=dict)
    prompt: GenerationPromptV1 | None = None
    output_role: str
    output_box: Box | None = None
    qa: list[str] = Field(default_factory=list)
    max_attempts: int = Field(1, ge=1, le=3)
    budget_units: int = Field(0, ge=0)

    @model_validator(mode="after")
    def task_rules(self) -> Self:
        if (self.provider == TaskProvider.MUSE) != (self.operation == TaskOperation.GENERATE):
            raise ValueError("generate uses Muse exclusively")
        if self.operation == TaskOperation.GENERATE:
            if self.prompt is None or self.budget_units < 1:
                raise ValueError("generate requires prompt and budget")
        elif self.operation == TaskOperation.INSPECT:
            if self.provider != TaskProvider.GEMINI:
                raise ValueError("inspect requires Gemini")
        elif self.provider not in (TaskProvider.CPU, TaskProvider.STORAGE) or self.budget_units:
            raise ValueError("deterministic tasks require cpu/storage and zero image budget")
        return self


class TaskGraphV1(Contract):
    schema_version: Literal["task-graph.v1"] = "task-graph.v1"
    plan_hash: Hash
    tasks: list[TaskSpecV1]

    def topological_order(self) -> list[str]:
        tasks = {task.task_key: task for task in self.tasks}
        visited: set[str] = set()
        active: list[str] = []
        result: list[str] = []

        def visit(key: str) -> None:
            if key in active:
                raise ValueError("cycle: " + " -> ".join(active[active.index(key) :] + [key]))
            if key in visited:
                return
            if key not in tasks:
                raise ValueError(f"missing dependency: {key}")
            active.append(key)
            for parent in tasks[key].depends_on:
                visit(parent)
            active.pop()
            visited.add(key)
            result.append(key)

        for key in tasks:
            visit(key)
        return result

    def validate_graph(self, plan: ArtworkPlanV1 | None = None) -> Self:
        keys = {task.task_key for task in self.tasks}
        if len(keys) != len(self.tasks):
            raise ValueError("duplicate task keys")
        outputs = [(t.layer_id, t.option_key, t.output_role) for t in self.tasks]
        if len(set(outputs)) != len(outputs):
            raise ValueError("duplicate output keys")
        for task in self.tasks:
            if not set(task.depends_on) <= keys:
                raise ValueError("missing dependency")
            if not set(task.input_task_keys + task.reference_task_keys) <= set(task.depends_on):
                raise ValueError("inputs and references must be dependencies")
            if plan is not None and task.layer_id is not None:
                layers = {layer.id: layer for layer in plan.layers}
                if task.layer_id not in layers:
                    raise ValueError("unknown plan layer")
                if (
                    layers[task.layer_id].type == LayerType.TEXT
                    and task.operation == TaskOperation.GENERATE
                ):
                    raise ValueError("text layers must never generate images")
        self.topological_order()
        return self

    @model_validator(mode="after")
    def graph_rules(self, info: ValidationInfo) -> Self:
        plan = info.context.get("plan") if isinstance(info.context, dict) else None
        return self.validate_graph(plan)


class TaskState(StrEnum):
    QUEUED = "queued"
    WAITING_DEPENDENCIES = "waiting_dependencies"
    RUNNING = "running"
    SUBMITTED = "submitted"
    RETRY_WAIT = "retry_wait"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    BLOCKED = "blocked"
    AMBIGUOUS = "ambiguous"
    CANCELED = "canceled"
    SKIPPED = "skipped"


class QAStatus(StrEnum):
    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"
    UNKNOWN = "unknown"


class QASeverity(StrEnum):
    CRITICAL = "critical"
    MAJOR = "major"
    MINOR = "minor"


class QACheckResultV1(Contract):
    check_id: str
    check_version: str
    status: QAStatus
    severity: QASeverity
    affected_layer_ids: list[Key] = Field(default_factory=list)
    affected_task_keys: list[TaskKey] = Field(default_factory=list)
    evidence: dict[str, JsonValue] = Field(default_factory=dict)
    message: str


class QAPreviewV1(Contract):
    key: Key
    label: str
    storage_key: str
    kind: Literal["qa_preview"] = "qa_preview"


class QAReportV1(Contract):
    schema_version: Literal["artwork-qa.v1"] = "artwork-qa.v1"
    plan_hash: Hash
    asset_hashes: dict[str, Hash] = Field(default_factory=dict)
    checks: list[QACheckResultV1]
    visual_qa: dict[str, JsonValue] | None = None
    overall: QAStatus = QAStatus.UNKNOWN
    previews: list[QAPreviewV1] = Field(default_factory=list)

    @model_validator(mode="after")
    def aggregate(self) -> Self:
        for status in (QAStatus.FAIL, QAStatus.UNKNOWN):
            if any(c.severity == QASeverity.CRITICAL and c.status == status for c in self.checks):
                self.overall = status
                return self
        rank = {QAStatus.PASS: 0, QAStatus.WARN: 1, QAStatus.UNKNOWN: 2, QAStatus.FAIL: 3}
        self.overall = max(
            (c.status for c in self.checks), key=rank.__getitem__, default=QAStatus.UNKNOWN
        )
        return self


class LayraPrintV0(Contract):
    widthMm: float | None = Field(None, gt=0)
    heightMm: float | None = Field(None, gt=0)
    dpi: int | None = Field(None, gt=0)


class LayraLayerV0(Contract):
    folder: Key | None = None
    type: LayerType
    label: str
    framing: Framing | None = None
    default: Key | None = None
    box: Box | None = None
    sceneBox: Box | None = None
    fit: Literal["cover", "contain"] | None = None
    maxLength: int | None = Field(None, ge=1, le=64)
    font: str | None = None
    color: HexColor | None = None
    strokes: list[TextStrokeV1] | None = None
    align: Literal["left", "center", "right"] | None = None
    textTransform: Literal["none", "upper", "lower"] | None = None
    maxFontPx: int | None = Field(None, ge=1)
    rotation: float | None = Field(None, ge=-45, le=45)
    curve: float | None = Field(None, ge=-1, le=1)
    warp: TextWarpV1 | None = None
    maxLines: int | None = Field(None, ge=1, le=3)
    letterSpacing: float | None = Field(None, ge=0, le=0.5)
    letterWeight: float | None = Field(None, ge=0, le=0.1)
    # The sample text the package preview was rendered with.
    sampleText: str | None = Field(None, max_length=64)
    # Phrases the buyer picks from (a dropdown) instead of typing.
    presets: list[Preset] | None = Field(None, max_length=MAX_PRESETS)
    # Member types: a member layer's type (group) and role, a member slot's member types
    # (groups, no files of its own), and the slot (its folder) a name layer belongs to.
    role: str | None = None
    group: Key | None = None
    groups: list[Key] | None = None
    slot: Key | None = None


class LayraMockupV0(Contract):
    folder: Key
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    printBox: Box
    rotation: float | None = None


class LayraGenerationV0(Contract):
    tool: str
    model: str
    upscaler: str
    notes: str


class LayraRightsV0(Contract):
    fonts: str
    referenceImages: str
    humanEdited: bool


class LayraManifestV0(Contract):
    schemaVersion: Literal["layra-artwork-package.v0"] = "layra-artwork-package.v0"
    id: Key
    title: str
    canvas: Canvas
    print: LayraPrintV0
    layers: list[LayraLayerV0]
    mockups: list[LayraMockupV0]
    generation: LayraGenerationV0
    rights: LayraRightsV0

    def model_dump(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        kwargs["exclude_none"] = True
        return super().model_dump(*args, **kwargs)

    def model_dump_json(self, *args: Any, **kwargs: Any) -> str:
        kwargs["exclude_none"] = True
        return super().model_dump_json(*args, **kwargs)


class PackageStatus(StrEnum):
    DRAFT = "draft"
    PACKAGE_VALIDATED = "package_validated"
    INVALID = "invalid"


class LayraStatus(StrEnum):
    WAITING_LAYRA_IMPORT = "waiting_layra_import"
    LAYRA_IMPORTED = "layra_imported"


# Names used by the master-spec overview; canonical v1 names above stay frozen.
LayerSpec = LayerSpecV1
GenerationTaskSpecV1 = TaskSpecV1
QAResultV1 = QAReportV1


def cutout_layer_ids(plan: ArtworkPlanV1) -> set[str]:
    """Whole-canvas drawn layers: on a blank cut along the art, each one's white backdrop
    must be transparent, or it would hide the layers below and be cut as a square."""
    return {
        item.id
        for item in plan.layers
        if item.type in {"image", "choice"}
        and item.framing == "canvas"
        and not item.role.startswith("part_")
    }
