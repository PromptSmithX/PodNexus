"use client";
import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { master } from "@/lib/api/master";
import type { Schema } from "@/lib/api/queries";
import { Badge, date } from "./common";
import { Button } from "./ui/button";
import { MutationError, QueryContent } from "./phase2-common";

export function SupplierSync({ id }: { id: string }) {
  const [now] = useState(() => Date.now());
  const history = useQuery({
    queryKey: ["master", "syncs", id],
    queryFn: ({ signal }) => master.syncs(id, signal),
    refetchInterval: (q) =>
      q.state.data?.some((s) => ["running", "queued"].includes(s.status))
        ? 3000
        : false,
  });
  const sync = useMutation({
    mutationFn: () => master.sync(id),
    onSuccess: () => void history.refetch(),
  });
  return (
    <section className="panel space-y-3">
      <h2 className="font-semibold">Đồng bộ catalog Printify</h2>
      <Button
        disabled={
          sync.isPending ||
          history.data?.some((s) => ["running", "queued"].includes(s.status))
        }
        onClick={() => sync.mutate()}
      >
        Đồng bộ ngay
      </Button>
      <MutationError error={sync.error} />
      <QueryContent query={history}>
        {(items) => (
          <>
            {items.length ? (
              <>
                <p>
                  Đồng bộ gần nhất:{" "}
                  {date(items[0].finished_at ?? items[0].created_at)}
                </p>
                <p>
                  Độ mới catalog:{" "}
                  {items[0].finished_at &&
                  now - Date.parse(items[0].finished_at) > 86400000
                    ? "Đã cũ (hơn 24 giờ)"
                    : items[0].status === "succeeded"
                      ? "Đã đồng bộ"
                      : "Chưa xác minh"}
                </p>
                <table className="w-full text-left text-sm">
                  <caption className="text-left">Lịch sử đồng bộ</caption>
                  <thead>
                    <tr>
                      <th>Thời gian</th>
                      <th>Trạng thái</th>
                      <th>Số liệu thực tế</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((s) => (
                      <tr key={s.id}>
                        <td>{date(s.created_at)}</td>
                        <td>
                          <Badge status={s.status} />
                        </td>
                        <td>
                          {Object.entries(s.counters ?? {}).map(
                            ([key, value]) => (
                              <p key={key}>
                                {key}: {String(value)}
                              </p>
                            ),
                          )}
                          {s.error && (
                            <p role="alert">
                              {typeof s.error.message === "string"
                                ? s.error.message
                                : "Đồng bộ bị chặn"}{" "}
                              {typeof s.error.action === "string"
                                ? s.error.action
                                : ""}
                            </p>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            ) : (
              <p>Chưa có lần đồng bộ; độ mới catalog chưa rõ.</p>
            )}
          </>
        )}
      </QueryContent>
    </section>
  );
}

// Wave A BlankDetail does not yet expose these persisted supplier fields.
// Read only explicitly present, validated values; template readiness is not physical verification.
export function SupplierBlankMetadata({ blank }: { blank: Schema<"BlankDetail"> }) {
  const geometry = "geometry_status" in blank && typeof blank.geometry_status === "string" && ["verified", "partial", "unknown"].includes(blank.geometry_status) ? blank.geometry_status : "unknown";
  const link = "product_url" in blank && typeof blank.product_url === "string" && /^https?:\/\//i.test(blank.product_url) ? blank.product_url : null;
  const verified = "url_kind" in blank && blank.url_kind === "product_detail";
  const candidate = "url_kind" in blank && blank.url_kind === "candidate_unverified";
  const ids = "external_ids" in blank && blank.external_ids && typeof blank.external_ids === "object" ? Object.entries(blank.external_ids).filter((entry): entry is [string, string] => typeof entry[1] === "string") : [];
  return <section className="panel space-y-2"><h2 className="font-semibold">Dữ liệu catalog nhà cung cấp</h2><p>geometry_status: {geometry}</p>{link ? <a className="text-link" target="_blank" rel="noopener noreferrer" href={link}>{verified ? "Link chi tiết đã xác minh" : candidate ? "Trang phôi trên Printify - chưa xác minh" : "Link catalog chung - chưa xác minh"}</a> : <p>Link sản phẩm: Chưa rõ · chưa xác minh</p>}<p>External IDs: {ids.length ? ids.map(([key, value]) => `${key}: ${value}`).join(" · ") : "Chưa rõ"}</p>{!("geometry_status" in blank) && <p className="text-xs">API chưa cung cấp trạng thái geometry và link catalog.</p>}</section>;
}
