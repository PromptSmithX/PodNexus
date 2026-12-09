"use client";

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { phase2 } from "@/lib/api/phase2";
import { allPages, queries, type Schema } from "@/lib/api/queries";
import { MutationError, QueryContent } from "./phase2-common";
import { Button } from "./ui/button";
import { Modal } from "./ui/dialog";

const numericLimits: [string, string, number, number][] = [
  ["target_ideas", "Ý tưởng mục tiêu", 1, 100],
  ["max_candidates", "Ứng viên tối đa", 1, 200],
  ["max_images", "Ảnh tối đa", 0, 400],
];

export function CreateDevelopmentRun({ onCreated }: { onCreated: () => void }) {
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<Schema<"WorkflowMode">>("fixture");
  const sources = useQuery({
    queryKey: ["phase2", "all-sources"],
    queryFn: () =>
      allPages((cursor) => queries.sources({ cursor, limit: 100 })),
    enabled: open,
  });
  const suppliers = useQuery({
    queryKey: ["phase2", "all-suppliers"],
    queryFn: () =>
      allPages((cursor) => phase2.suppliers({ cursor, limit: 100 })),
    enabled: open,
  });
  const create = useMutation({
    mutationFn: phase2.createRun,
    onSuccess: () => {
      setOpen(false);
      onCreated();
    },
  });

  return (
    <>
      <Button onClick={() => setOpen(true)}>Tạo lượt phát triển</Button>
      <Modal
        open={open}
        onOpenChange={setOpen}
        title="Tạo lượt phát triển"
        description="Chọn nguồn, catalog và giới hạn. Fixture dùng nhà cung cấp mock; live được máy chủ kiểm tra ngân sách."
      >
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            create.mutate({
              mode,
              provider_profile: form.get(
                "provider_profile",
              ) as Schema<"ProviderProfile">,
              market_source_ids: form.getAll("sources").map(String),
              supplier_ids: form.getAll("suppliers").map(String),
              market: String(form.get("market")),
              target_ideas: Number(form.get("target_ideas")),
              max_candidates: Number(form.get("max_candidates")),
              max_images: Number(form.get("max_images")),
              max_cost_usd: String(form.get("max_cost_usd")),
              snapshot_cutoff: null,
              reuse_existing_crawl: true,
            });
          }}
        >
          <label className="field">
            Chế độ
            <select
              value={mode}
              onChange={(e) =>
                setMode(e.target.value as Schema<"WorkflowMode">)
              }
            >
              <option value="fixture">Fixture</option>
              <option value="live">Live</option>
            </select>
          </label>
          <label className="field">
            Hồ sơ provider
            <select name="provider_profile">
              <option value="mock">Mock</option>
              {mode === "live" && (
                <option value="configured">Đã cấu hình</option>
              )}
            </select>
          </label>
          <QueryContent query={sources}>
            {(items) => (
              <fieldset>
                <legend>Nguồn thị trường</legend>
                {items.map((s) => (
                  <label className="block" key={s.id}>
                    <input type="checkbox" name="sources" value={s.id} />{" "}
                    {s.domain}
                  </label>
                ))}
              </fieldset>
            )}
          </QueryContent>
          <QueryContent query={suppliers}>
            {(items) => (
              <fieldset>
                <legend>Catalog nhà cung cấp</legend>
                {items
                  .filter((s) =>
                    mode === "fixture"
                      ? s.data_origin === "fixture"
                      : s.data_origin !== "fixture",
                  )
                  .map((s) => (
                    <label className="block" key={s.id}>
                      <input type="checkbox" name="suppliers" value={s.id} />{" "}
                      {s.name} · {s.approval_status}
                    </label>
                  ))}
              </fieldset>
            )}
          </QueryContent>
          <label className="field">
            Thị trường
            <input name="market" required />
          </label>
          {numericLimits.map(([name, title, min, max]) => (
            <label className="field" key={name}>
              {title}
              <input type="number" name={name} min={min} max={max} required />
            </label>
          ))}
          <label className="field">
            Ngân sách tối đa (USD)
            <input
              name="max_cost_usd"
              type="number"
              min="0"
              step="0.000001"
              required
            />
          </label>
          <MutationError error={create.error} />
          <Button
            type="submit"
            disabled={
              create.isPending || sources.isPending || suppliers.isPending
            }
          >
            Tạo lượt
          </Button>
        </form>
      </Modal>
    </>
  );
}
