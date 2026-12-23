/** Member slots: the buyer puts one member (a person or pet type) in each slot, then picks
 * that type's parts. Mirrors backend composer.py so the preview matches the exports. */
import type { Schema } from "@/lib/api/queries";

type Stack = Schema<"ArtworkStackV1">;
type Spec = Stack["layers"][number]["spec"];
export type Slot = NonNullable<Stack["slots"]>[number];
export type Rect = { x: number; y: number; w: number; h: number };

export const SLOT_ROLE = "member_slot";

/** A member type's base or part: shown only inside a slot, never on its own. */
export function isGroupSpec(spec: Spec): boolean {
  return (
    !!spec.group &&
    (spec.role === "base_character" || spec.role.startsWith("part_"))
  );
}

/** The member type shown in a slot ("" = the slot is off). */
export function slotGroup(choices: Record<string, string>, slot: Slot): string {
  return choices[slot.id] ?? slot.default_group;
}

/** The option of one of a member type's layers picked in a slot. */
export function memberChoice(
  choices: Record<string, string>,
  slotId: string,
  spec: Spec,
): string {
  return choices[`${slotId}/${spec.id}`] ?? spec.default ?? "";
}

/** One member type's layers, bottom to top. */
export function groupLayers(layers: Stack["layers"], group: string) {
  return layers
    .filter((l) => isGroupSpec(l.spec) && l.spec.group === group)
    .sort((a, b) => a.spec.order - b.spec.order);
}

/** The member's standard frame scaled into the slot: aspect kept, centred, bottom-aligned
 * (server: composer.place_in_slot). */
export function placeInSlot(frame: { w: number; h: number }, slot: Rect): Rect {
  const scale = Math.min(slot.w / frame.w, slot.h / frame.h);
  const w = Math.max(1, Math.round(frame.w * scale));
  const h = Math.max(1, Math.round(frame.h * scale));
  return {
    x: slot.x + Math.floor((slot.w - w) / 2),
    y: slot.y + slot.h - h,
    w,
    h,
  };
}

/** How many slots are on. */
export function enabledCount(
  slots: Slot[],
  choices: Record<string, string>,
): number {
  return slots.filter((s) => slotGroup(choices, s) !== "").length;
}

/** The choices after switching a slot on or off; never below the minimum members. */
export function toggleSlot(
  slots: Slot[],
  choices: Record<string, string>,
  slot: Slot,
  minMembers: number,
): Record<string, string> {
  if (slotGroup(choices, slot) !== "") {
    if (enabledCount(slots, choices) <= minMembers) return choices;
    return { ...choices, [slot.id]: "" };
  }
  return { ...choices, [slot.id]: slot.default_group };
}

export type MemberLayoutInput = {
  slotId: string;
  frameW: number;
  frameH: number;
  contentBox: Rect;
};

export type PlacedMember = {
  slotId: string;
  rect: Rect;
  z: number;
  nameAnchorX: number;
  nameAnchorY: number;
};

function round2(v: number): number {
  return Math.round(v * 100) / 100;
}

export function rowZOrder(indices: number[], baseZ: number): Map<number, number> {
  const n = indices.length;
  const mid = (n - 1) / 2;
  const ordered = Array.from({ length: n }, (_, i) => i).sort((a, b) => {
    const da = -Math.abs(a - mid);
    const db = -Math.abs(b - mid);
    return da !== db ? da - db : a - b;
  });
  const map = new Map<number, number>();
  ordered.forEach((pos, rank) => {
    map.set(indices[pos], baseZ + rank);
  });
  return map;
}

function placeRow(
  members: MemberLayoutInput[],
  indices: number[],
  region: Rect,
  floorY: number,
  scale: number,
  overlap: number,
  nameY: number,
  zMap: Map<number, number>,
): PlacedMember[] {
  if (indices.length === 0) return [];
  const n = indices.length;
  const widths = indices.map((i) => members[i].contentBox.w * scale);
  const avgW = widths.reduce((a, b) => a + b, 0) / n;
  const stepOverlap = n > 1 ? overlap * avgW : 0;
  const totalW = widths.reduce((a, b) => a + b, 0) - stepOverlap * (n - 1);
  let cursorX = region.x + (region.w - totalW) / 2;

  const placed: PlacedMember[] = [];
  for (const idx of indices) {
    const m = members[idx];
    const cw = m.contentBox.w * scale;
    const ch = m.contentBox.h * scale;
    const cxScaled = m.contentBox.x * scale;
    const cyScaled = m.contentBox.y * scale;

    const frameX = cursorX - cxScaled;
    const frameY = floorY - (cyScaled + ch);
    const frameW = m.frameW * scale;
    const frameH = m.frameH * scale;

    placed.push({
      slotId: m.slotId,
      rect: {
        x: round2(frameX),
        y: round2(frameY),
        w: round2(frameW),
        h: round2(frameH),
      },
      z: zMap.get(idx) ?? 0,
      nameAnchorX: round2(cursorX + cw / 2),
      nameAnchorY: round2(nameY),
    });
    cursorX += cw - stepOverlap;
  }
  return placed;
}

