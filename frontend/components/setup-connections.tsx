"use client";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { master } from "@/lib/api/master";
import type { Schema } from "@/lib/api/queries";
import { PageTitle, date } from "./common";
import { MutationError, QueryContent } from "./phase2-common";
import { Button } from "./ui/button";

const states = {
  not_configured: "Chưa cấu hình",
  connected: "Đã kết nối",
  needs_login: "Cần đăng nhập",
  error: "Lỗi",
  unverified: "Chưa xác minh",
};
export function ConnectionCard({
  connection,
}: {
  connection: Schema<"ConnectionStatusV1">;
}) {
  const client = useQueryClient();
  const [secret, setSecret] = useState("");
  const [vision, setVision] = useState("");
  const [reasoning, setReasoning] = useState("");
  const [confirm, setConfirm] = useState(false);
  const refresh = () =>
    void client.invalidateQueries({ queryKey: ["master", "status"] });
  const save = useMutation({
    mutationFn: () =>
      master.connection(connection.provider, {
        secret: secret || null,
        settings:
          connection.provider === "gemini"
            ? {
                ...(vision ? { AI_VISION_MODEL: vision } : {}),
                ...(reasoning ? { AI_REASONING_MODEL: reasoning } : {}),
              }
            : {},
      }),
    onSuccess: () => {
      setSecret("");
      refresh();
    },
  });
  const check = useMutation({
    mutationFn: (live: boolean) => master.check(connection.provider, live),
    onSuccess: refresh,
  });
  const [pollUntil, setPollUntil] = useState(0);
  const login = useMutation({
    // Starts Muse4AI if needed and opens its own sign-in window on this computer.
    mutationFn: () => master.connection("muse", { secret: null, settings: {} }),
    onSuccess: (result) => {
      refresh();
      if (result.state === "needs_login") setPollUntil(Date.now() + 120_000);
    },
  });
  // While the Muse4AI window is open, re-check every 3 s for up to 2 minutes.
  useQuery({
    queryKey: ["muse-login-poll", pollUntil],
    queryFn: async () => {
      const result = await master.check("muse", true);
      if (result.state === "connected" || Date.now() > pollUntil) {
        setPollUntil(0);
        refresh();
      }
      return result;
    },
    enabled: connection.provider === "muse" && pollUntil > 0,
    refetchInterval: 3000,
  });
  return (
    <article className="panel space-y-3">
      <h2 className="font-semibold">
        {connection.provider === "gemini"
          ? "Gemini"
          : connection.provider === "printify"
            ? "Printify"
            : "Muse"}
      </h2>
      <p role="status">
        {states[connection.state]} {connection.configured && "· đã lưu"}
      </p>
      <p className="text-xs">
        Kiểm tra: {date(connection.last_checked_at)} · Thành công:{" "}
        {date(connection.last_ok_at)}
      </p>
      <p>{connection.detail}</p>
      <p>{connection.action}</p>
      {connection.provider !== "muse" && (
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <label className="block">
            {connection.provider} key/token
            <input
              className="field"
              aria-label={`${connection.provider} key/token`}
              type="password"
              autoComplete="off"
              value={secret}
              onChange={(e) => setSecret(e.target.value)}
            />
          </label>
          {connection.provider === "gemini" && (
            <details>
              <summary>Mô hình nâng cao</summary>
              <label className="block">
                Vision model
                <input
                  className="field"
                  value={vision}
                  onChange={(e) => setVision(e.target.value)}
                />
              </label>
              <label className="block">
                Reasoning model
                <input
                  className="field"
                  value={reasoning}
                  onChange={(e) => setReasoning(e.target.value)}
                />
              </label>
            </details>
          )}
          <Button
            type="submit"
            disabled={save.isPending || (!secret && !vision && !reasoning)}
          >
            Lưu {connection.provider}
          </Button>
        </form>
      )}
      {connection.provider === "muse" && (
        <>
          <Button
            disabled={login.isPending || pollUntil > 0}
            onClick={() => login.mutate()}
          >
            {pollUntil > 0 ? "Đang chờ đăng nhập Muse…" : "Kết nối Muse"}
          </Button>
          {pollUntil > 0 && (
            <p role="status">
              Đăng nhập trong cửa sổ Muse4AI vừa mở; trang sẽ tự cập nhật.
            </p>
          )}
        </>
      )}
      <div className="flex gap-2">
        <Button
          variant="outline"
          disabled={check.isPending}
          onClick={() => check.mutate(false)}
        >
          Kiểm tra
        </Button>
        <Button
          variant="outline"
          disabled={check.isPending}
          onClick={() => setConfirm(true)}
        >
          Kiểm tra live
        </Button>
      </div>
      {confirm && (
        <div
          role="dialog"
          aria-label="Xác nhận kiểm tra live"
          className="rounded border p-3 space-y-2"
        >
          <p>
            Kiểm tra live có thể dùng quota: Gemini gửi yêu cầu văn bản giới
            hạn; Printify đọc catalog; Muse kiểm tra phiên đăng nhập.
          </p>
          <Button
            onClick={() => {
              setConfirm(false);
              check.mutate(true);
            }}
          >
            Xác nhận kiểm tra live
          </Button>
          <Button variant="outline" onClick={() => setConfirm(false)}>
            Hủy
          </Button>
        </div>
      )}
      <MutationError error={save.error || check.error || login.error} />
    </article>
  );
}

export function SetupConnections() {
  const status = useQuery({
    queryKey: ["master", "status"],
    queryFn: ({ signal }) => master.status(signal),
  });
  return (
    <div className="space-y-5">
      <PageTitle
        title="Thiết lập & Kết nối"
        description="Nhập khóa Gemini, Printify và đăng nhập Muse một lần."
      />
      <QueryContent query={status}>
        {(data) => (
          <>
            <div className="grid gap-4 lg:grid-cols-3">
              {data.connections.map((c) => (
                <ConnectionCard key={c.provider} connection={c} />
              ))}
            </div>
            <section className="panel">
              <h2 className="font-semibold">Sẵn sàng chạy</h2>
              <ul>
                {data.readiness.map((item) => (
                  <li key={item.key} className="py-2">
                    {item.ok === true ? "✓" : item.ok === false ? "!" : "?"}{" "}
                    {item.message} {item.code && <code>{item.code}</code>}
                    <p>{item.action}</p>
                  </li>
                ))}
              </ul>
            </section>
            <section className="panel">
              <h2 className="font-semibold">Layra</h2>
              <p>
                Exporter:{" "}
                {data.layra.exporter_ready ? "Sẵn sàng" : "Chưa sẵn sàng"} ·
                Importer: đang chờ
              </p>
            </section>
          </>
        )}
      </QueryContent>
    </div>
  );
}
