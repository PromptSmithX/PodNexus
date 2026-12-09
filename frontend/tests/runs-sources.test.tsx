import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Runs, RunDetail, RunsTable } from "@/components/runs";
import { SourceDetail, Sources } from "@/components/sources";
import { page, run, runId, source, sourceId } from "./fixtures";
import { mockApi, mount, respond } from "./helpers";
import { navigate } from "./navigation";
import { fetchMock } from "./setup";
import type { Schema } from "@/lib/api/queries";

describe("crawl runs", () => {
  it("maps sources through the shared cache and shows short run IDs with full titles", async () => {
    mockApi();
    mount(
      <>
        <RunsTable runs={[run]} />
        <RunsTable runs={[run]} />
      </>,
    );
    expect(
      await screen.findAllByRole("link", { name: source.domain }),
    ).toHaveLength(2);
    for (const link of screen.getAllByRole("link", {
      name: runId.slice(0, 8),
    })) {
      expect(link).toHaveAttribute("title", runId);
      expect(link).toHaveAttribute("href", `/crawl-runs/${runId}`);
    }
    expect(
      screen.queryByRole("link", { name: sourceId }),
    ).not.toBeInTheDocument();
    expect(
      fetchMock.mock.calls.filter(
        ([r]) => new URL((r as Request).url).pathname === "/api/v1/sources",
      ),
    ).toHaveLength(1);
  });
  it("shows actual counts and no percentage for an unknown total", async () => {
    navigate(`/crawl-runs/${runId}`);
    mockApi({ [`/api/v1/crawl-runs/${runId}`]: () => respond(run) });
    mount(<RunDetail id={runId} />);
    expect(
      await screen.findByText(/Chưa biết tổng số job/),
    ).toBeInTheDocument();
    expect(screen.getByText("Phát hiện").nextElementSibling).toHaveTextContent(
      "2",
    );
    expect(screen.getByText("Trích xuất").nextElementSibling).toHaveTextContent(
      "1",
    );
    expect(document.body.textContent).not.toContain("%");
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
  });
  it("shows the source domain and full run ID in the run detail header", async () => {
    navigate(`/crawl-runs/${runId}`);
    mockApi({ [`/api/v1/crawl-runs/${runId}`]: () => respond(run) });
    mount(<RunDetail id={runId} />);
    expect(
      await screen.findByRole("heading", { name: `Lượt ${runId}` }),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(new RegExp(source.domain)),
    ).toBeInTheDocument();
    expect(
      screen.queryByText(new RegExp(`Nguồn ${sourceId}`)),
    ).not.toBeInTheDocument();
  });
  it("posts a confirmed fixture request with safe defaults", async () => {
    navigate("/crawl-runs");
    let body: Schema<"CrawlRunCreate"> | undefined;
    mockApi({
      "GET /api/v1/crawl-runs": () => respond(page([])),
      "POST /api/v1/crawl-runs": async (request) => {
        body = await request.json();
        return respond({ id: runId, status: "queued" }, 202);
      },
    });
    mount(<Runs />);
    fireEvent.click(screen.getByRole("button", { name: "Chạy fixture crawl" }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByRole("option", { name: source.domain });
    fireEvent.change(within(dialog).getByLabelText("Nguồn"), {
      target: { value: sourceId },
    });
    expect(body).toBeUndefined();
    expect(within(dialog).getByLabelText("Fixture set")).toHaveValue(
      "pawfecthouse",
    );
    fireEvent.click(within(dialog).getByLabelText(/Tôi xác nhận/));
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Xác nhận Demo / fixture" }),
    );
    await waitFor(() =>
      expect(body).toEqual({
        source_id: sourceId,
        mode: "fixture",
        fixture_set: "pawfecthouse",
        collection_ids: [],
        levels: ["discovery", "detail"],
        limits: { max_products: 20, max_pages: 2 },
      }),
    );
  });
  it("confirms cancellation and handles a 403 response gracefully", async () => {
    navigate(`/crawl-runs/${runId}`);
    let posts = 0;
    mockApi({
      [`/api/v1/crawl-runs/${runId}`]: () => respond(run),
      [`POST /api/v1/crawl-runs/${runId}/cancel`]: () => {
        posts++;
        return respond(
          {
            code: "forbidden",
            message: "Admin required",
            details: null,
            request_id: "cancel-1",
          },
          403,
        );
      },
    });
    mount(<RunDetail id={runId} />);
    await screen.findByText(/Chưa biết tổng số job/);
    fireEvent.click(screen.getByRole("button", { name: "Hủy lượt thu thập" }));
    expect(posts).toBe(0);
    const dialog = screen.getByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Xác nhận" }));
    expect(
      await within(dialog).findByText(
        "Bạn không có quyền thực hiện thao tác này.",
      ),
    ).toBeInTheDocument();
    expect(posts).toBe(1);
  });
  it("retries an eligible job only after confirmation", async () => {
    navigate(`/crawl-runs/${runId}`);
    let posts = 0;
    const job: Schema<"JobItem"> = {
      id: "job-1",
      run_id: runId,
      data_origin: "fixture",
      job_type: "extract_product",
      target_url: "https://fixture.example/products/ornament",
      state: "failed",
      attempt: 1,
      max_attempts: 3,
      available_at: run.created_at,
      lease_until: null,
      last_error: { code: "timeout", message: "Timed out", retryable: true },
      priority: 0,
      created_at: run.created_at,
      updated_at: run.created_at,
    };
    mockApi({
      [`/api/v1/crawl-runs/${runId}`]: () =>
        respond({ ...run, status: "partial", jobs: page([job]) }),
      "POST /api/v1/crawl-jobs/job-1/retry": () => {
        posts++;
        return respond({ ...job, state: "queued" });
      },
    });
    mount(<RunDetail id={runId} />);
    await screen.findByText("Timed out");
    fireEvent.click(screen.getByRole("button", { name: "Thử lại job" }));
    expect(posts).toBe(0);
    fireEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "Xác nhận",
      }),
    );
    await waitFor(() => expect(posts).toBe(1));
  });
  it("polls active runs and stops polling when terminal", async () => {
    vi.useFakeTimers();
    navigate(`/crawl-runs/${runId}`);
    let calls = 0;
    mockApi({
      [`/api/v1/crawl-runs/${runId}`]: () =>
        respond({ ...run, status: ++calls === 1 ? "running" : "succeeded" }),
    });
    const view = mount(<RunDetail id={runId} />);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(50);
    });
    expect(calls).toBe(1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3100);
    });
    expect(calls).toBe(2);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(9000);
    });
    expect(calls).toBe(2);
    view.unmount();
  });
});

