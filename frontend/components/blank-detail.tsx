"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { phase2 } from "@/lib/api/phase2";
import { Badge, Empty, PageTitle, date, money } from "./common";
import { FixtureBanner, QueryContent, unknown } from "./phase2-common";
import { SupplierBlankMetadata } from "./supplier-sync";

export function BlankDetailView({ id }: { id: string }) {
  const query = useQuery({
    queryKey: ["phase2", "blank", id],
    queryFn: ({ signal }) => phase2.blank(id, signal),
  });

  return (
    <QueryContent query={query}>
      {(blank) => (
        <div className="space-y-6">
          <PageTitle
            title={`${blank.sku} · ${blank.variant_key}`}
            description={`Nhà cung cấp ${blank.supplier_code} · Rev ${blank.revision ?? unknown}`}
            action={
              <Link
                className="text-link text-sm"
                href={`/suppliers/${blank.supplier_id}`}
              >
                ← Danh sách phôi NCC
              </Link>
            }
          />
          <FixtureBanner origin={blank.data_origin} />
          <SupplierBlankMetadata blank={blank} />
          <div className="flex flex-wrap gap-2">
            <Badge status={blank.approval_status} />
            <Badge status={blank.availability} />
            {blank.template_readiness.map((t) => (
              <Badge key={t.region_key} status={t.status} />
            ))}
          </div>

          {blank.spec && (
            <section className="panel space-y-2 text-sm">
              <h2 className="text-lg font-semibold">
                Thông số phiên bản hiện tại
              </h2>
              <p>
                Loại: {blank.spec.product_type ?? unknown} · Chất liệu:{" "}
                {blank.spec.material ?? unknown} · Dáng:{" "}
                {blank.spec.shape ?? unknown} ({blank.spec.shape_mode})
              </p>
              <p>
                Thị trường: {blank.spec.market} · Giá phôi:{" "}
                {money(blank.spec.unit_cost, blank.spec.currency)} · Vận chuyển:{" "}
                {money(blank.spec.shipping_cost, blank.spec.currency)} · Lead
                time: {blank.spec.lead_time_days ?? unknown} ngày
              </p>
              <p>
                Kích thước (mm): W={blank.spec.dimensions_mm.width ?? unknown} ·
                H={blank.spec.dimensions_mm.height ?? unknown} · D=
                {blank.spec.dimensions_mm.diameter ?? unknown} · T=
                {blank.spec.dimensions_mm.thickness ?? unknown}
              </p>
              {blank.spec.tolerances && (
                <p>
                  Dung sai: {blank.spec.tolerances.size_mm ?? unknown} mm ·{" "}
                  {blank.spec.tolerances.notes ?? unknown}
                </p>
              )}
            </section>
          )}

          <section className="panel space-y-3">
            <h2 className="text-lg font-semibold">
              Lịch sử phiên bản ({blank.revisions.length})
            </h2>
            {blank.revisions.length ? (
              <div className="space-y-3">
                {blank.revisions.map((rev) => (
                  <article
                    key={rev.id}
                    className="rounded border p-3 space-y-2 text-sm"
                  >
                    <div className="flex flex-wrap justify-between gap-2">
                      <span className="font-semibold">
                        Revision {rev.revision}
                      </span>
                      <span className="text-xs text-neutral-500">
                        Hiệu lực: {date(rev.effective_at)} · Tạo:{" "}
                        {date(rev.created_at)}
                      </span>
                    </div>
                    <p className="text-xs text-neutral-500">
                      Hash: {rev.content_hash}
                    </p>
                    <div className="space-y-1">
                      <p className="text-xs font-medium">Templates:</p>
                      {rev.templates.length ? (
                        <ul className="space-y-1 text-xs">
                          {rev.templates.map((tpl) => (
                            <li
                              key={tpl.region_key}
                              className="flex flex-wrap items-center gap-2"
                            >
                              <span>{tpl.region_key}</span>
                              <Badge status={tpl.status} />
                              <span>
                                {tpl.geometry
                                  ? `${tpl.geometry.coordinate_system} (${tpl.geometry.canvas_w}×${tpl.geometry.canvas_h}, ${tpl.geometry.side})`
                                  : "Chưa có geometry"}
                              </span>
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <p className="text-xs text-amber-800">
                          Chưa có template vùng in.
                        </p>
                      )}
                    </div>
                  </article>
                ))}
              </div>
            ) : (
              <Empty>Chưa có lịch sử phiên bản.</Empty>
            )}
          </section>
        </div>
      )}
    </QueryContent>
  );
}
