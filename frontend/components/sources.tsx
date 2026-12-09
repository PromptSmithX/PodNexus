"use client";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { queries, type Schema } from "@/lib/api/queries";
import { useUrlState } from "@/lib/url-state";
import {
  Badge,
  Empty,
  ErrorState,
  Loading,
  PageTitle,
  Pagination,
  date,
  value,
} from "./common";
import { RunDialog } from "./run-actions";

export function liveBlockedReason(source: Schema<"SourceListItem">) {
  if (source.access_status === "pending")
    return "Live bị khóa: nguồn đang chờ phê duyệt. Liên hệ quản trị để ghi nhận căn cứ và phạm vi quyền hợp lệ.";
  if (source.access_status === "revoked")
    return "Live bị khóa: quyền nguồn đã bị thu hồi. Liên hệ quản trị để kiểm tra quyền trước khi chạy lại.";
  if (source.expires_at && Date.parse(source.expires_at) <= Date.now())
    return "Live bị khóa: quyền đã hết hạn. Liên hệ quản trị để cập nhật căn cứ quyền.";
  if (!source.live_enabled)
    return "Live bị khóa trong cấu hình máy chủ. Quản trị cần xác nhận quyền và bật chế độ live trên máy chủ.";
  if (!source.permission_scope.levels?.length)
    return "Live bị khóa: chưa có mức thu thập nào được cấp phép.";
  return undefined;
}
export function SourceScope({ scope }: { scope: Schema<"PermissionScope"> }) {
  return (
    <div className="space-y-1 text-xs">
      <p>Mức: {scope.levels?.join(", ") || "Chưa cấp phép"}</p>
      <p>Lưu ảnh: {value(scope.images)}</p>
      <p>Lưu raw: {value(scope.raw_storage)}</p>
      <p>Screenshot: {value(scope.screenshots)}</p>
    </div>
  );
}
export function SourcesTable({
  sources,
  actions = false,
}: {
  sources: Schema<"SourceListItem">[];
  actions?: boolean;
}) {
  return sources.length ? (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Nguồn / trạng thái</th>
            <th>Phạm vi quyền</th>
            <th>Selector / thành công gần nhất</th>
            <th>Lỗi gần nhất</th>
            {actions && <th>Thu thập</th>}
          </tr>
        </thead>
        <tbody>
          {sources.map((source) => (
            <tr key={source.id}>
              <td>
                <Link
                  className="text-link font-medium"
                  href={`/sources/${source.id}`}
                >
                  {source.domain}
                </Link>
                <p className="my-2">
                  <Badge status={source.access_status} />
                </p>
                <p>Live: {source.live_enabled ? "Bật tại máy chủ" : "Tắt"}</p>
                <p>Hết hạn: {date(source.expires_at)}</p>
              </td>
              <td>
                <SourceScope scope={source.permission_scope} />
              </td>
              <td>
                <p>{value(source.selector_version)}</p>
                <p className="mt-2">{date(source.latest_success_at)}</p>
                {source.latest_run && (
                  <Link
                    className="text-link mt-2 inline-block"
                    href={`/crawl-runs/${source.latest_run.id}`}
                  >
                    Lượt gần nhất
                  </Link>
                )}
              </td>
              <td>
                {source.last_error ? (
                  <>
                    <p className="text-red-800">
                      {source.last_error.code}: {source.last_error.message}
                    </p>
                    <p>{value(source.last_error.details)}</p>
                  </>
                ) : (
                  "Không ghi nhận lỗi"
                )}
              </td>
              {actions && (
                <td className="min-w-52">
                  <RunDialog
                    source={source}
                    mode="live"
                    disabled={!!liveBlockedReason(source)}
                    disabledReason={liveBlockedReason(source)}
                  />
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  ) : (
    <Empty>
      Chưa có nguồn. Cần khởi tạo nguồn trên API trước khi tạo lượt fixture.
    </Empty>
  );
}
export function Sources() {
  const url = useUrlState();
  const result = useQuery({
    queryKey: ["sources", url.cursor],
    queryFn: ({ signal }) => queries.sources({ cursor: url.cursor }, signal),
  });
  return (
    <>
      <PageTitle
        title="Nguồn dữ liệu"
        description="Kiểm tra quyền thu thập, phạm vi lưu trữ và phiên bản selector trước khi chạy."
      />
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
          <SourcesTable sources={result.data.items} actions />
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
export function SourceDetail({ id }: { id: string }) {
  const result = useQuery({
    queryKey: ["source", id],
    queryFn: ({ signal }) => queries.source(id, signal),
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
  const source = result.data;
  return (
    <>
      <Link href="/sources" className="text-link mb-5 inline-block">
        ← Nguồn dữ liệu
      </Link>
      <PageTitle
        title={source.domain}
        description="Cấu hình và căn cứ quyền từ API; live luôn được kiểm tra lại tại máy chủ."
      />
      <SourcesTable sources={[source]} />
      <div className="mt-5 grid gap-5 xl:grid-cols-2">
        <section className="panel">
          <h2 className="section-title">Căn cứ & giới hạn</h2>
          <dl className="detail-list">
            <dt>Căn cứ quyền</dt>
            <dd>{value(source.permission_ref)}</dd>
            <dt>Người phê duyệt</dt>
            <dd>{value(source.approved_by)}</dd>
            <dt>Giới hạn tốc độ</dt>
            <dd>{value(source.rate_limit)}</dd>
            <dt>Chính sách lưu trữ</dt>
            <dd>{value(source.retention_policy)}</dd>
            <dt>Tạo / cập nhật</dt>
            <dd>
              {date(source.created_at)} / {date(source.updated_at)}
            </dd>
          </dl>
        </section>
        <section className="panel">
          <h2 className="section-title">Cấu hình nguồn</h2>
          <dl className="detail-list">
            <dt>Collection seed</dt>
            <dd>{value(source.config.seed_collection_urls)}</dd>
            <dt>Host cho phép</dt>
            <dd>{value(source.config.allowed_hosts)}</dd>
            <dt>CDN ảnh</dt>
            <dd>{value(source.config.image_cdn_hosts)}</dd>
            <dt>Deep crawl budget</dt>
            <dd>{value(source.config.deep_crawl_budget)}</dd>
            <dt>Lịch chạy (cron)</dt>
            <dd>
              {source.config.schedule ? (
                <code>{source.config.schedule}</code>
              ) : (
                value(null)
              )}
            </dd>
            <dt>Múi giờ</dt>
            <dd>{source.config.timezone}</dd>
            <dt>Trạng thái scheduler</dt>
            <dd className="text-xs text-neutral-600">
              Cấu hình tại máy chủ (API không trả về trạng thái bật/tắt).
            </dd>
          </dl>
        </section>
      </div>
      <p className="notice my-5">
        Chỉ xem cấu hình: API hiện chưa trả về quyền chỉnh sửa quản trị cho
        phiên này. Liên hệ quản trị để thay đổi cấu hình hoặc phạm vi quyền.
      </p>
      <div className="flex flex-wrap items-start gap-4">
        <RunDialog source={source} />
        <RunDialog
          source={source}
          mode="live"
          disabled={!!liveBlockedReason(source)}
          disabledReason={liveBlockedReason(source)}
        />
      </div>
    </>
  );
}
