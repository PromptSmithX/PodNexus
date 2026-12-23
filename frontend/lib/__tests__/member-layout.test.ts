import { describe, expect, it } from "vitest";
import cases from "../../../backend/tests/fixtures/member_layout_cases.json";
import { layoutMembers } from "../member-slots";

describe("layoutMembers parity", () => {
  it("matches backend layout_members within 1px on all fixture cases", () => {
    for (const c of cases) {
      const result = layoutMembers(
        c.region,
        c.members.map((m) => ({
          slotId: m.slot_id,
          frameW: m.frame_w,
          frameH: m.frame_h,
          contentBox: m.content_box,
        })),
        {
          gapName: c.gap_name,
          maxScale: (c as { max_scale?: number }).max_scale,
          floorY: (c as { floor_y?: number }).floor_y,
        },
      );
      expect(result).toHaveLength(c.expected.length);
      result.forEach((got, i) => {
        const exp = c.expected[i];
        expect(got.slotId).toBe(exp.slot_id);
        expect(got.z).toBe(exp.z);
        expect(Math.abs(got.rect.x - exp.rect.x)).toBeLessThanOrEqual(1);
        expect(Math.abs(got.rect.y - exp.rect.y)).toBeLessThanOrEqual(1);
        expect(Math.abs(got.rect.w - exp.rect.w)).toBeLessThanOrEqual(1);
        expect(Math.abs(got.rect.h - exp.rect.h)).toBeLessThanOrEqual(1);
        expect(Math.abs(got.nameAnchorX - exp.name_anchor_x)).toBeLessThanOrEqual(1);
        expect(Math.abs(got.nameAnchorY - exp.name_anchor_y)).toBeLessThanOrEqual(1);
      });
    }
  });
});
