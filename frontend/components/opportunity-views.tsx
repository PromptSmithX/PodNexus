"use client";

import Link from "next/link";
import type { Schema } from "@/lib/api/queries";
import { useUrlState } from "@/lib/url-state";
import {
  Badge,
  ExternalLink,
  ImagePlaceholder,
  SelectFilter,
  money,
  value,
} from "./common";
import { FixtureBanner, unknown } from "./phase2-common";
import { origins, translations, UrlSelect, UrlText } from "./phase2-filters";

const opportunityStatuses = ["scored", "insufficient_evidence"] as const;
const analysisStatuses = [
  "queued",
  "running",
  "succeeded",
  "failed",
  "invalid",
] as const;

export function MerchantClaimsList({
  claims,
}: {
  claims: Schema<"SalesSignal">[];
}) {
  if (!claims.length) {
    return (
      <p className="text-xs text-neutral-500">Merchant claim: {unknown}</p>
    );
  }
  return (
    <ul className="space-y-1 text-xs">
      {claims.map((claim, idx) => (
        <li
          key={`${claim.type}-${idx}`}
          className="rounded bg-neutral-50 px-2 py-1"
        >
          <span className="font-medium">Merchant claim</span>: {claim.raw_text}{" "}
          · phạm vi: {claim.scope || unknown}
          {claim.period_days != null ? ` · ${claim.period_days} ngày` : ""}
        </li>
      ))}
    </ul>
  );
}

export function OpportunityFilters({
  sources,
}: {
  sources: { id: string; domain: string }[];
}) {
  const url = useUrlState();
  return (
    <div className="panel mb-5 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <UrlSelect
        name="data_origin"
        title="Nguồn dữ liệu"
        values={origins}
        defaultValue="fixture"
      />
      <SelectFilter
        label="Nguồn thu thập"
        value={url.params.get("source_id") ?? ""}
        onChange={(v) => url.set({ source_id: v })}
        options={sources.map((s) => [s.id, s.domain])}
      />
      <UrlText name="market" title="Thị trường" />
      <UrlText name="product_type" title="Loại sản phẩm" />
      <UrlText name="material" title="Chất liệu" />
      <UrlSelect
        name="status"
        title="Trạng thái chấm điểm"
        values={opportunityStatuses}
      />
      <UrlSelect
        name="analysis_status"
        title="Trạng thái phân tích"
        values={analysisStatuses}
      />
      <SelectFilter
        label="Phôi hợp lệ"
        value={url.params.get("has_eligible_match") ?? ""}
        onChange={(v) => url.set({ has_eligible_match: v })}
        options={[
          ["true", "Đã có phôi phù hợp"],
          ["false", "Chưa có phôi phù hợp"],
        ]}
      />
      <UrlText
        name="min_coverage"
        title="Độ phủ tối thiểu (0–1)"
        type="number"
      />
      <UrlSelect
        name="sort"
        title="Sắp xếp"
        values={["score", "created_at"]}
        defaultValue="score"
      />
    </div>
  );
}

export function OpportunityCard({
  item,
}: {
  item: Schema<"OpportunityListItem">;
}) {
  return (
    <article className="panel space-y-3">
      <FixtureBanner origin={item.data_origin} />
      <ImagePlaceholder
        image={item.hero_image}
        title={item.title ?? "Sản phẩm"}
      />
      <h2 className="font-semibold">
        <Link className="text-link" href={`/opportunities/${item.id}`}>
          {item.title ?? "Sản phẩm chưa có tiêu đề"}
        </Link>
      </h2>
      <p className="text-xs">
        <ExternalLink href={item.source_url}>{item.source_domain}</ExternalLink>
      </p>
      <p className="text-sm">
        <span className="font-medium">Quan sát</span>:{" "}
        {money(item.latest_price, item.currency)} · Đánh giá:{" "}
        {item.review_count ?? unknown} (phạm vi: {item.rating_scope ?? unknown})
      </p>
      <MerchantClaimsList claims={item.merchant_claims} />
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span>Điểm: {item.score?.score ?? unknown}</span>
        <span>Độ phủ: {item.score?.coverage ?? unknown}</span>
        {item.score?.status === "insufficient_evidence" && (
          <Badge status="insufficient_evidence" />
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        <Badge status={item.analysis_status ?? "unknown"} />
        <Badge status={item.match_summary.best_status ?? "unknown"} />
        {item.match_summary.sourcing_required && (
          <Badge status="sourcing_required" />
        )}
      </div>
      <p className="text-xs text-neutral-500">
        {item.product_type ?? unknown} · {item.material ?? unknown} ·{" "}
        {item.shape ?? unknown}
      </p>
    </article>
  );
}

export function OpportunitiesTable({
  items,
}: {
  items: Schema<"OpportunityListItem">[];
}) {
  return (
    <div className="overflow-x-auto panel">
      <table className="w-full text-left text-sm">
        <thead>
          <tr className="border-b">
            <th className="p-2">Sản phẩm</th>
            <th className="p-2">Nguồn</th>
            <th className="p-2">Giá quan sát</th>
            <th className="p-2">Đánh giá / Claim</th>
            <th className="p-2">Điểm / Độ phủ</th>
            <th className="p-2">Phân tích</th>
            <th className="p-2">Ghép phôi</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={item.id} className="border-t align-top">
              <td className="p-2">
                <Link
                  className="text-link font-medium"
                  href={`/opportunities/${item.id}`}
                >
                  {item.title ?? "Sản phẩm chưa có tiêu đề"}
                </Link>
                <p className="text-xs text-neutral-500">
                  {translations[item.data_origin] ?? item.data_origin} ·{" "}
                  {value(item.product_type)}
                </p>
              </td>
              <td className="p-2 text-xs">
                <ExternalLink href={item.source_url}>
                  {item.source_domain}
                </ExternalLink>
              </td>
              <td className="p-2">{money(item.latest_price, item.currency)}</td>
              <td className="p-2 text-xs">
                <p>
                  {item.review_count ?? unknown} ({item.rating_scope ?? unknown}
                  )
                </p>
                <MerchantClaimsList claims={item.merchant_claims} />
              </td>
              <td className="p-2 text-xs">
                <p>
                  {item.score?.score ?? unknown} ·{" "}
                  {item.score?.coverage ?? unknown}
                </p>
                {item.score?.status === "insufficient_evidence" && (
                  <Badge status="insufficient_evidence" />
                )}
              </td>
              <td className="p-2">
                <Badge status={item.analysis_status ?? "unknown"} />
              </td>
              <td className="p-2">
                <Badge status={item.match_summary.best_status ?? "unknown"} />
                {item.match_summary.sourcing_required && (
                  <p className="mt-1 text-xs">Cần tìm phôi</p>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
