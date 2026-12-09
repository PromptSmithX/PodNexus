"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { phase2 } from "@/lib/api/phase2";
import { Badge, Empty, PageTitle } from "./common";
import { IdeaAuditPanels, IdeaComparisonHeader } from "./idea-brief";
import { IdeaReviewActions } from "./idea-review";
import { IdeaTabs } from "./idea-tabs";
import { AdminAction, FixtureBanner, QueryContent } from "./phase2-common";

export { DesignerBrief } from "./idea-brief";

export function IdeaDetail({ id }: { id: string }) {
  const client = useQueryClient();
  const [revisionId, setRevisionId] = useState<string | null>(null);
  const query = useQuery({
    queryKey: ["phase2", "idea", id],
    queryFn: ({ signal }) => phase2.idea(id, signal),
  });
  const refresh = () => void client.invalidateQueries({ queryKey: ["phase2"] });
  const visuals = useMutation({
    mutationFn: (idea_revision_id: string) =>
      phase2.requestVisuals(id, {
        idea_revision_id,
        roles: ["concept_artwork", "product_mockup"],
      }),
    onSuccess: refresh,
  });

  return (
    <QueryContent query={query}>
      {(idea) => {
        const revision = idea.revisions.find(
          (r) => r.id === (revisionId ?? idea.current_revision_id),
        );
        const spec = revision?.spec;
        const current = revision?.id === idea.current_revision_id;

        return (
          <div className="space-y-6">
            <PageTitle
              title={spec?.title_en ?? "Ý tưởng chưa có phiên bản"}
              description={`Revision ${revision?.revision ?? "chưa rõ"} · ${idea.id}`}
              action={
                <AdminAction>
                  <IdeaReviewActions
                    id={id}
                    revisionId={idea.current_revision_id}
                    canApprove={
                      idea.pipeline_status === "review_ready" && current
                    }
                    onReviewed={refresh}
                  />
                </AdminAction>
              }
            />
            <FixtureBanner origin={idea.data_origin} />
            <div className="flex flex-wrap gap-2">
              <Badge status={idea.pipeline_status} />
              <Badge status={idea.review_status} />
              {idea.match_status && <Badge status={idea.match_status} />}
            </div>

            {!spec || !revision ? (
              <Empty>Chưa có phiên bản ý tưởng.</Empty>
            ) : (
              <>
                <IdeaComparisonHeader idea={idea} spec={spec} />
                <IdeaTabs
                  id={id}
                  idea={idea}
                  revision={revision}
                  spec={spec}
                  current={current}
                  onRequestVisuals={() => visuals.mutate(revision.id)}
                  visualPending={visuals.isPending}
                  visualError={visuals.error}
                />
              </>
            )}
            <IdeaAuditPanels idea={idea} onSelectRevision={setRevisionId} />
          </div>
        );
      }}
    </QueryContent>
  );
}
