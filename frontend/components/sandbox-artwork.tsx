"use client";
/* eslint-disable @next/next/no-img-element -- authenticated preview blob */
import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { master } from "@/lib/api/master";
import type { Schema } from "@/lib/api/queries";
import { MutationError } from "./phase2-common";

export function ArtworkSandbox({
  id,
  plan,
}: {
  id: string;
  plan: Schema<"ArtworkPlanV1">;
}) {
  const [input, setInput] = useState<Schema<"ArtworkPreviewV1">>({
    choices: Object.fromEntries(
      plan.layers
        .filter((l) => l.type === "choice" && l.default)
        .map((l) => [l.id, l.default!]),
    ),
    texts: {},
    photo: "none",
  });
  const [debounced, setDebounced] = useState(input);
  const image = useRef<HTMLImageElement>(null);
  const invalid = plan.layers.some(
    (l) =>
      l.type === "text" &&
      (input.texts?.[l.id]?.length ?? 0) > (l.max_length ?? 0),
  );
  useEffect(() => {
    if (invalid) return;
    const timer = setTimeout(() => setDebounced(input), 350);
    return () => clearTimeout(timer);
  }, [input, invalid]);
  const preview = useQuery({
    queryKey: ["master", "preview", id, debounced],
    queryFn: ({ signal }) => master.preview(id, debounced, signal),
    enabled: !invalid,
  });
  useEffect(() => {
    if (!preview.data) return;
    const next = URL.createObjectURL(preview.data);
    if (image.current) image.current.src = next;
    return () => URL.revokeObjectURL(next);
  }, [preview.data]);
  return (
    <section className="panel space-y-3">
      <h3 className="font-semibold">Xem trước & Cá nhân hóa</h3>
      <p className="text-xs">Xem trước QA - không phải bản render Layra</p>
      {preview.data ? (
        <img
          ref={image}
          alt="Artwork ghép từ lớp thực tế"
          className="w-full object-contain"
        />
      ) : (
        <p>Chưa có bản xem trước.</p>
      )}
      {preview.isFetching && <p role="status">Đang dựng bản xem trước…</p>}
      {plan.layers
        .filter((l) => l.type === "choice")
        .map((l) => (
          <label key={l.id} className="block">
            {l.label}
            <select
              className="field"
              value={input.choices?.[l.id] ?? l.default ?? ""}
              onChange={(e) =>
                setInput({
                  ...input,
                  choices: { ...input.choices, [l.id]: e.target.value },
                })
              }
            >
              {(l.options ?? []).map((o) => (
                <option key={o.key} value={o.key}>
                  {o.label}
                </option>
              ))}
            </select>
          </label>
        ))}
      {plan.layers
        .filter((l) => l.type === "text")
        .map((l) => (
          <label key={l.id} className="block">
            {l.label}
            <input
              className="field"
              maxLength={l.max_length ?? undefined}
              value={input.texts?.[l.id] ?? ""}
              onChange={(e) =>
                setInput({
                  ...input,
                  texts: { ...input.texts, [l.id]: e.target.value },
                })
              }
            />
            <span className="text-xs">Tối đa {l.max_length} ký tự</span>
          </label>
        ))}
      {plan.layers.some((l) => l.type === "photo") && (
        <label className="block">
          Ảnh thử
          <select
            className="field"
            value={input.photo}
            onChange={(e) =>
              setInput({
                ...input,
                photo: e.target.value as "portrait" | "landscape" | "none",
              })
            }
          >
            <option value="none">Không ảnh</option>
            <option value="portrait">Ảnh dọc</option>
            <option value="landscape">Ảnh ngang</option>
          </select>
        </label>
      )}
      {invalid && <p role="alert">Vượt quá số ký tự cho phép.</p>}
      <MutationError error={preview.error} />
    </section>
  );
}
