"use client";

import Link from "next/link";
import {
  RunCenter,
  RunCenterResume,
  RunCenterArtworkCounters,
} from "./run-center";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { phase2 } from "@/lib/api/phase2";
import { activeRun } from "@/lib/api/queries";
import { useUrlState } from "@/lib/url-state";
import { Badge, date, Empty, PageTitle, Pagination, value } from "./common";
import { CreateDevelopmentRun } from "./development-run-form";
import { DevelopmentCounters, RunEventItem } from "./development-run-parts";
import {
  AdminAction,
  FixtureBanner,
  MutationError,
  QueryContent,
  unknown,
} from "./phase2-common";
import { Button } from "./ui/button";

export { DevelopmentCounters, StageRetry } from "./development-run-parts";
export { CreateDevelopmentRun } from "./development-run-form";

export function DevelopmentRuns() {
  const url = useUrlState();
  const query = useQuery({
    queryKey: ["phase2", "runs", url.cursor],
    queryFn: ({ signal }) => phase2.runs({ cursor: url.cursor }, signal),
    refetchInterval: (q) =>
      q.state.data?.items.some((r) => activeRun(r.status)) ? 3000 : false,
  });

  return (
    <>
      <PageTitle
        title="Tiến độ phát triển"
        description="Theo dõi lượt chạy, ngân sách và các bước bị chặn."
        action={
          <details>
            <summary>Tùy chọn lượt chạy cũ</summary>
            <CreateDevelopmentRun onCreated={() => void query.refetch()} />
          </details>
        }
      />
      <RunCenter />
      <QueryContent query={query}>
        {(data) => (
          <>
            {!data.items.length ? (
              <Empty>
                Chưa có lượt phát triển. Tạo lượt fixture để bắt đầu.
              </Empty>
            ) : (
              <div className="space-y-4">
                {data.items.map((run) => (
                  <article className="panel space-y-3" key={run.id}>
                    <FixtureBanner origin={run.data_origin} />
                    <Link
                      className="text-link"
                      href={`/development-runs/${run.id}`}
                    >
                      {run.id}
                    </Link>{" "}
                    <Badge status={run.status} />
                    <p>
                      {run.mode} · {run.provider_profile} ·{" "}
                      {date(run.created_at)} · Ngân sách USD {run.budget_usd}
                    </p>
                    <DevelopmentCounters counters={run.counters} />
                  </article>
                ))}
              </div>
            )}
            <Pagination
              hasMore={data.has_more}
              nextCursor={data.next_cursor}
              {...url}
            />
          </>
        )}
      </QueryContent>
    </>
  );
}

