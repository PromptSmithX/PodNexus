"use client";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { allPages, queries, type Schema } from "@/lib/api/queries";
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
  originOptions,
  CollectionTitle,
} from "./common";
export function Collections() {
  const url = useUrlState();
  const origins: Schema<"DataOrigin">[] = [
    "fixture",
    "authorized_live",
    "authorized_import",
  ];
  const origin = origins.find((o) => o === url.params.get("data_origin"));
  const source = url.params.get("source_id");
  const result = useQuery({
    queryKey: ["collections", source, origin, url.cursor],
    queryFn: ({ signal }) =>
      queries.collections(
        { source_id: source, data_origin: origin, cursor: url.cursor },
        signal,
      ),
  });
  const sources = useQuery({
    queryKey: ["source-options"],
    queryFn: ({ signal }) =>
      allPages((cursor) => queries.sources({ cursor, limit: 100 }, signal)),
  });
  return (
    <>
      <PageTitle
        title="Bộ sưu tập"
        description="Nhóm sản phẩm theo collection tại nguồn, tách riêng xuất xứ dữ liệu."
      />
      <div className="panel mb-5 grid gap-3 sm:grid-cols-2">
        <SelectFilter
          label="Nguồn"
          value={source ?? ""}
          options={sources.data?.map((s) => [s.id, s.domain]) ?? []}
          onChange={(source_id) => url.set({ source_id })}
        />
        <SelectFilter
          label="Xuất xứ dữ liệu"
          value={origin ?? ""}
          options={originOptions}
          onChange={(data_origin) => url.set({ data_origin })}
        />
      </div>
      {sources.isError && (
        <ErrorState
          error={sources.error}
          retry={() => {
            void sources.refetch();
          }}
        />
      )}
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
          {result.data.items.length ? (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Bộ sưu tập</th>
                    <th>Sản phẩm</th>
                    <th>Xuất xứ</th>
                    <th>Lần ghi nhận cuối</th>
                    <th>Nguồn</th>
                  </tr>
                </thead>
                <tbody>
                  {result.data.items.map((c) => (
                    <tr key={c.id}>
                      <td>
                        <Link
                          className="text-link font-medium"
                          href={`/products?collection_id=${c.id}&data_origin=${c.data_origin}`}
                        >
                          <CollectionTitle collection={c} />
                        </Link>
                      </td>
                      <td>
                        <Link
                          className="text-link"
                          href={`/products?collection_id=${c.id}&data_origin=${c.data_origin}`}
                        >
                          {c.product_count}
                        </Link>
                      </td>
                      <td>
                        <Badge status={c.data_origin} />
                      </td>
                      <td>{date(c.last_seen_at)}</td>
                      <td>
                        <ExternalLink href={c.canonical_url}>
                          Collection gốc
                        </ExternalLink>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <Empty />
          )}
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
