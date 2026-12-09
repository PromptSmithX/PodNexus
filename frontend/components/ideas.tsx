"use client";
import Link from "next/link";
import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { phase2, type IdeaQuery } from "@/lib/api/phase2";
import { allPages } from "@/lib/api/queries";
import { useUrlState } from "@/lib/url-state";
import { Badge, Empty, PageTitle, Pagination, SelectFilter } from "./common";
import { FixtureBanner, QueryContent, unknown } from "./phase2-common";
import { enumValue, matchStatuses, origins, pipelineStatuses, reviewStatuses, UrlSelect, UrlText } from "./phase2-filters";
import { BulkApprove, IdeaReviewActions } from "./idea-review";
import { StoredVisual } from "./idea-visual";

export function Ideas() {
  const url = useUrlState();
  const router = useRouter();
  const client = useQueryClient();
  const grid = useRef<HTMLDivElement>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const queryParams: IdeaQuery = {
    cursor: url.cursor, pipeline_status: enumValue(url.params.get("pipeline_status"), pipelineStatuses) ?? (url.params.has("pipeline_status") ? undefined : "review_ready"), review_status: enumValue(url.params.get("review_status"), reviewStatuses) ?? (url.params.has("review_status") ? undefined : "pending"),
    data_origin: enumValue(url.params.get("data_origin"), origins), product_type: url.params.get("product_type"), niche: url.params.get("niche"), supplier_id: url.params.get("supplier_id"), concept_family_id: url.params.get("concept_family_id"), created_from: url.params.get("created_from"), created_to: url.params.get("created_to"), match_status: enumValue(url.params.get("match_status"), matchStatuses), sort: enumValue(url.params.get("sort"), ["score", "created_at"]), include_rejected: url.params.get("include_rejected") === "true" || url.params.get("review_status") === "rejected",
  };
  const query = useQuery({ queryKey: ["phase2", "ideas", queryParams], queryFn: ({ signal }) => phase2.ideas(queryParams, signal) });
  const suppliers = useQuery({ queryKey: ["phase2", "all-suppliers"], queryFn: () => allPages((cursor) => phase2.suppliers({ cursor, limit: 100 })) });
  const refresh = () => { setSelected(new Set()); void client.invalidateQueries({ queryKey: ["phase2"] }); };
  return <><PageTitle title="Ý tưởng AI" description="Concept gốc để nhân viên xem xét và chuyển sang phát triển thiết kế." /><div className="panel mb-5 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
    <UrlSelect name="pipeline_status" title="Tiến trình" values={pipelineStatuses} defaultValue="review_ready" /><UrlSelect name="review_status" title="Đánh giá" values={reviewStatuses} defaultValue="pending" /><UrlSelect name="data_origin" title="Nguồn dữ liệu" values={origins} /><UrlSelect name="match_status" title="Ghép phôi" values={matchStatuses} />
    <SelectFilter label="Nhà cung cấp" value={url.params.get("supplier_id") ?? ""} onChange={(v) => url.set({ supplier_id: v })} options={(suppliers.data ?? []).map((s) => [s.id, s.name])} /><UrlText name="product_type" title="Loại sản phẩm" /><UrlText name="niche" title="Niche" /><UrlText name="concept_family_id" title="Nhóm concept" /><UrlText name="created_from" title="Từ ngày" type="datetime-local" /><UrlText name="created_to" title="Đến ngày" type="datetime-local" /><UrlSelect name="sort" title="Sắp xếp" values={["score", "created_at"]} defaultValue="score" />
    <label className="flex items-center gap-2"><input type="checkbox" checked={url.params.get("include_rejected") === "true"} onChange={(e) => url.set({ include_rejected: e.target.checked ? "true" : null })} />Bao gồm đã từ chối</label>
  </div><QueryContent query={query}>{(data) => <div className="space-y-5"><BulkApprove items={data.items.filter((i) => selected.has(i.id) && i.pipeline_status === "review_ready" && i.review_status === "pending")} onReviewed={refresh} /><p className="text-xs text-neutral-500">Phím mũi tên hoặc j/k để di chuyển giữa thẻ; Enter mở ý tưởng.</p>{data.items.length ? <div ref={grid} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-5" onKeyDown={(event) => {
    if ((event.target as HTMLElement).matches("input,select,textarea,button,a")) return;
    const cards = Array.from(grid.current?.querySelectorAll<HTMLElement>("[data-idea-card]") ?? []);
    const index = cards.indexOf(document.activeElement as HTMLElement);
    if (["j", "ArrowRight", "ArrowDown", "k", "ArrowLeft", "ArrowUp"].includes(event.key)) { event.preventDefault(); const next = ["j", "ArrowRight", "ArrowDown"].includes(event.key) ? index + 1 : index - 1; cards[Math.min(Math.max(next, 0), cards.length - 1)]?.focus(); }
    if (event.key === "Enter" && index >= 0) { event.preventDefault(); router.push(`/ideas/${data.items[index].id}`); }
  }}>{data.items.map((idea) => <article data-idea-card tabIndex={0} key={idea.id} aria-label={idea.title_en ?? idea.id} className="panel space-y-3 focus-visible:outline-2"><FixtureBanner origin={idea.data_origin} />{idea.concept_visual?.status === "succeeded" && idea.concept_visual.output_index !== null ? <StoredVisual generationId={idea.concept_visual.image_generation_id} index={idea.concept_visual.output_index} title={idea.title_en ?? "Concept"} /> : <div className="flex aspect-square items-center justify-center rounded bg-neutral-100">Chưa có concept mockup</div>}<h2 className="font-semibold"><Link className="text-link" href={`/ideas/${idea.id}`}>{idea.title_en ?? "Ý tưởng chưa có tiêu đề"}</Link></h2><p className="text-sm">{idea.target?.niche ?? unknown} · {idea.target?.occasion.join(", ") || unknown}</p><p>{idea.blank_summary?.sku ?? unknown} · {idea.blank_summary?.material ?? unknown}</p><Badge status={idea.match_status} /><p className="text-xs">Cá nhân hóa: {idea.personalization_summary ? `${idea.personalization_summary.field_count} trường · lặp tối đa ${idea.personalization_summary.max_repeat ?? unknown}` : unknown}</p><p className="text-xs">Độ phức tạp: {idea.complexity ?? unknown} · QA: {idea.qa_status ?? unknown}</p><Badge status={idea.pipeline_status} /> <Badge status={idea.review_status} /><label className="flex gap-2 text-sm"><input type="checkbox" checked={selected.has(idea.id)} disabled={idea.pipeline_status !== "review_ready" || idea.review_status !== "pending" || !idea.current_revision_id} onChange={(e) => { const next = new Set(selected); if (e.target.checked) next.add(idea.id); else next.delete(idea.id); setSelected(next); }} />Chọn {idea.title_en ?? idea.id}</label><IdeaReviewActions id={idea.id} revisionId={idea.current_revision_id} canApprove={idea.pipeline_status === "review_ready"} onReviewed={refresh} /></article>)}</div> : <Empty>Chưa có ý tưởng phù hợp. Điều chỉnh bộ lọc hoặc tạo lượt phát triển.</Empty>}<Pagination hasMore={data.has_more} nextCursor={data.next_cursor} {...url} /></div>}</QueryContent></>;
}