/** Deterministic auto-layout for 1..N enabled member slots inside `region`.
 * Mirrors backend `member_layout.layout_members`. */
export function layoutMembers(
  region: Rect,
  members: MemberLayoutInput[],
  options?: {
    overlap?: number;
    minScaleRatio?: number;
    gapName?: number;
    maxScale?: number;
    floorY?: number;
  },
): PlacedMember[] {
  const n = members.length;
  if (n === 0 || region.w <= 0 || region.h <= 0) return [];

  const overlap = options?.overlap ?? 0.18;
  const minScaleRatio = options?.minScaleRatio ?? 0.55;
  let nameBandH = options?.gapName ?? region.h * 0.12;
  nameBandH = Math.max(0, Math.min(region.h * 0.5, nameBandH));
  const availH = Math.max(1, region.h - nameBandH);
  const floorY = options?.floorY ?? region.y + availH;
  const nameY = floorY + nameBandH / 2;

  const contentWs = members.map((m) => Math.max(1, m.contentBox.w));
  const contentHs = members.map((m) => Math.max(1, m.contentBox.h));
  const maxW = Math.max(...contentWs);
  const maxH = Math.max(...contentHs);

  let oneScale = Math.min(region.w / maxW, availH / maxH);
  if (options?.maxScale !== undefined) {
    oneScale = Math.min(options.maxScale, oneScale);
  }

  const avgW = contentWs.reduce((a, b) => a + b, 0) / n;
  const totalW =
    contentWs.reduce((a, b) => a + b, 0) - overlap * (n - 1) * avgW;
  const fitW = region.w / Math.max(1, totalW);
  const fitH = availH / maxH;
  let scale = Math.min(fitW, fitH);
  if (options?.maxScale !== undefined) {
    scale = Math.min(options.maxScale, scale);
  }

  if (scale < minScaleRatio * oneScale && n >= 4) {
    const byHeight = Array.from({ length: n }, (_, i) => i).sort((a, b) =>
      contentHs[a] !== contentHs[b] ? contentHs[b] - contentHs[a] : a - b,
    );
    const backCount = Math.ceil(n / 2);
    const backSet = new Set(byHeight.slice(0, backCount));
    const backIndices = Array.from({ length: n }, (_, i) => i).filter((i) =>
      backSet.has(i),
    );
    const frontIndices = Array.from({ length: n }, (_, i) => i).filter(
      (i) => !backSet.has(i),
    );

    const rowFitW = (idxs: number[], sMult: number): number => {
      const ws = idxs.map((i) => contentWs[i] * sMult);
      const aw = ws.reduce((a, b) => a + b, 0) / idxs.length;
      const tw = ws.reduce((a, b) => a + b, 0) - overlap * (idxs.length - 1) * aw;
      return region.w / Math.max(1, tw);
    };

    let rowScale = Math.min(
      rowFitW(backIndices, 0.9),
      rowFitW(frontIndices, 1.0),
      availH / (maxH * 1.15),
    );
    if (options?.maxScale !== undefined) {
      rowScale = Math.min(options.maxScale, rowScale);
    }
    const backScale = rowScale * 0.9;
    const frontMaxH =
      Math.max(...frontIndices.map((i) => contentHs[i])) * rowScale;
    const backFloorY = floorY - 0.25 * frontMaxH;

    const zMap = new Map<number, number>();
    rowZOrder(backIndices, 0).forEach((z, idx) => zMap.set(idx, z));
    rowZOrder(frontIndices, backIndices.length).forEach((z, idx) =>
      zMap.set(idx, z),
    );

    const placedBack = placeRow(
      members,
      backIndices,
      region,
      backFloorY,
      backScale,
      overlap,
      nameY,
      zMap,
    );
    const placedFront = placeRow(
      members,
      frontIndices,
      region,
      floorY,
      rowScale,
      overlap,
      nameY,
      zMap,
    );
    const byId = new Map<string, PlacedMember>();
    for (const p of [...placedBack, ...placedFront]) {
      byId.set(p.slotId, p);
    }
    return members.map((m) => byId.get(m.slotId)!);
  }

  const allIndices = Array.from({ length: n }, (_, i) => i);
  const zMap = rowZOrder(allIndices, 0);
  return placeRow(
    members,
    allIndices,
    region,
    floorY,
    scale,
    overlap,
    nameY,
    zMap,
  );
}
