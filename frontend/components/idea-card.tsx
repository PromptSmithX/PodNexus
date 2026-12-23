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
import { AdvancedToggle } from "./ui/advanced-toggle";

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
      className="panel flex flex-col gap-3 p-4 transition-shadow hover:shadow-md focus-visible:outline-2"
    >
      <FixtureBanner origin={idea.data_origin} />

      <Link
        href={`/ideas/${idea.id}`}
        className="block overflow-hidden rounded-xl bg-[#f1f3f6]"
      >
        {artwork?.preview ? (
          <ArtworkFeedPreview asset={artwork.preview} />
        ) : idea.concept_visual?.status === "succeeded" &&
          idea.concept_visual.output_index !== null ? (
          <StoredVisual
            generationId={idea.concept_visual.image_generation_id}
            index={idea.concept_visual.output_index}
            title={idea.title_en ?? "Concept"}
          />
        ) : (
          <div className="flex aspect-square items-center justify-center px-4 text-center text-xs text-[#8a93a2]">
            Chưa có ảnh xem trước
          </div>
        )}
      </Link>

      <div className="flex items-start justify-between gap-2">
        <h2 className="line-clamp-2 text-sm font-semibold leading-snug text-[#14181f]">
          <Link className="hover:text-[#4f46e5]" href={`/ideas/${idea.id}`}>
            {idea.title_en ?? "Ý tưởng chưa có tiêu đề"}
          </Link>
        </h2>
        <Badge status={idea.review_status} />
      </div>

      {idea.target?.niche && (
        <p className="text-xs text-[#5f6672]">{idea.target.niche}</p>
      )}

      <div className="mt-auto space-y-2.5 pt-1">
        <label className="flex items-center gap-2 text-xs text-[#5f6672]">
          <input
            type="checkbox"
            checked={checked}
            disabled={!selectable}
            onChange={(e) => onToggle(e.target.checked)}
          />
          Chọn ý tưởng này
        </label>

        <IdeaReviewActions
          id={idea.id}
          revisionId={idea.current_revision_id}
          canApprove={idea.pipeline_status === "review_ready"}
          onReviewed={onReviewed}
        />

        <AdvancedToggle label="Chi tiết">
          <div className="space-y-1.5 text-xs text-[#5f6672]">
            <p>
              Phôi: {idea.blank_summary?.supplier_code ?? unknown} ·{" "}
              {idea.blank_summary?.sku ?? unknown}
            </p>
            <p>
              Cá nhân hóa:{" "}
              {idea.personalization_summary
                ? `${idea.personalization_summary.field_count} trường`
                : unknown}
            </p>
            <p>
              Độ phức tạp: {idea.complexity ?? unknown} · QA:{" "}
              {idea.qa_status ?? unknown}
            </p>
            <div className="flex flex-wrap gap-1 pt-1">
              <Badge status={idea.match_status} />
              <Badge status={idea.pipeline_status} />
            </div>
            <ArtworkFeedSummary artwork={artwork} />
          </div>
        </AdvancedToggle>
      </div>
    </article>
  );
}
