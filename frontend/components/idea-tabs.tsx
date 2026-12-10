"use client";

import Link from "next/link";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { master } from "@/lib/api/master";
import { IdeaArtwork } from "./idea-artwork";
import * as Tabs from "@radix-ui/react-tabs";
import type { Schema } from "@/lib/api/queries";
import { Badge, ExternalLink } from "./common";
import { DesignerBrief } from "./idea-brief";
import { PersonalizationBlueprint, ZoneOverlay } from "./idea-layout";
import { VisualGeneration } from "./idea-visual";
import { AdminAction, MutationError, unknown } from "./phase2-common";
import { Button } from "./ui/button";

const tabs = [
  ["overview", "Tổng quan"],
  ["market", "Thị trường"],
  ["blank", "Phôi"],
  ["artwork", "Artwork"],
  ["personalization", "Cá nhân hóa"],
  ["qa", "QA"],
  ["brief", "Brief"],
] as const;

function IdeaArtworkTab({
  spec,
  revisionVisuals,
  current,
  onRequestVisuals,
  visualPending,
  visualError,
}: {
  spec: Schema<"ProductIdeaSpecV1">;
  revisionVisuals: Schema<"IdeaVisualItem">[];
  current: boolean;
  onRequestVisuals: () => void;
  visualPending: boolean;
  visualError: unknown;
}) {
  return (
    <div className="space-y-4">
      <p>
        {spec.art_direction.style} · {spec.art_direction.pattern} ·{" "}
        {spec.art_direction.typography}
      </p>
      <div className="flex flex-wrap gap-2" aria-label="Bảng màu">
        {spec.art_direction.palette.map((color) => (
          <span
            key={color}
            className="flex items-center gap-2 rounded border p-2 text-xs"
          >
            <span
              className="inline-block h-5 w-5 border"
              style={{
                backgroundColor: /^#[\da-f]{3,8}$/i.test(color)
                  ? color
                  : undefined,
              }}
            />
            {color}
          </span>
        ))}
      </div>
      <ZoneOverlay layout={spec.layout} />
      {revisionVisuals.length > 0 && (
        <div className="grid gap-4 md:grid-cols-2">
          {revisionVisuals.map((v) => (
            <div key={v.id} className="panel space-y-2">
              <VisualGeneration id={v.image_generation_id} title={v.role} />
              <p className="text-xs">QA hình ảnh: {v.qa_status}</p>
            </div>
          ))}
        </div>
      )}
      <h3 className="font-semibold">Asset plan</h3>
      <ul className="space-y-2">
        {spec.asset_plan.map((asset) => (
          <li className="panel" key={asset.key}>
            {asset.key} · {asset.kind} · layer {asset.layer_order} ·{" "}
            {asset.variants?.join(", ") || unknown} · anchor{" "}
            {asset.anchor ?? unknown}
          </li>
        ))}
      </ul>
      {current && (
        <AdminAction>
          <Button disabled={visualPending} onClick={onRequestVisuals}>
            Tạo artwork và mockup
          </Button>
          <MutationError error={visualError} />
        </AdminAction>
      )}
    </div>
  );
}

function IdeaQaTab({
  conceptFamilyId,
  revision,
  spec,
}: {
  conceptFamilyId: string;
  revision: Schema<"IdeaRevisionItem">;
  spec: Schema<"ProductIdeaSpecV1">;
}) {
  return (
    <div className="space-y-3">
      <h2 className="font-semibold">Kiểm tra phiên bản</h2>
      {revision.validation.checks.map((check, i) => (
        <article className="panel" key={i}>
          <Badge status={check.passed ? "succeeded" : "failed"} />
          <p>
            {check.code} · {check.severity} · {check.message} · {check.path}
          </p>
        </article>
      ))}
      <p>Độ phức tạp: {spec.production.complexity}</p>
      <h3 className="font-semibold">Cảnh báo IP và rủi ro</h3>
      <ul>
        {spec.production.risks.map((risk) => (
          <li key={risk}>{risk}</li>
        ))}
      </ul>
      <h3 className="font-semibold">Designer checks</h3>
      <ul>
        {spec.production.designer_checks.map((check) => (
          <li key={check}>{check}</li>
        ))}
      </ul>
      <Link
        className="text-link"
        href={`/ideas?concept_family_id=${conceptFamilyId}&include_rejected=true`}
      >
        Các ý tưởng cùng nhóm concept
      </Link>
      <p>Trạng thái sản xuất: concept only</p>
    </div>
  );
}

