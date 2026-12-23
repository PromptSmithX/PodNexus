"use client";
import Link from "next/link";
import type { ReactNode } from "react";
import { ApiError } from "@/lib/api/client";
import type { Schema } from "@/lib/api/queries";
import { Button } from "./ui/button";

export const missing = "Chưa thu thập";
export function value(input: unknown): string {
  if (input === null || input === undefined) return missing;
  if (typeof input === "boolean") return input ? "Có" : "Không";
  return typeof input === "object" ? JSON.stringify(input) : String(input);
}
export function date(input?: string | null) {
  return input
    ? new Date(input).toLocaleString("vi-VN", { timeZone: "Asia/Ho_Chi_Minh" })
    : missing;
}
export function money(price?: string | null, currency?: string | null) {
  if (price == null) return missing;
  const amount = Number(price);
  if (!Number.isFinite(amount)) return value(price);
  if (currency) {
    try {
      // Currency defaults supply the correct fraction digits (USD 2, JPY 0, KWD 3).
      return new Intl.NumberFormat("en-US", {
        style: "currency",
        currency,
        currencyDisplay: "code",
      }).format(amount);
    } catch {
      /* Preserve unrecognized currency metadata in the fallback. */
    }
  }
  return `${new Intl.NumberFormat("en-US", { maximumFractionDigits: 20 }).format(amount)} ${currency ?? "(chưa biết tiền tệ)"}`;
}
export function rating(input?: string | null) {
  if (input == null) return missing;
  const amount = Number(input);
  return Number.isFinite(amount)
    ? new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(
        amount,
      )
    : input;
}
export function collectionName(
  collection: Pick<Schema<"CollectionItem">, "title" | "canonical_url">,
) {
  if (collection.title?.trim()) return collection.title;
  try {
    return new URL(collection.canonical_url).pathname;
  } catch {
    return collection.canonical_url;
  }
}
export function CollectionTitle({
  collection,
}: {
  collection: Schema<"CollectionItem">;
}) {
  return (
    <>
      {collectionName(collection)}
      {!collection.title?.trim() && (
        <>
          {" "}
          <span className="ml-2 text-xs font-normal text-neutral-500">
            chưa có tiêu đề
          </span>
        </>
      )}
    </>
  );
}
const labels: Record<string, string> = {
  fixture: "Demo / fixture",
  authorized_live: "Live",
  authorized_import: "Nhập được cấp phép",
  pending: "Chờ phê duyệt",
  approved: "Đã phê duyệt",
  revoked: "Đã thu hồi",
  discovered: "Đã phát hiện",
  partial: "Một phần",
  complete: "Đầy đủ",
  failed: "Lỗi",
  blocked: "Bị chặn",
  not_attempted: "Chưa thực hiện",
  complete_for_observed_scope: "Đủ phạm vi đã quan sát",
  queued: "Đang chờ",
  running: "Đang chạy",
  succeeded: "Hoàn thành",
  canceled: "Đã hủy",
  retry_wait: "Chờ thử lại",
  metadata_only: "Chỉ metadata",
  downloaded: "Đã lưu",
  observed: "Đã quan sát",
  inferred: "Suy luận",
  unknown: "Không phân loại được",
  ornament: "Đồ treo trang trí",
  mug: "Cốc",
  plaque: "Bảng trang trí",
  blanket: "Chăn",
  t_shirt: "Áo thun",
  ceramic: "Gốm",
  acrylic: "Acrylic",
  wood: "Gỗ",
  fabric: "Vải",
  circle: "Tròn",
  rectangle: "Chữ nhật",
  heart: "Trái tim",
  custom: "Tùy chỉnh",
};
export const label = (input?: string | null) =>
  input == null ? missing : (labels[input] ?? input);
