"use client";
import type { Schema } from "@/lib/api/queries";

export function ZoneOverlay({
  layout,
  canvas,
}: {
  layout: Schema<"IdeaLayoutV1">;
  canvas?: { width: number; height: number };
}) {
  const width =
    layout.coordinate_system === "normalized_0_1" ? 1 : canvas?.width;
  const height =
    layout.coordinate_system === "normalized_0_1" ? 1 : canvas?.height;
  if (!width || !height)
    return (
      <p role="alert">
        Chưa có kích thước canvas để hiển thị vùng mm chính xác.
      </p>
    );
  return (
    <svg
      className="aspect-square w-full border bg-neutral-50"
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label="Sơ đồ các vùng bố cục"
    >
      <title>Vùng bố cục · {layout.coordinate_system}</title>
      {layout.zones.map((zone) => (
        <g key={zone.id}>
          <rect
            data-testid="layout-zone"
            x={zone.rect[0]}
            y={zone.rect[1]}
            width={zone.rect[2]}
            height={zone.rect[3]}
            fill="rgba(59,130,246,0.12)"
            stroke="#2563eb"
            strokeWidth={width / 250}
          />
          <text
            x={zone.rect[0] + width / 100}
            y={zone.rect[1] + height / 30}
            fontSize={width / 35}
          >
            {zone.id}
          </text>
        </g>
      ))}
    </svg>
  );
}
export function PersonalizationBlueprint({
  spec,
}: {
  spec: Schema<"ProductIdeaSpecV1">;
}) {
  return (
    <div className="space-y-4">
      <p className="rounded bg-amber-50 p-3">
        Bản thiết kế tĩnh, không phải preview
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead>
            <tr>
              {[
                "Field",
                "Type",
                "Required",
                "Limits",
                "Options",
                "Dependencies",
              ].map((v) => (
                <th className="p-2" key={v}>
                  {v}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {spec.personalization.fields.map((field) => (
              <tr className="border-t" key={field.key}>
                <td className="p-2">{field.key}</td>
                <td>{field.type}</td>
                <td>{field.required ? "Có" : "Không"}</td>
                <td>
                  {field.min ?? "Chưa rõ"}–{field.max ?? "Chưa rõ"}; độ dài{" "}
                  {field.max_length ?? "Chưa rõ"}
                </td>
                <td>
                  {field.options ? JSON.stringify(field.options) : "Chưa rõ"}
                </td>
                <td>
                  {field.visible_when
                    ? `${field.visible_when.field} ${field.visible_when.op} ${JSON.stringify(field.visible_when.value)}`
                    : "Không có"}
                  {field.repeat_by && ` · Lặp theo ${field.repeat_by}`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <h3 className="font-semibold">Cấu hình mẫu · defaults</h3>
      <pre className="panel overflow-auto">
        {JSON.stringify(spec.personalization.defaults, null, 2)}
      </pre>
      <h3 className="font-semibold">Quy tắc phụ thuộc</h3>
      <ul>
        {spec.personalization.dependencies.map((d, index) => (
          <li key={index}>
            {d.field} ← {d.visible_when.field} {d.visible_when.op}{" "}
            {JSON.stringify(d.visible_when.value)}
          </li>
        ))}
      </ul>
      <p>Tràn bố cục: {spec.personalization.overflow_policy}</p>
      {spec.layout.layout_variants.map((variant, i) => (
        <p key={i}>
          Số lượng {variant.count_range.join("–")}: {variant.strategy}
        </p>
      ))}
    </div>
  );
}
