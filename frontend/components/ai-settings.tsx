"use client";
import { useQuery } from "@tanstack/react-query";
import { phase2 } from "@/lib/api/phase2";
import { useUrlState } from "@/lib/url-state";
import { Badge, date, Empty, PageTitle, Pagination } from "./common";
import { FixtureBanner, QueryContent, unknown } from "./phase2-common";

const reasons: Record<string, string> = {
  ai_live_disabled: "AI live đang tắt",
  gemini_key_missing: "Chưa cấu hình xác thực Gemini",
  vision_model_missing: "Chưa cấu hình mô hình phân tích ảnh",
  reasoning_model_missing: "Chưa cấu hình mô hình suy luận",
  budget_zero: "Ngân sách chưa được cấp",
  price_cap_missing: "Chưa đặt giới hạn chi phí mỗi yêu cầu",
  fixture_configured_forbidden: "Fixture chỉ dùng mock",
  workflow_disabled: "Workflow đang tắt",
  muse_unavailable: "Muse chưa sẵn sàng",
  auth: "Cần xác thực provider",
  quota: "Đã hết hạn mức",
  disabled: "Provider bị tắt",
  budget_exceeded: "Vượt ngân sách",
};
export const providerReason = (code: string) =>
  reasons[code] ?? "Provider chưa sẵn sàng (mã chưa được hỗ trợ)";
export function ProviderStatus() {
  const query = useQuery({
    queryKey: ["phase2", "providers"],
    queryFn: ({ signal }) => phase2.providers(signal),
  });
  return (
    <QueryContent query={query}>
      {(providers) =>
        providers.length ? (
          <div className="grid gap-4 md:grid-cols-3">
            {providers.map((p) => (
              <article className="panel space-y-2" key={p.operation}>
                <h2 className="font-semibold">
                  {p.operation === "image"
                    ? "Tạo ảnh · Muse"
                    : p.operation === "vision"
                      ? "Đọc ảnh"
                      : "Suy luận"}
                </h2>
                <p>
                  {p.provider} · {p.model ?? unknown}
                </p>
                <Badge status={p.ready ? "succeeded" : "blocked"} />
                <ul>
                  {p.reason_codes.map((code) => (
                    <li key={code}>{providerReason(code)}</li>
                  ))}
                </ul>
              </article>
            ))}
          </div>
        ) : (
          <Empty>Chưa có trạng thái provider.</Empty>
        )
      }
    </QueryContent>
  );
}
export function AISettings() {
  const url = useUrlState();
  const usage = useQuery({
    queryKey: ["phase2", "usage", url.cursor],
    queryFn: ({ signal }) => phase2.usage({ cursor: url.cursor }, signal),
  });
  return (
    <>
      <PageTitle
        title="Cấu hình AI"
        description="Khả năng và mức sẵn sàng do máy chủ cung cấp. Thông tin xác thực được cấu hình trên máy chủ."
      />
      <ProviderStatus />
      <h2 className="my-6 text-lg font-semibold">Sử dụng và chi phí</h2>
      <QueryContent query={usage}>
        {(data) => (
          <>
            {data.items.length ? (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead>
                    <tr>
                      {[
                        "Thời điểm",
                        "Nguồn",
                        "Provider / tác vụ",
                        "Token vào / ra",
                        "Ảnh",
                        "Chi phí USD",
                      ].map((title) => (
                        <th className="p-3" key={title}>
                          {title}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((item) => (
                      <tr className="border-t" key={item.id}>
                        <td className="p-3">{date(item.created_at)}</td>
                        <td>
                          <FixtureBanner origin={item.data_origin} />
                          <Badge status={item.data_origin} />
                        </td>
                        <td>
                          {item.provider} / {item.operation}
                        </td>
                        <td>
                          {item.usage.input_tokens ?? unknown} /{" "}
                          {item.usage.output_tokens ?? unknown}
                        </td>
                        <td>{item.images ?? unknown}</td>
                        <td>
                          {item.cost_usd ?? unknown} ·{" "}
                          <Badge status={item.cost_status} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty>Chưa có sử dụng AI được ghi nhận.</Empty>
            )}
            <Pagination
              hasMore={data.has_more}
              nextCursor={data.next_cursor}
              {...url}
            />
          </>
        )}
      </QueryContent>
    </>
  );
}
