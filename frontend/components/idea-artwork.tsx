"use client";
/* eslint-disable @next/next/no-img-element -- authenticated object URLs */
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { master, saveBlob } from "@/lib/api/master";
import type { Schema } from "@/lib/api/queries";
import { Badge } from "./common";
import { MutationError, QueryContent } from "./phase2-common";
import { Button } from "./ui/button";
import { ArtworkSandbox } from "./sandbox-artwork";
import { ArtworkLivePreview } from "./artwork-live-preview";

export function SupplierLinkBadge({ pin }: { pin: Schema<"SupplierPinV1"> }) {
  const [copied, setCopied] = useState("");
  const safe =
    pin.product_url && /^https?:\/\//i.test(pin.product_url)
      ? pin.product_url
      : null;
  return (
    <section className="panel space-y-2" aria-label="Nhà cung cấp artwork">
      <h3 className="font-semibold">Nhà cung cấp · Printify</h3>
      <p>Geometry: {pin.geometry_status}</p>
      {safe ? (
        <a
          className="text-link"
          href={safe}
          target="_blank"
          rel="noopener noreferrer"
        >
          {pin.url_kind === "product_detail"
            ? "Link chi tiết đã xác minh"
            : pin.url_kind === "candidate_unverified"
              ? "Trang phôi trên Printify - chưa xác minh"
              : "Link catalog chung - chưa xác minh"}
        </a>
      ) : (
        <p>Chưa có link nhà cung cấp</p>
      )}
      {pin.url_kind !== "product_detail" && (
        <p className="text-amber-800">
          Cảnh báo: link sản phẩm chưa được xác minh.
        </p>
      )}
      <div className="flex flex-wrap gap-3">
        {Object.entries(pin.external_ids ?? {}).map(([key, value]) => (
          <span key={key}>
            {key}: {value}{" "}
            <Button
              variant="outline"
              onClick={() => {
                void navigator.clipboard
                  .writeText(value)
                  .then(() => setCopied(key))
                  .catch(() => setCopied("Không thể sao chép"));
              }}
            >
              Sao chép {key}
            </Button>
          </span>
        ))}
      </div>
      {copied && (
        <p role="status">
          {copied === "Không thể sao chép" ? copied : `Đã sao chép ${copied}`}
        </p>
      )}
    </section>
  );
}

export function ArtworkAsset({
  asset,
}: {
  asset: Schema<"ArtworkAssetViewV1">;
}) {
  const query = useQuery({
    queryKey: ["master", "asset", asset.id],
    queryFn: ({ signal }) => master.asset(asset.id, signal),
  });
  const image = useRef<HTMLImageElement>(null);
  useEffect(() => {
    if (!query.data) return;
    const next = URL.createObjectURL(query.data);
    if (image.current) image.current.src = next;
    return () => URL.revokeObjectURL(next);
  }, [query.data]);
  return (
    <div className="space-y-2">
      {query.data && (
        <img
          ref={image}
          alt={`Asset ${asset.layer_id ?? asset.role}`}
          className="max-h-52 object-contain"
        />
      )}
      <p>
        {asset.width ?? "Chưa rõ"} × {asset.height ?? "Chưa rõ"} px · Alpha:{" "}
        {asset.has_alpha ? "Có" : "Không"} ·{" "}
        {asset.stale ? "Đã cũ" : "Hiện tại"}
      </p>
      <p className="break-all text-xs">SHA256: {asset.sha256}</p>
      <details>
        <summary>Nguồn và lớp tham chiếu</summary>
        <pre className="whitespace-pre-wrap text-xs">
          {JSON.stringify(asset.provenance, null, 2)}
        </pre>
      </details>
      <Button
        variant="outline"
        disabled={!query.data || asset.stale}
        onClick={() => query.data && saveBlob(query.data, `${asset.id}.png`)}
      >
        Tải asset
      </Button>
      <MutationError error={query.error} />
    </div>
  );
}

