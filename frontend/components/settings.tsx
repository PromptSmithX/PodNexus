"use client";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { baseUrl } from "@/lib/api/client";
import { queries } from "@/lib/api/queries";
import { ErrorState, PageTitle } from "./common";
import { Button } from "./ui/button";

export function Settings() {
  const [message, setMessage] = useState("");
  const client = useQueryClient();
  // Reading an actual API response lets the shared client detect X-Demo-Mode.
  const connection = useQuery({
    queryKey: ["settings-connection"],
    queryFn: ({ signal }) => queries.sources({ limit: 1 }, signal),
  });
  return (
    <>
      <PageTitle
        title="Cài đặt kết nối"
        description="Kết nối API của môi trường hiện tại và khóa truy cập tùy chọn."
      />
      <section className="panel max-w-2xl space-y-5">
        <div>
          <h2 className="section-title">API base URL</h2>
          <code className="break-all text-sm">{baseUrl}/api/v1</code>
          <p className="mt-2 text-sm text-neutral-500">
            Cấu hình qua NEXT_PUBLIC_API_BASE_URL. Thay đổi biến môi trường cần
            khởi động lại frontend.
          </p>
        </div>
        <form
          className="space-y-4"
          onSubmit={async (event) => {
            event.preventDefault();
            const form = event.currentTarget;
            const key = String(new FormData(form).get("api_key") ?? "").trim();
            try {
              if (key) localStorage.setItem("pod-api-key", key);
              else localStorage.removeItem("pod-api-key");
              setMessage(
                key
                  ? "Đã lưu API key trên trình duyệt này."
                  : "Đã xóa khóa trình duyệt; sử dụng khóa môi trường nếu có.",
              );
              form.reset();
              await client.resetQueries();
            } catch {
              setMessage("Không thể lưu khóa trong trình duyệt này.");
            }
          }}
        >
          <label className="field">
            <span>API key tùy chọn</span>
            <input
              name="api_key"
              type="password"
              autoComplete="off"
              placeholder="Nhập khóa mới hoặc để trống để xóa"
            />
          </label>
          <p className="text-xs text-neutral-500">
            Khóa lưu trong localStorage của trình duyệt, ưu tiên hơn
            NEXT_PUBLIC_API_KEY và gửi qua X-API-Key. Không đưa khóa quản trị
            vào frontend công khai.
          </p>
          <Button type="submit">Lưu kết nối</Button>
          <p role="status" className="text-sm">
            {message}
          </p>
        </form>
        {connection.isError && (
          <ErrorState
            error={connection.error}
            retry={() => {
              void connection.refetch();
            }}
          />
        )}
        {connection.isSuccess && (
          <p className="text-sm">
            Đã kết nối API. Chế độ demo được thông báo theo header X-Demo-Mode
            của máy chủ.
          </p>
        )}
      </section>
    </>
  );
}
