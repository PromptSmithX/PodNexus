"use client";

import type { Schema } from "@/lib/api/queries";
import { useUrlState } from "@/lib/url-state";
import { SelectFilter } from "./common";
import {
  matchStatuses,
  origins,
  pipelineStatuses,
  reviewStatuses,
  UrlSelect,
  UrlText,
} from "./phase2-filters";

export function IdeaFilters({
  suppliers,
}: {
  suppliers: Schema<"SupplierItem">[];
}) {
  const url = useUrlState();
  return (
    <div className="panel mb-5 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <UrlSelect
        name="pipeline_status"
        title="Tiến trình"
        values={pipelineStatuses}
        defaultValue="review_ready"
      />
      <UrlSelect
        name="review_status"
        title="Đánh giá"
        values={reviewStatuses}
        defaultValue="pending"
      />
      <UrlSelect name="data_origin" title="Nguồn dữ liệu" values={origins} />
      <UrlSelect name="match_status" title="Ghép phôi" values={matchStatuses} />
      <SelectFilter
        label="QA artwork"
        value={url.params.get("artwork_qa") ?? ""}
        onChange={(v) => url.set({ artwork_qa: v })}
        options={[
          ["pass", "Đạt"],
          ["warn", "Cảnh báo"],
          ["fail", "Lỗi"],
          ["unknown", "Chưa rõ"],
        ]}
      />
      <SelectFilter
        label="Gói Layra"
        value={url.params.get("layra_package") ?? ""}
        onChange={(v) => url.set({ layra_package: v })}
        options={[
          ["package_validated", "Đã xác thực"],
          ["draft", "Bản nháp"],
          ["none", "Chưa có gói khả dụng"],
        ]}
      />
      <SelectFilter
        label="Nhà cung cấp"
        value={url.params.get("supplier_id") ?? ""}
        onChange={(v) => url.set({ supplier_id: v })}
        options={suppliers.map((s) => [s.id, s.name])}
      />
      <UrlText name="product_type" title="Loại sản phẩm" />
      <UrlText name="niche" title="Niche" />
      <UrlText name="concept_family_id" title="Nhóm concept" />
      <UrlText name="created_from" title="Từ ngày" type="datetime-local" />
      <UrlText name="created_to" title="Đến ngày" type="datetime-local" />
      <UrlSelect
        name="sort"
        title="Sắp xếp"
        values={["score", "created_at"]}
        defaultValue="score"
      />
      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={url.params.get("include_rejected") === "true"}
          onChange={(e) =>
            url.set({ include_rejected: e.target.checked ? "true" : null })
          }
        />
        Bao gồm đã từ chối
      </label>
    </div>
  );
}
