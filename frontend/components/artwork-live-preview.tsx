"use client";
/* eslint-disable @next/next/no-img-element -- authenticated mockup blob */
import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { master } from "@/lib/api/master";
import type { Schema } from "@/lib/api/queries";
import { MutationError } from "./phase2-common";
import { Button } from "./ui/button";

type Stack = Schema<"ArtworkStackV1">;
type StackLayer = Schema<"ArtworkStackLayerV1">;
type Spec = StackLayer["spec"];

/** Every image the stack needs, decoded once: asset id -> bitmap. */
async function loadBitmaps(
  stack: Stack,
  signal: AbortSignal,
): Promise<Map<string, ImageBitmap>> {
  const ids = new Set<string>();
  for (const layer of stack.layers) {
    if (layer.asset_id) ids.add(layer.asset_id);
    for (const id of Object.values(layer.option_asset_ids ?? {})) ids.add(id);
  }
  const entries = await Promise.all(
    [...ids].map(async (id) => {
      const blob = await master.asset(id, signal);
      return [id, await createImageBitmap(blob)] as const;
    }),
  );
  return new Map(entries);
}

/** Approved fonts registered under their id, so canvas text matches the server. */
async function loadFonts(stack: Stack, signal: AbortSignal): Promise<string[]> {
  const loaded: string[] = [];
  for (const id of Object.keys(stack.fonts ?? {})) {
    const family = `pod-${id}`;
    if (![...document.fonts].some((f) => f.family === family)) {
      const data = await master.font(id, signal);
      const face = await new FontFace(family, data).load();
      document.fonts.add(face);
    }
    loaded.push(family);
  }
  return loaded;
}

function transformText(spec: Spec, text: string): string {
  if (spec.text_transform === "upper") return text.toUpperCase();
  if (spec.text_transform === "lower") return text.toLowerCase();
  return text;
}

type Warp = NonNullable<Spec["warp"]>;

/** Height of the bent text relative to the straight text (server: TextWarpV1.span). */
function warpSpan(warp: Warp): number {
  let top = Infinity;
  let bottom = -Infinity;
  for (let i = 0; i <= 40; i++) {
    const u = i / 20 - 1;
    top = Math.min(top, -0.5 + warp.top[0] * u + warp.top[1] * u * u);
    bottom = Math.max(
      bottom,
      0.5 + warp.bottom[0] * u + warp.bottom[1] * u * u,
    );
  }
  return bottom - top;
}

type Ink = { x: number; y: number; w: number; h: number };

/** The text set straight in a tile the size of its box, with the server's fitting rule:
 * the largest size (up to max_font_px) whose ink, outline and bend fit the box. */
/** Space between stacked lines, as a share of the font size (server: LINE_GAP). */
const LINE_GAP = 0.15;

/** The text as one line and every break at spaces into up to maxLines (server: line_splits). */
function lineSplits(text: string, maxLines: number): string[][] {
  const words = text.split(" ");
  const options: string[][] = [[text]];
  for (let i = 1; maxLines >= 2 && i < words.length; i++) {
    options.push([words.slice(0, i).join(" "), words.slice(i).join(" ")]);
  }
  for (let i = 1; maxLines >= 3 && i < words.length; i++) {
    for (let j = i + 1; j < words.length; j++) {
      options.push([
        words.slice(0, i).join(" "),
        words.slice(i, j).join(" "),
        words.slice(j).join(" "),
      ]);
    }
  }
  return options.filter((lines) => lines.every((line) => line.length > 0));
}

