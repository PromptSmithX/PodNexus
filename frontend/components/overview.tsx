"use client";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { activeRun, queries, type Schema } from "@/lib/api/queries";
import { useUrlState } from "@/lib/url-state";
import {
  Badge,
  Empty,
  ErrorState,
  Loading,
  PageTitle,
  date,
  value,
} from "./common";
import { Button } from "./ui/button";
import { Counters, RunsTable } from "./runs";
import { SourcesTable } from "./sources";
import { DevelopmentOverview } from "./development-overview";

function OriginMetrics({ group }: { group: Schema<"OriginSummary"> }) {
  const origin = `data_origin=${group.data_origin}`;
  const metrics = [
    ["Sản phẩm duy nhất", group.unique_products, `/products?${origin}`],
    [
      "Mới phát hiện trong khoảng",
      group.newly_discovered,
      `/products?${origin}&sort=first_seen_desc`,
    ],
    [
      "Chi tiết đầy đủ",
      group.detail_complete,
      `/products?${origin}&extraction_status=complete`,
    ],
    [
      "Chi tiết một phần",
      group.detail_partial,
      `/products?${origin}&extraction_status=partial`,
    ],
    [
      "Đã quan sát cá nhân hóa",
      group.personalization_observed,
      `/products?${origin}&has_personalization=true`,
    ],
    ["Job lỗi", group.jobs_failed, `/crawl-runs?${origin}&status=failed`],
    ["Job bị chặn", group.jobs_blocked, `/crawl-runs?${origin}&status=blocked`],
  ] as const;
  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-semibold">
          <Badge status={group.data_origin} />
        </h2>
        <p className="text-xs text-neutral-500">
          Cập nhật: {date(group.last_updated_at)}
        </p>
      </div>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-4">
        {metrics.map(([title, count, href]) => (
          <Link
            key={title}
            href={href}
            className="panel transition-colors hover:bg-neutral-50"
          >
            <p className="text-xs text-neutral-500">{title}</p>
            <p className="mt-3 text-3xl font-semibold">{count}</p>
            <p className="mt-3 text-xs text-neutral-500">Xem dữ liệu →</p>
          </Link>
        ))}
      </div>
      <div className="panel">
        <h3 className="section-title">Pipeline · số đếm thực tế</h3>
        <Counters counters={group.counters} />
      </div>
      {Object.keys(group.missing_fields).length > 0 && (
        <div className="notice">
          <h3 className="font-medium">Dữ liệu thiếu cần kiểm tra</h3>
          <ul className="mt-2 space-y-1">
            {Object.entries(group.missing_fields).map(([field, count]) => (
              <li key={field}>
                <Link
                  className="text-link"
                  href={`/products?${origin}&extraction_status=partial`}
                >
                  {field}: {count}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
export function Overview() {
  const url = useUrlState();
  const from = url.params.get("from_at") || undefined,
    to = url.params.get("to_at") || undefined;
  const result = useQuery({
    queryKey: ["summary", from, to],
    queryFn: ({ signal }) => queries.summary(from, to, signal),
    refetchInterval: (q) =>
      q.state.data?.recent_runs.some((run) => activeRun(run.status))
        ? 3000
        : false,
  });
  return (
    <>
      <PageTitle
        title="Tổng quan nghiên cứu"
        description="Số liệu từ API theo từng xuất xứ. Dữ liệu demo và dữ liệu được cấp phép được trình bày riêng."
      />
      <form
        className="panel mb-6 flex flex-wrap items-end gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          const start = String(data.get("from") ?? ""),
            end = String(data.get("to") ?? "");
          url.set({
            from_at: start ? `${start}T00:00:00+07:00` : null,
            to_at: end ? `${end}T23:59:59+07:00` : null,
          });
        }}
      >
        <label className="field">
          <span>Từ ngày (giờ Việt Nam)</span>
          <input name="from" type="date" defaultValue={from?.slice(0, 10)} />
        </label>
        <label className="field">
          <span>Đến ngày</span>
          <input name="to" type="date" defaultValue={to?.slice(0, 10)} />
        </label>
        <Button type="submit" variant="outline">
          Áp dụng khoảng
        </Button>
      </form>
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
        <div className="space-y-8">
          <p className="text-xs text-neutral-500">
            Khoảng thống kê:{" "}
            {!result.data.from_at && !result.data.to_at
              ? "Toàn bộ thời gian"
              : `${result.data.from_at ? date(result.data.from_at) : "Từ đầu"} → ${result.data.to_at ? date(result.data.to_at) : "Hiện tại"}`}
            . Liên kết “mới phát hiện” sắp xếp theo lần đầu; trang sản phẩm chưa
            hỗ trợ lọc khoảng ngày.
          </p>
          {result.data.by_origin.length ? (
            result.data.by_origin.map((group) => (
              <OriginMetrics key={group.data_origin} group={group} />
            ))
          ) : (
            <Empty />
          )}
          <section>
            <h2 className="section-title">Trạng thái nguồn</h2>
            <SourcesTable sources={result.data.sources} />
          </section>
          <section>
            <h2 className="section-title">Lượt thu thập gần đây</h2>
            <RunsTable runs={result.data.recent_runs} />
          </section>
          <section>
            <h2 className="section-title">Lỗi cần xử lý</h2>
            {result.data.errors.length ? (
              <div className="space-y-3">
                {result.data.errors.map((error, i) => (
                  <div className="error-panel" key={i}>
                    <p>
                      {error.code}: {error.message}
                    </p>
                    <p>{value(error.details)}</p>
                    <Link
                      href="/crawl-runs?status=failed"
                      className="text-link"
                    >
                      Kiểm tra lượt có lỗi
                    </Link>
                  </div>
                ))}
              </div>
            ) : (
              <p className="panel text-sm text-neutral-500">
                Không ghi nhận lỗi cần xử lý.
              </p>
            )}
          </section>
        </div>
      )}
      <DevelopmentOverview />
    </>
  );
}
