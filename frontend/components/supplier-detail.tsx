"use client";

import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { phase2, type BlankQuery } from "@/lib/api/phase2";
import type { Schema } from "@/lib/api/queries";
import { useUrlState } from "@/lib/url-state";
import { Badge, Empty, PageTitle, Pagination, money } from "./common";
import { QueryContent, unknown } from "./phase2-common";
import { enumValue, UrlSelect, UrlText } from "./phase2-filters";
import { SupplierImport } from "./supplier-import";
import { SupplierSync } from "./supplier-sync";

const supplierApprovals = ["candidate", "approved", "suspended"] as const;
const availabilities = [
  "available",
  "limited",
  "unavailable",
  "unknown",
] as const;
const templateStatuses = [
  "verified",
  "unverified",
  "template_unknown",
] as const;

function BlankFilters() {
  return (
    <div className="panel grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <UrlText name="q" title="Tìm SKU / từ khóa" />
      <UrlText name="product_type" title="Loại sản phẩm" />
      <UrlText name="material" title="Chất liệu" />
      <UrlText name="shape" title="Hình dáng" />
      <UrlText name="market" title="Thị trường" />
      <UrlSelect
        name="approval_status"
        title="Phê duyệt"
        values={supplierApprovals}
      />
      <UrlSelect
        name="availability"
        title="Tình trạng kho"
        values={availabilities}
      />
      <UrlSelect
        name="template_status"
        title="Trạng thái template"
        values={templateStatuses}
      />
    </div>
  );
}

function BlanksTable({ items }: { items: Schema<"BlankItem">[] }) {
  return (
    <div className="overflow-x-auto panel">
      <table className="w-full text-left text-sm">
        <thead>
          <tr className="border-b">
            <th className="p-2">SKU / Biến thể</th>
            <th className="p-2">Loại / Chất liệu / Dáng</th>
            <th className="p-2">Thị trường / Giá</th>
            <th className="p-2">Trạng thái</th>
            <th className="p-2">Template & Geometry</th>
          </tr>
        </thead>
        <tbody>
          {items.map((blank) => {
            const hasUnknownTemplate =
              !blank.template_readiness.length ||
              blank.template_readiness.some(
                (t) => t.status === "template_unknown",
              );
            return (
              <tr key={blank.id} className="border-t align-top">
                <td className="p-2">
                  <Link
                    className="text-link font-medium"
                    href={`/blanks/${blank.id}`}
                  >
                    {blank.sku} · {blank.variant_key}
                  </Link>
                  <p className="text-xs text-neutral-500">
                    Rev {blank.revision ?? unknown}
                  </p>
                </td>
                <td className="p-2 text-xs">
                  {blank.spec?.product_type ?? unknown} ·{" "}
                  {blank.spec?.material ?? unknown} ·{" "}
                  {blank.spec?.shape ?? unknown}
                </td>
                <td className="p-2 text-xs">
                  {blank.spec?.market ?? unknown} ·{" "}
                  {money(blank.spec?.unit_cost, blank.spec?.currency)}
                </td>
                <td className="p-2 space-y-1">
                  <div>
                    <Badge status={blank.approval_status} />
                  </div>
                  <div>
                    <Badge status={blank.availability} />
                  </div>
                </td>
                <td className="p-2 space-y-1">
                  {blank.template_readiness.map((t) => (
                    <div
                      key={t.region_key}
                      className="flex items-center gap-2 text-xs"
                    >
                      <span>{t.region_key}</span>
                      <Badge status={t.status} />
                    </div>
                  ))}
                  {hasUnknownTemplate && (
                    <p className="text-xs text-amber-800">
                      Thiếu thông số geometry hoặc template chưa xác minh
                    </p>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function SupplierDetail({ id }: { id: string }) {
  const url = useUrlState();
  const client = useQueryClient();
  const supplier = useQuery({
    queryKey: ["master", "supplier", id],
    queryFn: ({ signal }) => phase2.suppliers({ limit: 100 }, signal),
  });
  const queryParams: BlankQuery = {
    cursor: url.cursor,
    product_type: url.params.get("product_type"),
    material: url.params.get("material"),
    shape: url.params.get("shape"),
    market: url.params.get("market"),
    approval_status: enumValue(
      url.params.get("approval_status"),
      supplierApprovals,
    ),
    availability: enumValue(url.params.get("availability"), availabilities),
    template_status: enumValue(
      url.params.get("template_status"),
      templateStatuses,
    ),
    q: url.params.get("q"),
  };

  const query = useQuery({
    queryKey: ["phase2", "blanks", id, queryParams],
    queryFn: ({ signal }) => phase2.blanks(id, queryParams, signal),
  });
  const refresh = () => void client.invalidateQueries({ queryKey: ["phase2"] });

  return (
    <div className="space-y-6">
      <PageTitle
        title="Danh sách phôi nhà cung cấp"
        description={`Nhà cung cấp ${id}`}
        action={
          <Link className="text-link text-sm" href="/suppliers">
            ← Quay lại nhà cung cấp
          </Link>
        }
      />
      {supplier.data?.items
        .find((s) => s.id === id)
        ?.code.toLowerCase()
        .includes("printify") && <SupplierSync id={id} />}
      <details>
        <summary>Nhập thủ công (tùy chọn)</summary>
        <SupplierImport supplierId={id} onCommitted={refresh} />
      </details>
      <BlankFilters />
      <QueryContent query={query}>
        {(data) => (
          <div className="space-y-4">
            {data.items.length ? (
              <BlanksTable items={data.items} />
            ) : (
              <Empty>Chưa có phôi phù hợp bộ lọc.</Empty>
            )}
            <Pagination
              hasMore={data.has_more}
              nextCursor={data.next_cursor}
              {...url}
            />
          </div>
        )}
      </QueryContent>
    </div>
  );
}
