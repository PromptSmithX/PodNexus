"use client";

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  imageRequest,
  outputBlob,
  type Generation,
  type GenerationPage,
  type MuseStatus,
} from "@/lib/api/images";
import { Button } from "@/components/ui/button";

const statusLabels: Record<Generation["status"], string> = {
  queued: "Đang chờ",
  submitting: "Đang gửi",
  running: "Đang tạo ảnh",
  succeeded: "Hoàn tất",
  failed: "Lỗi",
  ambiguous: "Cần kiểm tra trong Muse",
  canceled: "Đã hủy",
};

export function connectionLabel(status?: MuseStatus) {
  if (!status) return "Đang kiểm tra Muse4AI…";
  if (status.muse4ai === "outdated") return "Phiên bản Muse4AI khác đang chạy";
  if (status.muse4ai === "starting") return "Muse4AI đang khởi động";
  if (status.muse4ai !== "running") return "Muse4AI chưa chạy";
  return {
    ready: "Sẵn sàng",
    needs_login: "Cần đăng nhập",
    quota_limited: "Hết lượt",
    error: "Không kết nối được Muse",
  }[status.connection];
}

function OutputImage({ id, index }: { id: string; index: number }) {
  const [url, setUrl] = useState<string>();
  const [error, setError] = useState(false);
  useEffect(() => {
    let canceled = false;
    let objectUrl: string | undefined;
    outputBlob(id, index)
      .then((blob) => {
        if (canceled) return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      .catch(() => {
        if (!canceled) setError(true);
      });
    return () => {
      canceled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [id, index]);
  if (!url)
    return (
      <p className="text-sm text-neutral-500">
        {error ? "Không tải được ảnh." : "Đang tải ảnh…"}
      </p>
    );
  return (
    <div className="space-y-2">
      <a
        href={url}
        target="_blank"
        rel="noreferrer"
        aria-label={`Mở ảnh ${index + 1}`}
      >
        {/* Authenticated blob URL; original generated dimensions vary. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={url}
          alt={`Ảnh đã tạo ${index + 1}`}
          className="aspect-square w-full rounded-md border object-contain"
        />
      </a>
      <a
        href={url}
        download={`muse-${id}-${index + 1}`}
        className="text-sm underline"
      >
        Tải ảnh {index + 1}
      </a>
    </div>
  );
}

export function Images() {
  const client = useQueryClient();
  const [prompt, setPrompt] = useState("");
  const [repeat, setRepeat] = useState(1);
  const [reference, setReference] = useState<File>();
  const [preview, setPreview] = useState<string>();
  const [cursor, setCursor] = useState<string | null>(null);
  const [formError, setFormError] = useState<string>();
  const [confirmation, setConfirmation] = useState<string>();
  const status = useQuery({
    queryKey: ["muse-status"],
    queryFn: () => imageRequest<MuseStatus>("/muse/status"),
    refetchInterval: 2500,
  });
  const history = useQuery({
    queryKey: ["image-generations", cursor],
    queryFn: () =>
      imageRequest<GenerationPage>(
        `/image-generations?limit=12${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`,
      ),
    refetchInterval: 3000,
  });
  const refresh = () => {
    void client.invalidateQueries({ queryKey: ["image-generations"] });
    void client.invalidateQueries({ queryKey: ["muse-status"] });
  };
  const action = useMutation({
    mutationFn: (name: string) =>
      imageRequest<MuseStatus>(`/muse/${name}`, { method: "POST" }),
    onSuccess: refresh,
  });
  const create = useMutation({
    mutationFn: async () => {
      const data = new FormData();
      data.set("prompt", prompt.trim());
      data.set("repeat", String(repeat));
      if (reference) data.set("reference", reference);
      return imageRequest<Generation>("/image-generations", {
        method: "POST",
        body: data,
      });
    },
    onSuccess: () => {
      setCursor(null);
      refresh();
    },
  });
  const retry = useMutation({
    mutationFn: ({ id, confirmed }: { id: string; confirmed: boolean }) =>
      imageRequest<Generation>(
        `/image-generations/${encodeURIComponent(id)}/retry`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ confirm_ambiguous: confirmed }),
        },
      ),
    onSuccess: () => {
      setConfirmation(undefined);
      setCursor(null);
      refresh();
    },
  });

  useEffect(() => {
    return () => {
      if (preview) URL.revokeObjectURL(preview);
    };
  }, [preview]);
  const ready =
    status.data?.muse4ai === "running" && status.data.connection === "ready";
  const error =
    formError ??
    create.error?.message ??
    action.error?.message ??
    retry.error?.message ??
    status.error?.message ??
    history.error?.message;
  return (
    <main className="mx-auto max-w-6xl space-y-7 p-6 lg:p-10">
      <div>
        <h1 className="text-2xl font-semibold">Tạo ảnh</h1>
        <p className="mt-2 text-sm text-neutral-600">
          Tạo ảnh từ mô tả hoặc ảnh tham chiếu qua tài khoản Muse của bạn.
        </p>
      </div>
      <section
        aria-label="Kết nối Muse"
        className="space-y-4 rounded-lg border bg-white p-5"
      >
        <div>
          <h2 className="font-semibold">{connectionLabel(status.data)}</h2>
          <p className="mt-1 text-sm text-neutral-500">
            {status.data?.message ??
              "Đăng nhập trong cửa sổ Muse4AI trên máy chủ chạy ứng dụng."}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            disabled={action.isPending}
            onClick={() => action.mutate("login")}
          >
            Đăng nhập Muse
          </Button>
          <Button
            variant="outline"
            disabled={action.isPending || status.data?.muse4ai !== "running"}
            onClick={() => action.mutate("signout")}
          >
            Đổi tài khoản / Đăng xuất
          </Button>
          {status.data?.muse4ai === "outdated" && (
            <Button
              disabled={action.isPending}
              onClick={() => action.mutate("use-bundled")}
            >
              Dùng bản đi kèm
            </Button>
          )}
        </div>
      </section>
      {error && (
        <p
          role="alert"
          className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-800"
        >
          {error}
        </p>
      )}
      <form
        className="space-y-4 rounded-lg border bg-white p-5"
        onSubmit={(e) => {
          e.preventDefault();
          setFormError(undefined);
          create.mutate();
        }}
      >
        <label className="block text-sm font-medium" htmlFor="image-prompt">
          Mô tả ảnh
        </label>
        <textarea
          id="image-prompt"
          required
          maxLength={4000}
          rows={5}
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          className="w-full rounded-md border p-3 text-sm"
          placeholder="Mô tả chủ thể, phong cách, màu sắc và bố cục…"
        />
        <div className="flex flex-wrap items-start gap-6">
          <div className="space-y-2">
            <label
              className="block text-sm font-medium"
              htmlFor="image-reference"
            >
              Ảnh tham chiếu (tùy chọn)
            </label>
            <input
              id="image-reference"
              type="file"
              accept="image/png,image/jpeg,image/webp"
              onChange={(e) => {
                const file = e.target.files?.[0];
                setFormError(undefined);
                if (
                  file &&
                  (!["image/png", "image/jpeg", "image/webp"].includes(
                    file.type,
                  ) ||
                    file.size > 20 * 1024 * 1024)
                ) {
                  setFormError("Chọn PNG, JPEG hoặc WEBP tối đa 20 MiB.");
                  e.target.value = "";
                  setReference(undefined);
                  return;
                }
                setReference(file);
                setPreview(file ? URL.createObjectURL(file) : undefined);
              }}
              className="max-w-full text-sm"
            />
            {reference && preview && (
              <div className="flex items-start gap-3">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={preview}
                  alt="Ảnh tham chiếu đã chọn"
                  className="h-24 w-24 rounded border object-contain"
                />
                <Button
                  type="button"
                  variant="ghost"
                  onClick={() => {
                    setReference(undefined);
                    const input = document.getElementById(
                      "image-reference",
                    ) as HTMLInputElement;
                    input.value = "";
                  }}
                >
                  Bỏ ảnh
                </Button>
              </div>
            )}
          </div>
          <label className="space-y-2 text-sm font-medium">
            Số ảnh
            <select
              aria-label="Số ảnh"
              value={repeat}
              onChange={(e) => setRepeat(Number(e.target.value))}
              className="block rounded-md border p-2"
            >
              {[1, 2, 3, 4].map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </label>
        </div>
        <Button
          disabled={!ready || !prompt.trim() || create.isPending}
          type="submit"
        >
          {create.isPending ? "Đang gửi…" : "Tạo ảnh"}
        </Button>
        {!ready && (
          <p className="text-sm text-neutral-500">
            Kết nối Muse cần sẵn sàng để tạo ảnh.
          </p>
        )}
      </form>
      <section aria-label="Lịch sử tạo ảnh" className="space-y-4">
        <h2 className="text-lg font-semibold">Lịch sử tạo ảnh</h2>
        {history.isPending && <p>Đang tải lịch sử…</p>}
        {history.data?.items.length === 0 && (
          <p className="text-sm text-neutral-500">Chưa có lượt tạo ảnh.</p>
        )}
        {history.data?.items.map((item) => (
          <article
            key={item.id}
            className="space-y-4 rounded-lg border bg-white p-5"
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <span
                className={`rounded px-2 py-1 text-xs ${item.status === "succeeded" ? "bg-green-50 text-green-800" : ["failed", "ambiguous"].includes(item.status) ? "bg-amber-50 text-amber-900" : "bg-neutral-100"}`}
              >
                {statusLabels[item.status]}
              </span>
              <time
                className="text-xs text-neutral-500"
                dateTime={item.created_at}
              >
                {new Date(item.created_at).toLocaleString("vi-VN")}
              </time>
            </div>
            <p className="whitespace-pre-wrap text-sm">{item.prompt}</p>
            {item.error && (
              <p className="text-sm text-amber-900">{item.error.message}</p>
            )}
            {item.outputs.length > 0 && (
              <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
                {item.outputs.map((_, i) => (
                  <OutputImage key={i} id={item.id} index={i} />
                ))}
              </div>
            )}
            {item.status === "failed" && (
              <Button
                variant="outline"
                disabled={retry.isPending}
                onClick={() => retry.mutate({ id: item.id, confirmed: false })}
              >
                Thử lại
              </Button>
            )}
            {item.status === "ambiguous" && (
              <div className="space-y-3 text-sm">
                <p>
                  Yêu cầu có thể đã được Muse nhận. Kiểm tra trong Muse trước
                  khi gửi lại; gửi lại có thể tạo trùng và dùng thêm lượt.
                </p>
                {confirmation === item.id ? (
                  <div className="flex flex-wrap gap-2">
                    <Button
                      disabled={retry.isPending}
                      onClick={() =>
                        retry.mutate({ id: item.id, confirmed: true })
                      }
                    >
                      Tôi đã kiểm tra, chấp nhận tạo trùng
                    </Button>
                    <Button
                      variant="ghost"
                      onClick={() => setConfirmation(undefined)}
                    >
                      Hủy
                    </Button>
                  </div>
                ) : (
                  <Button
                    variant="outline"
                    onClick={() => setConfirmation(item.id)}
                  >
                    Tôi muốn gửi lại
                  </Button>
                )}
              </div>
            )}
          </article>
        ))}
        <div className="flex gap-2">
          {cursor && (
            <Button variant="outline" onClick={() => setCursor(null)}>
              Mới nhất
            </Button>
          )}
          {history.data?.has_more && (
            <Button
              variant="outline"
              onClick={() => setCursor(history.data?.next_cursor ?? null)}
            >
              Trang tiếp
            </Button>
          )}
        </div>
      </section>
    </main>
  );
}
