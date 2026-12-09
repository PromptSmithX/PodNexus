"use client";

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { phase2 } from "@/lib/api/phase2";
import type { Schema } from "@/lib/api/queries";
import { Badge, Empty, value } from "./common";
import { AdminAction, MutationError, unknown } from "./phase2-common";
import { Button } from "./ui/button";
import { Modal } from "./ui/dialog";

export function MatchReviewActions({
  matchId,
  onReviewed,
}: {
  matchId: string;
  onReviewed: () => void;
}) {
  const [decision, setDecision] = useState<"accepted" | "rejected" | null>(
    null,
  );
  const mutation = useMutation({
    mutationFn: (body: Schema<"MatchReview">) =>
      phase2.reviewMatch(matchId, body),
    onSuccess: () => {
      setDecision(null);
      onReviewed();
    },
  });

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          variant="outline"
          onClick={() => setDecision("accepted")}
        >
          Chấp nhận phôi
        </Button>
        <Button
          type="button"
          variant="outline"
          onClick={() => setDecision("rejected")}
        >
          Từ chối phôi
        </Button>
      </div>
      <Modal
        open={decision !== null}
        onOpenChange={(open) => {
          if (!open) setDecision(null);
        }}
        title={
          decision === "accepted" ? "Chấp nhận ghép phôi" : "Từ chối ghép phôi"
        }
        description="Ghi nhận lý do đánh giá của nhân viên đối với phương án ghép phôi này."
      >
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (!decision) return;
            const reason = String(
              new FormData(event.currentTarget).get("reason") ?? "",
            ).trim();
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

export function OpportunityMatchesSection({
  matches,
  onReviewed,
}: {
  matches: Schema<"MatchItem">[];
  onReviewed: () => void;
}) {
  return (
    <section className="panel space-y-4">
      <h2 className="text-lg font-semibold">
        So sánh ghép phôi ({matches.length})
      </h2>
      {matches.length ? (
        <div className="space-y-4">
          {matches.map((m) => (
            <article key={m.id} className="rounded border p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge status={m.result.status} />
                  <Badge status={m.review_status} />
                  <span className="text-sm">
                    Điểm: {m.result.score ?? unknown}
                  </span>
                  <span className="text-xs text-neutral-500">
                    Blank rev: {m.blank_revision_id}
                  </span>
                </div>
                <AdminAction>
                  <MatchReviewActions matchId={m.id} onReviewed={onReviewed} />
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
  );
}
