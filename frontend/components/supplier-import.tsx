"use client";
import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { phase2 } from "@/lib/api/phase2";
import type { Schema } from "@/lib/api/queries";
import { AdminAction, MutationError } from "./phase2-common";
import { Button } from "./ui/button";

export function SupplierImport({
  supplierId,
  onCommitted,
}: {
  supplierId: string;
  onCommitted: () => void;
}) {
  const [preview, setPreview] = useState<Schema<"ImportPreview"> | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const upload = useMutation({
    mutationFn: (file: File) => phase2.importPreview(supplierId, file),
    onSuccess: (result) => {
      setPreview(result);
      setConfirmed(false);
    },
  });
  const commit = useMutation({
    mutationFn: () => phase2.importCommit(supplierId, preview!.id),
    onSuccess: (result) => {
      setPreview(result);
      onCommitted();
    },
  });
  return (
    <AdminAction>
      <section className="panel space-y-4">
        <h2 className="font-semibold">Nhập catalog CSV</h2>
        <p className="text-sm">
          1. Tải file → 2. Kiểm tra báo cáo → 3. Xác nhận ghi dữ liệu. Dùng tên
          cột của BlankRevisionV1; các ô cấu trúc dùng JSON.
        </p>
        <label className="field">
          File CSV / JSON
          <input
            type="file"
            accept=".csv,.json,text/csv,application/json"
            disabled={upload.isPending || commit.isPending}
            onChange={(e) => {
              const file = e.target.files?.[0];
              setPreview(null);
              setConfirmed(false);
              if (file) upload.mutate(file);
            }}
          />
        </label>
        <MutationError error={upload.error} />
        {preview && (
          <>
            <p role="status">
              {preview.status === "committed"
                ? "Đã ghi catalog"
                : "Bản xem trước"}{" "}
              · {preview.row_count} dòng
            </p>
            <h3 className="font-medium">Vấn đề từng dòng và trùng lặp</h3>
            <pre className="max-h-96 overflow-auto whitespace-pre-wrap rounded bg-neutral-50 p-3 text-xs">
              {JSON.stringify(preview.report, null, 2)}
            </pre>
            {preview.status === "previewed" && (
              <>
                <label className="flex gap-2">
                  <input
                    type="checkbox"
                    checked={confirmed}
                    onChange={(e) => setConfirmed(e.target.checked)}
                  />
                  Tôi đã kiểm tra báo cáo và xác nhận ghi catalog
                </label>
                <Button
                  disabled={!confirmed || commit.isPending}
                  onClick={() => commit.mutate()}
                >
                  Ghi catalog
                </Button>
              </>
            )}
            <MutationError error={commit.error} />
          </>
        )}
      </section>
    </AdminAction>
  );
}