function straightTile(
  spec: Spec,
  text: string,
): { tile: HTMLCanvasElement; ink: Ink } | null {
  const box = spec.box;
  if (!box) return null;
  const tile = document.createElement("canvas");
  tile.width = box.w;
  tile.height = box.h;
  const ctx = tile.getContext("2d") as CanvasRenderingContext2D & {
    letterSpacing: string;
  };
  const family = `"pod-${spec.font_id}", serif`;
  const span = spec.warp ? warpSpan(spec.warp) : 1;
  const maxPx = spec.max_font_px ?? box.h;
  const setup = (size: number, lines: string[]) => {
    // Outlines keep their ratio to the letters when the text shrinks (server: at_size).
    const factor = size < maxPx ? size / maxPx : 1;
    const strokes = (spec.strokes ?? []).map((s) => ({
      color: s.color,
      width: Math.max(1, Math.round(s.width * factor)),
    }));
    const bold = Math.round((spec.letter_weight ?? 0) * size);
    const outline = strokes.reduce((sum, s) => sum + s.width, 0) + bold;
    ctx.font = `${size}px ${family}`;
    ctx.letterSpacing = `${(spec.letter_spacing ?? 0) * size}px`;
    const rows = lines.map((line) => {
      const m = ctx.measureText(line);
      return {
        line,
        m,
        w: m.actualBoundingBoxLeft + m.actualBoundingBoxRight + 2 * outline,
        h: m.actualBoundingBoxAscent + m.actualBoundingBoxDescent + 2 * outline,
      };
    });
    const gap = lines.length > 1 ? Math.round(LINE_GAP * size) : 0;
    return {
      rows,
      strokes,
      bold,
      outline,
      gap,
      w: Math.max(...rows.map((r) => r.w)),
      h: rows.reduce((sum, r) => sum + r.h, 0) + gap * (rows.length - 1),
    };
  };
  const fit = (lines: string[]) => {
    let lo = 0;
    let hi = Math.min(box.h, maxPx);
    while (lo < hi) {
      const mid = Math.ceil((lo + hi) / 2);
      const { w, h } = setup(mid, lines);
      if (w <= box.w && h * span <= box.h) lo = mid;
      else hi = mid - 1;
    }
    return lo;
  };
  // Of the ways to break the text, the largest letters; an extra line must buy >5%.
  let best = { size: fit([text]), lines: [text] };
  const maxLines = spec.max_lines ?? 1;
  if (maxLines > 1 && text.includes(" ")) {
    for (const lines of lineSplits(text, maxLines).slice(1)) {
      const size = fit(lines);
      const need = lines.length > best.lines.length ? 1.05 : 1;
      if (size > best.size * need) best = { size, lines };
    }
  }
  const layout = setup(Math.max(1, best.size), best.lines);
  const { strokes, bold, outline, gap, w, h } = layout;
  const fill = spec.color ?? "#000000";
  ctx.textBaseline = "alphabetic";
  ctx.lineJoin = "round";
  let top = (box.h - h) / 2;
  let left = box.w;
  for (const row of layout.rows) {
    const x0 =
      spec.align === "left"
        ? 0
        : spec.align === "right"
          ? box.w - row.w
          : (box.w - row.w) / 2;
    left = Math.min(left, x0);
    const x = x0 + outline + row.m.actualBoundingBoxLeft;
    const y = top + outline + row.m.actualBoundingBoxAscent;
    let cumulative = outline;
    for (const stroke of [...strokes].reverse()) {
      ctx.lineWidth = 2 * cumulative;
      ctx.strokeStyle = stroke.color;
      ctx.strokeText(row.line, x, y);
      cumulative -= stroke.width;
    }
    if (bold) {
      ctx.lineWidth = 2 * bold;
      ctx.strokeStyle = fill;
      ctx.strokeText(row.line, x, y);
    }
    ctx.fillStyle = fill;
    ctx.fillText(row.line, x, y);
    top += row.h + gap;
  }
  return { tile, ink: { x: left, y: (box.h - h) / 2, w, h } };
}

/** Bend the straight text into its warp, column by column (server: warp_tile). */
function bendTile(
  tile: HTMLCanvasElement,
  ink: Ink,
  warp: Warp,
): HTMLCanvasElement {
  const out = document.createElement("canvas");
  out.width = tile.width;
  out.height = tile.height;
  const ctx = out.getContext("2d")!;
  const half = Math.max(1, ink.w / 2);
  const cx = ink.x + ink.w / 2;
  const cy = ink.y + ink.h / 2;
  const columns: Array<[number, number, number]> = [];
  let minTop = Infinity;
  let maxBottom = -Infinity;
  for (let c = Math.floor(ink.x); c < Math.ceil(ink.x + ink.w); c++) {
    const u = Math.max(-1, Math.min(1, (c + 0.5 - cx) / half));
    const top = cy + ink.h * (-0.5 + warp.top[0] * u + warp.top[1] * u * u);
    const bottom =
      cy + ink.h * (0.5 + warp.bottom[0] * u + warp.bottom[1] * u * u);
    columns.push([c, top, bottom]);
    minTop = Math.min(minTop, top);
    maxBottom = Math.max(maxBottom, bottom);
  }
  const shift = (minTop + maxBottom) / 2 - cy;
  for (const [c, top, bottom] of columns) {
    ctx.drawImage(
      tile,
      c,
      ink.y,
      1,
      ink.h,
      c,
      top - shift,
      1,
      Math.max(1, bottom - top),
    );
  }
  return out;
}

