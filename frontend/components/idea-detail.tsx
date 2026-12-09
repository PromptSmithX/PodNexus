"use client";
import Link from "next/link";
import { useState } from "react";
import * as Tabs from "@radix-ui/react-tabs";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { phase2 } from "@/lib/api/phase2";
import { Badge, date, Empty, PageTitle } from "./common";
import { AdminAction, FixtureBanner, MutationError, QueryContent } from "./phase2-common";
import { IdeaReviewActions } from "./idea-review";
import { PersonalizationBlueprint, ZoneOverlay } from "./idea-layout";
import { Button } from "./ui/button";

const tabs = [["overview", "Tổng quan"], ["market", "Thị trường"], ["blank", "Phôi"], ["artwork", "Artwork"], ["personalization", "Cá nhân hóa"], ["qa", "QA"], ["brief", "Brief"]] as const;
export function DesignerBrief({ id, approved }: { id: string; approved: boolean }) {
  const query = useQuery({ queryKey: ["phase2", "brief", id], queryFn: ({ signal }) => phase2.brief(id, signal), enabled: approved });
  const download = useMutation({ mutationFn: async () => {
    const markdown = await phase2.briefMarkdown(id);
    const url = URL.createObjectURL(new Blob([markdown], { type: "text/markdown;charset=utf-8" }));
    const link = document.createElement("a"); link.href = url; link.download = `idea-${id}.md`; document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  } });
  if (!approved) return <p className="panel">Brief bàn giao chỉ khả dụng sau khi phiên bản được phê duyệt.</p>;
  return <QueryContent query={query}>{(brief) => <div className="space-y-4"><Button disabled={download.isPending} onClick={() => download.mutate()}>Tải brief .md</Button><MutationError error={download.error} /><h3 className="font-semibold">{brief.spec.title_en} · revision {brief.revision}</h3><p>{brief.spec.summary_vi}</p><dl className="panel"><dt>Idea revision</dt><dd>{brief.idea_revision_id}</dd><dt>Blank revision</dt><dd>{brief.spec.blank_revision_id}</dd><dt>Constraints</dt><dd>{brief.constraints.join(" · ") || "Chưa rõ"}</dd><dt>Designer checks</dt><dd>{brief.designer_checks.join(" · ") || "Chưa rõ"}</dd></dl><pre className="max-h-[40rem] overflow-auto whitespace-pre-wrap rounded bg-neutral-50 p-4 text-xs">{JSON.stringify(brief, null, 2)}</pre></div>}</QueryContent>;
}
export function IdeaDetail({ id }: { id: string }) {
  const client = useQueryClient();
  const [revisionId, setRevisionId] = useState<string | null>(null);
  const query = useQuery({ queryKey: ["phase2", "idea", id], queryFn: ({ signal }) => phase2.idea(id, signal) });
  const refresh = () => void client.invalidateQueries({ queryKey: ["phase2"] });
  const visuals = useMutation({ mutationFn: (idea_revision_id: string) => phase2.requestVisuals(id, { idea_revision_id, roles: ["concept_artwork", "product_mockup"] }), onSuccess: refresh });
  return <QueryContent query={query}>{(idea) => {
    const revision = idea.revisions.find((r) => r.id === (revisionId ?? idea.current_revision_id));
    const spec = revision?.spec;
    const current = revision?.id === idea.current_revision_id;
    return <div className="space-y-6"><PageTitle title={spec?.title_en ?? "Ý tưởng chưa có phiên bản"} description={`Revision ${revision?.revision ?? "chưa rõ"} · ${idea.id}`} action={<AdminAction><IdeaReviewActions id={id} revisionId={idea.current_revision_id} canApprove={idea.pipeline_status === "review_ready" && current} onReviewed={refresh} /></AdminAction>} /><FixtureBanner origin={idea.data_origin} /><div className="flex gap-2"><Badge status={idea.pipeline_status} /><Badge status={idea.review_status} /></div>
      {!spec || !revision ? <Empty>Chưa có phiên bản ý tưởng.</Empty> : <>
        <div className="grid gap-4 md:grid-cols-3">{["Tham chiếu thị trường", "Phôi được ghép", "Concept mới"].map((title) => <section key={title} className="panel"><h2 className="font-semibold">{title}</h2><div className="my-3 flex aspect-square items-center justify-center bg-neutral-100 text-sm">Chưa có ảnh khả dụng</div><p className="text-xs">Nguồn: {idea.data_origin} · concept only</p></section>)}</div>
        <Tabs.Root defaultValue="overview"><Tabs.List aria-label="Chi tiết ý tưởng" className="mb-5 flex flex-wrap gap-2 border-b pb-3">{tabs.map(([key, title]) => <Tabs.Trigger key={key} value={key} className="rounded px-3 py-2 text-sm data-[state=active]:bg-neutral-900 data-[state=active]:text-white focus-visible:outline-2">{title}</Tabs.Trigger>)}</Tabs.List>
          <Tabs.Content value="overview" className="panel space-y-3"><h2 className="font-semibold">{spec.title_en}</h2><p>{spec.summary_vi}</p><p>{spec.concept.story}</p><p>Góc tiếp cận: {spec.concept.selling_angle}</p><p>Khác biệt: {spec.concept.difference}</p><p>{spec.target.niche} · {spec.target.recipient} · {spec.target.occasion.join(", ")}</p><p>Điểm ý tưởng: {idea.score ?? "Chưa rõ"}</p></Tabs.Content>
          <Tabs.Content value="market" className="space-y-3"><h2 className="font-semibold">Manifest thị trường được ghim</h2>{spec.market_reference_ids.map((ref) => <p key={ref}><Link className="text-link" href={`/opportunities/${ref}`}>{ref}</Link></p>)}<p>Bằng chứng: {spec.evidence_refs.join(", ") || "Chưa rõ"}</p></Tabs.Content>
          <Tabs.Content value="blank" className="panel space-y-3"><h2 className="font-semibold">Phôi / phiên bản được ghim</h2><p>{spec.blank_revision_id}</p><p>Vùng in: {spec.layout.print_region}</p><p>Template revision: {spec.layout.template_revision_id ?? "Chưa rõ"}</p><Link className="text-link" href="/suppliers">Tra catalog phôi</Link></Tabs.Content>
          <Tabs.Content value="artwork" className="space-y-4"><p>{spec.art_direction.style} · {spec.art_direction.pattern} · {spec.art_direction.typography}</p><div className="flex flex-wrap gap-2" aria-label="Bảng màu">{spec.art_direction.palette.map((color) => <span key={color} className="flex items-center gap-2 rounded border p-2 text-xs"><span className="inline-block h-5 w-5 border" style={{ backgroundColor: /^#[\da-f]{3,8}$/i.test(color) ? color : undefined }} />{color}</span>)}</div><ZoneOverlay layout={spec.layout} /><h3 className="font-semibold">Asset plan</h3><ul>{spec.asset_plan.map((asset) => <li className="panel" key={asset.key}>{asset.key} · {asset.kind} · layer {asset.layer_order} · {asset.variants.join(", ")} · anchor {asset.anchor ?? "Chưa rõ"}</li>)}</ul>{current && <AdminAction><Button disabled={visuals.isPending} onClick={() => visuals.mutate(revision.id)}>Tạo artwork và mockup</Button><MutationError error={visuals.error} /></AdminAction>}</Tabs.Content>
          <Tabs.Content value="personalization"><PersonalizationBlueprint spec={spec} /></Tabs.Content>
          <Tabs.Content value="qa" className="space-y-3"><h2 className="font-semibold">Kiểm tra phiên bản</h2>{revision.validation.checks.map((check, i) => <article className="panel" key={i}><Badge status={check.passed ? "succeeded" : "failed"} /><p>{check.code} · {check.severity} · {check.message} · {check.path}</p></article>)}<p>Độ phức tạp: {spec.production.complexity}</p><h3 className="font-semibold">Cảnh báo IP và rủi ro</h3><ul>{spec.production.risks.map((risk) => <li key={risk}>{risk}</li>)}</ul><h3 className="font-semibold">Designer checks</h3><ul>{spec.production.designer_checks.map((check) => <li key={check}>{check}</li>)}</ul><Link className="text-link" href={`/ideas?concept_family_id=${idea.concept_family_id}&include_rejected=true`}>Các ý tưởng cùng nhóm concept</Link><p>Trạng thái sản xuất: concept only</p></Tabs.Content>
          <Tabs.Content value="brief"><DesignerBrief id={id} approved={idea.review_status === "approved" && current} /></Tabs.Content>
        </Tabs.Root>
      </>}
      <section className="panel"><h2 className="mb-3 font-semibold">Lịch sử phiên bản</h2>{idea.revisions.map((r) => <p key={r.id}><Button variant="ghost" onClick={() => setRevisionId(r.id)}>Revision {r.revision} · {date(r.created_at)}</Button></p>)}</section>
    </div>;
  }}</QueryContent>;
}
