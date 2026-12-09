"use client";
import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { outputBlob } from "@/lib/api/images";
import { phase2 } from "@/lib/api/phase2";
import { Badge } from "./common";
import { MutationError } from "./phase2-common";
import { Button } from "./ui/button";
import { Modal } from "./ui/dialog";

export function StoredVisual({
  generationId,
  index = 0,
  title,
}: {
  generationId: string;
  index?: number;
  title: string;
}) {
  const [url, setUrl] = useState<string>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let canceled = false;
    let objectUrl: string | undefined;
    outputBlob(generationId, index)
      .then((blob) => {
        if (canceled) return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      .catch(() => {
        if (!canceled) setFailed(true);
      });
    return () => {
      canceled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [generationId, index]);
  // Stored output bytes are authenticated; opaque storage keys and remote URLs are never image src values.
  if (!url) {
    return (
      <div
        role="img"
        aria-label={title}
        className="flex aspect-square items-center justify-center rounded bg-neutral-100 text-sm"
      >
        {failed ? "Ảnh chưa khả dụng" : "Đang tải ảnh…"}
      </div>
    );
  }
  return (
    /* eslint-disable-next-line @next/next/no-img-element */
    <img
      className="aspect-square w-full rounded object-contain"
      src={url}
      alt={title}
    />
  );
}
export function VisualGeneration({ id, title }: { id: string; title: string }) {
  const [confirm, setConfirm] = useState(false);
  const query = useQuery({
    queryKey: ["phase2", "generation", id],
    queryFn: ({ signal }) => phase2.generation(id, signal),
    refetchInterval: (q) =>
      ["queued", "running", "submitting", "polling"].includes(
        q.state.data?.status ?? "",
      )
        ? 3000
        : false,
  });
  const retry = useMutation({
    mutationFn: (confirmed: boolean) => phase2.retryGeneration(id, confirmed),
    onSuccess: () => {
      setConfirm(false);
      void query.refetch();
    },
  });
  return (
    <div className="space-y-3">
      <h3>{title}</h3>
      <Badge status={query.data?.status} />
      {query.data?.status === "succeeded" && (
        <StoredVisual generationId={id} title={title} />
      )}
      {query.error && <MutationError error={query.error} />}
      {query.data && ["failed", "ambiguous"].includes(query.data.status) && (
        <Button
          variant="outline"
          disabled={retry.isPending}
          onClick={() =>
            query.data?.status === "ambiguous"
              ? setConfirm(true)
              : retry.mutate(false)
          }
        >
          Thử lại ảnh
        </Button>
      )}
      <MutationError error={retry.error} />
      <Modal
        open={confirm}
        onOpenChange={setConfirm}
        title="Xác nhận gửi lại ảnh"
        description="Kết quả lần gửi trước chưa rõ. Gửi lại có thể tạo ảnh trùng và phát sinh chi phí."
      >
        <Button disabled={retry.isPending} onClick={() => retry.mutate(true)}>
          Tôi hiểu, gửi lại ảnh
        </Button>
      </Modal>
    </div>
  );
}
