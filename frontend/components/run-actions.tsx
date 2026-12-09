"use client";
import { useId, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { allPages, queries, type Schema } from "@/lib/api/queries";
import { ErrorState, Loading, label } from "./common";
import { Button } from "./ui/button";
import { Modal } from "./ui/dialog";

export function ConfirmAction({
  title,
  description,
  action,
  disabled,
  disabledReason,
  onSuccess,
}: {
  title: string;
  description: string;
  action: () => Promise<unknown>;
  disabled?: boolean;
  disabledReason?: string;
  onSuccess?: () => void;
}) {
  const reasonId = useId();
  const [open, setOpen] = useState(false);
  const client = useQueryClient();
  const mutation = useMutation({
    mutationFn: action,
    onSuccess: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: ["runs"] }),
        client.invalidateQueries({ queryKey: ["run"] }),
        client.invalidateQueries({ queryKey: ["summary"] }),
      ]);
      setOpen(false);
      onSuccess?.();
    },
  });
  return (
    <div>
      <Button
        variant="outline"
        disabled={disabled}
        aria-describedby={disabledReason ? reasonId : undefined}
        onClick={() => {
          mutation.reset();
          setOpen(true);
        }}
      >
        {title}
      </Button>
      {disabledReason && (
        <p id={reasonId} className="mt-2 max-w-md text-xs text-neutral-500">
          {disabledReason}
        </p>
      )}
      <Modal
        open={open}
        onOpenChange={(v) => {
          if (!mutation.isPending) setOpen(v);
        }}
        title={`Xác nhận: ${title}`}
        description={description}
      >
        <div className="space-y-4">
          {mutation.isError && (
            <ErrorState
              error={mutation.error}
              retry={() => mutation.mutate()}
            />
          )}
          <div className="flex gap-3">
            <Button
              disabled={mutation.isPending}
              onClick={() => mutation.mutate()}
            >
              {mutation.isPending ? "Đang xử lý…" : "Xác nhận"}
            </Button>
            <Button
              variant="outline"
              disabled={mutation.isPending}
              onClick={() => setOpen(false)}
            >
              Quay lại
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
export function RunDialog({
  source,
  mode = "fixture",
  disabled = false,
  disabledReason,
}: {
  source?: Schema<"SourceListItem">;
  mode?: "fixture" | "live";
  disabled?: boolean;
  disabledReason?: string;
}) {
  const reasonId = useId();
  const [open, setOpen] = useState(false);
  const [levels, setLevels] = useState<Schema<"CrawlLevel">[]>([
    "discovery",
    "detail",
  ]);
  const router = useRouter();
  const client = useQueryClient();
  const sources = useQuery({
    queryKey: ["source-options"],
    queryFn: ({ signal }) =>
      allPages((cursor) => queries.sources({ cursor, limit: 100 }, signal)),
    enabled: open && !source,
  });
  const mutation = useMutation({
    mutationFn: queries.createRun,
    onSuccess: async (run) => {
      await client.invalidateQueries({ queryKey: ["runs"] });
      setOpen(false);
      router.push(`/crawl-runs/${run.id}`);
    },
  });
  const title =
    mode === "fixture" ? "Chạy fixture crawl" : "Chạy live được cấp phép";
  const availableLevels: Schema<"CrawlLevel">[] =
    mode === "live"
      ? (source?.permission_scope.levels ?? [])
      : ["discovery", "detail", "personalization"];
  return (
    <div>
      <Button
        disabled={disabled}
        aria-describedby={disabledReason ? reasonId : undefined}
        onClick={() => {
          mutation.reset();
          setLevels(
            mode === "fixture"
              ? ["discovery", "detail"]
              : availableLevels.filter((l) => l !== "personalization"),
          );
          setOpen(true);
        }}
      >
        {title}
      </Button>
      {disabledReason && (
        <p id={reasonId} className="mt-2 max-w-md text-xs text-neutral-500">
          {disabledReason}
        </p>
      )}
      <Modal
        open={open}
        onOpenChange={(v) => {
          if (!mutation.isPending) setOpen(v);
        }}
        title={title}
        description={
          mode === "fixture"
            ? "Đọc fixture offline, không gửi yêu cầu đến website nguồn. Mọi kết quả được ghi nhãn Demo / fixture."
            : "Chỉ chạy trong phạm vi quyền hiện có. API kiểm tra lại quyền, phạm vi và giới hạn trước khi tạo lượt thu thập."
        }
      >
        {!source && sources.isPending ? (
          <Loading />
        ) : !source && sources.isError ? (
          <ErrorState
            error={sources.error}
            retry={() => {
              void sources.refetch();
            }}
          />
        ) : (
          <form
            className="space-y-4"
            onSubmit={(event) => {
              event.preventDefault();
              const data = new FormData(event.currentTarget);
              mutation.mutate({
                source_id: source?.id ?? String(data.get("source_id")),
                mode,
                levels,
                fixture_set:
                  mode === "fixture" ? String(data.get("fixture_set")) : null,
                collection_ids: [],
                limits: {
                  max_products: Number(data.get("max_products")),
                  max_pages: Number(data.get("max_pages")),
                },
              });
            }}
          >
            {source ? (
              <p>Nguồn: {source.domain}</p>
            ) : (
              <label className="field">
                <span>Nguồn</span>
                <select name="source_id" required defaultValue="">
                  <option value="" disabled>
                    Chọn nguồn
                  </option>
                  {sources.data?.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.domain}
                    </option>
                  ))}
                </select>
                {sources.data?.length === 0 && (
                  <span>Chưa có nguồn. Cần khởi tạo nguồn trên API trước.</span>
                )}
              </label>
            )}
            {mode === "fixture" && (
              <label className="field">
                <span>Fixture set</span>
                <input
                  name="fixture_set"
                  required
                  pattern={"[a-zA-Z0-9_\\-]+"}
                  defaultValue="pawfecthouse"
                />
              </label>
            )}
            <fieldset>
              <legend className="mb-2 text-sm">Mức thu thập</legend>
              <div className="flex flex-wrap gap-4">
                {availableLevels.map((level) => (
                  <label
                    key={level}
                    className="flex items-center gap-2 text-sm"
                  >
                    <input
                      type="checkbox"
                      checked={levels.includes(level)}
                      onChange={(event) =>
                        setLevels((old) =>
                          event.target.checked
                            ? [...old, level]
                            : old.filter((l) => l !== level),
                        )
                      }
                    />
                    {
                      {
                        discovery: "Phát hiện",
                        detail: "Chi tiết",
                        personalization: "Cá nhân hóa",
                      }[level]
                    }
                  </label>
                ))}
              </div>
            </fieldset>
            <div className="grid grid-cols-2 gap-3">
              <label className="field">
                <span>Tối đa sản phẩm</span>
                <input
                  type="number"
                  name="max_products"
                  defaultValue={20}
                  min={1}
                  required
                />
              </label>
              <label className="field">
                <span>Tối đa trang</span>
                <input
                  type="number"
                  name="max_pages"
                  defaultValue={2}
                  min={1}
                  required
                />
              </label>
            </div>
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" required />
              <span>
                Tôi xác nhận tạo lượt thu thập{" "}
                {mode === "fixture"
                  ? "Demo / fixture"
                  : "live trong phạm vi đã cấp phép"}{" "}
                với cấu hình trên.
              </span>
            </label>
            {mutation.isError && (
              <ErrorState
                error={mutation.error}
                retry={() => {
                  if (mutation.variables) mutation.mutate(mutation.variables);
                }}
              />
            )}
            <Button
              type="submit"
              disabled={
                mutation.isPending ||
                levels.length === 0 ||
                (!source && !sources.data?.length)
              }
            >
              {mutation.isPending
                ? "Đang tạo…"
                : `Xác nhận ${label(mode) === mode ? mode : label(mode)}`}
            </Button>
          </form>
        )}
      </Modal>
    </div>
  );
}