const MIN_TEXT_CONTRAST = 3;
const MIN_OPAQUE_SHARE = 0.25;

function srgbLuminance(r: number, g: number, b: number): number {
  const lin = (v: number) =>
    v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

function hexLuminance(color: string): number {
  const v = (i: number) => parseInt(color.slice(i, i + 2), 16) / 255;
  return srgbLuminance(v(1), v(3), v(5));
}

function contrastRatio(a: number, b: number): number {
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

/** Median luminance of the art already drawn in the box; null when under 25% holds art
 * (server: composer.box_background). */
function boxBackground(
  ctx: CanvasRenderingContext2D,
  box: { x: number; y: number; w: number; h: number },
): number | null {
  const x = Math.max(0, Math.floor(box.x));
  const y = Math.max(0, Math.floor(box.y));
  const w = Math.min(ctx.canvas.width - x, Math.floor(box.w));
  const h = Math.min(ctx.canvas.height - y, Math.floor(box.h));
  if (w <= 0 || h <= 0) return null;
  let data: Uint8ClampedArray;
  try {
    data = ctx.getImageData(x, y, w, h).data;
  } catch {
    return null;
  }
  const lums: number[] = [];
  for (let i = 0; i < data.length; i += 4) {
    if (data[i + 3] >= 128) {
      lums.push(srgbLuminance(data[i] / 255, data[i + 1] / 255, data[i + 2] / 255));
    }
  }
  if (lums.length / (data.length / 4) < MIN_OPAQUE_SHARE) return null;
  lums.sort((p, q) => p - q);
  const mid = lums.length >> 1;
  return lums.length % 2 ? lums[mid] : (lums[mid - 1] + lums[mid]) / 2;
}

function hslToHex(h: number, s: number, l: number): string {
  const a = s * Math.min(l, 1 - l);
  const f = (n: number) => {
    const k = (n + h * 12) % 12;
    const c = l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1));
    return Math.round(c * 255)
      .toString(16)
      .padStart(2, "0")
      .toUpperCase();
  };
  return `#${f(0)}${f(8)}${f(4)}`;
}

/** The spec with a fill that reads on the art below (server: composer.readable_text_spec):
 * unchanged at contrast >= 3, else the fill's hue moved to the far side of the background,
 * else near-white / near-black. */
function readableSpec(spec: Spec, background: number | null): Spec {
  if (background === null || !spec.color) return spec;
  const colors = [spec.color, ...(spec.strokes ?? []).map((s) => s.color)];
  const best = Math.max(
    ...colors.filter(Boolean).map((c) => contrastRatio(hexLuminance(c), background)),
  );
  if (best >= MIN_TEXT_CONTRAST) return spec;
  const dark = background < 0.18;
  const v = (i: number) => parseInt(spec.color!.slice(i, i + 2), 16) / 255;
  const [r, g, b] = [v(1), v(3), v(5)];
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const l = (max + min) / 2;
  const d = max - min;
  const sat = d === 0 ? 0 : d / (1 - Math.abs(2 * l - 1));
  let hue = 0;
  if (d !== 0) {
    if (max === r) hue = (((g - b) / d) % 6 + 6) % 6;
    else if (max === g) hue = (b - r) / d + 2;
    else hue = (r - g) / d + 4;
    hue /= 6;
  }
  const tinted = hslToHex(hue, Math.min(sat, 0.5), dark ? 0.93 : 0.12);
  const color =
    contrastRatio(hexLuminance(tinted), background) >= MIN_TEXT_CONTRAST
      ? tinted
      : dark
        ? "#F8F5F0"
        : "#231A12";
  return { ...spec, color };
}

