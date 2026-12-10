"use client";

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { phase2 } from "@/lib/api/phase2";
import type { Schema } from "@/lib/api/queries";
import { date } from "./common";
import { MutationError, unknown } from "./phase2-common";
import { Button } from "./ui/button";
import { Modal } from "./ui/dialog";

const counterLabels: Record<keyof Schema<"RunCountersV2">, string> = {
  plans_created: "Kế hoạch đã tạo",
  tasks_succeeded: "Tác vụ hoàn thành",
  tasks_failed: "Tác vụ thất bại",
  tasks_blocked: "Tác vụ bị chặn",
  muse_submissions: "Lượt gửi Muse",
  assets_created: "Tài nguyên đã tạo",
  qa_passed: "QA đạt",
  packages_validated: "Gói đã xác thực",
  eligible: "Đủ điều kiện",
  analyzed: "Đã phân tích",
  matched: "Đã ghép phôi",
  sourcing_required: "Cần tìm phôi",
  ideas_proposed: "Ý tưởng đề xuất",
  duplicate_rejected: "Trùng lặp",
  validation_failed: "Kiểm tra thất bại",
  qa_failed: "QA thất bại",
  images_succeeded: "Ảnh hoàn thành",
  review_ready: "Sẵn sàng duyệt",
};

export function DevelopmentCounters({
  counters,
}: {
  counters: Schema<"RunCountersV2">;
}) {
  return (
    <dl className="grid grid-cols-2 gap-3 lg:grid-cols-5">
      {Object.entries(counterLabels).map(([key, title]) => (
        <div className="panel" key={key}>
          <dt className="text-xs text-neutral-500">{title}</dt>
          <dd className="mt-2 text-2xl">
            {counters[key as keyof typeof counterLabels] ?? unknown}
          </dd>
        </div>
      ))}
    </dl>
  );
}

export function StageRetry({
  id,
  ambiguous,
  onRetried,
}: {
  id: string;
  ambiguous: boolean;
  onRetried: () => void;
}) {
  const [confirm, setConfirm] = useState(false);
  const retry = useMutation({
    mutationFn: (confirmed: boolean) => phase2.retryStage(id, confirmed),
    onSuccess: () => {
      setConfirm(false);
      onRetried();
    },
  });

  return (
    <>
      <Button
        variant="outline"
        disabled={retry.isPending}
        onClick={() => (ambiguous ? setConfirm(true) : retry.mutate(false))}
      >
        Thử lại bước
      </Button>
      <MutationError error={retry.error} />
      <Modal
        open={confirm}
        onOpenChange={setConfirm}
        title="Xác nhận gửi lại không rõ kết quả"
        description="Yêu cầu trước có thể đã được nhận. Gửi lại có thể tạo ảnh trùng và phát sinh chi phí."
      >
        <Button disabled={retry.isPending} onClick={() => retry.mutate(true)}>
          Tôi hiểu, gửi lại
        </Button>
      </Modal>
    </>
  );
}

export function RunEventItem({
  event,
  onRetried,
  stageSpend,
}: {
  event: Schema<"WorkflowEventItem">;
  onRetried: () => void;
  stageSpend?: string;
}) {
  return (
    <li className="panel">
      <p>
        {date(event.created_at)} · {event.stage ?? unknown} · {event.event_type}
      </p>
      <p>{event.reason_code ?? "Không có lý do bổ sung"}</p>
      <p>
        {event.provider ?? unknown} · {event.model ?? unknown} · Chi phí theo
        bước: {stageSpend == null ? unknown : `USD ${stageSpend}`}
      </p>
      {event.usage && (
        <p>
          Token vào: {event.usage.input_tokens ?? unknown} · ra:{" "}
          {event.usage.output_tokens ?? unknown}
        </p>
      )}
      {event.stage_job_id &&
        /failed|blocked|ambiguous/.test(event.event_type) && (
          <StageRetry
            id={event.stage_job_id}
            ambiguous={event.event_type.includes("ambiguous")}
            onRetried={onRetried}
          />
        )}
    </li>
  );
}