describe("source access", () => {
  it("disables live actions only when live mode is off on the server", async () => {
    navigate("/sources");
    mockApi({
      "/api/v1/sources": () =>
        respond(
          page([{ ...source, access_status: "pending", live_enabled: false }]),
        ),
    });
    mount(<Sources />);
    const button = await screen.findByRole("button", {
      name: "Chạy live crawl",
    });
    expect(button).toBeDisabled();
    expect(screen.getByText(/Live đang tắt trên máy chủ/)).toBeInTheDocument();
    expect(
      fetchMock.mock.calls.every(([r]) => (r as Request).method === "GET"),
    ).toBe(true);
  });
  it("enables live actions without any approval when live mode is on", async () => {
    navigate("/sources");
    mockApi({
      "/api/v1/sources": () =>
        respond(
          page([{ ...source, access_status: "pending", live_enabled: true }]),
        ),
    });
    mount(<Sources />);
    const button = await screen.findByRole("button", {
      name: "Chạy live crawl",
    });
    expect(button).toBeEnabled();
  });
  it("keeps source config read-only when API does not grant edit permission", async () => {
    mockApi({ [`/api/v1/sources/${sourceId}`]: () => respond(source) });
    mount(<SourceDetail id={sourceId} />);
    expect(
      await screen.findByText(/API hiện chưa trả về quyền chỉnh sửa quản trị/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });
});
