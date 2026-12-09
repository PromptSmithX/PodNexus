"use client";
import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { phase2 } from "@/lib/api/phase2";
import { activeRun, allPages, queries, type Schema } from "@/lib/api/queries";
import { useUrlState } from "@/lib/url-state";
import { Badge, date, Empty, PageTitle, Pagination, value } from "./common";
import { AdminAction, FixtureBanner, MutationError, QueryContent, unknown } from "./phase2-common";
import { Button } from "./ui/button";
import { Modal } from "./ui/dialog";

const counterLabels: Record<keyof Schema<"RunCountersV2">, string> = {
  eligible: "Đủ điều kiện", analyzed: "Đã phân tích", matched: "Đã ghép phôi", sourcing_required: "Cần tìm phôi", ideas_proposed: "Ý tưởng đề xuất", duplicate_rejected: "Trùng lặp", validation_failed: "Kiểm tra thất bại", qa_failed: "QA thất bại", images_succeeded: "Ảnh hoàn thành", review_ready: "Sẵn sàng duyệt",
};
export function DevelopmentCounters({ counters }: { counters: Schema<"RunCountersV2"> }) {
  return <dl className="grid grid-cols-2 gap-3 lg:grid-cols-5">{Object.entries(counterLabels).map(([key, title]) => <div className="panel" key={key}><dt className="text-xs text-neutral-500">{title}</dt><dd className="mt-2 text-2xl">{counters[key as keyof typeof counterLabels] ?? unknown}</dd></div>)}</dl>;
}
export function CreateDevelopmentRun({ onCreated }: { onCreated: () => void }) {
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<Schema<"WorkflowMode">>("fixture");
  const sources = useQuery({ queryKey: ["phase2", "all-sources"], queryFn: () => allPages((cursor) => queries.sources({ cursor, limit: 100 })), enabled: open });
  const suppliers = useQuery({ queryKey: ["phase2", "all-suppliers"], queryFn: () => allPages((cursor) => phase2.suppliers({ cursor, limit: 100 })), enabled: open });
  const create = useMutation({ mutationFn: phase2.createRun, onSuccess: () => { setOpen(false); onCreated(); } });
  return <><Button onClick={() => setOpen(true)}>Tạo lượt phát triển</Button><Modal open={open} onOpenChange={setOpen} title="Tạo lượt phát triển" description="Chọn nguồn, catalog và giới hạn. Fixture dùng nhà cung cấp mock; live được máy chủ kiểm tra ngân sách.">
    <form className="space-y-4" onSubmit={(event) => { event.preventDefault(); const form = new FormData(event.currentTarget); create.mutate({ mode, provider_profile: form.get("provider_profile") as Schema<"ProviderProfile">, market_source_ids: form.getAll("sources").map(String), supplier_ids: form.getAll("suppliers").map(String), market: String(form.get("market")), target_ideas: Number(form.get("target_ideas")), max_candidates: Number(form.get("max_candidates")), max_images: Number(form.get("max_images")), max_cost_usd: String(form.get("max_cost_usd")), snapshot_cutoff: null, reuse_existing_crawl: true }); }}>
      <label className="field">Chế độ<select value={mode} onChange={(e) => setMode(e.target.value as Schema<"WorkflowMode">)}><option value="fixture">Fixture</option><option value="live">Live</option></select></label>
      <label className="field">Hồ sơ provider<select name="provider_profile"><option value="mock">Mock</option>{mode === "live" && <option value="configured">Đã cấu hình</option>}</select></label>
      <QueryContent query={sources}>{(items) => <fieldset><legend>Nguồn thị trường</legend>{items.map((s) => <label className="block" key={s.id}><input type="checkbox" name="sources" value={s.id} /> {s.domain}</label>)}</fieldset>}</QueryContent>
      <QueryContent query={suppliers}>{(items) => <fieldset><legend>Catalog nhà cung cấp</legend>{items.filter((s) => mode === "fixture" ? s.data_origin === "fixture" : s.data_origin !== "fixture").map((s) => <label className="block" key={s.id}><input type="checkbox" name="suppliers" value={s.id} /> {s.name} · {s.approval_status}</label>)}</fieldset>}</QueryContent>
      <label className="field">Thị trường<input name="market" required /></label>
      {[["target_ideas", "Ý tưởng mục tiêu", 1, 100], ["max_candidates", "Ứng viên tối đa", 1, 200], ["max_images", "Ảnh tối đa", 0, 400]].map(([name, title, min, max]) => <label className="field" key={name}>{title}<input type="number" name={String(name)} min={min} max={max} required /></label>)}
      <label className="field">Ngân sách tối đa (USD)<input name="max_cost_usd" type="number" min="0" step="0.000001" required /></label>
      <MutationError error={create.error} /><Button type="submit" disabled={create.isPending || sources.isPending || suppliers.isPending}>Tạo lượt</Button>
    </form>
  </Modal></>;
}
export function DevelopmentRuns() {
  const url = useUrlState();
  const query = useQuery({ queryKey: ["phase2", "runs", url.cursor], queryFn: ({ signal }) => phase2.runs({ cursor: url.cursor }, signal), refetchInterval: (q) => q.state.data?.items.some((r) => activeRun(r.status)) ? 3000 : false });
  return <><PageTitle title="Tiến độ phát triển" description="Theo dõi lượt chạy, ngân sách và các bước bị chặn." action={<CreateDevelopmentRun onCreated={() => void query.refetch()} />} /><QueryContent query={query}>{(data) => <>{!data.items.length ? <Empty>Chưa có lượt phát triển. Tạo lượt fixture để bắt đầu.</Empty> : <div className="space-y-4">{data.items.map((run) => <article className="panel space-y-3" key={run.id}><FixtureBanner origin={run.data_origin} /><Link className="text-link" href={`/development-runs/${run.id}`}>{run.id}</Link> <Badge status={run.status} /><p>{run.mode} · {run.provider_profile} · {date(run.created_at)} · Ngân sách USD {run.budget_usd}</p><DevelopmentCounters counters={run.counters} /></article>)}</div>}<Pagination hasMore={data.has_more} nextCursor={data.next_cursor} {...url} /></>}</QueryContent></>;
}
export function StageRetry({ id, ambiguous, onRetried }: { id: string; ambiguous: boolean; onRetried: () => void }) {
  const [confirm, setConfirm] = useState(false);
  const retry = useMutation({ mutationFn: (confirmed: boolean) => phase2.retryStage(id, confirmed), onSuccess: () => { setConfirm(false); onRetried(); } });
  return <><Button variant="outline" disabled={retry.isPending} onClick={() => ambiguous ? setConfirm(true) : retry.mutate(false)}>Thử lại bước</Button><MutationError error={retry.error} /><Modal open={confirm} onOpenChange={setConfirm} title="Xác nhận gửi lại không rõ kết quả" description="Yêu cầu trước có thể đã được nhận. Gửi lại có thể tạo ảnh trùng và phát sinh chi phí."><Button disabled={retry.isPending} onClick={() => retry.mutate(true)}>Tôi hiểu, gửi lại</Button></Modal></>;
}
export function DevelopmentRunDetail({ id }: { id: string }) {
  const client = useQueryClient();
  const url = useUrlState();
  const run = useQuery({ queryKey: ["phase2", "run", id], queryFn: ({ signal }) => phase2.run(id, signal), refetchInterval: (q) => activeRun(q.state.data?.status) ? 3000 : false });
  const events = useQuery({ queryKey: ["phase2", "events", id, url.cursor], queryFn: ({ signal }) => phase2.events(id, { cursor: url.cursor }, signal), refetchInterval: activeRun(run.data?.status) ? 3000 : false });
  const refresh = () => void client.invalidateQueries({ queryKey: ["phase2"] });
  const cancel = useMutation({ mutationFn: () => phase2.cancelRun(id), onSuccess: refresh });
  return <><PageTitle title="Chi tiết lượt phát triển" description={id} /><QueryContent query={run}>{(data) => <div className="space-y-5"><FixtureBanner origin={data.data_origin} /><Badge status={data.status} /><p>{date(data.created_at)} · {data.provider_profile} · Ngân sách USD {data.budget_usd}</p><DevelopmentCounters counters={data.counters} /><p>Tổng công việc: chưa rõ · Không ước lượng phần trăm hoàn thành.</p>{data.error && <p role="alert" className="error-panel">{value(data.error)}</p>}{activeRun(data.status) && <AdminAction><Button variant="outline" disabled={cancel.isPending} onClick={() => cancel.mutate()}>Hủy lượt</Button><MutationError error={cancel.error} /></AdminAction>}</div>}</QueryContent>
    <h2 className="my-5 text-lg font-semibold">Các bước và nhật ký</h2><QueryContent query={events}>{(data) => <>{data.items.length ? <ol className="space-y-3">{data.items.map((event) => <li className="panel" key={event.id}><p>{date(event.created_at)} · {event.stage ?? unknown} · {event.event_type}</p><p>{event.reason_code ?? "Không có lý do bổ sung"}</p><p>{event.provider ?? unknown} · {event.model ?? unknown} · Chi phí theo bước: {unknown}</p>{event.usage && <p>Token vào: {event.usage.input_tokens ?? unknown} · ra: {event.usage.output_tokens ?? unknown}</p>}{event.stage_job_id && /failed|blocked|ambiguous/.test(event.event_type) && <StageRetry id={event.stage_job_id} ambiguous={event.event_type.includes("ambiguous")} onRetried={refresh} />}</li>)}</ol> : <Empty>Chưa có sự kiện.</Empty>}<Pagination hasMore={data.has_more} nextCursor={data.next_cursor} {...url} /></>}</QueryContent></>;
}