export function LayerRetry({
  id,
  task,
}: {
  id: string;
  task: Schema<"ArtworkTaskViewV1">;
}) {
  const [confirm, setConfirm] = useState(false);
  const [checked, setChecked] = useState(false);
  const client = useQueryClient();
  const retry = useMutation({
    mutationFn: () =>
      master.retry(id, task.task_key, task.state === "ambiguous" && checked),
    onSuccess: () => {
      setConfirm(false);
      void client.invalidateQueries({ queryKey: ["master"] });
    },
  });
  return (
    <div className="space-y-2">
      <Button
        disabled={
          retry.isPending ||
          ["running", "submitted", "queued", "waiting_dependencies"].includes(
            task.state,
          )
        }
        onClick={() => {
          setChecked(false);
          setConfirm(true);
        }}
      >
        Tạo lại lớp này
      </Button>
      {confirm && (
        <div
          role="dialog"
          aria-label="Xác nhận tạo lại lớp"
          className="rounded border p-3 space-y-2"
        >
          <p>
            Tạo lại lớp này có thể dùng quota. Asset phụ thuộc, QA và gói cũ sẽ
            mất hiệu lực.
          </p>
          {task.state === "ambiguous" && (
            <label>
              <input
                type="checkbox"
                checked={checked}
                onChange={(e) => setChecked(e.target.checked)}
              />
              Tôi đã kiểm tra Muse; gửi lại có thể tạo trùng và phát sinh chi
              phí.
            </label>
          )}
          <Button
            disabled={
              retry.isPending || (task.state === "ambiguous" && !checked)
            }
            onClick={() => retry.mutate()}
          >
            Xác nhận tạo lại
          </Button>
          <Button variant="outline" onClick={() => setConfirm(false)}>
            Hủy
          </Button>
        </div>
      )}
      <MutationError error={retry.error} />
    </div>
  );
}

export function ArtworkPackages({ id }: { id: string }) {
  const packages = useQuery({
    queryKey: ["master", "packages", id],
    queryFn: ({ signal }) => master.packages(id, signal),
  });
  const download = useMutation({
    mutationFn: async (p: Schema<"ArtworkPackageViewV1">) =>
      saveBlob(
        await master.download(id, p.id),
        `layra-${id}-v${p.version}.zip`,
      ),
  });
  return (
    <QueryContent query={packages}>
      {(items) => (
        <section className="space-y-3">
          {items.length === 0 && <p>Chưa có gói Layra.</p>}
          {items.map((p) => (
            <article key={p.id} className="panel space-y-2">
              <p>
                Phiên bản {p.version} ·{" "}
                {p.status === "draft" ? "Bản nháp" : p.status} ·{" "}
                {p.stale ? "Đã cũ" : "Hiện tại"}
              </p>
              <p>Đang chờ Layra import</p>
              <p className="break-all text-xs">
                ZIP SHA256: {p.zip_sha256 ?? "Chưa rõ"}
              </p>
              {!p.stale &&
                p.download_url &&
                ["draft", "package_validated"].includes(p.status) && (
                  <Button
                    disabled={download.isPending}
                    onClick={() => download.mutate(p)}
                  >
                    Tải gói Layra{p.status === "draft" ? " · Bản nháp" : ""}
                  </Button>
                )}
            </article>
          ))}
          <MutationError error={download.error} />
        </section>
      )}
    </QueryContent>
  );
}

