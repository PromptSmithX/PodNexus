"use client";

import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { phase2, type IdeaQuery } from "@/lib/api/phase2";
import { allPages } from "@/lib/api/queries";
import { useUrlState } from "@/lib/url-state";
import { Empty, PageTitle, Pagination } from "./common";
import { IdeaCard, handleIdeaGridKeyDown } from "./idea-card";
import { IdeaFilters } from "./idea-filters";
import { BulkApprove } from "./idea-review";
import { QueryContent } from "./phase2-common";
import {
  enumValue,
  matchStatuses,
  origins,
  pipelineStatuses,
  reviewStatuses,
} from "./phase2-filters";

export function Ideas() {
  const url = useUrlState();
  const router = useRouter();
  const client = useQueryClient();
  const grid = useRef<HTMLDivElement>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());

  const queryParams: IdeaQuery = {
    cursor: url.cursor,
    pipeline_status:
      enumValue(url.params.get("pipeline_status"), pipelineStatuses) ??
      (url.params.has("pipeline_status") ? undefined : "review_ready"),
    review_status:
      enumValue(url.params.get("review_status"), reviewStatuses) ??
      (url.params.has("review_status") ? undefined : "pending"),
    data_origin: enumValue(url.params.get("data_origin"), origins),
    product_type: url.params.get("product_type"),
    niche: url.params.get("niche"),
    supplier_id: url.params.get("supplier_id"),
    concept_family_id: url.params.get("concept_family_id"),
    created_from: url.params.get("created_from"),
    created_to: url.params.get("created_to"),
    match_status: enumValue(url.params.get("match_status"), matchStatuses),
    sort: enumValue(url.params.get("sort"), ["score", "created_at"]),
    include_rejected:
      url.params.get("include_rejected") === "true" ||
      url.params.get("review_status") === "rejected",
  };

  const query = useQuery({
    queryKey: ["phase2", "ideas", queryParams],
    queryFn: ({ signal }) => phase2.ideas(queryParams, signal),
  });
  const suppliers = useQuery({
    queryKey: ["phase2", "all-suppliers"],
    queryFn: () =>
      allPages((cursor) => phase2.suppliers({ cursor, limit: 100 })),
  });
  const refresh = () => {
    setSelected(new Set());
    void client.invalidateQueries({ queryKey: ["phase2"] });
  };

  return (
    <>
      <PageTitle
        title="Ý tưởng AI"
        description="Concept gốc để nhân viên xem xét và chuyển sang phát triển thiết kế."
      />
      <IdeaFilters suppliers={suppliers.data ?? []} />
      <QueryContent query={query}>
        {(data) => (
          <div className="space-y-5">
            <BulkApprove
              items={data.items.filter(
                (i) =>
                  selected.has(i.id) &&
                  i.pipeline_status === "review_ready" &&
                  i.review_status === "pending",
              )}
              onReviewed={refresh}
            />
            <p className="text-xs text-neutral-500">
              Phím mũi tên hoặc j/k để di chuyển giữa thẻ; Enter mở ý tưởng.
            </p>
            {data.items.length ? (
              <div
                ref={grid}
                className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-5"
                onKeyDown={(event) =>
                  handleIdeaGridKeyDown(event, grid, data.items, (id) =>
                    router.push(`/ideas/${id}`),
                  )
                }
              >
                {data.items.map((idea) => (
                  <IdeaCard
                    key={idea.id}
                    idea={idea}
                    checked={selected.has(idea.id)}
                    onToggle={(checked) => {
                      const next = new Set(selected);
                      if (checked) next.add(idea.id);
                      else next.delete(idea.id);
                      setSelected(next);
                    }}
                    onReviewed={refresh}
                  />
                ))}
              </div>
            ) : (
              <Empty>
                Chưa có ý tưởng phù hợp. Điều chỉnh bộ lọc hoặc tạo lượt phát
                triển.
              </Empty>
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
