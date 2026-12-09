"use client";

import Link from "next/link";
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
        action={<CreateDevelopmentRun onCreated={() => void query.refetch()} />}
      />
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
      <QueryContent query={run}>
        {(data) => (
          <div className="space-y-5">
            <FixtureBanner origin={data.data_origin} />
            <Badge status={data.status} />
            <p>
              {date(data.created_at)} · {data.provider_profile} · Ngân sách USD{" "}
              {data.budget_usd}
            </p>
            <DevelopmentCounters counters={data.counters} />
            <p>
              Tổng công việc: chưa rõ · Không ước lượng phần trăm hoàn thành.
            </p>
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
