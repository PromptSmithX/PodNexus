"use client";
import { useRef } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { master } from "@/lib/api/master";
import { phase2 } from "@/lib/api/phase2";
import { queries, type Schema } from "@/lib/api/queries";
import { Button } from "./ui/button";
import { MutationError, QueryContent } from "./phase2-common";

export function RunCenter() {
  const router = useRouter();
  const locked = useRef(false);
  const status = useQuery({
    queryKey: ["master", "status"],
    queryFn: ({ signal }) => master.status(signal),
  });
  const sources = useQuery({
    queryKey: ["master", "sources"],
    queryFn: ({ signal }) => queries.sources({ limit: 100 }, signal),
  });
  const suppliers = useQuery({
    queryKey: ["master", "suppliers"],
    queryFn: ({ signal }) => phase2.suppliers({ limit: 100 }, signal),
  });
  const run = useMutation({
    mutationFn: async (profile: "pilot" | "offline") => {
      if (!status.data || !sources.data || !suppliers.data)
        throw new Error("Chưa tải đủ cấu hình.");
      return master.run(
        {
          profile,
          pipeline: "layer_first",
          market_mode: "existing",
          mode: profile === "offline" ? "fixture" : "live",
          provider_profile: profile === "offline" ? "mock" : "configured",
          market_source_ids: sources.data.items
            .filter(
              (s) => profile === "offline" || s.access_status === "approved",
            )
            .map((s) => s.id),
          supplier_ids: suppliers.data.items
            .filter((s) =>
              profile === "offline"
                ? s.data_origin === "fixture"
                : s.code.toLowerCase().includes("printify"),
            )
            .map((s) => s.id),
          market: "US",
          target_ideas: 1,
          max_candidates: 10,
          max_images:
            profile === "offline" ? 4 : status.data.budgets.muse_max_per_run,
          max_muse_submissions:
            profile === "offline" ? 4 : status.data.budgets.muse_max_per_run,
          max_artwork_ideas: 1,
          max_cost_usd: status.data.budgets.gemini_run_usd,
          snapshot_cutoff: null,
          reuse_existing_crawl: true,
        },
        crypto.randomUUID(),
      );
    },
    onSuccess: (data) => router.push(`/development-runs/${data.id}`),
    onSettled: () => {
      locked.current = false;
    },
  });
  const start = (profile: "pilot" | "offline") => {
    if (locked.current) return;
    locked.current = true;
    run.mutate(profile);
  };
  const ready = !!sources.data && !!suppliers.data;
  return (
    <section className="panel space-y-3" aria-label="Run Center">
      <h2 className="font-semibold">Run Center</h2>
      <QueryContent query={status}>
        {(data) => {
          const offlineBlock = data.readiness.find(
            (r) => r.key === "offline_isolation" && r.ok === false,
          );
          return (
            <>
              <ul className="flex flex-wrap gap-3 text-sm">
                {data.readiness.map((r) => (
                  <li key={r.key}>
                    {r.ok === true ? "✓" : "!"} {r.message}
                    <p>{r.action}</p>
                  </li>
                ))}
                <li>
                  Layra:{" "}
                  {data.layra.exporter_ready
                    ? "Exporter sẵn sàng"
                    : "Exporter chưa sẵn sàng"}{" "}
                  · đang chờ import
                </li>
              </ul>
              <Button
                disabled={!data.can_run_pilot || !ready || run.isPending}
                onClick={() => start("pilot")}
              >
                Chạy end-to-end
              </Button>
              {!data.can_run_pilot && (
                <p role="status">
                  {data.run_disabled_reason ||
                    "Chưa đủ điều kiện chạy pilot. Kiểm tra Thiết lập & Kết nối."}
                </p>
              )}
              {!ready && <p>Chưa tải đủ nguồn dữ liệu và catalog.</p>}
              <Button
                variant="outline"
                disabled={!ready || run.isPending || !!offlineBlock}
                onClick={() => start("offline")}
              >
                Chạy offline (dữ liệu mẫu)
              </Button>
              {offlineBlock && (
                <p role="status">
                  {offlineBlock.message} {offlineBlock.action}
                </p>
              )}
              <p className="text-xs">Offline: FIXTURE · SYNTHETIC</p>
              <RunCenterAutomation />
            </>
          );
        }}
      </QueryContent>
      <MutationError error={run.error || sources.error || suppliers.error} />
    </section>
  );
}

export function RunCenterAutomation() {
  const client = useQueryClient();
  const schedule = useQuery({
    queryKey: ["master", "schedule"],
    queryFn: ({ signal }) => master.schedule(signal),
    retry: false,
  });
  const save = useMutation({
    mutationFn: (enabled: boolean) => {
      if (!schedule.data) throw new Error("Chưa tải được lịch tự động.");
      return master.setSchedule({ ...schedule.data, enabled });
    },
    onSuccess: (data) => client.setQueryData(["master", "schedule"], data),
  });
  return (
    <section className="space-y-2">
      <label className="flex gap-2">
        <input
          type="checkbox"
          disabled={!schedule.data || save.isPending}
          checked={schedule.data?.enabled ?? false}
          onChange={(e) => save.mutate(e.target.checked)}
        />
        Tự động hằng ngày
      </label>
      <p>Bật sau khi chạy thử live thành công</p>
      {schedule.data && (
        <p className="text-xs">
          Lịch: {schedule.data.cron} · {schedule.data.timezone} · Mục tiêu:{" "}
          {schedule.data.daily_idea_target} · Quota:{" "}
          {schedule.data.production_quota}
        </p>
      )}
      <MutationError error={save.error || schedule.error} />
    </section>
  );
}

export function RunCenterResume({ id }: { id: string }) {
  const client = useQueryClient();
  const resume = useMutation({
    mutationFn: () => master.resume(id),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["phase2"] }),
  });
  return (
    <div>
      <Button disabled={resume.isPending} onClick={() => resume.mutate()}>
        Thử lại các bước lỗi
      </Button>
      <MutationError error={resume.error} />
    </div>
  );
}

export function RunCenterArtworkCounters({
  counters,
}: {
  counters: Schema<"RunCountersV2">;
}) {
  const fields = [
    ["plans_created", "Plan đã tạo"],
    ["tasks_succeeded", "Task thành công"],
    ["tasks_failed", "Task lỗi"],
    ["tasks_blocked", "Task bị chặn"],
    ["muse_submissions", "Yêu cầu Muse"],
    ["packages_validated", "Gói đã xác thực"],
  ] as const;
  return (
    <dl className="grid gap-3 sm:grid-cols-3">
      {fields.map(([key, label]) => (
        <div className="panel" key={key}>
          <dt className="text-xs text-neutral-500">{label}</dt>
          <dd className="text-xl">{counters[key] ?? "Chưa rõ"}</dd>
        </div>
      ))}
    </dl>
  );
}
