"use client";

import Link from "next/link";
import type { KeyboardEvent, RefObject } from "react";
import type { Schema } from "@/lib/api/queries";
import { Badge } from "./common";
import { IdeaReviewActions } from "./idea-review";
import { StoredVisual } from "./idea-visual";
import {
  ArtworkFeedPreview,
  ArtworkFeedSummary,
  type ArtworkFeed,
} from "./idea-artwork-feed";
import { FixtureBanner, unknown } from "./phase2-common";

export function handleIdeaGridKeyDown(
  event: KeyboardEvent<HTMLDivElement>,
  grid: RefObject<HTMLDivElement | null>,
  items: Schema<"IdeaListItem">[],
  onOpen: (id: string) => void,
) {
  if ((event.target as HTMLElement).matches("input,select,textarea,button,a")) {
    return;
  }
  const cards = Array.from(
    grid.current?.querySelectorAll<HTMLElement>("[data-idea-card]") ?? [],
  );
  const index = cards.indexOf(document.activeElement as HTMLElement);
  if (
    ["j", "ArrowRight", "ArrowDown", "k", "ArrowLeft", "ArrowUp"].includes(
      event.key,
    )
  ) {
    event.preventDefault();
    const next = ["j", "ArrowRight", "ArrowDown"].includes(event.key)
      ? index + 1
      : index - 1;
    cards[Math.min(Math.max(next, 0), cards.length - 1)]?.focus();
  }
  if (event.key === "Enter" && index >= 0) {
    event.preventDefault();
    onOpen(cards[index].dataset.ideaId ?? items[index].id);
  }
}

export function IdeaCard({
  idea,
  checked,
  onToggle,
  onReviewed,
  artwork,
}: {
  idea: Schema<"IdeaListItem">;
  checked: boolean;
  onToggle: (checked: boolean) => void;
  onReviewed: () => void;
  artwork?: ArtworkFeed;
}) {
  const selectable =
    idea.pipeline_status === "review_ready" &&
    idea.review_status === "pending" &&
    Boolean(idea.current_revision_id);

  return (
    <article
      data-idea-card
      data-idea-id={idea.id}
      tabIndex={0}
      aria-label={idea.title_en ?? idea.id}
      className="panel space-y-3 focus-visible:outline-2"
    >
      <FixtureBanner origin={idea.data_origin} />
      {artwork?.preview ? (
        <ArtworkFeedPreview asset={artwork.preview} />
      ) : artwork?.plan ? (
        <div className="flex aspect-square items-center justify-center rounded bg-neutral-100">
          Artwork: {artwork.plan.status} · Chưa có bản ghép QA
        </div>
      ) : idea.concept_visual?.status === "succeeded" &&
        idea.concept_visual.output_index !== null ? (
        <StoredVisual
          generationId={idea.concept_visual.image_generation_id}
          index={idea.concept_visual.output_index}
          title={idea.title_en ?? "Concept"}
        />
      ) : (
        <div className="flex aspect-square items-center justify-center rounded bg-neutral-100">
          Chưa có concept mockup
        </div>
      )}
      <h2 className="font-semibold">
        <Link className="text-link" href={`/ideas/${idea.id}`}>
          {idea.title_en ?? "Ý tưởng chưa có tiêu đề"}
        </Link>
      </h2>
      <p className="text-sm">
        {idea.target?.niche ?? unknown} ·{" "}
        {idea.target?.occasion.join(", ") || unknown}
      </p>
      <p>
        {idea.blank_summary?.supplier_code ?? unknown} ·{" "}
        {idea.blank_summary?.sku ?? unknown} ·{" "}
        {idea.blank_summary?.material ?? unknown}
      </p>
      <ArtworkFeedSummary artwork={artwork} />
      <Badge status={idea.match_status} />
      <p className="text-xs">
        Cá nhân hóa:{" "}
        {idea.personalization_summary
          ? `${idea.personalization_summary.field_count} trường · lặp tối đa ${idea.personalization_summary.max_repeat ?? unknown}`
          : unknown}
      </p>
      <p className="text-xs">
        Độ phức tạp: {idea.complexity ?? unknown} · QA:{" "}
        {idea.qa_status ?? unknown}
      </p>
      <Badge status={idea.pipeline_status} />{" "}
      <Badge status={idea.review_status} />
      <label className="flex gap-2 text-sm">
        <input
          type="checkbox"
          checked={checked}
          disabled={!selectable}
          onChange={(e) => onToggle(e.target.checked)}
        />
        Chọn {idea.title_en ?? idea.id}
      </label>
      <IdeaReviewActions
        id={idea.id}
        revisionId={idea.current_revision_id}
        canApprove={idea.pipeline_status === "review_ready"}
        onReviewed={onReviewed}
      />
    </article>
  );
}
