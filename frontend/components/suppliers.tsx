"use client";

import Link from "next/link";
import { SupplierSync } from "./supplier-sync";
import { useState } from "react";
import * as Tabs from "@radix-ui/react-tabs";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { phase2 } from "@/lib/api/phase2";
import type { Schema } from "@/lib/api/queries";
import { useUrlState } from "@/lib/url-state";
import { Badge, Empty, PageTitle, Pagination, date } from "./common";
import {
  AdminAction,
  FixtureBanner,
  MutationError,
  QueryContent,
  unknown,
} from "./phase2-common";
import { origins } from "./phase2-filters";
import { Button } from "./ui/button";
import { Modal } from "./ui/dialog";

export { SupplierDetail } from "./supplier-detail";
export { BlankDetailView } from "./blank-detail";

const supplierApprovals = ["candidate", "approved", "suspended"] as const;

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
              approval_status: form.get(
                "approval_status",
              ) as Schema<"SupplierApproval">,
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
                        <Link
                          className="text-link"
                          href={`/opportunities/${req.manifest_id}`}
                        >
                          {req.manifest_id}
                        </Link>
                      </td>
                      <td className="p-2">
                        <Badge status={req.data_origin} />
                      </td>
                      <td className="p-2">
                        <Badge status={req.status} />
                      </td>
                      <td className="p-2 text-xs">
                        {req.reason_codes.join(", ") || unknown}
                      </td>
                      <td className="p-2 text-xs">{date(req.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <Empty>Chưa có yêu cầu tìm nguồn phôi.</Empty>
          )}
          <Pagination
            hasMore={data.has_more}
            nextCursor={data.next_cursor}
            {...url}
          />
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
        <Tabs.List
          aria-label="Quản lý phôi"
          className="mb-5 flex flex-wrap gap-2 border-b pb-3"
        >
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
                            <Link
                              className="text-link"
                              href={`/suppliers/${sup.id}`}
                            >
                              {sup.name}
                            </Link>
                          </h2>
                          <Badge status={sup.approval_status} />
                        </div>
                        <p className="text-xs text-neutral-500">
                          Mã: {sup.code} · Tạo lúc: {date(sup.created_at)}
                        </p>
                        {sup.notes && <p className="text-sm">{sup.notes}</p>}
                        {sup.code.toLowerCase().includes("printify") && (
                          <SupplierSync id={sup.id} />
                        )}
                      </article>
                    ))}
                  </div>
                ) : (
                  <Empty>Chưa có nhà cung cấp nào.</Empty>
                )}
                <Pagination
                  hasMore={data.has_more}
                  nextCursor={data.next_cursor}
                  {...url}
                />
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
