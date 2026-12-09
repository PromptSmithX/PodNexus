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
import { PersonalizationTree } from "./personalization-tree";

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
export function Personalization({
  id,
  onField,
}: {
  id: string;
  onField?: (fieldPath: string) => void;
}) {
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
  return <PersonalizationTree data={result.data} onField={onField} />;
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
