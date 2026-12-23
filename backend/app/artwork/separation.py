"""The fixed Muse separation edit: one element onto a flat key colour; code lifts it off."""

from app.artwork.contracts import ArtworkPlanV1

# Muse isolates one element of an option image onto a flat key colour; code lifts it off.
SEPARATE_PROMPT = (
    "Edit the reference image with one quick image edit: keep only the {element}, with its "
    "shape, colours and details unchanged, at about the same size and place; paint every "
    "other pixel a flat pure {key} background. A small shift or size change is fine (it is "
    "aligned afterwards), so do not use segmentation or other tools and do not install "
    "anything. No shadow, no outline, no new details, nothing else."
)
# Added to a separate task's prompt when it is drawn again: the last result either left the
# image unpainted, or redrew, moved or resized the element so it no longer matched.
SEPARATE_RETRY = (
    " A previous attempt failed: it either did not repaint the background, or it redrew, "
    "moved or resized the {element}. This time leave the {element} itself untouched (the "
    "same pixels, the same size, the same place as in the reference) and only repaint "
    "every other pixel flat pure {key}."
)
# Muse draws a separation again this many times before the option fails.
SEPARATE_ATTEMPTS = 3

# Key colours Muse can paint flat: (hex, name, hue in degrees).
SEPARATION_KEYS = (("#00FF00", "green", 120.0), ("#FF00FF", "magenta", 300.0))


def separation_key(plan: ArtworkPlanV1) -> tuple[str, str]:
    """The flat background an element is separated onto: the key colour whose hue is farthest
    from every (saturated) palette colour, so the art never contains the key."""
    import colorsys

    hues = []
    for color in plan.art_direction.palette:
        r, g, b = (int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))
        hue, sat, val = colorsys.rgb_to_hsv(r, g, b)
        if sat >= 0.25 and val >= 0.15:
            hues.append(hue * 360)

    def clearance(key_hue: float) -> float:
        return min((min(abs(key_hue - h), 360 - abs(key_hue - h)) for h in hues), default=360.0)

    best = max(SEPARATION_KEYS, key=lambda key: clearance(key[2]))
    return best[0], f"{best[0]} {best[1]}"
