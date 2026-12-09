"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { phase2, type OpportunityQuery } from "@/lib/api/phase2";
import { useUrlState } from "@/lib/url-state";
import { Empty, PageTitle, Pagination } from "./common";
import {
  OpportunitiesTable,
  OpportunityCard,
  OpportunityFilters,
} from "./opportunity-views";
import { QueryContent, useSourceOptions } from "./phase2-common";
import { enumValue, origins } from "./phase2-filters";
import { Button } from "./ui/button";

const opportunityStatuses = ["scored", "insufficient_evidence"] as const;
const analysisStatuses = [
  "queued",
  "running",
  "succeeded",
  "failed",
  "invalid",
] as const;

export function Opportunities() {
  const url = useUrlState();
  const [view, setView] = useState<"grid" | "table">("grid");
  const sources = useSourceOptions();
  const hasMatchParam = url.params.get("has_eligible_match");
  const minCoverageParam = url.params.get("min_coverage");
  const parsedMinCoverage =
    minCoverageParam && Number.isFinite(Number(minCoverageParam))
      ? Number(minCoverageParam)
      : undefined;

  const queryParams: OpportunityQuery = {
    cursor: url.cursor,
    data_origin:
      enumValue(url.params.get("data_origin"), origins) ??
      (url.params.has("data_origin") ? undefined : "fixture"),
    source_id: url.params.get("source_id"),
    market: url.params.get("market"),
    product_type: url.params.get("product_type"),
    material: url.params.get("material"),
    status: enumValue(url.params.get("status"), opportunityStatuses),
    analysis_status: enumValue(
      url.params.get("analysis_status"),
      analysisStatuses,
    ),
    has_eligible_match:
      hasMatchParam === "true"
        ? true
        : hasMatchParam === "false"
          ? false
          : undefined,
    min_coverage: parsedMinCoverage,
    sort: enumValue(url.params.get("sort"), ["score", "created_at"]) ?? "score",
  };

  const query = useQuery({
    queryKey: ["phase2", "opportunities", queryParams],
    queryFn: ({ signal }) => phase2.opportunities(queryParams, signal),
  });

  return (
    <>
      <PageTitle
        title="Cơ hội sản phẩm"
        description="Tín hiệu nhu cầu thị trường đã được ghim snapshot, chấm điểm theo độ phủ bằng chứng và trạng thái ghép phôi."
        action={
          <div className="flex gap-2" role="group" aria-label="Chế độ hiển thị">
            <Button
              type="button"
              variant={view === "grid" ? "default" : "outline"}
              onClick={() => setView("grid")}
            >
              Lưới
            </Button>
            <Button
              type="button"
              variant={view === "table" ? "default" : "outline"}
              onClick={() => setView("table")}
            >
              Bảng
            </Button>
          </div>
        }
      />

      <OpportunityFilters sources={sources.data?.items ?? []} />

      <QueryContent query={query}>
        {(data) => (
          <div className="space-y-5">
            {!data.items.length ? (
              <Empty>Chưa có cơ hội sản phẩm phù hợp bộ lọc.</Empty>
            ) : view === "grid" ? (
              <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
                {data.items.map((item) => (
                  <OpportunityCard key={item.id} item={item} />
                ))}
              </div>
            ) : (
              <OpportunitiesTable items={data.items} />
            )}
            <Pagination
              hasMore={data.has_more}
              nextCursor={data.next_cursor}
              {...url}
            />
          </div>
        )}
      </QueryContent>
    </>
  );
}