export function Badge({ status }: { status: string | null | undefined }) {
  const tone = [
    "approved",
    "complete",
    "succeeded",
    "observed",
    "complete_for_observed_scope",
    "downloaded",
  ].includes(status ?? "")
    ? "badge-ok"
    : ["failed", "blocked", "revoked"].includes(status ?? "")
      ? "badge-error"
      : [
            "partial",
            "pending",
            "not_attempted",
            "metadata_only",
            "inferred",
          ].includes(status ?? "")
        ? "badge-warn"
        : "badge-neutral";
  return <span className={`badge ${tone}`}>{label(status)}</span>;
}
export function PageTitle({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <header className="mb-7 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="break-words text-2xl font-bold tracking-tight text-[#14181f]">
          {title}
        </h1>
        {description && (
          <p className="mt-1.5 max-w-2xl text-sm text-[#5f6672]">
            {description}
          </p>
        )}
      </div>
      {action}
    </header>
  );
}
export function Loading() {
  return (
    <div role="status" aria-label="Đang tải dữ liệu" className="space-y-4">
      <span className="sr-only">Đang tải dữ liệu…</span>
      {[1, 2, 3].map((n) => (
        <div key={n} className="h-24 animate-pulse rounded-xl bg-[#e9ecf1]" />
      ))}
    </div>
  );
}
export function ErrorState({
  error,
  retry,
}: {
  error: unknown;
  retry: () => void;
}) {
  return (
    <div role="alert" className="error-panel">
      <p className="font-medium">
        {error instanceof ApiError && error.status === 403
          ? "Bạn không có quyền thực hiện thao tác này."
          : "Không thể tải dữ liệu."}
      </p>
      <p>{error instanceof Error ? error.message : "Lỗi không xác định"}</p>
      {error instanceof ApiError && (
        <p className="text-xs">
          {error.envelope.code} · Mã yêu cầu: {error.envelope.request_id}
        </p>
      )}
      <Button variant="outline" onClick={retry}>
        Thử lại
      </Button>
    </div>
  );
}
export function Empty({ children }: { children?: ReactNode }) {
  return (
    <div className="empty-state">
      <p className="font-medium">Chưa có dữ liệu</p>
      <div className="mt-2 text-sm text-neutral-500">
        {children ?? (
          <>
            Chạy một lượt fixture tại{" "}
            <Link className="text-link" href="/crawl-runs">
              Lượt thu thập
            </Link>{" "}
            hoặc điều chỉnh bộ lọc.
          </>
        )}
      </div>
    </div>
  );
}
export function ExternalLink({
  href,
  children,
  className = "text-link",
}: {
  href?: string | null;
  children: ReactNode;
  className?: string;
}) {
  if (!href || !/^https?:\/\//i.test(href)) return <span>{missing}</span>;
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className={className}
    >
      {children} ↗
    </a>
  );
}
export function ImagePlaceholder({
  image,
  title,
}: {
  image?: Schema<"ImageMeta"> | null;
  title?: string | null;
}) {
  // thumbnail_ref/storage_key are opaque, not an approved serving URL in the frozen API.
  return (
    <div
      className="image-placeholder"
      role="img"
      aria-label={`Ảnh chưa khả dụng: ${title ?? image?.alt_text ?? "sản phẩm"}`}
    >
      <span className="text-3xl text-neutral-300" aria-hidden="true">
        ▧
      </span>
      <span>{image ? "Ảnh metadata · xem nguồn" : "Chưa thu thập ảnh"}</span>
    </div>
  );
}
export function Pagination({
  hasMore,
  nextCursor,
  canPrevious,
  previous,
  next,
  busy = false,
}: {
  hasMore?: boolean;
  nextCursor?: string | null;
  canPrevious: boolean;
  previous: () => void;
  next: (cursor: string) => void;
  busy?: boolean;
}) {
  return (
    <nav
      aria-label="Phân trang"
      className="mt-6 flex items-center justify-end gap-3"
    >
      <Button
        variant="outline"
        disabled={!canPrevious || busy}
        onClick={previous}
      >
        Trước
      </Button>
      <Button
        variant="outline"
        disabled={!hasMore || !nextCursor || busy}
        onClick={() => nextCursor && next(nextCursor)}
      >
        Tiếp
      </Button>
    </nav>
  );
}
export function SelectFilter({
  label: name,
  value: selected,
  onChange,
  options,
  all = "Tất cả",
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: readonly (readonly [string, string])[];
  all?: string | null;
}) {
  return (
    <label className="field">
      <span>{name}</span>
      <select
        value={selected}
        onChange={(event) => onChange(event.target.value)}
      >
        {all !== null && <option value="">{all}</option>}
        {options.map(([v, text]) => (
          <option key={v} value={v}>
            {text}
          </option>
        ))}
      </select>
    </label>
  );
}
export const originOptions = [
  "fixture",
  "authorized_live",
  "authorized_import",
].map((v) => [v, label(v)] as const);
export const statusOptions = [
  "discovered",
  "partial",
  "complete",
  "failed",
].map((v) => [v, label(v)] as const);
export function SalesClaims({
  market,
}: {
  market?: Schema<"MarketSignals"> | null;
}) {
  return (
    <>
      {market?.sales_signals?.map((claim, i) => (
        <p key={i} className="mt-2 text-xs text-neutral-600">
          <strong>Claim từ nguồn (chưa xác minh): </strong>
          <span lang="en">{claim.raw_text}</span>
        </p>
      ))}
    </>
  );
}
