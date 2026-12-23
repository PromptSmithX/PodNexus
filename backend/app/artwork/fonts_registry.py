"""Server-owned font identifiers; binaries and OFL licenses ship in the fonts folder."""

from pathlib import Path
from typing import Any

FONT_DIR = Path(__file__).with_name("fonts")
LICENSE = "SIL OFL 1.1"
OFL = LICENSE
APACHE = "Apache License 2.0"


def _font(
    family: str, style: str, ttf: str, license_file: str, license: str = LICENSE
) -> dict[str, Any]:
    return {
        "family": family,
        "license": license,
        "ttf_path": FONT_DIR / ttf,
        "style": style,
        "license_file": license_file,
    }


APPROVED_FONTS: dict[str, dict[str, Any]] = {
    "geist-regular": _font(
        "Geist", "neutral modern sans-serif", "geist-regular.ttf", "LICENSE.txt"
    ),
    "cinzel-regular": _font(
        "Cinzel", "classical engraved all-caps serif", "cinzel.ttf", "OFL-cinzel.txt"
    ),
    "playfair-display-regular": _font(
        "Playfair Display", "high-contrast serif", "playfairdisplay.ttf", "OFL-playfairdisplay.txt"
    ),
    "oswald-regular": _font("Oswald", "condensed bold sans", "oswald.ttf", "OFL-oswald.txt"),
    "dancing-script-regular": _font(
        "Dancing Script", "casual handwritten script", "dancingscript.ttf", "OFL-dancingscript.txt"
    ),
    "graduate-regular": _font(
        "Graduate",
        "collegiate varsity block letters (sports jerseys, team names, numbers)",
        "graduate.ttf",
        "OFL-graduate.txt",
    ),
    "alfa-slab-one-regular": _font(
        "Alfa Slab One",
        "heavy bold slab serif (punchy titles)",
        "alfaslabone.ttf",
        "OFL-alfaslabone.txt",
    ),
    "bebas-neue-regular": _font(
        "Bebas Neue",
        "tall bold all-caps display sans (numbers, labels)",
        "bebasneue.ttf",
        "OFL-bebasneue.txt",
    ),
    "bungee-regular": _font(
        "Bungee",
        "blocky athletic display letters (jersey numbers, scoreboard digits)",
        "bungee.ttf",
        "OFL-bungee.txt",
    ),
    "great-vibes-regular": _font(
        "Great Vibes",
        "elegant formal calligraphy script (names, wedding)",
        "greatvibes.ttf",
        "OFL-greatvibes.txt",
    ),
    # Free fonts (Google Fonts, OFL or Apache), static instances of the named weight.
    "anton-regular": _font(
        "Anton Regular",
        "heavy condensed all-caps sans (bold names, numbers)",
        "anton-regular.ttf",
        "OFL-anton-regular.txt",
        OFL,
    ),
    "saira-stencil-one": _font(
        "Saira Stencil One",
        "athletic stencil letters (team names)",
        "saira-stencil-one.ttf",
        "OFL-saira-stencil-one.txt",
        OFL,
    ),
    "black-ops-one": _font(
        "Black Ops One",
        "rugged military stencil block letters",
        "black-ops-one.ttf",
        "OFL-black-ops-one.txt",
        OFL,
    ),
    "racing-sans-one": _font(
        "Racing Sans One",
        "fast slanted sports sans",
        "racing-sans-one.ttf",
        "OFL-racing-sans-one.txt",
        OFL,
    ),
    "teko-bold": _font(
        "Teko Bold",
        "tall squared condensed sports sans (jersey numbers)",
        "teko-bold.ttf",
        "OFL-teko-bold.txt",
        OFL,
    ),
    "bowlby-one-sc": _font(
        "Bowlby One Sc",
        "fat heavy athletic small caps",
        "bowlby-one-sc.ttf",
        "OFL-bowlby-one-sc.txt",
        OFL,
    ),
    "playfair-display-black": _font(
        "Playfair Display Black",
        "very bold high-contrast serif (bold elegant names)",
        "playfair-display-black.ttf",
        "OFL-playfair-display-black.txt",
        OFL,
    ),
    "playfair-display-bold-italic": _font(
        "Playfair Display Bold Italic",
        "bold italic high-contrast serif",
        "playfair-display-bold-italic.ttf",
        "OFL-playfair-display-bold-italic.txt",
        OFL,
    ),
    "dm-serif-display": _font(
        "Dm Serif Display",
        "bold display serif with sharp contrast",
        "dm-serif-display.ttf",
        "OFL-dm-serif-display.txt",
        OFL,
    ),
    "dm-serif-display-italic": _font(
        "Dm Serif Display Italic",
        "bold display serif italic",
        "dm-serif-display-italic.ttf",
        "OFL-dm-serif-display-italic.txt",
        OFL,
    ),
    "abril-fatface": _font(
        "Abril Fatface",
        "ultra-heavy didone serif (poster titles)",
        "abril-fatface.ttf",
        "OFL-abril-fatface.txt",
        OFL,
    ),
    "libre-baskerville-bold": _font(
        "Libre Baskerville Bold",
        "bold classic book serif",
        "libre-baskerville-bold.ttf",
        "OFL-libre-baskerville-bold.txt",
        OFL,
    ),
    "averia-serif-bold": _font(
        "Averia Serif Bold",
        "soft rounded bold serif",
        "averia-serif-bold.ttf",
        "OFL-averia-serif-bold.txt",
        OFL,
    ),
    "rozha-one": _font(
        "Rozha One", "heavy high-contrast display serif", "rozha-one.ttf", "OFL-rozha-one.txt", OFL
    ),
    "pacifico": _font(
        "Pacifico", "bold rounded retro brush script", "pacifico.ttf", "OFL-pacifico.txt", OFL
    ),
    "lobster": _font(
        "Lobster", "bold connected retro script", "lobster.ttf", "OFL-lobster.txt", OFL
    ),
    "lobster-two-bold-italic": _font(
        "Lobster Two Bold Italic",
        "bold slanted connected script",
        "lobster-two-bold-italic.ttf",
        "OFL-lobster-two-bold-italic.txt",
        OFL,
    ),
    "kaushan-script": _font(
        "Kaushan Script",
        "energetic brush script",
        "kaushan-script.ttf",
        "OFL-kaushan-script.txt",
        OFL,
    ),
    "dancing-script-bold": _font(
        "Dancing Script Bold",
        "bold casual handwritten script",
        "dancing-script-bold.ttf",
        "OFL-dancing-script-bold.txt",
        OFL,
    ),
    "sacramento": _font(
        "Sacramento", "thin flowing monoline script", "sacramento.ttf", "OFL-sacramento.txt", OFL
    ),
    "allura": _font("Allura", "elegant formal script", "allura.ttf", "OFL-allura.txt", OFL),
    "alex-brush": _font(
        "Alex Brush", "flourished calligraphy script", "alex-brush.ttf", "OFL-alex-brush.txt", OFL
    ),
    "courgette": _font(
        "Courgette",
        "medium-weight friendly italic script",
        "courgette.ttf",
        "OFL-courgette.txt",
        OFL,
    ),
    "cookie": _font("Cookie", "soft retro brush script", "cookie.ttf", "OFL-cookie.txt", OFL),
    "parisienne": _font(
        "Parisienne", "light romantic calligraphy", "parisienne.ttf", "OFL-parisienne.txt", OFL
    ),
    "yellowtail": _font(
        "Yellowtail",
        "bold retro sign-painter script",
        "yellowtail.ttf",
        "APACHE-yellowtail.txt",
        APACHE,
    ),
    "satisfy": _font(
        "Satisfy", "smooth casual brush script", "satisfy.ttf", "APACHE-satisfy.txt", APACHE
    ),
    "berkshire-swash": _font(
        "Berkshire Swash",
        "bold swash serif script (holiday)",
        "berkshire-swash.ttf",
        "OFL-berkshire-swash.txt",
        OFL,
    ),
    "caveat-brush": _font(
        "Caveat Brush", "bold handwritten marker", "caveat-brush.ttf", "OFL-caveat-brush.txt", OFL
    ),
    "permanent-marker": _font(
        "Permanent Marker",
        "thick felt marker handwriting",
        "permanent-marker.ttf",
        "APACHE-permanent-marker.txt",
        APACHE,
    ),
    "patrick-hand": _font(
        "Patrick Hand", "neat friendly handwriting", "patrick-hand.ttf", "OFL-patrick-hand.txt", OFL
    ),
    "gochi-hand": _font(
        "Gochi Hand", "playful kid handwriting", "gochi-hand.ttf", "OFL-gochi-hand.txt", OFL
    ),
    "amatic-sc-bold": _font(
        "Amatic Sc Bold",
        "tall narrow hand-drawn caps",
        "amatic-sc-bold.ttf",
        "OFL-amatic-sc-bold.txt",
        OFL,
    ),
    "fredoka-bold": _font(
        "Fredoka Bold",
        "bold rounded friendly sans (cute)",
        "fredoka-bold.ttf",
        "OFL-fredoka-bold.txt",
        OFL,
    ),
    "baloo-2-extrabold": _font(
        "Baloo 2 Extrabold",
        "chubby rounded sans (kids, cute)",
        "baloo-2-extrabold.ttf",
        "OFL-baloo-2-extrabold.txt",
        OFL,
    ),
    "chewy": _font("Chewy", "bouncy cartoon letters", "chewy.ttf", "APACHE-chewy.txt", APACHE),
    "sniglet-extrabold": _font(
        "Sniglet Extrabold",
        "bubbly rounded heavy letters",
        "sniglet-extrabold.ttf",
        "OFL-sniglet-extrabold.txt",
        OFL,
    ),
    "lilita-one": _font(
        "Lilita One", "bold rounded display caps", "lilita-one.ttf", "OFL-lilita-one.txt", OFL
    ),
    "luckiest-guy": _font(
        "Luckiest Guy",
        "fat comic display caps",
        "luckiest-guy.ttf",
        "APACHE-luckiest-guy.txt",
        APACHE,
    ),
    "cinzel-decorative-bold": _font(
        "Cinzel Decorative Bold",
        "ornate classical caps",
        "cinzel-decorative-bold.ttf",
        "OFL-cinzel-decorative-bold.txt",
        OFL,
    ),
    "mountains-of-christmas-bold": _font(
        "Mountains Of Christmas Bold",
        "whimsical festive Christmas letters",
        "mountains-of-christmas-bold.ttf",
        "APACHE-mountains-of-christmas-bold.txt",
        APACHE,
    ),
    "unifraktur-cook": _font(
        "Unifraktur Cook",
        "blackletter gothic",
        "unifraktur-cook.ttf",
        "OFL-unifraktur-cook.txt",
        OFL,
    ),
    "rye": _font("Rye", "western saloon decorative letters", "rye.ttf", "OFL-rye.txt", OFL),
}


