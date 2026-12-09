"use client";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  activeRun,
  allPages,
  queries,
  type RunQuery,
  type Schema,
} from "@/lib/api/queries";
import { useUrlState } from "@/lib/url-state";
import {
  Badge,
  Empty,
  ErrorState,
  ExternalLink,
  Loading,
  PageTitle,
  Pagination,
  SelectFilter,
  date,
  label,
  originOptions,
  value,
} from "./common";
import { ConfirmAction, RunDialog } from "./run-actions";

const counterLabels: Record<keyof Schema<"RunCounters">, string> = {
  discovered: "Phát hiện",
  deduped: "Đã khử trùng",
  extracted: "Trích xuất",
  partial: "Một phần",
  failed: "Lỗi",
  blocked: "Bị chặn",
  queued: "Đang chờ",
  running: "Đang chạy",
  succeeded: "Thành công",
  canceled: "Đã hủy",
  retry_wait: "Chờ thử lại",
  images_downloaded: "Ảnh đã lưu",
};
export function Counters({ counters }: { counters: Schema<"RunCounters"> }) {
  return (
    <dl className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-3 xl:grid-cols-4">
      {Object.entries(counterLabels).map(([key, title]) => (
        <div key={key}>
          <dt className="text-neutral-500">{title}</dt>
          <dd className="mt-1 font-semibold">
            {counters[key as keyof typeof counters]}
          </dd>
        </div>
      ))}
    </dl>
  );
}
export function RunsTable({ runs }: { runs: Schema<"RunListItem">[] }) {
  const sources = useQuery({
    queryKey: ["source-options"],
    queryFn: ({ signal }) =>
      allPages((cursor) => queries.sources({ cursor, limit: 100 }, signal)),
    enabled: runs.length > 0,
  });
  const domains = new Map(
    sources.data?.map((source) => [source.id, source.domain]),
  );
  return runs.length ? (
    <>
      {sources.isError && (
        <ErrorState
          error={sources.error}
          retry={() => {
            void sources.refetch();
          }}
        />
      )}
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Lượt / nguồn</th>
              <th>Chế độ / trạng thái</th>
              <th>Thời gian</th>
              <th>Bộ đếm thực tế</th>
            </tr>
          </thead>
          <tbody>
            {runs.map((run) => (
              <tr key={run.id}>
                <td>
                  <Link
                    className="text-link font-medium"
                    href={`/crawl-runs/${run.id}`}
                    title={run.id}
                  >
                    {run.id.slice(0, 8)}
                  </Link>
                  <p className="mt-2">
                    Nguồn:{" "}
                    <Link
                      className="text-link"
                      href={`/sources/${run.source_id}`}
                      title={run.source_id}
                    >
                      {domains.get(run.source_id) ??
                        (sources.isPending
                          ? "Đang tải nguồn…"
                          : "Nguồn chưa khả dụng")}
                    </Link>
                  </p>
                  <p className="mt-2">Mức: {run.levels.join(", ")}</p>
                </td>
                <td>
                  <Badge status={run.status} />
                  <p className="my-2">
                    {run.mode === "fixture"
                      ? `fixture · ${value(run.fixture_set)}`
                      : "live"}
                  </p>
                  <Badge status={run.data_origin} />
                </td>
                <td>
                  <p>Tạo: {date(run.created_at)}</p>
                  <p>Bắt đầu: {date(run.started_at)}</p>
                  <p>Kết thúc: {date(run.finished_at)}</p>
                </td>
                <td className="min-w-64">
                  <Counters counters={run.counters} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  ) : (
    <Empty />
  );
}
export function Runs() {
  const url = useUrlState();
  const statuses: Schema<"RunState">[] = [
    "queued",
    "running",
    "succeeded",
    "partial",
    "failed",
    "blocked",
    "canceled",
  ];
  const origins: Schema<"DataOrigin">[] = [
    "fixture",
    "authorized_live",
    "authorized_import",
  ];
  const query: RunQuery = {
    cursor: url.cursor,
    source_id: url.params.get("source_id"),
    status: statuses.find((s) => s === url.params.get("status")),
    data_origin: origins.find((s) => s === url.params.get("data_origin")),
    mode:
      url.params.get("mode") === "fixture"
        ? "fixture"
        : url.params.get("mode") === "live"
          ? "live"
          : undefined,
  };
  const result = useQuery({
    queryKey: ["runs", query],
    queryFn: ({ signal }) => queries.runs(query, signal),
    refetchInterval: (q) =>
      q.state.data?.items.some((run) => activeRun(run.status)) ? 3000 : false,
  });
  return (
    <>
      <PageTitle
        title="Lượt thu thập"
        description="Theo dõi số job thực tế, lỗi trích xuất và các lượt fixture offline."
        action={<RunDialog />}
      />
      <div className="panel mb-5 grid gap-3 sm:grid-cols-3">
        <SelectFilter
          label="Trạng thái"
          value={query.status ?? ""}
          options={statuses.map((s) => [s, label(s)])}
          onChange={(status) => url.set({ status })}
        />
        <SelectFilter
          label="Xuất xứ dữ liệu"
          value={query.data_origin ?? ""}
          options={originOptions}
          onChange={(data_origin) => url.set({ data_origin })}
        />
        <SelectFilter
          label="Chế độ"
          value={query.mode ?? ""}
          options={[
            ["fixture", "Fixture offline"],
            ["live", "Live"],
          ]}
          onChange={(mode) => url.set({ mode })}
        />
      </div>
      {result.isPending ? (
        <Loading />
      ) : result.isError ? (
        <ErrorState
          error={result.error}
          retry={() => {
            void result.refetch();
          }}
        />
      ) : (
        <>
          <RunsTable runs={result.data.items} />
          <Pagination
            {...url}
            hasMore={result.data.has_more}
            nextCursor={result.data.next_cursor}
          />
        </>
      )}
    </>
  );
}
export function RunDetail({ id }: { id: string }) {
  const url = useUrlState();
  const sources = useQuery({
    queryKey: ["source-options"],
    queryFn: ({ signal }) =>
      allPages((cursor) => queries.sources({ cursor, limit: 100 }, signal)),
  });
  const result = useQuery({
    queryKey: ["run", id, url.cursor],
    queryFn: ({ signal }) => queries.run(id, { cursor: url.cursor }, signal),
    refetchInterval: (q) => (activeRun(q.state.data?.status) ? 3000 : false),
  });
  if (result.isPending) return <Loading />;
  if (result.isError)
    return (
      <ErrorState
        error={result.error}
        retry={() => {
          void result.refetch();
        }}
      />
    );
  const run = result.data;
  const sourceDomain = sources.data?.find(
    (source) => source.id === run.source_id,
  )?.domain;
  const jobs =
    url.params.get("errors") === "true"
      ? run.jobs.items.filter((j) => j.last_error)
      : run.jobs.items;
  const finished =
    run.counters.succeeded +
    run.counters.partial +
    run.counters.failed +
    run.counters.blocked +
    run.counters.canceled;
  return (
    <>
      <Link className="text-link mb-5 inline-block" href="/crawl-runs">
        ← Lượt thu thập
      </Link>
      <PageTitle
        title={`Lượt ${run.id}`}
        description={`Nguồn ${
          sourceDomain ??
          (sources.isPending ? "Đang tải nguồn…" : "Nguồn chưa khả dụng")
        } · ${run.levels.join(", ")} · ${run.mode}`}
        action={
          <ConfirmAction
            title="Hủy lượt thu thập"
            description="Dừng các job đang chờ và yêu cầu dừng an toàn các job đang chạy."
            action={() => queries.cancelRun(id)}
            disabled={!activeRun(run.status)}
          />
        }
      />
      <section className="panel mb-5 space-y-4">
        <div className="flex flex-wrap gap-3">
          <Badge status={run.status} />
          <Badge status={run.data_origin} />
          {run.mode === "fixture" && <p>Fixture: {value(run.fixture_set)}</p>}
        </div>
        <p className="text-sm">
          Bắt đầu: {date(run.started_at)} · Kết thúc: {date(run.finished_at)}
        </p>
        <p className="text-sm">
          Giới hạn: {run.limits.max_products} sản phẩm · {run.limits.max_pages}{" "}
          trang · Policy: {value(run.policy_version)}
        </p>
        <Counters counters={run.counters} />
        <p role="status" className="text-sm">
          {finished} job đã kết thúc /{" "}
          {run.total_jobs === null
            ? "Chưa biết tổng số job"
            : `${run.total_jobs} job`}
          {activeRun(run.status) && " · Đang cập nhật mỗi 3 giây…"}
        </p>
      </section>
      <section className="mb-5 space-y-2" aria-label="Lỗi của lượt thu thập">
        {run.errors.map((error, i) => (
          <div key={i} className="error-panel">
            <p>
              {error.code}: {error.message}
            </p>
            <p>{value(error.details)}</p>
          </div>
        ))}
      </section>
      <label className="mb-4 flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={url.params.get("errors") === "true"}
          onChange={(e) =>
            url.set({ errors: e.target.checked ? "true" : null }, false)
          }
        />
        Chỉ xem job có lỗi trên trang này
      </label>
      {jobs.length ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Job / mục tiêu</th>
                <th>Trạng thái / lần thử</th>
                <th>Lỗi</th>
                <th>Thao tác</th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => (
                <tr key={job.id}>
                  <td>
                    <p>{job.job_type}</p>
                    <p className="mt-2 text-xs">{job.id}</p>
                    <ExternalLink href={job.target_url}>
                      {job.target_url}
                    </ExternalLink>
                    <p className="mt-2">
                      <Badge status={job.data_origin} />
                    </p>
                  </td>
                  <td>
                    <Badge status={job.state} />
                    <p className="mt-2">
                      {job.attempt} / {job.max_attempts} lần
                    </p>
                    <p className="mt-2">Sẵn sàng: {date(job.available_at)}</p>
                  </td>
                  <td>
                    {job.last_error ? (
                      <>
                        <p>{job.last_error.code}</p>
                        <p>{job.last_error.message}</p>
                        <p>{value(job.last_error.details)}</p>
                      </>
                    ) : (
                      "Không ghi nhận lỗi"
                    )}
                  </td>
                  <td>
                    <ConfirmAction
                      title="Thử lại job"
                      description={`Xác nhận thử lại job ${job.id}. API sẽ kiểm tra quyền và giới hạn lần thử.`}
                      action={() => queries.retryJob(job.id)}
                      disabled={
                        !job.last_error?.retryable ||
                        job.attempt >= job.max_attempts ||
                        !["failed", "partial", "retry_wait"].includes(job.state)
                      }
                      disabledReason={
                        !job.last_error?.retryable
                          ? "Job không có lỗi được phép thử lại."
                          : job.attempt >= job.max_attempts
                            ? "Đã đạt giới hạn lần thử."
                            : undefined
                      }
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty>
          {url.params.get("errors") === "true"
            ? "Không có job có lỗi trên trang này."
            : "Chưa có job cho lượt này."}
        </Empty>
      )}
      <Pagination
        {...url}
        hasMore={run.jobs.has_more}
        nextCursor={run.jobs.next_cursor}
      />
    </>
  );
}
