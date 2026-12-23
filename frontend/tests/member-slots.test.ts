import { describe, expect, it } from "vitest";
import {
  enabledCount,
  memberChoice,
  placeInSlot,
  slotGroup,
  toggleSlot,
  type Slot,
} from "@/lib/member-slots";

const slots: Slot[] = [
  {
    id: "slot-1",
    label: "Member 1",
    default_group: "man",
    groups: ["man", "dog"],
  },
  {
    id: "slot-2",
    label: "Member 2",
    default_group: "woman",
    groups: ["woman", "dog"],
  },
];

describe("member slots", () => {
  it("scales a member frame into the slot keeping aspect, centred and bottom-aligned", () => {
    // 250x500 frame into a 400x500 slot at (50, 300): full height, centred, bottom 800.
    expect(
      placeInSlot({ w: 250, h: 500 }, { x: 50, y: 300, w: 400, h: 500 }),
    ).toEqual({
      x: 125,
      y: 300,
      w: 250,
      h: 500,
    });
    // A narrow slot is bounded by width and the figure sits on the slot's bottom.
    expect(
      placeInSlot({ w: 250, h: 500 }, { x: 0, y: 0, w: 100, h: 500 }),
    ).toEqual({
      x: 0,
      y: 300,
      w: 100,
      h: 200,
    });
  });

  it("falls back to the slot's default member type and the layer default", () => {
    expect(slotGroup({}, slots[0])).toBe("man");
    expect(slotGroup({ "slot-1": "dog" }, slots[0])).toBe("dog");
    expect(slotGroup({ "slot-1": "" }, slots[0])).toBe("");
    const spec = { id: "man-hair", default: "short" } as never;
    expect(memberChoice({}, "slot-1", spec)).toBe("short");
    expect(memberChoice({ "slot-1/man-hair": "long" }, "slot-1", spec)).toBe(
      "long",
    );
  });

  it("switches slots off and on but never below the minimum members", () => {
    const off = toggleSlot(slots, {}, slots[0], 1);
    expect(off).toEqual({ "slot-1": "" });
    expect(enabledCount(slots, off)).toBe(1);
    // The last member cannot be switched off.
    expect(toggleSlot(slots, off, slots[1], 1)).toBe(off);
    // Switching back on restores the slot's default member type.
    expect(toggleSlot(slots, off, slots[0], 1)).toEqual({ "slot-1": "man" });
  });
});
