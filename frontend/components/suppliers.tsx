"use client";

import Link from "next/link";
import { useState } from "react";
import * as Tabs from "@radix-ui/react-tabs";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { phase2, type BlankQuery } from "@/lib/api/phase2";
import type { Schema } from "@/lib/api/queries";
import { useUrlState } from "@/lib/url-state";
import { Badge, Empty, PageTitle, Pagination, date, money } from "./common";
import { AdminAction, FixtureBanner, MutationError, QueryContent, unknown } from "./phase2-common";
import { enumValue, origins, UrlSelect, UrlText } from "./phase2-filters";
import { SupplierImport } from "./supplier-import";
import { Button } from "./ui/button";
import { Modal } from "./ui/dialog";

const supplierApprovals = ["candidate", "approved", "suspended"] as const;
const availabilities = ["available", "limited", "unavailable", "unknown"] as const;
const templateStatuses = ["verified", "unverified", "template_unknown"] as const;

function CreateSupplierModal({ onCreated }: { onCreated: () => void }) {
  const [open, setOpen] = useState(false);
  const mutation = useMutation({
    mutationFn: (body: Schema<"SupplierCreate">) => phase2.createSupplier(body),
    onSuccess: () => {
      setOpen(false);
      onCreated();
    },
  });

  return (
    <AdminAction>
      <Button type="button" onClick={() => setOpen(true)}>
        Thêm nhà cung cấp
      </Button>
      <Modal
        open={open}
        onOpenChange={setOpen}
        title="Tạo nhà cung cấp"
        description="Thêm nhà cung cấp phôi mới. Dữ liệu thử nghiệm dùng nguồn fixture."
      >
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            mutation.mutate({
              code: String(form.get("code") ?? "").trim(),
              name: String(form.get("name") ?? "").trim(),
              approval_status: form.get("approval_status") as Schema<"SupplierApproval">,
              data_origin: form.get("data_origin") as Schema<"DataOrigin">,
              source_ref: String(form.get("source_ref") ?? "").trim() || null,
              notes: String(form.get("notes") ?? "").trim() || null,
            });
          }}
        >
          <label className="field">
            Mã nhà cung cấp
            <input name="code" required />
          </label>
          <label className="field">
            Tên nhà cung cấp
            <input name="name" required />
          </label>
          <label className="field">
            Trạng thái phê duyệt
            <select name="approval_status" defaultValue="candidate">
              {supplierApprovals.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Nguồn dữ liệu
            <select name="data_origin" defaultValue="fixture">
              {origins.map((o) => (
                <option key={o} value={o}>
                  {o}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Tham chiếu nguồn
            <input name="source_ref" />
          </label>
          <label className="field">
            Ghi chú
            <textarea name="notes" />
          </label>
          <MutationError error={mutation.error} />
          <Button type="submit" disabled={mutation.isPending}>
            Tạo nhà cung cấp
          </Button>
        </form>
      </Modal>
    </AdminAction>
  );
}

function SourcingRequestsTab() {
  const url = useUrlState();
  const query = useQuery({
    queryKey: ["phase2", "sourcing", url.cursor],
    queryFn: ({ signal }) => phase2.sourcing({ cursor: url.cursor }, signal),
  });

  return (
    <QueryContent query={query}>
      {(data) => (
        <div className="space-y-4">
          {data.items.length ? (
            <div className="overflow-x-auto panel">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="border-b">
                    <th className="p-2">Manifest</th>
                    <th className="p-2">Nguồn</th>
                    <th className="p-2">Trạng thái</th>
                    <th className="p-2">Lý do</th>
                    <th className="p-2">Tạo lúc</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((req) => (
                    <tr key={req.id} className="border-t">
                      <td className="p-2">
                        <Link className="text-link" href={`/opportunities/${req.manifest_id}`}>
                          {req.manifest_id}
                        </Link>
                      </td>
                      <td className="p-2">
                        <Badge status={req.data_origin} />
                      </td>
                      <td className="p-2">
                        <Badge status={req.status} />
                      </td>
                      <td className="p-2 text-xs">{req.reason_codes.join(", ") || unknown}</td>
                      <td className="p-2 text-xs">{date(req.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <Empty>Chưa có yêu cầu tìm nguồn phôi.</Empty>
          )}
          <Pagination hasMore={data.has_more} nextCursor={data.next_cursor} {...url} />
        </div>
      )}
    </QueryContent>
  );
}

export function Suppliers() {
  const url = useUrlState();
  const client = useQueryClient();
  const query = useQuery({
    queryKey: ["phase2", "suppliers", url.cursor],
    queryFn: ({ signal }) => phase2.suppliers({ cursor: url.cursor }, signal),
  });
  const refresh = () => void client.invalidateQueries({ queryKey: ["phase2"] });

  return (
    <>
      <PageTitle
        title="Catalog phôi & nhà cung cấp"
        description="Quản lý nhà cung cấp, nhập catalog phôi, xác minh template in và theo dõi yêu cầu tìm phôi."
        action={<CreateSupplierModal onCreated={refresh} />}
      />

      <Tabs.Root defaultValue="suppliers">
        <Tabs.List aria-label="Quản lý phôi" className="mb-5 flex flex-wrap gap-2 border-b pb-3">
          <Tabs.Trigger
            value="suppliers"
            className="rounded px-3 py-2 text-sm data-[state=active]:bg-neutral-900 data-[state=active]:text-white"
          >
            Nhà cung cấp
          </Tabs.Trigger>
          <Tabs.Trigger
            value="sourcing"
            className="rounded px-3 py-2 text-sm data-[state=active]:bg-neutral-900 data-[state=active]:text-white"
          >
            Yêu cầu tìm phôi
          </Tabs.Trigger>
        </Tabs.List>

        <Tabs.Content value="suppliers">
          <QueryContent query={query}>
            {(data) => (
              <div className="space-y-4">
                {data.items.length ? (
                  <div className="grid gap-4 md:grid-cols-2">
                    {data.items.map((sup) => (
                      <article key={sup.id} className="panel space-y-2">
                        <FixtureBanner origin={sup.data_origin} />
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <h2 className="font-semibold">
                            <Link className="text-link" href={`/suppliers/${sup.id}`}>
                              {sup.name}
                            </Link>
                          </h2>
                          <Badge status={sup.approval_status} />
                        </div>
                        <p className="text-xs text-neutral-500">
                          Mã: {sup.code} · Tạo lúc: {date(sup.created_at)}
                        </p>
                        {sup.notes && <p className="text-sm">{sup.notes}</p>}
                      </article>
                    ))}
                  </div>
                ) : (
                  <Empty>Chưa có nhà cung cấp nào.</Empty>
                )}
                <Pagination hasMore={data.has_more} nextCursor={data.next_cursor} {...url} />
              </div>
            )}
          </QueryContent>
        </Tabs.Content>

        <Tabs.Content value="sourcing">
          <SourcingRequestsTab />
        </Tabs.Content>
      </Tabs.Root>
    </>
  );
}

export function SupplierDetail({ id }: { id: string }) {
  const url = useUrlState();
  const client = useQueryClient();
  const queryParams: BlankQuery = {
    cursor: url.cursor,
    product_type: url.params.get("product_type"),
    material: url.params.get("material"),
    shape: url.params.get("shape"),
    market: url.params.get("market"),
    approval_status: enumValue(url.params.get("approval_status"), supplierApprovals),
    availability: enumValue(url.params.get("availability"), availabilities),
    template_status: enumValue(url.params.get("template_status"), templateStatuses),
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

      <SupplierImport supplierId={id} onCommitted={refresh} />

      <div className="panel grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <UrlText name="q" title="Tìm SKU / từ khóa" />
        <UrlText name="product_type" title="Loại sản phẩm" />
        <UrlText name="material" title="Chất liệu" />
        <UrlText name="shape" title="Hình dáng" />
        <UrlText name="market" title="Thị trường" />
        <UrlSelect name="approval_status" title="Phê duyệt" values={supplierApprovals} />
        <UrlSelect name="availability" title="Tình trạng kho" values={availabilities} />
        <UrlSelect name="template_status" title="Trạng thái template" values={templateStatuses} />
      </div>

      <QueryContent query={query}>
        {(data) => (
          <div className="space-y-4">
            {data.items.length ? (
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
                    {data.items.map((blank) => {
                      const hasUnknownTemplate =
                        !blank.template_readiness.length ||
                        blank.template_readiness.some((t) => t.status === "template_unknown");
                      return (
                        <tr key={blank.id} className="border-t align-top">
                          <td className="p-2">
                            <Link className="text-link font-medium" href={`/blanks/${blank.id}`}>
                              {blank.sku} · {blank.variant_key}
                            </Link>
                            <p className="text-xs text-neutral-500">Rev {blank.revision ?? unknown}</p>
                          </td>
                          <td className="p-2 text-xs">
                            {blank.spec?.product_type ?? unknown} · {blank.spec?.material ?? unknown} ·{" "}
                            {blank.spec?.shape ?? unknown}
                          </td>
                          <td className="p-2 text-xs">
                            {blank.spec?.market ?? unknown} · {money(blank.spec?.unit_cost, blank.spec?.currency)}
                          </td>
                          <td className="p-2 space-y-1">
                            <div><Badge status={blank.approval_status} /></div>
                            <div><Badge status={blank.availability} /></div>
                          </td>
                          <td className="p-2 space-y-1">
                            {blank.template_readiness.map((t) => (
                              <div key={t.region_key} className="flex items-center gap-2 text-xs">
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
            ) : (
              <Empty>Chưa có phôi phù hợp bộ lọc.</Empty>
            )}
            <Pagination hasMore={data.has_more} nextCursor={data.next_cursor} {...url} />
          </div>
        )}
      </QueryContent>
    </div>
  );
}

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
              <Link className="text-link text-sm" href={`/suppliers/${blank.supplier_id}`}>
                ← Danh sách phôi NCC
              </Link>
            }
          />
          <FixtureBanner origin={blank.data_origin} />
          <div className="flex flex-wrap gap-2">
            <Badge status={blank.approval_status} />
            <Badge status={blank.availability} />
            {blank.template_readiness.map((t) => (
              <Badge key={t.region_key} status={t.status} />
            ))}
          </div>

          {blank.spec && (
            <section className="panel space-y-2 text-sm">
              <h2 className="text-lg font-semibold">Thông số phiên bản hiện tại</h2>
              <p>
                Loại: {blank.spec.product_type ?? unknown} · Chất liệu: {blank.spec.material ?? unknown} · Dáng:{" "}
                {blank.spec.shape ?? unknown} ({blank.spec.shape_mode})
              </p>
              <p>
                Thị trường: {blank.spec.market} · Giá phôi: {money(blank.spec.unit_cost, blank.spec.currency)} · Vận
                chuyển: {money(blank.spec.shipping_cost, blank.spec.currency)} · Lead time:{" "}
                {blank.spec.lead_time_days ?? unknown} ngày
              </p>
              <p>
                Kích thước (mm): W={blank.spec.dimensions_mm.width ?? unknown} · H=
                {blank.spec.dimensions_mm.height ?? unknown} · D={blank.spec.dimensions_mm.diameter ?? unknown} · T=
                {blank.spec.dimensions_mm.thickness ?? unknown}
              </p>
              {blank.spec.tolerances && (
                <p>
                  Dung sai: {blank.spec.tolerances.size_mm ?? unknown} mm · {blank.spec.tolerances.notes ?? unknown}
                </p>
              )}
            </section>
          )}

          <section className="panel space-y-3">
            <h2 className="text-lg font-semibold">Lịch sử phiên bản ({blank.revisions.length})</h2>
            {blank.revisions.length ? (
              <div className="space-y-3">
                {blank.revisions.map((rev) => (
                  <article key={rev.id} className="rounded border p-3 space-y-2 text-sm">
                    <div className="flex flex-wrap justify-between gap-2">
                      <span className="font-semibold">Revision {rev.revision}</span>
                      <span className="text-xs text-neutral-500">
                        Hiệu lực: {date(rev.effective_at)} · Tạo: {date(rev.created_at)}
                      </span>
                    </div>
                    <p className="text-xs text-neutral-500">Hash: {rev.content_hash}</p>
                    <div className="space-y-1">
                      <p className="text-xs font-medium">Templates:</p>
                      {rev.templates.length ? (
                        <ul className="space-y-1 text-xs">
                          {rev.templates.map((tpl) => (
                            <li key={tpl.region_key} className="flex flex-wrap items-center gap-2">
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
                        <p className="text-xs text-amber-800">Chưa có template vùng in.</p>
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
