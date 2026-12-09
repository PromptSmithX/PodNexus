"use client";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { queries, type Schema } from "@/lib/api/queries";
import { useLocalCursor } from "@/lib/local-cursor";
import {
  Badge,
  Empty,
  ErrorState,
  ExternalLink,
  ImagePlaceholder,
  Loading,
  Pagination,
  SalesClaims,
  date,
  label,
  money,
  rating,
  value,
} from "./common";
import { Button } from "./ui/button";

export function Images({ id }: { id: string }) {
  const page = useLocalCursor();
  const result = useQuery({
    queryKey: ["images", id, page.cursor],
    queryFn: ({ signal }) =>
      queries.images(id, { cursor: page.cursor }, signal),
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
  return (
    <>
      <p className="notice mb-5">
        Ảnh hiển thị placeholder theo chính sách nguồn. Liên kết nguồn mở riêng;
        ứng dụng không tự tải ảnh từ website bên ngoài.
      </p>
      {result.data.items.length ? (
        <div className="products-grid">
          {result.data.items.map((image, i) => (
            <article
              className="panel space-y-3"
              key={image.id ?? `${image.source_url}-${i}`}
            >
              <ImagePlaceholder image={image} />
              <Badge status={image.data_origin} />
              <p>
                Vị trí: {value(image.position)} · Vai trò:{" "}
                {label(image.image_role)}
              </p>
              <p>
                {value(image.width)} × {value(image.height)} px
              </p>
              <Badge status={image.download_status} />
              <p>{value(image.alt_text)}</p>
              <p className="text-xs">{date(image.captured_at)}</p>
              <ExternalLink href={image.source_url}>
                Ảnh gốc tại nguồn
              </ExternalLink>
            </article>
          ))}
        </div>
      ) : (
        <Empty>Chưa thu thập metadata ảnh cho sản phẩm này.</Empty>
      )}
      <Pagination
        {...page}
        hasMore={result.data.has_more}
        nextCursor={result.data.next_cursor}
      />
    </>
  );
}
export function Personalization({ id }: { id: string }) {
  const result = useQuery({
    queryKey: ["personalization", id],
    queryFn: ({ signal }) => queries.personalization(id, signal),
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
  const schema = result.data.personalization;
  if (!schema)
    return (
      <Empty>
        Cá nhân hóa chưa quan sát. Có thể chạy fixture với mức thu thập
        personalization.
      </Empty>
    );
  const groups = new Map<string, Schema<"PersonalizationField">[]>();
  schema.fields?.forEach((field) => {
    const group = `${field.parent_group ?? "Chung"} · Lặp theo: ${field.repeat_by ?? "không lặp"}`;
    groups.set(group, [...(groups.get(group) ?? []), field]);
  });
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap gap-3">
        <Badge status={result.data.data_origin} />
        <Badge status={schema.coverage} />
        <span>Phiên bản: {value(result.data.version)}</span>
        <span>{date(result.data.captured_at)}</span>
      </div>
      <p className="text-sm">
        Có cá nhân hóa: {value(schema.has_personalization)} · Có live preview:{" "}
        {value(schema.has_live_preview)}
      </p>
      <p className="notice">Phạm vi chỉ phản ánh các nhánh đã quan sát.</p>
      {!groups.size && <Empty>Chưa quan sát trường cá nhân hóa.</Empty>}
      {[...groups.entries()].map(([group, fields]) => (
        <details className="panel" key={group} open>
          <summary className="cursor-pointer font-medium">{group}</summary>
          <div className="mt-4 space-y-4">
            {fields.map((field) => (
              <article
                className="rounded-md border border-neutral-200 p-4"
                key={field.key}
              >
                <h3 className="font-medium" lang="en">
                  {field.label_raw ?? field.key}
                </h3>
                <dl className="detail-list mt-3">
                  <dt>Khóa / loại</dt>
                  <dd>
                    {field.key} · {field.type}
                  </dd>
                  <dt>Bắt buộc</dt>
                  <dd>{value(field.required)}</dd>
                  <dt>Tùy chọn</dt>
                  <dd>
                    {field.options == null ? (
                      "chưa quan sát"
                    ) : (
                      <>
                        <span>{field.options.length} tùy chọn</span>
                        <ul className="mt-2 list-inside list-disc">
                          {field.options.map((option, i) => (
                            <li key={i} lang="en">
                              {typeof option === "object"
                                ? value(option.label_raw ?? option.value_raw)
                                : value(option)}
                            </li>
                          ))}
                        </ul>
                      </>
                    )}
                  </dd>
                  <dt>Phạm vi tùy chọn</dt>
                  <dd>{label(field.options_status)}</dd>
                  <dt>Giới hạn ký tự</dt>
                  <dd>{value(field.max_length)}</dd>
                  <dt>Ràng buộc</dt>
                  <dd>{value(field.constraints)}</dd>
                  <dt>Điều kiện hiển thị</dt>
                  <dd>{value(field.visible_when)}</dd>
                  <dt>Đường đã quan sát</dt>
                  <dd>{value(field.observed_in_path)}</dd>
                  <dt>Giá trị mặc định</dt>
                  <dd>{value(field.default_value)}</dd>
                </dl>
              </article>
            ))}
          </div>
        </details>
      ))}
      <section className="panel">
        <h3 className="section-title">Đường đã quan sát</h3>
        {schema.observed_paths?.length ? (
          <ul>
            {schema.observed_paths.map((path) => (
              <li key={path}>{path}</li>
            ))}
          </ul>
        ) : (
          <p>chưa quan sát</p>
        )}
        <h3 className="section-title mt-5">Nhánh chưa khám phá</h3>
        {schema.unexplored_paths?.length ? (
          <ul>
            {schema.unexplored_paths.map((path) => (
              <li key={path}>{path} — chưa quan sát</li>
            ))}
          </ul>
        ) : (
          <p>
            Không có nhánh chưa khám phá được ghi nhận; không khẳng định toàn bộ
            cấu hình đã được duyệt.
          </p>
        )}
      </section>
    </div>
  );
}
export function Evidence({
  id,
  field,
  clear,
}: {
  id: string;
  field: string;
  clear: () => void;
}) {
  const page = useLocalCursor();
  const result = useQuery({
    queryKey: ["evidence", id, field, page.cursor],
    queryFn: ({ signal }) =>
      queries.evidence(
        id,
        { cursor: page.cursor, field_path: field || undefined },
        signal,
      ),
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
  return (
    <>
      <div className="mb-4 flex items-center gap-3">
        <p className="text-sm">Trường: {field || "Tất cả"}</p>
        {field && (
          <Button variant="outline" onClick={clear}>
            Xem tất cả bằng chứng
          </Button>
        )}
      </div>
      {result.data.items.length ? (
        <div className="table-wrap">
          <table>
            <caption className="sr-only">Bằng chứng theo trường</caption>
            <thead>
              <tr>
                <th>Trường / nguồn</th>
                <th>Phương pháp / selector</th>
                <th>Thời gian / phiên bản</th>
                <th>Trích đoạn</th>
              </tr>
            </thead>
            <tbody>
              {result.data.items.map((item) => (
                <tr key={item.id}>
                  <td>
                    <p>{value(item.field_path)}</p>
                    <ExternalLink href={item.url}>Nguồn gốc</ExternalLink>
                    <p className="mt-2">
                      <Badge status={item.data_origin} />
                    </p>
                  </td>
                  <td>
                    <p>{item.method}</p>
                    <code>{value(item.selector_or_json_path)}</code>
                  </td>
                  <td>
                    {date(item.captured_at)}
                    <p>Parser: {item.parser_version}</p>
                  </td>
                  <td>
                    <pre className="max-h-56 overflow-auto whitespace-pre-wrap break-words font-sans">
                      {value(item.raw_excerpt)}
                    </pre>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty>Chưa có bằng chứng{field ? ` cho trường ${field}` : ""}.</Empty>
      )}
      <Pagination
        {...page}
        hasMore={result.data.has_more}
        nextCursor={result.data.next_cursor}
      />
    </>
  );
}
function PriceHistory({ items }: { items: Schema<"SnapshotItem">[] }) {
  const groups = new Map<string, Schema<"SnapshotItem">[]>();
  items.forEach((item) => {
    if (item.price != null && item.currency && item.captured_at) {
      const key = JSON.stringify([
        item.context_key,
        item.data_origin,
        item.currency,
      ]);
      groups.set(key, [...(groups.get(key) ?? []), item]);
    }
  });
  const series = [...groups.values()].find(
    (group) => new Set(group.map((p) => p.captured_at)).size >= 2,
  );
  if (!series)
    return (
      <p className="mb-4 text-sm text-neutral-500">
        Biểu đồ cần ít nhất hai mốc thời gian cùng bối cảnh, xuất xứ và tiền tệ.
      </p>
    );
  const points = [...series].sort(
    (a, b) => Date.parse(a.captured_at!) - Date.parse(b.captured_at!),
  );
  const prices = points.map((p) => Number(p.price));
  if (prices.some((p) => !Number.isFinite(p))) return null;
  const min = Math.min(...prices),
    max = Math.max(...prices);
  const start = Date.parse(points[0].captured_at!),
    end = Date.parse(points.at(-1)!.captured_at!);
  const coords = points
    .map(
      (p, i) =>
        `${20 + ((Date.parse(p.captured_at!) - start) / (end - start)) * 560},${140 - ((prices[i] - min) / (max - min || 1)) * 110}`,
    )
    .join(" ");
  return (
    <figure className="panel mb-5">
      <figcaption className="mb-2 text-sm">
        Giá {points[0].currency} · {points[0].context_key} ·{" "}
        {label(points[0].data_origin)}
      </figcaption>
      <svg
        viewBox="0 0 600 170"
        role="img"
        aria-label={`Giá từ ${money(points[0].price, points[0].currency)} đến ${money(points.at(-1)!.price, points[0].currency)}`}
        className="max-h-48 w-full"
      >
        <path d="M20 15V145H585" stroke="#d4d4d4" fill="none" />
        <polyline
          points={coords}
          stroke="#404040"
          fill="none"
          strokeWidth="2"
        />
      </svg>
      <p className="text-xs text-neutral-500">
        {date(points[0].captured_at)} → {date(points.at(-1)!.captured_at)} ·{" "}
        {money(String(min), points[0].currency)}–
        {money(String(max), points[0].currency)}
      </p>
    </figure>
  );
}
function SnapshotPage({ id, context }: { id: string; context: string }) {
  const page = useLocalCursor();
  const result = useQuery({
    queryKey: ["snapshots", id, context, page.cursor],
    queryFn: ({ signal }) =>
      queries.snapshots(
        id,
        { cursor: page.cursor, context_key: context || undefined },
        signal,
      ),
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
  return (
    <>
      {result.data.items.length ? (
        <>
          <PriceHistory items={result.data.items} />
          <div className="table-wrap">
            <table>
              <caption className="sr-only">Lịch sử tín hiệu thị trường</caption>
              <thead>
                <tr>
                  <th>Thời gian / xuất xứ</th>
                  <th>Bối cảnh</th>
                  <th>Giá / giá so sánh</th>
                  <th>Đánh giá</th>
                  <th>Claim / badge nguồn</th>
                </tr>
              </thead>
              <tbody>
                {result.data.items.map((snapshot) => (
                  <tr key={snapshot.id}>
                    <td>
                      {date(snapshot.captured_at)}
                      <p>
                        <Badge status={snapshot.data_origin} />
                      </p>
                    </td>
                    <td>
                      <code>{snapshot.context_key}</code>
                      <p>Variant: {value(snapshot.market_context?.variant)}</p>
                    </td>
                    <td>
                      {money(snapshot.price, snapshot.currency)}
                      <p>
                        {money(snapshot.compare_at_price, snapshot.currency)}
                      </p>
                      <p>Còn hàng: {value(snapshot.available)}</p>
                    </td>
                    <td>
                      {rating(snapshot.rating_value)} ·{" "}
                      {value(snapshot.review_count)} nhận xét
                      <p>Phạm vi: {snapshot.rating_scope}</p>
                      <p>Lượt đánh giá: {value(snapshot.rating_count)}</p>
                    </td>
                    <td>
                      <SalesClaims market={snapshot} />
                      {snapshot.badges?.map((badge) => (
                        <p key={badge} lang="en">
                          Badge nguồn: {badge}
                        </p>
                      ))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : (
        <Empty>Chưa có snapshot thị trường trong bối cảnh này.</Empty>
      )}
      <Pagination
        {...page}
        hasMore={result.data.has_more}
        nextCursor={result.data.next_cursor}
      />
    </>
  );
}
export function MarketHistory({ id }: { id: string }) {
  const [context, setContext] = useState("");
  return (
    <>
      <form
        className="mb-5 flex items-end gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          setContext(
            String(new FormData(event.currentTarget).get("context") ?? ""),
          );
        }}
      >
        <label className="field flex-1">
          <span>Lọc context_key chính xác</span>
          <input name="context" placeholder='["US","en-us","USD","unknown"]' />
        </label>
        <Button type="submit" variant="outline">
          Lọc bối cảnh
        </Button>
      </form>
      <SnapshotPage id={id} context={context} key={context} />
    </>
  );
}
