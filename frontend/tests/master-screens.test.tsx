import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  ConnectionCard,
  SetupConnections,
} from "@/components/setup-connections";
import { RunCenter, RunCenterResume } from "@/components/run-center";
import {
  ArtworkAsset,
  IdeaArtwork,
  ArtworkPackages,
  LayerRetry,
  SupplierLinkBadge,
} from "@/components/idea-artwork";
import { ArtworkSandbox } from "@/components/sandbox-artwork";
import { SupplierSync } from "@/components/supplier-sync";
import type { Schema } from "@/lib/api/queries";
import { mount, mockApi, respond } from "./helpers";
import { source, page } from "./fixtures";
import { fetchMock } from "./setup";
import { push } from "./navigation";

const budgets = {
  gemini_run_usd: "1",
  gemini_daily_usd: "5",
  gemini_max_call_usd: "0.1",
  muse_max_per_run: 4,
  muse_max_per_day: 8,
  live_approved: true,
};
const connection: Schema<"ConnectionStatusV1"> = {
  provider: "gemini",
  state: "connected",
  configured: true,
  last_checked_at: null,
  last_ok_at: null,
  detail: "Đã cấu hình",
  action: "Kiểm tra trước khi chạy",
};
const status = {
  connections: [connection],
  readiness: [
    {
      key: "source",
      ok: true,
      message: "Nguồn sẵn sàng",
      action: "Có thể chạy",
    },
  ],
  budgets,
  live_approved: true,
  can_run_pilot: true,
  run_disabled_reason: null,
  layra: { exporter_ready: true, importer: "pending" },
};
const task: Schema<"ArtworkTaskViewV1"> = {
  task_key: "bg-master",
  operation: "generate",
  provider: "muse",
  layer_id: "background",
  state: "failed",
  depends_on: [],
  attempt: 1,
};
const pin: Schema<"SupplierPinV1"> = {
  blank_revision_id: "revision",
  external_ids: {},
  product_url: "https://printify.com/catalog/",
  url_kind: "catalog_fallback",
  geometry_status: "partial",
};
const plan: Schema<"ArtworkPlanV1"> = {
  schema_version: "artwork-plan.v1",
  idea_revision_id: "revision",
  supplier: pin,
  canvas: { width: 100, height: 100 },
  hanging_hole: false,
  print: { source: "SYNTHETIC" },
  art_direction: {
    style: "SYNTHETIC",
    palette: ["#123456"],
    lighting: "flat",
    motifs: [],
    forbid_baked_personalization: true,
  },
  layers: [
    {
      id: "name",
      order: 1,
      type: "text",
      label: "Enter Name",
      framing: "box",
      box: { x: 0, y: 0, w: 90, h: 30 },
      max_length: 4,
      font_id: "test",
      color: "#123456",
      role: "name",
    },
  ],
  mockup: { strategy: "flat_artwork_only" },
  package_grade: "draft",
  prompt_version: "test",
};

beforeEach(() => {
  vi.stubGlobal("URL", URL);
  URL.createObjectURL = vi.fn(() => "blob:synthetic");
  URL.revokeObjectURL = vi.fn();
});