/** Live text drawn like the server's composer: fit, outline, weight, bend, then turn. */
function drawText(ctx: CanvasRenderingContext2D, plain: Spec, raw: string) {
  const box = plain.box;
  if (!box || !raw) return;
  const spec = readableSpec(plain, boxBackground(ctx, box));
  const straight = straightTile(spec, transformText(spec, raw));
  if (!straight) return;
  const tile = spec.warp
    ? bendTile(straight.tile, straight.ink, spec.warp)
    : straight.tile;
  ctx.save();
  ctx.translate(box.x + box.w / 2, box.y + box.h / 2);
  // Server rotation is counter-clockwise; canvas rotation is clockwise.
  if (spec.rotation) ctx.rotate((-spec.rotation * Math.PI) / 180);
  ctx.drawImage(tile, -box.w / 2, -box.h / 2);
  ctx.restore();
}

function drawDesign(
  canvas: HTMLCanvasElement,
  stack: Stack,
  bitmaps: Map<string, ImageBitmap>,
  choices: Record<string, string>,
  texts: Record<string, string>,
) {
  canvas.width = stack.canvas.width;
  canvas.height = stack.canvas.height;
  const ctx = canvas.getContext("2d")!;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  for (const layer of stack.layers) {
    const spec = layer.spec;
    if (spec.type === "text") {
      drawText(ctx, spec, texts[spec.id] ?? "");
      continue;
    }
    if (spec.type === "photo") continue;
    const id =
      spec.type === "choice"
        ? layer.option_asset_ids?.[choices[spec.id] ?? spec.default ?? ""]
        : layer.asset_id;
    const bitmap = id ? bitmaps.get(id) : undefined;
    if (!bitmap) continue;
    if (spec.framing === "box" && spec.box) {
      ctx.drawImage(bitmap, spec.box.x, spec.box.y, spec.box.w, spec.box.h);
    } else {
      ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    }
  }
}