# Style families, so a font is only matched against lettering of its own kind.
STYLE_GROUPS: dict[str, str] = {
    "sport": "varsity, jersey, athletic block or condensed letters and numbers",
    "sans": "plain modern sans-serif",
    "serif": "upright serif (classic, bold or high-contrast)",
    "serif_italic": "slanted italic serif",
    "script": "connected cursive, calligraphy or brush script",
    "handwritten": "casual hand lettering or marker",
    "rounded": "chubby rounded, bubbly or cartoon letters",
    "display": "decorative display letters (slab, stencil, western, blackletter)",
    "festive": "whimsical holiday or ornamental letters",
}
_GROUPS: dict[str, tuple[str, ...]] = {
    "geist-regular": ("sans",),
    "cinzel-regular": ("serif",),
    "playfair-display-regular": ("serif",),
    "oswald-regular": ("sport", "sans"),
    "dancing-script-regular": ("script",),
    "graduate-regular": ("sport",),
    "alfa-slab-one-regular": ("display", "serif"),
    "bebas-neue-regular": ("sport", "sans"),
    "bungee-regular": ("sport", "display"),
    "great-vibes-regular": ("script",),
    "anton-regular": ("sport", "sans"),
    "saira-stencil-one": ("sport", "display"),
    "black-ops-one": ("sport", "display"),
    "racing-sans-one": ("sport",),
    "teko-bold": ("sport", "sans"),
    "bowlby-one-sc": ("sport", "display"),
    "playfair-display-black": ("serif",),
    "playfair-display-bold-italic": ("serif_italic",),
    "dm-serif-display": ("serif",),
    "dm-serif-display-italic": ("serif_italic",),
    "abril-fatface": ("serif", "display"),
    "libre-baskerville-bold": ("serif",),
    "averia-serif-bold": ("serif",),
    "rozha-one": ("serif",),
    "pacifico": ("script",),
    "lobster": ("script",),
    "lobster-two-bold-italic": ("script",),
    "kaushan-script": ("script", "handwritten"),
    "dancing-script-bold": ("script",),
    "sacramento": ("script",),
    "allura": ("script",),
    "alex-brush": ("script",),
    "courgette": ("script",),
    "cookie": ("script",),
    "parisienne": ("script",),
    "yellowtail": ("script",),
    "satisfy": ("script",),
    "berkshire-swash": ("script", "festive"),
    "caveat-brush": ("handwritten",),
    "permanent-marker": ("handwritten",),
    "patrick-hand": ("handwritten",),
    "gochi-hand": ("handwritten",),
    "amatic-sc-bold": ("handwritten",),
    "fredoka-bold": ("rounded",),
    "baloo-2-extrabold": ("rounded",),
    "chewy": ("rounded",),
    "sniglet-extrabold": ("rounded",),
    "lilita-one": ("rounded",),
    "luckiest-guy": ("rounded", "display"),
    "cinzel-decorative-bold": ("serif", "festive"),
    "mountains-of-christmas-bold": ("festive",),
    "unifraktur-cook": ("display",),
    "rye": ("display",),
}
for _font_id, _entry in APPROVED_FONTS.items():
    _entry["groups"] = _GROUPS.get(_font_id, ("sans",))


def fonts_in_groups(groups: list[str]) -> list[str]:
    """Approved fonts of any of the given style groups (all fonts when none match)."""
    wanted = {g for g in groups if g in STYLE_GROUPS}
    chosen = [k for k, v in APPROVED_FONTS.items() if wanted & set(v["groups"])]
    return chosen or list(APPROVED_FONTS)


def font_catalogue() -> list[dict[str, str]]:
    """Id, style and style groups of every approved font, for the planner to choose from."""
    return [
        {"id": key, "style": str(value["style"]), "groups": ",".join(value["groups"])}
        for key, value in APPROVED_FONTS.items()
    ]
