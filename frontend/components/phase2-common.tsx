"use client";
import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { ApiError } from "@/lib/api/client";
import { queries } from "@/lib/api/queries";
import { ErrorState, Loading, Empty } from "./common";

export const unknown = "Chưa rõ";
export function FixtureBanner({ origin }: { origin?: string }) {
  return origin === "fixture" ? (
    <p
      role="status"
      className="rounded border border-amber-300 bg-amber-50 p-3 text-sm"
    >
      FIXTURE · SYNTHETIC — dữ liệu thử nghiệm
    </p>
  ) : null;
}
export function MutationError({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <p role="alert" className="error-panel">
      {error instanceof ApiError && error.status === 409
        ? "Phiên bản đã thay đổi. Tải lại trước khi duyệt. "
        : ""}
      {error instanceof Error ? error.message : "Thao tác thất bại."}
    </p>
  );
}
export function QueryContent<T>({
  query,
  children,
}: {
  query: {
    isPending: boolean;
    error: unknown;
    data?: T;
    refetch: () => unknown;
  };
  children: (data: T) => ReactNode;
}) {
  if (query.isPending) return <Loading />;
  if (query.error)
    return (
      <ErrorState error={query.error} retry={() => void query.refetch()} />
    );
  return query.data === undefined ? <Empty /> : children(query.data);
}
// No role introspection endpoint exists; the server authorizes every mutation.
export function AdminAction({ children }: { children: ReactNode }) {
  return (
    <div className="space-y-3">
      <p className="text-xs text-neutral-500">
        Thao tác quản trị · máy chủ kiểm tra quyền truy cập
      </p>
      {children}
    </div>
  );
}
export function useSourceOptions() {
  return useQuery({
    queryKey: ["phase2", "sources"],
    queryFn: ({ signal }) => queries.sources({ limit: 100 }, signal),
  });
}