export function ArtworkLivePreview({ id }: { id: string }) {
  const stack = useQuery({
    queryKey: ["master", "stack", id],
    queryFn: ({ signal }) => master.stack(id, signal),
  });
  const images = useQuery({
    queryKey: ["master", "stack-images", id, stack.data?.plan_id],
    queryFn: async ({ signal }) => {
      const [bitmaps] = await Promise.all([
        loadBitmaps(stack.data!, signal),
        loadFonts(stack.data!, signal),
      ]);
      return bitmaps;
    },
    enabled: !!stack.data,
    staleTime: Infinity,
  });
  const [choices, setChoices] = useState<Record<string, string>>({});
  const [texts, setTexts] = useState<Record<string, string> | null>(null);
  const [view, setView] = useState<"mockup" | "design">("mockup");
  const designRef = useRef<HTMLCanvasElement>(null);
  const mockupRef = useRef<HTMLImageElement>(null);
  const [request, setRequest] = useState<Schema<"ArtworkPreviewV1"> | null>(
    null,
  );
  const samples = useMemo(
    () =>
      Object.fromEntries(
        (stack.data?.layers ?? [])
          .filter((l) => l.spec.type === "text")
          .map((l) => [l.spec.id, l.sample_text ?? ""]),
      ),
    [stack.data],
  );
  const values = texts ?? samples;

  useEffect(() => {
    const data = stack.data;
    const bitmaps = images.data;
    const designCanvas = designRef.current;
    if (!data || !bitmaps || !designCanvas) return;
    drawDesign(designCanvas, data, bitmaps, choices, values);
  }, [stack.data, images.data, choices, values, view]);

  // The mockup is rendered by the server, exactly like the packaged mockups.
  useEffect(() => {
    const timer = setTimeout(
      () => setRequest({ choices, texts: values, photo: "none" }),
      300,
    );
    return () => clearTimeout(timer);
  }, [choices, values]);
  const mockup = useQuery({
    queryKey: ["master", "mockup", id, request],
    queryFn: ({ signal }) => master.mockup(id, request!, signal),
    enabled: !!request && !!stack.data?.mockup,
    placeholderData: (previous) => previous,
  });
  useEffect(() => {
    if (!mockup.data) return;
    const next = URL.createObjectURL(mockup.data);
    if (mockupRef.current) mockupRef.current.src = next;
    return () => URL.revokeObjectURL(next);
  }, [mockup.data, view]);

  if (!stack.data) {
    return (
      <section className="panel">
        <p>Đang tải các lớp…</p>
        <MutationError error={stack.error} />
      </section>
    );
  }
  const hasMockup = !!stack.data.mockup;
  const shown = hasMockup ? view : "design";
  return (
    <section className="panel space-y-3" aria-label="Xem trước trực tiếp">
      <h3 className="font-semibold">Xem trước trực tiếp</h3>
      <p className="text-xs">
        Trình duyệt xếp các lớp như trang bán hàng: chọn tuỳ chọn hoặc gõ chữ là
        đổi ngay.
      </p>
      {hasMockup && (
        <div role="tablist" aria-label="Chế độ xem" className="flex gap-2">
          <Button
            role="tab"
            aria-selected={shown === "mockup"}
            variant={shown === "mockup" ? undefined : "outline"}
            onClick={() => setView("mockup")}
          >
            Mockup
          </Button>
          <Button
            role="tab"
            aria-selected={shown === "design"}
            variant={shown === "design" ? undefined : "outline"}
            onClick={() => setView("design")}
          >
            Thiết kế
          </Button>
        </div>
      )}
      <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <div className="bg-neutral-100">
          <canvas
            ref={designRef}
            aria-label="Thiết kế ghép từ lớp"
            className={
              shown === "design" ? "h-auto w-full object-contain" : "hidden"
            }
          />
          <img
            ref={mockupRef}
            alt="Mockup sản phẩm"
            className={
              shown === "mockup" ? "h-auto w-full object-contain" : "hidden"
            }
          />
          {shown === "mockup" && mockup.isFetching && (
            <p role="status" className="text-xs">
              Đang dựng mockup…
            </p>
          )}
          {images.isLoading && <p role="status">Đang tải ảnh các lớp…</p>}
        </div>
        <div className="space-y-3">
          {stack.data.layers
            .filter((l) => l.spec.type === "choice")
            .map(({ spec }) => (
              <fieldset key={spec.id} className="space-y-1">
                <legend className="font-medium">{spec.label}</legend>
                <div className="flex flex-wrap gap-2">
                  {(spec.options ?? []).map((o) => {
                    const active =
                      (choices[spec.id] ?? spec.default ?? "") === o.key;
                    return (
                      <Button
                        key={o.key}
                        variant={active ? undefined : "outline"}
                        aria-pressed={active}
                        onClick={() =>
                          setChoices({ ...choices, [spec.id]: o.key })
                        }
                      >
                        {o.color_hex && (
                          <span
                            aria-hidden
                            className="mr-1 inline-block h-3 w-3 rounded-full border"
                            style={{ background: o.color_hex }}
                          />
                        )}
                        {o.label}
                      </Button>
                    );
                  })}
                </div>
              </fieldset>
            ))}
          {stack.data.layers
            .filter((l) => l.spec.type === "text")
            .map(({ spec }) => (
              <label key={spec.id} className="block">
                {spec.label}
                {spec.presets?.length ? (
                  // Phrases the buyer picks from instead of typing.
                  <select
                    className="field"
                    value={values[spec.id] ?? spec.presets[0]}
                    onChange={(e) =>
                      setTexts({ ...values, [spec.id]: e.target.value })
                    }
                  >
                    {spec.presets.map((phrase) => (
                      <option key={phrase} value={phrase}>
                        {phrase}
                      </option>
                    ))}
                  </select>
                ) : (
                  <>
                    <input
                      className="field"
                      maxLength={spec.max_length ?? undefined}
                      value={values[spec.id] ?? ""}
                      onChange={(e) =>
                        setTexts({ ...values, [spec.id]: e.target.value })
                      }
                    />
                    <span className="text-xs">
                      Tối đa {spec.max_length} ký tự
                    </span>
                  </>
                )}
              </label>
            ))}
          {!hasMockup && (
            <p className="text-xs">
              Chưa có mockup dạng lớp cho kế hoạch này (cần chạy lại để tạo).
            </p>
          )}
        </div>
      </div>
      <MutationError error={images.error} />
      <MutationError error={mockup.error} />
    </section>
  );
}
