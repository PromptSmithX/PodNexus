"use client";

import Link from "next/link";
import { useMutation, useQuery } from "@tanstack/react-query";
import { phase2 } from "@/lib/api/phase2";
import type { Schema } from "@/lib/api/queries";
import { Badge, date, Empty } from "./common";
import { StoredVisual } from "./idea-visual";
import { MutationError, QueryContent, unknown } from "./phase2-common";
import { Button } from "./ui/button";

export function DesignerBrief({
  id,
  approved,
}: {
  id: string;
  approved: boolean;
}) {
  const query = useQuery({
    queryKey: ["phase2", "brief", id],
    queryFn: ({ signal }) => phase2.brief(id, signal),
    enabled: approved,
  });
  const download = useMutation({
    mutationFn: async () => {
      const markdown = await phase2.briefMarkdown(id);
      const url = URL.createObjectURL(
        new Blob([markdown], { type: "text/markdown;charset=utf-8" }),
      );
      const link = document.createElement("a");
      link.href = url;
      link.download = `idea-${id}.md`;
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    },
  });
  if (!approved) {
    return (
      <p className="panel">
        Brief bàn giao chỉ khả dụng sau khi phiên bản được phê duyệt.
      </p>
    );
  }
  return (
    <QueryContent query={query}>
      {(brief) => (
        <div className="space-y-4">
          <Button
            disabled={download.isPending}
            onClick={() => download.mutate()}
          >
            Tải brief .md
          </Button>
          <MutationError error={download.error} />
          <h3 className="font-semibold">
            {brief.spec.title_en} · revision {brief.revision}
          </h3>
          <p>{brief.spec.summary_vi}</p>
          <dl className="panel">
            <dt>Idea revision</dt>
            <dd>{brief.idea_revision_id}</dd>
            <dt>Blank revision</dt>
            <dd>{brief.spec.blank_revision_id}</dd>
            <dt>Constraints</dt>
            <dd>{brief.constraints.join(" · ") || unknown}</dd>
            <dt>Designer checks</dt>
            <dd>{brief.designer_checks.join(" · ") || unknown}</dd>
          </dl>
          <pre className="max-h-[40rem] overflow-auto whitespace-pre-wrap rounded bg-neutral-50 p-4 text-xs">
            {JSON.stringify(brief, null, 2)}
          </pre>
        </div>
      )}
    </QueryContent>
  );
}

export function IdeaComparisonHeader({
  idea,
  spec,
}: {
  idea: Schema<"IdeaDetail">;
  spec: Schema<"ProductIdeaSpecV1">;
}) {
  const firstMarketRef = idea.market_references?.[0];
  return (
    <div className="grid gap-4 md:grid-cols-3">
      <section className="panel space-y-2">
        <h2 className="font-semibold">Tham chiếu thị trường</h2>
        <div className="my-2 flex aspect-square flex-col items-center justify-center rounded bg-neutral-100 p-3 text-center text-sm">
          {firstMarketRef ? (
            <>
              <p className="font-medium">
                {firstMarketRef.title ?? firstMarketRef.manifest_id}
              </p>
              <Link
                className="text-link mt-2 text-xs"
                href={`/opportunities/${firstMarketRef.manifest_id}`}
              >
                Mở cơ hội sản phẩm
              </Link>
            </>
          ) : (
            "Chưa có ảnh khả dụng"
          )}
        </div>
        <p className="text-xs">
          Nguồn: {idea.data_origin} · Bằng chứng:{" "}
          {(idea.evidence_refs ?? []).length} · concept only
        </p>
      </section>

      <section className="panel space-y-2">
        <h2 className="font-semibold">Phôi được ghép</h2>
        <div className="my-2 flex aspect-square flex-col items-center justify-center rounded bg-neutral-100 p-3 text-center text-sm">
          {idea.blank ? (
            <>
              <p className="font-medium">
                {idea.blank.sku} · {idea.blank.variant_key}
              </p>
              <p className="text-xs text-neutral-600">
                {idea.blank.supplier_code}
              </p>
              <Link
                className="text-link mt-2 text-xs"
                href={`/blanks/${idea.blank.id}`}
              >
                Xem thông số phôi
              </Link>
            </>
          ) : (
            "Chưa có ảnh khả dụng"
          )}
        </div>
        <p className="text-xs">
          Nguồn: {idea.data_origin} · SKU:{" "}
          {idea.blank?.sku ?? spec.blank_revision_id} · concept only
        </p>
      </section>

      <section className="panel space-y-2">
        <h2 className="font-semibold">Concept mới</h2>
        {idea.concept_visual?.status === "succeeded" &&
        idea.concept_visual.output_index !== null ? (
          <StoredVisual
            generationId={idea.concept_visual.image_generation_id}
            index={idea.concept_visual.output_index}
            title={spec.title_en}
          />
        ) : (
          <div className="my-2 flex aspect-square items-center justify-center rounded bg-neutral-100 text-sm">
            Chưa có ảnh khả dụng
          </div>
        )}
        <p className="text-xs">Nguồn: {idea.data_origin} · concept only</p>
      </section>
    </div>
  );
}

export function IdeaAuditPanels({
  idea,
  onSelectRevision,
}: {
  idea: Schema<"IdeaDetail">;
  onSelectRevision: (id: string) => void;
}) {
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <section className="panel space-y-2">
        <h2 className="font-semibold">Lịch sử phiên bản</h2>
        {idea.revisions.map((r) => (
          <p key={r.id}>
            <Button variant="ghost" onClick={() => onSelectRevision(r.id)}>
              Revision {r.revision} · {date(r.created_at)}
            </Button>
          </p>
        ))}
      </section>
      <section className="panel space-y-2">
        <h2 className="font-semibold">Ghi chú duyệt</h2>
        {idea.reviews?.length ? (
          <ul className="space-y-2 text-sm">
            {idea.reviews.map((rev) => (
              <li key={rev.id} className="rounded border p-2">
                <Badge status={rev.decision} /> · {rev.actor} ·{" "}
                {date(rev.created_at)}
                {rev.reason_code && (
                  <p className="text-xs">Mã: {rev.reason_code}</p>
                )}
                {rev.reason_text && (
                  <p className="text-xs">{rev.reason_text}</p>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <Empty>Chưa có lịch sử duyệt.</Empty>
        )}
      </section>
    </div>
  );
}
