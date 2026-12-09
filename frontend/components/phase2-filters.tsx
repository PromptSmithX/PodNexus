"use client";
import { useUrlState } from "@/lib/url-state";
import { SelectFilter } from "./common";

export function enumValue<T extends string>(
  input: string | null,
  values: readonly T[],
): T | undefined {
  return values.find((value) => value === input);
}
export const pipelineStatuses = [
  "draft",
  "validation_failed",
  "needs_review",
  "review_ready",
  "sourcing_required",
] as const;
export const reviewStatuses = [
  "pending",
  "approved",
  "rejected",
  "needs_changes",
  "saved",
] as const;
export const origins = [
  "fixture",
  "authorized_live",
  "authorized_import",
] as const;
export const matchStatuses = [
  "exact_verified",
  "compatible_with_changes",
  "candidate_unverified",
  "incompatible",
] as const;
export const translations: Record<string, string> = {
  draft: "Bản nháp",
  validation_failed: "Không đạt kiểm tra",
  needs_review: "Cần xem xét",
  review_ready: "Sẵn sàng duyệt",
  sourcing_required: "Cần tìm phôi",
  pending: "Chờ duyệt",
  approved: "Đã duyệt",
  rejected: "Đã từ chối",
  needs_changes: "Cần thay đổi",
  saved: "Đã lưu",
  fixture: "Fixture",
  authorized_live: "Live được phép",
  authorized_import: "Nhập được phép",
  exact_verified: "Khớp đã xác minh",
  compatible_with_changes: "Cần điều chỉnh",
  candidate_unverified: "Ứng viên chưa xác minh",
  incompatible: "Không tương thích",
  scored: "Đủ bằng chứng chấm điểm",
  insufficient_evidence: "Không đủ bằng chứng",
  queued: "Đang chờ",
  running: "Đang chạy",
  succeeded: "Hoàn thành",
  failed: "Thất bại",
  invalid: "Không hợp lệ",
  candidate: "Ứng viên",
  suspended: "Tạm ngưng",
  available: "Có sẵn",
  limited: "Hạn chế",
  unavailable: "Không có sẵn",
  unknown: "Chưa rõ",
  verified: "Đã xác minh",
  unverified: "Chưa xác minh",
  template_unknown: "Chưa có template",
  score: "Điểm",
  created_at: "Mới nhất",
};
export function UrlSelect({
  name,
  title,
  values,
  defaultValue = "",
}: {
  name: string;
  title: string;
  values: readonly string[];
  defaultValue?: string;
}) {
  const url = useUrlState();
  return (
    <SelectFilter
      label={title}
      value={url.params.get(name) ?? defaultValue}
      onChange={(v) => url.set({ [name]: v })}
      options={values.map((v) => [v, translations[v] ?? v])}
    />
  );
}
export function UrlText({
  name,
  title,
  type = "text",
}: {
  name: string;
  title: string;
  type?: string;
}) {
  const url = useUrlState();
  return (
    <label className="field">
      {title}
      <input
        key={url.params.get(name) ?? ""}
        type={type}
        defaultValue={url.params.get(name) ?? ""}
        onBlur={(e) => {
          if (e.target.value !== (url.params.get(name) ?? ""))
            url.set({ [name]: e.target.value });
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter") e.currentTarget.blur();
        }}
      />
    </label>
  );
}
