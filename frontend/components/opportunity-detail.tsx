"use client";

import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { phase2 } from "@/lib/api/phase2";
import type { Schema } from "@/lib/api/queries";
import {
  Badge,
  Empty,
  ExternalLink,
  ImagePlaceholder,
  PageTitle,
  date,
  money,
} from "./common";
import { EvidenceDrawer } from "./evidence-drawer";
import { OpportunityMatchesSection } from "./opportunity-matches";
import {
  OpportunityAnalysisSection,
  OpportunityScoreSection,
} from "./opportunity-sections";
import {
  AdminAction,
  FixtureBanner,
  MutationError,
  QueryContent,
  unknown,
} from "./phase2-common";
import { Button } from "./ui/button";

export { MatchReviewActions } from "./opportunity-matches";

function OpportunitySummary({
  detail,
}: {
  detail: Schema<"OpportunityDetail">;
}) {
  return (
    <section className="panel grid gap-4 md:grid-cols-3">
      <div>
        <ImagePlaceholder
          image={detail.hero_image}
          title={detail.title ?? "Sản phẩm"}
        />
      </div>
      <div className="space-y-2 md:col-span-2">
        <p className="text-sm">
          Nguồn:{" "}
          <ExternalLink href={detail.source_url}>
            {detail.source_domain}
          </ExternalLink>{" "}
          ·{" "}
          <Link className="text-link" href={`/products/${detail.product_id}`}>
            Mở trang kiểm tra sản phẩm
          </Link>
        </p>
        <p className="text-sm">
          Giá quan sát: {money(detail.latest_price, detail.currency)} · Đánh
          giá: {detail.review_count ?? unknown} (
          {detail.rating_scope ?? unknown})
        </p>
        <p className="text-sm">
          Snapshot ghim: {detail.manifest.snapshot_id ?? unknown} ·{" "}
          {date(detail.manifest.snapshot_captured_at)}
        </p>
        <p className="text-sm">
          Vật lý: {detail.product_type ?? unknown} ·{" "}
          {detail.material ?? unknown} · {detail.shape ?? unknown}
        </p>
        <div className="flex flex-wrap gap-2">
          <Badge status={detail.score?.status ?? "unknown"} />
          <Badge status={detail.analysis_status ?? "unknown"} />
          <Badge status={detail.match_summary.best_status ?? "unknown"} />
        </div>
        {detail.merchant_claims.length > 0 && (
          <ul className="space-y-1 text-xs">
            {detail.merchant_claims.map((claim, idx) => (
              <li key={idx}>
                Merchant claim: {claim.raw_text} (phạm vi: {claim.scope})
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}

export function OpportunityDetail({ id }: { id: string }) {
  const client = useQueryClient();
  const [evidenceField, setEvidenceField] = useState<string | null>(null);
  const query = useQuery({
    queryKey: ["phase2", "opportunity", id],
    queryFn: ({ signal }) => phase2.opportunity(id, signal),
  });

  const refresh = () => void client.invalidateQueries({ queryKey: ["phase2"] });
  const analyze = useMutation({
    mutationFn: (productId: string) => phase2.analyze(productId),
    onSuccess: refresh,
  });
  const match = useMutation({
    mutationFn: (analysisId: string | null) => phase2.match(id, analysisId),
    onSuccess: refresh,
  });

  return (
    <QueryContent query={query}>
      {(detail) => (
        <div className="space-y-6">
          <PageTitle
            title={detail.title ?? "Cơ hội sản phẩm"}
            description={`Manifest ${detail.id} · Sản phẩm ${detail.product_id}`}
            action={
              <AdminAction>
                <div className="flex flex-wrap gap-2">
                  <Button
                    type="button"
                    disabled={analyze.isPending}
                    onClick={() => analyze.mutate(detail.product_id)}
                  >
                    Phân tích
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    disabled={match.isPending}
                    onClick={() =>
                      match.mutate(detail.latest_analysis?.id ?? null)
                    }
                  >
                    Ghép phôi
                  </Button>
                </div>
                <MutationError error={analyze.error ?? match.error} />
              </AdminAction>
            }
          />
          <FixtureBanner origin={detail.data_origin} />
          <OpportunitySummary detail={detail} />
          <OpportunityScoreSection
            score={detail.score}
            onInspectEvidence={setEvidenceField}
          />
          <OpportunityAnalysisSection analysis={detail.latest_analysis} />
          <OpportunityMatchesSection
            matches={detail.matches}
            onReviewed={refresh}
          />

          <section className="panel space-y-2">
            <h2 className="text-lg font-semibold">Ý tưởng liên quan</h2>
            {detail.related_idea_ids.length ? (
              <ul className="space-y-1">
                {detail.related_idea_ids.map((ideaId) => (
                  <li key={ideaId}>
                    <Link className="text-link" href={`/ideas/${ideaId}`}>
                      {ideaId}
                    </Link>
                  </li>
                ))}
              </ul>
            ) : (
              <Empty>Chưa có ý tưởng liên quan.</Empty>
            )}
          </section>

          <EvidenceDrawer
            productId={detail.product_id}
            fieldPath={evidenceField}
            open={evidenceField !== null}
            onOpenChange={(open) => {
              if (!open) setEvidenceField(null);
            }}
          />
        </div>
      )}
    </QueryContent>
  );
}