describe("M4G operator screens (SYNTHETIC fixtures)", () => {
  it("renders readiness, masked connections and Layra boundary", async () => {
    mockApi({
      "/api/v1/setup/status": () =>
        respond({ ...status, secret: "MUST-NOT-RENDER" }),
    });
    mount(<SetupConnections />);
    expect(await screen.findByText("Thiết lập & Kết nối")).toBeInTheDocument();
    expect(await screen.findByText(/Nguồn sẵn sàng/)).toBeInTheDocument();
    expect(screen.getByText(/Importer: đang chờ/)).toBeInTheDocument();
    expect(screen.queryByText(/MUST-NOT-RENDER/)).not.toBeInTheDocument();
  });
  it("never prefills a secret, clears it and checks live after saving", async () => {
    let checked: string | null = null;
    mockApi({
      "PUT /api/v1/settings/connections/gemini": async (r) => {
        expect(await r.json()).toMatchObject({ secret: "SYNTHETIC-SECRET" });
        return respond(connection);
      },
      "POST /api/v1/settings/connections/gemini/check": (_, url) => {
        checked = url.searchParams.get("live");
        return respond(connection);
      },
    });
    mount(<ConnectionCard connection={connection} />);
    const input = screen.getByLabelText("gemini key/token");
    expect(input).toHaveValue("");
    expect(input).toHaveAttribute("type", "password");
    expect(input).toHaveAttribute("autocomplete", "off");
    fireEvent.change(input, { target: { value: "SYNTHETIC-SECRET" } });
    fireEvent.click(screen.getByRole("button", { name: "Lưu gemini" }));
    await waitFor(() => expect(input).toHaveValue(""));
    await waitFor(() => expect(checked).toBe("true"));
  });
  it("has one check button that always runs the live probe", async () => {
    mockApi({
      "POST /api/v1/settings/connections/gemini/check": (_, url) => {
        expect(url.searchParams.get("live")).toBe("true");
        return respond(connection);
      },
    });
    mount(<ConnectionCard connection={connection} />);
    expect(screen.queryByRole("button", { name: "Kiểm tra live" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Kiểm tra kết nối" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());
    expect(screen.queryByRole("dialog")).toBeNull();
  });
  it("opens the Muse4AI sign-in window and polls until connected", async () => {
    let checks = 0;
    mockApi({
      "PUT /api/v1/settings/connections/muse": async (r) => {
        expect(await r.json()).toMatchObject({ secret: null, settings: {} });
        return respond({
          ...connection,
          provider: "muse",
          state: "needs_login",
        });
      },
      "POST /api/v1/settings/connections/muse/check": (_, url) => {
        expect(url.searchParams.get("live")).toBe("true");
        checks += 1;
        return respond({ ...connection, provider: "muse", state: "connected" });
      },
    });
    mount(
      <ConnectionCard
        connection={{ ...connection, provider: "muse", state: "needs_login" }}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Kết nối Muse" }));
    await waitFor(() => expect(checks).toBeGreaterThan(0));
    expect(
      await screen.findByRole("button", { name: "Kết nối Muse" }),
    ).toBeEnabled();
    expect(screen.queryByLabelText(/key\/token/)).not.toBeInTheDocument();
  });
  it("has no budget form on the setup page", async () => {
    mockApi({ "/api/v1/setup/status": () => respond(status) });
    mount(<SetupConnections />);
    expect(await screen.findByText("Thiết lập & Kết nối")).toBeInTheDocument();
    expect(screen.queryByText("Ngân sách")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Lưu ngân sách" }),
    ).not.toBeInTheDocument();
  });
  it("explains a disabled pilot button", async () => {
    mockApi({
      "/api/v1/setup/status": () =>
        respond({
          ...status,
          can_run_pilot: false,
          run_disabled_reason: "BLOCKED_BUDGET: Duyệt ngân sách",
        }),
      "/api/v1/suppliers": () => respond(page([])),
    });
    mount(<RunCenter />);
    expect(
      await screen.findByRole("button", { name: "Chạy end-to-end" }),
    ).toBeDisabled();
    expect(
      screen.getByText("BLOCKED_BUDGET: Duyệt ngân sách"),
    ).toBeInTheDocument();
  });
  it("disables offline run and shows the reason when the DB has live data", async () => {
    mockApi({
      "/api/v1/setup/status": () =>
        respond({
          ...status,
          readiness: [
            ...status.readiness,
            {
              key: "offline_isolation",
              ok: false,
              code: "BLOCKED_SOURCE_PERMISSION",
              message:
                "Cơ sở dữ liệu đang chứa dữ liệu live; chạy offline bị khóa.",
              action: "Chạy offline trên stack riêng.",
            },
          ],
        }),
      "/api/v1/sources": () =>
        respond({
          ...page([]),
          items: [source],
        }),
      "/api/v1/suppliers": () => respond(page([])),
    });
    mount(<RunCenter />);
    const button = await screen.findByRole("button", {
      name: "Chạy offline (dữ liệu mẫu)",
    });
    expect(button).toBeDisabled();
    expect(screen.getAllByText(/chạy offline bị khóa/).length).toBeGreaterThan(
      0,
    );
  });
  it("posts pilot once with an idempotency key and navigates to the real run", async () => {
    let calls = 0;
    mockApi({
      "/api/v1/setup/status": () => respond(status),
      "/api/v1/sources": () =>
        respond(page([{ ...source, access_status: "approved" }])),
      "/api/v1/suppliers": () =>
        respond(
          page([
            {
              id: "supplier",
              code: "printify",
              data_origin: "authorized_import",
            },
          ]),
        ),
      "POST /api/v1/development-runs": async (r) => {
        calls++;
        expect(r.headers.get("Idempotency-Key")).toBeTruthy();
        expect(await r.json()).toMatchObject({
          profile: "pilot",
          pipeline: "layer_first",
          provider_profile: "configured",
          max_muse_submissions: 4,
        });
        return respond({ id: "real-run" }, 202);
      },
    });
    mount(<RunCenter />);
    const button = await screen.findByRole("button", {
      name: "Chạy end-to-end",
    });
    await waitFor(() => expect(button).toBeEnabled());
    fireEvent.click(button);
    fireEvent.click(button);
    await waitFor(() =>
      expect(push).toHaveBeenCalledWith("/development-runs/real-run"),
    );
    expect(calls).toBe(1);
  });
  it("resumes failed tasks using the shared run endpoint", async () => {
    mockApi({
      "POST /api/v1/development-runs/run/resume": () =>
        respond({ id: "run" }, 202),
    });
    mount(<RunCenterResume id="run" />);
    fireEvent.click(
      screen.getByRole("button", { name: "Thử lại các bước lỗi" }),
    );
    await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());
  });
  it("labels a catalog fallback honestly and rejects unsafe links", () => {
    const view = mount(<SupplierLinkBadge pin={pin} />);
    expect(screen.getByRole("link")).toHaveTextContent(
      "Link catalog chung - chưa xác minh",
    );
    view.rerender(
      <SupplierLinkBadge
        pin={{ ...pin, product_url: "javascript:alert(1)" }}
      />,
    );
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });
  it("labels only verified product detail links as verified", () => {
    mount(<SupplierLinkBadge pin={{ ...pin, url_kind: "product_detail" }} />);
    expect(screen.getByRole("link")).toHaveTextContent(
      "Link chi tiết đã xác minh",
    );
  });
  it("offers only current draft or validated packages for download", async () => {
    mockApi({
      "/api/v1/ideas/idea/packages": () =>
        respond([
          {
            id: "draft",
            version: 1,
            status: "draft",
            stale: false,
            download_url: "/download",
          },
          {
            id: "valid",
            version: 2,
            status: "package_validated",
            stale: false,
            download_url: "/download",
          },
          {
            id: "invalid",
            version: 3,
            status: "invalid",
            stale: false,
            download_url: "/download",
          },
          {
            id: "stale",
            version: 4,
            status: "package_validated",
            stale: true,
            download_url: "/download",
          },
        ]),
    });
    mount(<ArtworkPackages id="idea" />);
    expect(
      await screen.findAllByRole("button", { name: /Tải gói Layra/ }),
    ).toHaveLength(2);
    expect(
      screen.getByRole("button", { name: "Tải gói Layra · Bản nháp" }),
    ).toBeInTheDocument();
    expect(screen.getAllByText("Đang chờ Layra import")).toHaveLength(4);
  });
  it("validates sandbox limits before calling the composer", async () => {
    let count = 0;
    mockApi({
      "POST /api/v1/ideas/idea/artwork-preview": () => {
        count++;
        return new Response(new Blob(["SYNTHETIC"], { type: "image/png" }));
      },
    });
    mount(<ArtworkSandbox id="idea" plan={plan} />);
    const name = screen.getByRole("textbox");
    expect(name).toHaveAttribute("maxlength", "4");
    await waitFor(() => expect(count).toBe(1));
    fireEvent.change(name, { target: { value: "TOO-LONG" } });
    expect(screen.getByRole("alert")).toHaveTextContent("Vượt quá");
    await new Promise((resolve) => setTimeout(resolve, 450));
    expect(count).toBe(1);
    expect(
      screen.getByText("Xem trước QA - không phải bản render Layra"),
    ).toBeInTheDocument();
  });
  it("shows the ordered tree, task prompt, lineage, QA and packages", async () => {
    mockApi({
      "/api/v1/ideas/idea/artwork-assets": () => respond([]),
      "/api/v1/ideas/idea/artwork-qa": () =>
        respond({
          report: {
            overall: "warn",
            checks: [
              {
                check_id: "text",
                status: "warn",
                severity: "warning",
                message: "SYNTHETIC font review",
                affected_layer_ids: ["name"],
              },
            ],
          },
        }),
      "POST /api/v1/ideas/idea/artwork-preview": () =>
        new Response(new Blob(["SYNTHETIC"])),
      "/api/v1/ideas/idea/packages": () => respond([]),
    });
    mount(
      <IdeaArtwork
        id="idea"
        view={{
          plan,
          plan_id: "plan",
          revision: 1,
          status: "draft",
          tasks: [
            {
              ...task,
              layer_id: "name",
              prompt: {
                prompt: "SYNTHETIC own master",
                prompt_version: "test",
                art_direction_hash: "a".repeat(64),
              },
            },
          ],
        }}
      />,
    );
    expect(
      screen.getByRole("button", { name: /01 Enter Name/ }),
    ).toBeInTheDocument();
    expect(
      await screen.findByText("QA warn: SYNTHETIC font review"),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Prompts" }));
    expect(screen.getByText("SYNTHETIC own master")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "QA artwork" }));
    expect(screen.getByText("QA: warn")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Packages" }));
    expect(await screen.findByText("Chưa có gói Layra.")).toBeInTheDocument();
  });
  it("loads asset bytes with auth and releases the object URL on unmount", async () => {
    localStorage.setItem("pod-api-key", "SYNTHETIC-AUTH");
    mockApi({
      "/api/v1/artwork-assets/asset/content": (r) => {
        expect(r.headers.get("X-API-Key")).toBe("SYNTHETIC-AUTH");
        return new Response(new Blob(["SYNTHETIC"]));
      },
    });
    const view = mount(
      <ArtworkAsset
        asset={{
          id: "asset",
          layer_id: "name",
          role: "master",
          mime: "image/png",
          has_alpha: true,
          sha256: "a".repeat(64),
          stale: false,
          provenance: { reference: "own-master" },
          download_url: "/content",
        }}
      />,
    );
    await waitFor(() =>
      expect(screen.getByRole("img")).toHaveAttribute("src", "blob:synthetic"),
    );
    expect(screen.getByRole("button", { name: "Tải asset" })).toBeEnabled();
    view.unmount();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:synthetic");
  });
  it("debounces valid sandbox inputs into the composer body", async () => {
    const bodies: unknown[] = [];
    mockApi({
      "POST /api/v1/ideas/idea/artwork-preview": async (r) => {
        bodies.push(await r.json());
        return new Response(new Blob(["SYNTHETIC"]));
      },
    });
    mount(<ArtworkSandbox id="idea" plan={plan} />);
    await waitFor(() => expect(bodies).toHaveLength(1));
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Amy" } });
    await waitFor(() => expect(bodies).toHaveLength(2));
    expect(bodies[1]).toMatchObject({ texts: { name: "Amy" }, photo: "none" });
  });
  it("requires explicit ambiguous confirmation before retrying a layer", async () => {
    mockApi({
      "POST /api/v1/ideas/idea/artwork-tasks/bg-master/retry": async (r) => {
        expect(await r.json()).toEqual({ confirm_ambiguous: true });
        return respond(task, 202);
      },
    });
    mount(<LayerRetry id="idea" task={{ ...task, state: "ambiguous" }} />);
    fireEvent.click(screen.getByRole("button", { name: "Tạo lại lớp này" }));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(
      screen.getByRole("button", { name: "Xác nhận tạo lại" }),
    ).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Xác nhận tạo lại" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledOnce());
  });
  it("renders supplier counts and partial state and requests a sync", async () => {
    const sync = {
      id: "sync",
      status: "partial",
      created_at: "2026-12-10T00:00:00Z",
      counters: { blueprints: 2, variants: 8 },
    };
    mockApi({
      "/api/v1/suppliers/supplier/sync-runs": () => respond([sync]),
      "POST /api/v1/suppliers/supplier/sync-runs": () => respond(sync, 202),
    });
    mount(<SupplierSync id="supplier" />);
    expect(await screen.findByText("blueprints: 2")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Đồng bộ ngay" }));
    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(([r]) => (r as Request).method === "POST"),
      ).toBe(true),
    );
  });
  it("shows the API blocker message and action", async () => {
    mockApi({
      "/api/v1/setup/status": () =>
        respond(
          {
            code: "BLOCKED_NO_CREDENTIALS",
            message: "Chưa có khóa",
            action: "Mở Thiết lập",
            retryable: false,
            run_id: null,
            task_id: null,
          },
          503,
        ),
    });
    mount(<SetupConnections />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Chưa có khóa Mở Thiết lập",
    );
  });
});
