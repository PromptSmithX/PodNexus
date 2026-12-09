"use client";
import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { phase2 } from "@/lib/api/phase2";
import type { Schema } from "@/lib/api/queries";
import { Button } from "./ui/button";
import { Modal } from "./ui/dialog";
import { MutationError } from "./phase2-common";

export function IdeaReviewActions({
  id,
  revisionId,
  canApprove,
  onReviewed,
}: {
  id: string;
  revisionId: string | null;
  canApprove: boolean;
  onReviewed: () => void;
}) {
  const [decision, setDecision] = useState<"approved" | "rejected" | null>(
    null,
  );
  const mutation = useMutation({
    mutationFn: (body: Schema<"IdeaReviewCreate">) =>
      phase2.reviewIdea(id, body),
    onSuccess: () => {
      setDecision(null);
      onReviewed();
    },
  });
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <Button
          disabled={!revisionId || !canApprove || mutation.isPending}
          onClick={() => setDecision("approved")}
        >
          Phê duyệt
        </Button>
        <Button
          variant="outline"
          disabled={!revisionId || mutation.isPending}
          onClick={() => setDecision("rejected")}
        >
          Từ chối
        </Button>
        <Button
          variant="outline"
          disabled={!revisionId || mutation.isPending}
          onClick={() =>
            revisionId &&
            mutation.mutate({ idea_revision_id: revisionId, decision: "saved" })
          }
        >
          Lưu
        </Button>
      </div>
      <MutationError error={mutation.error} />
      <Modal
        open={decision !== null}
        onOpenChange={(open) => {
          if (!open) setDecision(null);
        }}
        title={
          decision === "rejected" ? "Từ chối ý tưởng" : "Phê duyệt ý tưởng"
        }
        description="Quyết định gắn với phiên bản hiện tại. Phê duyệt để phát triển thiết kế, không xác nhận sẵn sàng in hay bán."
      >
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (!revisionId || !decision) return;
            const form = new FormData(e.currentTarget);
            if (
              decision === "rejected" &&
              !String(form.get("reason_text")).trim()
            )
              return;
            mutation.mutate({
              idea_revision_id: revisionId,
              decision,
              reason_code:
                decision === "rejected"
                  ? String(form.get("reason_code"))
                  : null,
              reason_text:
                decision === "rejected"
                  ? String(form.get("reason_text")).trim()
                  : null,
            });
          }}
        >
          {decision === "rejected" && (
            <>
              <label className="field">
                Mã lý do
                <select name="reason_code" required defaultValue="">
                  <option value="" disabled>
                    Chọn lý do
                  </option>
                  <option value="insufficient_evidence">
                    Thiếu bằng chứng
                  </option>
                  <option value="supplier_fit">Phôi không phù hợp</option>
                  <option value="originality">Cần khác biệt hơn</option>
                  <option value="layout">Bố cục chưa phù hợp</option>
                  <option value="other">Lý do khác</option>
                </select>
              </label>
              <label className="field">
                Giải thích
                <textarea name="reason_text" required />
              </label>
            </>
          )}
          <MutationError error={mutation.error} />
          <Button type="submit" disabled={mutation.isPending}>
            Xác nhận
          </Button>
        </form>
      </Modal>
    </div>
  );
}
export function BulkApprove({
  items,
  onReviewed,
}: {
  items: { id: string; current_revision_id: string | null }[];
  onReviewed: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [results, setResults] = useState<{ id: string; message: string }[]>([]);
  const mutation = useMutation({
    mutationFn: async () => {
      const completed: { id: string; message: string }[] = [];
      for (const item of items) {
        try {
          if (!item.current_revision_id)
            throw new Error("Chưa có phiên bản để duyệt");
          await phase2.reviewIdea(item.id, {
            idea_revision_id: item.current_revision_id,
            decision: "approved",
          });
          completed.push({ id: item.id, message: "Đã phê duyệt" });
        } catch (error) {
          completed.push({
            id: item.id,
            message:
              error instanceof Error
                ? `Lỗi: ${error.message}`
                : "Không thể duyệt",
          });
        }
        setResults([...completed]);
      }
    },
    onSuccess: onReviewed,
  });
  return (
    <>
      <Button
        disabled={!items.length || mutation.isPending}
        onClick={() => {
          setResults([]);
          setOpen(true);
        }}
      >
        Phê duyệt đã chọn ({items.length})
      </Button>
      <Modal
        open={open}
        onOpenChange={(v) => {
          if (!mutation.isPending) setOpen(v);
        }}
        title="Phê duyệt hàng loạt"
        description="Kiểm tra từng phiên bản riêng; lỗi một mục không che kết quả của các mục khác."
      >
        <Button
          disabled={mutation.isPending || results.length > 0}
          onClick={() => mutation.mutate()}
        >
          Xác nhận phê duyệt
        </Button>
        <ul aria-live="polite" className="mt-4 space-y-2">
          {results.map((result) => (
            <li key={result.id}>
              {result.id}: {result.message}
            </li>
          ))}
        </ul>
      </Modal>
    </>
  );
}
