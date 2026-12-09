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
  value,
} from "./common";
import { EvidenceDrawer } from "./evidence-drawer";
import { AdminAction, FixtureBanner, MutationError, QueryContent, unknown } from "./phase2-common";
import { Button } from "./ui/button";
import { Modal } from "./ui/dialog";

const basisLabels: Record<Schema<"ObservationBasis">, string> = {
  observed: "Quan sát",
  inferred: "Suy luận",
  unknown: "Chưa rõ",
  human_verified: "Đã xác minh",
  conflict: "Xung đột",
};

export function MatchReviewActions({
  matchId,
  onReviewed,
}: {
  matchId: string;
  onReviewed: () => void;
}) {
  const [decision, setDecision] = useState<"accepted" | "rejected" | null>(null);
  const mutation = useMutation({
    mutationFn: (body: Schema<"MatchReview">) => phase2.reviewMatch(matchId, body),
    onSuccess: () => {
      setDecision(null);
      onReviewed();
    },
  });

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" onClick={() => setDecision("accepted")}>
          Chấp nhận phôi
        </Button>
        <Button type="button" variant="outline" onClick={() => setDecision("rejected")}>
          Từ chối phôi
        </Button>
      </div>
      <Modal
        open={decision !== null}
        onOpenChange={(open) => {
          if (!open) setDecision(null);
        }}
        title={decision === "accepted" ? "Chấp nhận ghép phôi" : "Từ chối ghép phôi"}
        description="Ghi nhận lý do đánh giá của nhân viên đối với phương án ghép phôi này."
      >
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (!decision) return;
            const reason = String(new FormData(event.currentTarget).get("reason") ?? "").trim();
            if (!reason) return;
            mutation.mutate({ review_status: decision, reason });
          }}
        >
          <label className="field">
            Lý do đánh giá
            <textarea name="reason" required />
          </label>
          <MutationError error={mutation.error} />
          <Button type="submit" disabled={mutation.isPending}>
            Xác nhận
          </Button>
        </form>
      </Modal>
    </div>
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
                    onClick={() => match.mutate(detail.latest_analysis?.id ?? null)}
                  >
                    Ghép phôi
                  </Button>
                </div>
                <MutationError error={analyze.error ?? match.error} />
              </AdminAction>
            }
          />

          <FixtureBanner origin={detail.data_origin} />

          <section className="panel grid gap-4 md:grid-cols-3">
            <div>
              <ImagePlaceholder image={detail.hero_image} title={detail.title ?? "Sản phẩm"} />
            </div>
            <div className="space-y-2 md:col-span-2">
              <p className="text-sm">
                Nguồn: <ExternalLink href={detail.source_url}>{detail.source_domain}</ExternalLink> ·{" "}
                <Link className="text-link" href={`/products/${detail.product_id}`}>
                  Mở trang kiểm tra sản phẩm
                </Link>
              </p>
              <p className="text-sm">
                Giá quan sát: {money(detail.latest_price, detail.currency)} · Đánh giá: {detail.review_count ?? unknown} (
                {detail.rating_scope ?? unknown})
              </p>
              <p className="text-sm">
                Snapshot ghim: {detail.manifest.snapshot_id ?? unknown} · {date(detail.manifest.snapshot_captured_at)}
              </p>
              <p className="text-sm">
                Vật lý: {detail.product_type ?? unknown} · {detail.material ?? unknown} · {detail.shape ?? unknown}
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

          <section className="panel space-y-3">
            <h2 className="text-lg font-semibold">Phân rã điểm cơ hội</h2>
            {detail.score ? (
              <>
                <p className="text-sm">
                  Phiên bản: {detail.score.scoring_version} · Điểm: {detail.score.score ?? unknown} · Độ phủ:{" "}
                  {detail.score.coverage}{" "}
                  {detail.score.status === "insufficient_evidence" && <Badge status="insufficient_evidence" />}
                </p>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead>
                      <tr className="border-b">
                        <th className="p-2">Thành phần</th>
                        <th className="p-2">Trọng số</th>
                        <th className="p-2">Giá trị</th>
                        <th className="p-2">Lý do thiếu</th>
                        <th className="p-2">Bằng chứng</th>
                      </tr>
                    </thead>
                    <tbody>
                      {detail.score.components.map((comp) => (
                        <tr key={comp.name} className="border-t">
                          <td className="p-2 font-medium">{comp.name}</td>
                          <td className="p-2">{comp.weight}</td>
                          <td className="p-2">{comp.value ?? unknown}</td>
                          <td className="p-2 text-xs">{comp.missing_reason ?? "—"}</td>
                          <td className="p-2">
                            <Button
                              type="button"
                              variant="ghost"
                              onClick={() => setEvidenceField(comp.name)}
                            >
                              Xem bằng chứng ({comp.evidence_ids.length})
                            </Button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            ) : (
              <Empty>Chưa có dữ liệu chấm điểm.</Empty>
            )}
          </section>

          <section className="panel space-y-3">
            <h2 className="text-lg font-semibold">Phân tích AI (Quan sát vs Suy luận)</h2>
            {detail.latest_analysis ? (
              <div className="space-y-3">
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <Badge status={detail.latest_analysis.status} />
                  <span>
                    {detail.latest_analysis.provider} · {detail.latest_analysis.model ?? unknown}
                  </span>
                  <span>
                    Chi phí: {detail.latest_analysis.cost_usd ?? unknown} ({detail.latest_analysis.cost_status})
                  </span>
                </div>
                {detail.latest_analysis.result ? (
                  <>
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-sm">
                        <thead>
                          <tr className="border-b">
                            <th className="p-2">Trường</th>
                            <th className="p-2">Giá trị</th>
                            <th className="p-2">Cơ sở</th>
                            <th className="p-2">Độ tin cậy</th>
                          </tr>
                        </thead>
                        <tbody>
                          {detail.latest_analysis.result.physical_hypotheses.map((hyp, i) => (
                            <tr key={`${hyp.field}-${i}`} className="border-t">
                              <td className="p-2 font-medium">{hyp.field}</td>
                              <td className="p-2">{value(hyp.value)}</td>
                              <td className="p-2">
                                <Badge status={hyp.basis} />{" "}
                                <span className="text-xs">{basisLabels[hyp.basis]}</span>
                              </td>
                              <td className="p-2">{hyp.confidence}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <p className="text-sm">
                      Niche: {detail.latest_analysis.result.creative_features.niche ?? unknown} · Dịp:{" "}
                      {detail.latest_analysis.result.creative_features.occasions.join(", ") || unknown}
                    </p>
                    {detail.latest_analysis.result.uncertainties.length > 0 && (
                      <p className="text-xs text-amber-800">
                        Điểm chưa chắc chắn: {detail.latest_analysis.result.uncertainties.join(" · ")}
                      </p>
                    )}
                  </>
                ) : (
                  <p className="text-sm text-neutral-500">Chưa có kết quả phân tích có cấu trúc.</p>
                )}
              </div>
            ) : (
              <Empty>Chưa chạy phân tích sản phẩm.</Empty>
            )}
          </section>

          <section className="panel space-y-4">
            <h2 className="text-lg font-semibold">So sánh ghép phôi ({detail.matches.length})</h2>
            {detail.matches.length ? (
              <div className="space-y-4">
                {detail.matches.map((m) => (
                  <article key={m.id} className="rounded border p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge status={m.result.status} />
                        <Badge status={m.review_status} />
                        <span className="text-sm">Điểm: {m.result.score ?? unknown}</span>
                        <span className="text-xs text-neutral-500">
                          Blank rev: {m.blank_revision_id}
                        </span>
                      </div>
                      <AdminAction>
                        <MatchReviewActions matchId={m.id} onReviewed={refresh} />
                      </AdminAction>
                    </div>
                    {m.result.required_changes.length > 0 && (
                      <p className="text-xs text-amber-800">
                        Yêu cầu điều chỉnh: {m.result.required_changes.join(" · ")}
                      </p>
                    )}
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs">
                        <thead>
                          <tr className="border-b">
                            <th className="p-2">Trường</th>
                            <th className="p-2">Thị trường</th>
                            <th className="p-2">Phôi NCC</th>
                            <th className="p-2">Tương thích</th>
                            <th className="p-2">Lý do</th>
                          </tr>
                        </thead>
                        <tbody>
                          {m.result.comparisons.map((c, idx) => (
                            <tr key={`${c.field}-${idx}`} className="border-t">
                              <td className="p-2 font-medium">{c.field}</td>
                              <td className="p-2">{value(c.market_value)}</td>
                              <td className="p-2">{value(c.supplier_value)}</td>
                              <td className="p-2">{value(c.compatible)}</td>
                              <td className="p-2">{c.reason_code ?? "—"}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </article>
                ))}
              </div>
            ) : (
              <Empty>Chưa có kết quả ghép phôi.</Empty>
            )}
          </section>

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