export function DevelopmentRunDetail({ id }: { id: string }) {
  const client = useQueryClient();
  const url = useUrlState();
  const run = useQuery({
    queryKey: ["phase2", "run", id],
    queryFn: ({ signal }) => phase2.run(id, signal),
    refetchInterval: (q) => (activeRun(q.state.data?.status) ? 3000 : false),
  });
  const events = useQuery({
    queryKey: ["phase2", "events", id, url.cursor],
    queryFn: ({ signal }) => phase2.events(id, { cursor: url.cursor }, signal),
    refetchInterval: activeRun(run.data?.status) ? 3000 : false,
  });
  const refresh = () => void client.invalidateQueries({ queryKey: ["phase2"] });
  const cancel = useMutation({
    mutationFn: () => phase2.cancelRun(id),
    onSuccess: refresh,
  });

  return (
    <>
      <PageTitle title="Chi tiết lượt phát triển" description={id} />
      <p className="mb-4 text-sm">
        <Link
          className="text-link"
          href={`/ideas?workflow_run_id=${encodeURIComponent(id)}&pipeline_status=&review_status=`}
        >
          Xem ý tưởng của lượt chạy
        </Link>{" "}
        · API chưa hỗ trợ lọc theo lượt; danh sách hiện có thể bao gồm ý tưởng
        từ lượt khác.
      </p>
      <QueryContent query={run}>
        {(data) => (
          <div className="space-y-5">
            <FixtureBanner origin={data.data_origin} />
            {data.mode === "live" && (
              <p role="status">LIVE · Dữ liệu được cho phép</p>
            )}
            {["failed", "blocked", "partial"].includes(data.status) && (
              <RunCenterResume id={id} />
            )}
            <Badge status={data.status} />
            <p>
              {date(data.created_at)} · {data.provider_profile} · Ngân sách USD{" "}
              {data.budget_usd}
            </p>
            <DevelopmentCounters counters={data.counters} />
            {data.params?.pipeline === "layer_first" && (
              <RunCenterArtworkCounters counters={data.counters} />
            )}
            <section className="panel space-y-2" aria-label="Chi phí lượt chạy">
              <h2 className="text-base font-semibold">
                Chi phí &amp; hình ảnh
              </h2>
              {data.spend ? (
                <p className="text-sm">
                  Đã dùng: USD {data.spend.consumed_usd} · Đã giữ chỗ: USD{" "}
                  {data.spend.reserved_usd} · Chưa rõ kết quả: USD{" "}
                  {data.spend.uncertain_usd} · Ảnh:{" "}
                  {data.spend.images_succeeded}/{data.spend.images_requested}
                </p>
              ) : (
                <p className="text-sm">Chi phí: {unknown}</p>
              )}
            </section>
            <section
              className="panel space-y-3"
              aria-label="Tiến trình từng bước"
            >
              <h2 className="text-base font-semibold">Tiến trình từng bước</h2>
              {data.stages && data.stages.length > 0 ? (
                <ol className="space-y-2 text-sm">
                  {data.stages.map((st) => {
                    const c = st.counts;
                    const total = c
                      ? (c.queued ?? 0) +
                        (c.running ?? 0) +
                        (c.retry_wait ?? 0) +
                        (c.succeeded ?? 0) +
                        (c.skipped ?? 0) +
                        (c.blocked ?? 0) +
                        (c.failed ?? 0) +
                        (c.canceled ?? 0) +
                        (c.ambiguous ?? 0)
                      : null;
                    return (
                      <li
                        key={st.stage}
                        className="flex flex-wrap items-center justify-between gap-2 border-b border-neutral-100 pb-2 last:border-b-0"
                      >
                        <div>
                          <span className="font-medium">{st.stage}</span> ·{" "}
                          <span>
                            Tổng: {total ?? unknown} · Xong: {c?.succeeded ?? 0}
                            {(c?.running ?? 0) > 0
                              ? ` · Đang chạy: ${c?.running}`
                              : ""}
                            {(c?.blocked ?? 0) > 0
                              ? ` · Bị chặn: ${c?.blocked}`
                              : ""}
                            {(c?.failed ?? 0) > 0
                              ? ` · Thất bại: ${c?.failed}`
                              : ""}
                            {(c?.ambiguous ?? 0) > 0
                              ? ` · Chưa rõ: ${c?.ambiguous}`
                              : ""}
                          </span>
                        </div>
                        <div className="text-xs text-neutral-500">
                          Bắt đầu:{" "}
                          {st.first_started_at
                            ? date(st.first_started_at)
                            : unknown}{" "}
                          · Xong:{" "}
                          {st.last_finished_at
                            ? date(st.last_finished_at)
                            : unknown}{" "}
                          · USD {st.consumed_usd}
                        </div>
                      </li>
                    );
                  })}
                </ol>
              ) : (
                <p className="text-sm">
                  Tổng công việc: {unknown} · Không ước lượng phần trăm hoàn
                  thành.
                </p>
              )}
            </section>
            {data.error && (
              <p role="alert" className="error-panel">
                {value(data.error)}
              </p>
            )}
            {activeRun(data.status) && (
              <AdminAction>
                <Button
                  variant="outline"
                  disabled={cancel.isPending}
                  onClick={() => cancel.mutate()}
                >
                  Hủy lượt
                </Button>
                <MutationError error={cancel.error} />
              </AdminAction>
            )}
          </div>
        )}
      </QueryContent>
      <h2 className="my-5 text-lg font-semibold">Các bước và nhật ký</h2>
      <QueryContent query={events}>
        {(data) => (
          <>
            {data.items.length ? (
              <ol className="space-y-3">
                {data.items.map((event) => (
                  <RunEventItem
                    key={event.id}
                    event={event}
                    onRetried={refresh}
                    stageSpend={
                      run.data?.stages?.find(
                        (stage) => stage.stage === event.stage,
                      )?.consumed_usd
                    }
                  />
                ))}
              </ol>
            ) : (
              <Empty>Chưa có sự kiện.</Empty>
            )}
            <Pagination
              hasMore={data.has_more}
              nextCursor={data.next_cursor}
              {...url}
            />
          </>
        )}
      </QueryContent>
    </>
  );
}