export function IdeaArtwork({
  id,
  view,
}: {
  id: string;
  view: Schema<"ArtworkPlanViewV1">;
}) {
  const [selected, setSelected] = useState(view.plan.layers[0]?.id);
  const [tab, setTab] = useState("layers");
  const assets = useQuery({
    queryKey: ["master", "assets", id],
    queryFn: ({ signal }) => master.assets(id, signal),
    refetchInterval: view.tasks.some((t) =>
      ["running", "submitted", "queued", "waiting_dependencies"].includes(
        t.state,
      ),
    )
      ? 3000
      : false,
  });
  const qa = useQuery({
    queryKey: ["master", "qa", id],
    queryFn: ({ signal }) => master.qa(id, signal),
  });
  const layer = view.plan.layers.find((l) => l.id === selected);
  const tasks = view.tasks.filter((t) => t.layer_id === selected);
  return (
    <div className="space-y-4">
      <SupplierLinkBadge pin={view.plan.supplier} />
      <p>
        Artwork revision {view.revision} · {view.status} ·{" "}
        {view.plan.package_grade === "draft" ? "Bản nháp" : "Sản xuất"}
      </p>
      {(view.plan.blockers ?? []).map((b) => (
        <p role="alert" key={b}>
          {b} · Kiểm tra điều kiện trong Thiết lập & Kết nối.
        </p>
      ))}
      <div role="tablist" aria-label="Artwork">
        <Button
          role="tab"
          aria-selected={tab === "layers"}
          onClick={() => setTab("layers")}
        >
          Lớp
        </Button>
        <Button
          role="tab"
          aria-selected={tab === "live"}
          onClick={() => setTab("live")}
        >
          Xem trước
        </Button>
        <Button
          role="tab"
          aria-selected={tab === "prompts"}
          onClick={() => setTab("prompts")}
        >
          Prompts
        </Button>
        <Button
          role="tab"
          aria-selected={tab === "qa"}
          onClick={() => setTab("qa")}
        >
          QA artwork
        </Button>
        <Button
          role="tab"
          aria-selected={tab === "packages"}
          onClick={() => setTab("packages")}
        >
          Packages
        </Button>
      </div>
      {tab === "live" && <ArtworkLivePreview id={id} />}
      {tab === "layers" && (
        <div className="grid gap-4 xl:grid-cols-3">
          <ArtworkSandbox id={id} plan={view.plan} />
          <section className="panel">
            <h3 className="font-semibold">Cây lớp (dưới → trên)</h3>
            <ol className="space-y-2">
              {[...view.plan.layers]
                .sort((a, b) => a.order - b.order)
                .map((l) => (
                  <li key={l.id}>
                    <button
                      className="w-full rounded border p-3 text-left"
                      aria-pressed={selected === l.id}
                      onClick={() => setSelected(l.id)}
                    >
                      {String(l.order).padStart(2, "0")} {l.label} · {l.type} ·{" "}
                      {l.options?.length ?? 0} lựa chọn
                    </button>
                    {view.tasks
                      .filter((t) => t.layer_id === l.id)
                      .map((t) => (
                        <span key={t.task_key} className="m-1 inline-block">
                          <Badge status={t.state} />
                        </span>
                      ))}
                  </li>
                ))}
            </ol>
          </section>
          <section className="panel space-y-3">
            <h3 className="font-semibold">{layer?.label ?? "Chọn lớp"}</h3>
            <p>Chi phí lớp: Chưa rõ</p>
            {layer?.box && (
              <p>
                Hộp: {layer.box.x}, {layer.box.y}, {layer.box.w} × {layer.box.h}
              </p>
            )}
            <QueryContent query={assets}>
              {(items) => (
                <>
                  {items
                    .filter((a) => a.layer_id === selected)
                    .map((a) => (
                      <ArtworkAsset key={a.id} asset={a} />
                    ))}
                </>
              )}
            </QueryContent>
            {tasks.map((task) => (
              <article key={task.task_key} className="space-y-2 border-t pt-2">
                <p>
                  {task.task_key} · {task.operation} · {task.provider} · lần{" "}
                  {task.attempt} · {task.state}
                </p>
                <p>Phụ thuộc: {task.depends_on.join(", ") || "Không"}</p>
                {task.blocked_reason && (
                  <p role="alert">{task.blocked_reason}</p>
                )}
                {task.prompt && (
                  <pre className="whitespace-pre-wrap text-xs">
                    {task.prompt.prompt}
                  </pre>
                )}
                <LayerRetry id={id} task={task} />
              </article>
            ))}
            {qa.data?.report.checks
              .filter((c) => c.affected_layer_ids?.includes(selected))
              .map((c) => (
                <p key={c.check_id}>
                  QA {c.status}: {c.message}
                </p>
              ))}
          </section>
        </div>
      )}
      {tab === "prompts" && (
        <section className="panel space-y-3">
          {view.tasks
            .filter((t) => t.prompt)
            .map((t) => (
              <article key={t.task_key}>
                <h3>
                  {t.task_key} · {t.prompt?.prompt_version}
                </h3>
                <pre className="whitespace-pre-wrap">{t.prompt?.prompt}</pre>
                <p>{t.prompt?.negative_constraints?.join(" · ")}</p>
                <p>Phụ thuộc: {t.depends_on.join(", ")}</p>
              </article>
            ))}
        </section>
      )}
      {tab === "qa" && (
        <QueryContent query={qa}>
          {(q) => (
            <section className="panel">
              <h3>QA: {q.report.overall}</h3>
              {q.report.checks.map((c) => (
                <p key={c.check_id}>
                  {c.check_id} · {c.status} · {c.severity} · {c.message}
                </p>
              ))}
            </section>
          )}
        </QueryContent>
      )}
      {tab === "packages" && <ArtworkPackages id={id} />}
    </div>
  );
}