export function IdeaTabs({
  id,
  idea,
  revision,
  spec,
  current,
  onRequestVisuals,
  visualPending,
  visualError,
}: {
  id: string;
  idea: Schema<"IdeaDetail">;
  revision: Schema<"IdeaRevisionItem">;
  spec: Schema<"ProductIdeaSpecV1">;
  current: boolean;
  onRequestVisuals: () => void;
  visualPending: boolean;
  visualError: unknown;
}) {
  const revisionVisuals = (idea.visuals ?? []).filter(
    (v) => v.idea_revision_id === revision.id,
  );
  const plan = useQuery({
    queryKey: ["master", "plan", id],
    queryFn: ({ signal }) => master.plan(id, signal),
    retry: false,
    refetchInterval: (q) =>
      q.state.data?.tasks.some((t) =>
        ["running", "submitted", "queued", "waiting_dependencies"].includes(
          t.state,
        ),
      )
        ? 3000
        : false,
  });
  const [selectedTab, setSelectedTab] = useState<string | null>(null);
  const currentPlan =
    current && plan.data?.plan.idea_revision_id === revision.id
      ? plan.data
      : undefined;

  return (
    <Tabs.Root
      value={selectedTab ?? (currentPlan ? "artwork" : "overview")}
      onValueChange={setSelectedTab}
    >
      <Tabs.List
        aria-label="Chi tiết ý tưởng"
        className="mb-5 flex flex-wrap gap-2 border-b pb-3"
      >
        {tabs.map(([key, title]) => (
          <Tabs.Trigger
            key={key}
            value={key}
            className="rounded px-3 py-2 text-sm data-[state=active]:bg-neutral-900 data-[state=active]:text-white focus-visible:outline-2"
          >
            {title}
          </Tabs.Trigger>
        ))}
      </Tabs.List>

      <Tabs.Content value="overview" className="panel space-y-3">
        <h2 className="font-semibold">{spec.title_en}</h2>
        <p>{spec.summary_vi}</p>
        <p>{spec.concept.story}</p>
        <p>Góc tiếp cận: {spec.concept.selling_angle}</p>
        <p>Khác biệt: {spec.concept.difference}</p>
        <p>
          {spec.target.niche} · {spec.target.recipient} ·{" "}
          {spec.target.occasion.join(", ")}
        </p>
        <p>Điểm ý tưởng: {idea.score ?? unknown}</p>
      </Tabs.Content>

      <Tabs.Content value="market" className="panel space-y-3">
        <h2 className="font-semibold">Manifest thị trường được ghim</h2>
        {idea.market_references?.length ? (
          <ul className="space-y-2 text-sm">
            {idea.market_references.map((ref) => (
              <li
                key={ref.manifest_id}
                className="rounded border p-3 space-y-1"
              >
                <p className="font-medium">{ref.title ?? ref.manifest_id}</p>
                <div className="flex flex-wrap gap-3 text-xs">
                  <Link
                    className="text-link"
                    href={`/opportunities/${ref.manifest_id}`}
                  >
                    Cơ hội {ref.manifest_id}
                  </Link>
                  <Link
                    className="text-link"
                    href={`/products/${ref.product_id}`}
                  >
                    Sản phẩm {ref.product_id}
                  </Link>
                  <ExternalLink href={ref.source_url}>Nguồn gốc</ExternalLink>
                </div>
              </li>
            ))}
          </ul>
        ) : (
          spec.market_reference_ids.map((ref) => (
            <p key={ref}>
              <Link className="text-link" href={`/opportunities/${ref}`}>
                {ref}
              </Link>
            </p>
          ))
        )}
        <p className="text-xs">
          Bằng chứng: {spec.evidence_refs.join(", ") || unknown}
        </p>
      </Tabs.Content>

      <Tabs.Content value="blank" className="panel space-y-3">
        <h2 className="font-semibold">Phôi / phiên bản được ghim</h2>
        <p>Blank revision: {spec.blank_revision_id}</p>
        {idea.blank && (
          <p>
            SKU: {idea.blank.sku} · {idea.blank.variant_key} ·{" "}
            <Link className="text-link" href={`/blanks/${idea.blank.id}`}>
              Chi tiết phôi
            </Link>
          </p>
        )}
        <p>Vùng in: {spec.layout.print_region}</p>
        <p>Template revision: {spec.layout.template_revision_id ?? unknown}</p>
        <Link className="text-link" href="/suppliers">
          Tra catalog phôi
        </Link>
      </Tabs.Content>

      <Tabs.Content value="artwork">
        {currentPlan ? (
          <IdeaArtwork key={currentPlan.plan_id} id={id} view={currentPlan} />
        ) : (
          <>
            {plan.error && (
              <p className="text-sm">
                Plan artwork chưa khả dụng.{" "}
                {plan.error instanceof Error ? plan.error.message : ""}
              </p>
            )}
            <IdeaArtworkTab
              spec={spec}
              revisionVisuals={revisionVisuals}
              current={current}
              onRequestVisuals={onRequestVisuals}
              visualPending={visualPending}
              visualError={visualError}
            />
          </>
        )}
      </Tabs.Content>

      <Tabs.Content value="personalization">
        <PersonalizationBlueprint spec={spec} />
      </Tabs.Content>

      <Tabs.Content value="qa">
        <IdeaQaTab
          conceptFamilyId={idea.concept_family_id}
          revision={revision}
          spec={spec}
        />
      </Tabs.Content>

      <Tabs.Content value="brief">
        <DesignerBrief
          id={id}
          approved={idea.review_status === "approved" && current}
        />
      </Tabs.Content>
    </Tabs.Root>
  );
}
