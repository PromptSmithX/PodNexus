"use client";
/* eslint-disable @next/next/no-img-element -- authenticated content URL */
import { useEffect, useRef } from "react";
import { useQueries, useQuery } from "@tanstack/react-query";
import { master } from "@/lib/api/master";
import type { Schema } from "@/lib/api/queries";

export type ArtworkFeed = {
  plan?: Schema<"ArtworkPlanViewV1">;
  preview?: Schema<"ArtworkAssetViewV1">;
  qa?: string;
  packages?: Schema<"ArtworkPackageViewV1">[];
};

export function useArtworkFeed(ideas: Schema<"IdeaListItem">[]) {
  const plans = useQueries({
    queries: ideas.map((idea) => ({
      queryKey: ["master", "plan", idea.id],
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        master.plan(idea.id, signal),
      retry: false,
      staleTime: 30000,
    })),
  });
  const assets = useQueries({
    queries: ideas.map((idea, i) => ({
      queryKey: ["master", "assets", idea.id],
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        master.assets(idea.id, signal),
      enabled: !!plans[i].data,
      retry: false,
      staleTime: 30000,
    })),
  });
  const qa = useQueries({
    queries: ideas.map((idea, i) => ({
      queryKey: ["master", "qa", idea.id],
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        master.qa(idea.id, signal),
      enabled: !!plans[i].data,
      retry: false,
      staleTime: 30000,
    })),
  });
  const packages = useQueries({
    queries: ideas.map((idea, i) => ({
      queryKey: ["master", "packages", idea.id],
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        master.packages(idea.id, signal),
      enabled: !!plans[i].data,
      retry: false,
      staleTime: 30000,
    })),
  });
  return {
    pending: [...plans, ...assets, ...qa, ...packages].some(
      (q) => q.isFetching,
    ),
    cards: ideas.map((idea, i) => ({
      idea,
      artwork: {
        plan: plans[i].data,
        preview: assets[i].data?.find(
          (a) => a.role === "qa_preview" && !a.stale,
        ),
        qa: qa[i].data?.report.overall,
        packages: packages[i].data,
      } satisfies ArtworkFeed,
    })),
  };
}

export function ArtworkFeedPreview({
  asset,
}: {
  asset: Schema<"ArtworkAssetViewV1">;
}) {
  const query = useQuery({
    queryKey: ["master", "asset", asset.id],
    queryFn: ({ signal }) => master.asset(asset.id, signal),
  });
  const image = useRef<HTMLImageElement>(null);
  useEffect(() => {
    if (!query.data) return;
    const url = URL.createObjectURL(query.data);
    if (image.current) image.current.src = url;
    return () => URL.revokeObjectURL(url);
  }, [query.data]);
  return query.data ? (
    <img
      ref={image}
      alt="Xem trước artwork gốc · QA"
      className="aspect-square w-full rounded object-contain"
    />
  ) : (
    <div className="aspect-square rounded bg-neutral-100 p-3">
      {query.error
        ? "Không tải được bản xem trước"
        : "Đang tải bản xem trước QA…"}
    </div>
  );
}

export function ArtworkFeedSummary({ artwork }: { artwork?: ArtworkFeed }) {
  const pin = artwork?.plan?.plan.supplier;
  return (
    <div className="space-y-1 text-xs">
      <p>
        Trạng thái sản xuất: {artwork?.plan?.status ?? "Chưa có plan artwork"} ·
        QA: {artwork?.qa ?? "Chưa rõ"}
      </p>
      <p>
        Gói Layra:{" "}
        {artwork?.packages?.find(
          (p) => !p.stale && p.status === "package_validated",
        )
          ? "Đã xác thực · Đang chờ Layra import"
          : artwork?.packages?.some((p) => !p.stale && p.status === "draft")
            ? "Bản nháp"
            : "Chưa có gói khả dụng"}
      </p>
      {pin?.product_url && /^https?:\/\//i.test(pin.product_url) && (
        <a
          className="text-link"
          href={pin.product_url}
          target="_blank"
          rel="noopener noreferrer"
        >
          {pin.url_kind === "product_detail"
            ? "Link chi tiết đã xác minh"
            : pin.url_kind === "candidate_unverified"
              ? "Trang phôi trên Printify - chưa xác minh"
              : "Link catalog chung - chưa xác minh"}
        </a>
      )}
    </div>
  );
}
