import { fireEvent, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Ideas } from "@/components/ideas";
import { DesignerBrief, IdeaDetail } from "@/components/idea-detail";
import { Opportunities } from "@/components/opportunities";
import { OpportunityDetail } from "@/components/opportunity-detail";
import {
  BlankDetailView,
  SupplierDetail,
  Suppliers,
} from "@/components/suppliers";
import { CreateDevelopmentRun } from "@/components/development-runs";
import type { Schema } from "@/lib/api/queries";
import { mockApi, mount, respond } from "./helpers";
import { page, time } from "./fixtures";
import { navigate, push } from "./navigation";

const sampleSpec: Schema<"ProductIdeaSpecV1"> = {
  schema_version: "1.0",
  title_en: "SYNTHETIC Coffee Constellations Ornament",
  summary_vi: "SYNTHETIC Ý tưởng ornament chòm sao cà phê",
  market_reference_ids: ["00000000-0000-0000-0000-000000000001"],
  evidence_refs: ["00000000-0000-0000-0000-000000000002"],
  blank_revision_id: "00000000-0000-0000-0000-000000000003",
  target: {
    niche: "coffee_lovers",
    recipient: "friends",
    occasion: ["friendship"],
    emotion: "warmth",
  },
  concept: {
    story: "SYNTHETIC Coffee constellations",
    selling_angle: "Personalized zodiac cups",
    difference: "Minimalist line art",
  },
  art_direction: {
    style: "line_art",
    pattern: "constellation",
    palette: ["#1e293b", "#f59e0b"],
    typography: "serif",
  },
  layout: {
    coordinate_system: "normalized_0_1",
    print_region: "front",
    template_revision_id: null,
    zones: [{ id: "names", rect: [0.1, 0.7, 0.8, 0.2], asset_keys: ["cup"] }],
    layout_variants: [{ count_range: [2, 6], strategy: "arc" }],
  },
  personalization: {
    fields: [
      {
        key: "people_count",
        type: "integer_select",
        options: [2, 3, 6],
        required: true,
        min: 2,
        max: 6,
      },
    ],
    dependencies: [],
    overflow_policy: "fit_then_reject",
    defaults: { people_count: 2 },
  },
  asset_plan: [
    {
      key: "cup",
      kind: "illustration",
      variants: ["latte"],
      anchor: "center",
      layer_order: 1,
    },
  ],
  visual_requests: [
    { role: "concept_artwork", reference_policy: "blank_geometry_only" },
  ],
  production: {
    status: "concept_only",
    complexity: "medium",
    risks: ["SYNTHETIC small text risk"],
    designer_checks: ["Verify hole clearance"],
  },
};

const sampleIdeaDetail: Schema<"IdeaDetail"> = {
  id: "idea-1",
  concept_family_id: "fam-1",
  pipeline_status: "review_ready",
  review_status: "pending",
  current_revision_id: "rev-1",
  score: "0.8500",
  data_origin: "fixture",
  created_at: time,
  updated_at: time,
  title_en: sampleSpec.title_en,
  summary_vi: sampleSpec.summary_vi,
  target: sampleSpec.target,
  revisions: [
    {
      id: "rev-1",
      idea_id: "idea-1",
      revision: 1,
      parent_revision_id: null,
      spec: sampleSpec,
      validation: {
        checks: [
          {
            code: "layout.safe_zone",
            passed: true,
            severity: "warning",
            message: "SYNTHETIC check passed",
            path: "layout.zones[0]",
          },
        ],
      },
      created_at: time,
    },
  ],
  reviews: [],
  visuals: [],
  market_references: [
    {
      manifest_id: "man-1",
      product_id: "prod-1",
      title: "SYNTHETIC Market Ref",
      source_url: "https://example.com/item",
      analysis_id: null,
      match_id: null,
      evidence_ids: [],
    },
  ],
};

describe("Phase 2 pages and flows (SYNTHETIC fixtures)", () => {
  it("updates URL state when filtering ideas feed and shows fixture banner", async () => {
    navigate("/ideas");
    const ideaItem: Schema<"IdeaListItem"> = {
      id: "idea-1",
      concept_family_id: "fam-1",
      pipeline_status: "review_ready",
      review_status: "pending",
      current_revision_id: "rev-1",
      score: "0.8500",
      data_origin: "fixture",
      created_at: time,
      updated_at: time,
      title_en: "SYNTHETIC Coffee Ornament",
      target: sampleSpec.target,
      blank_summary: {
        blank_revision_id: "brev-1",
        supplier_code: "DEMO-SUP",
        sku: "DEMO-CIRCLE",
        product_type: "ornament",
        material: "ceramic",
        shape: "round",
      },
      personalization_summary: {
        field_count: 1,
        repeatable: true,
        max_repeat: 6,
      },
      complexity: "medium",
      qa_status: "passed",
      match_status: "exact_verified",
    };
    mockApi({
      "GET /api/v1/ideas": (_req, url) => {
        expect(url.searchParams.get("pipeline_status")).toBe("review_ready");
        expect(url.searchParams.get("review_status")).toBe("pending");
        return respond(page([ideaItem]));
      },
      "GET /api/v1/suppliers": () => respond(page([])),
    });

    mount(<Ideas />);
    expect(
      await screen.findByText("SYNTHETIC Coffee Ornament"),
    ).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("FIXTURE · SYNTHETIC");

    fireEvent.click(screen.getByRole("button", { name: /Bộ lọc nâng cao/ }));
    fireEvent.change(screen.getByLabelText("Ghép phôi"), {
      target: { value: "exact_verified" },
    });
    expect(push).toHaveBeenCalled();
  });

  it("renders idea detail tabs and gates brief download until approved", async () => {
    mockApi({
      "GET /api/v1/ideas/idea-1": () => respond(sampleIdeaDetail),
    });
    mount(<IdeaDetail id="idea-1" />);
    expect(
      await screen.findByRole("heading", {
        name: sampleSpec.title_en,
        level: 1,
      }),
    ).toBeInTheDocument();

    fireEvent.mouseDown(screen.getByRole("tab", { name: "Cá nhân hóa" }), {
      button: 0,
      ctrlKey: false,
    });
    expect(
      screen.getByText("Bản thiết kế tĩnh, không phải preview"),
    ).toBeInTheDocument();

    fireEvent.mouseDown(screen.getByRole("tab", { name: "Artwork" }), {
      button: 0,
      ctrlKey: false,
    });
    expect(screen.getByTestId("layout-zone")).toHaveAttribute("x", "0.1");

    fireEvent.mouseDown(screen.getByRole("tab", { name: "Brief" }), {
      button: 0,
      ctrlKey: false,
    });
    expect(
      screen.getByText(/chỉ khả dụng sau khi phiên bản được phê duyệt/),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Tải brief .md" }),
    ).not.toBeInTheDocument();
  });

  it("allows brief download when idea revision is approved", async () => {
    const brief: Schema<"DesignerBriefV1"> = {
      schema_version: "1.0",
      idea_id: "idea-1",
      idea_revision_id: "rev-1",
      revision: 1,
      spec: sampleSpec,
      validation: { checks: [] },
      constraints: ["SYNTHETIC constraint"],
      evidence_refs: [],
      designer_checks: ["Verify hole"],
    };
    mockApi({
      "GET /api/v1/ideas/idea-1/brief": () => respond(brief),
    });
    mount(<DesignerBrief id="idea-1" approved />);
    expect(
      await screen.findByRole("button", { name: "Tải brief .md" }),
    ).toBeInTheDocument();
  });

  it("renders opportunities feed with grid/table toggle and insufficient evidence badge", async () => {
    navigate("/opportunities");
    const opp: Schema<"OpportunityListItem"> = {
      id: "man-1",
      product_id: "prod-1",
      data_origin: "fixture",
      score: {
        scoring_version: "score.v1",
        components: [],
        score: null,
        coverage: "0.25",
        status: "insufficient_evidence",
      },
      created_at: time,
      title: "SYNTHETIC Friendship Ornament",
      source_id: "src-1",
      source_domain: "pawfecthouse.com",
      source_url: "https://pawfecthouse.com/demo",
      hero_image: null,
      product_type: "ornament",
      material: "ceramic",
      shape: "round",
      latest_price: "19.99",
      currency: "USD",
      review_count: 12,
      rating_scope: "product",
      merchant_claims: [
        {
          type: "sold_text",
          raw_text: "SYNTHETIC 100+ bought",
          scope: "product",
          verification: "source_displayed_claim",
          period_days: 30,
        },
      ],
      analysis_status: "succeeded",
      match_summary: {
        best_status: "exact_verified",
        eligible_count: 1,
        sourcing_required: false,
      },
    };
    mockApi({
      "GET /api/v1/opportunities": () => respond(page([opp])),
    });
    mount(<Opportunities />);
    expect(
      await screen.findByText("SYNTHETIC Friendship Ornament"),
    ).toBeInTheDocument();
    expect(screen.getByText(/Merchant claim/)).toBeInTheDocument();
    expect(screen.getByText("Không đủ bằng chứng")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Bảng" }));
    expect(screen.getByRole("table")).toBeInTheDocument();
  });

  it("renders opportunity detail score breakdown, evidence drawer, and match review", async () => {
    const detail: Schema<"OpportunityDetail"> = {
      id: "man-1",
      product_id: "prod-1",
      data_origin: "fixture",
      score: {
        scoring_version: "score.v1",
        components: [
          {
            name: "price",
            weight: "0.30",
            value: "0.80",
            raw: { price: 19.99 },
            evidence_ids: ["ev-1"],
            missing_reason: null,
          },
        ],
        score: "0.8000",
        coverage: "1.00",
        status: "scored",
      },
      created_at: time,
      title: "SYNTHETIC Detail Opp",
      source_id: "src-1",
      source_domain: "pawfecthouse.com",
      source_url: "https://pawfecthouse.com/demo",
      hero_image: null,
      product_type: "ornament",
      material: "ceramic",
      shape: "round",
      latest_price: "19.99",
      currency: "USD",
      review_count: 10,
      rating_scope: "product",
      merchant_claims: [],
      analysis_status: "succeeded",
      match_summary: {
        best_status: "compatible_with_changes",
        eligible_count: 1,
        sourcing_required: false,
      },
      manifest: {
        schema_version: "1.0",
        product_id: "prod-1",
        snapshot_id: "snap-1",
        snapshot_captured_at: time,
        personalization_config_id: null,
        personalization_hash: null,
        evidence_ids: ["ev-1"],
        images: [],
        data_origin: "fixture",
        policy_version: "manifest.v1",
        diagnostics: [],
      },
      latest_analysis: null,
      matches: [
        {
          id: "match-1",
          manifest_id: "man-1",
          analysis_id: null,
          blank_revision_id: "brev-1",
          matcher_version: "match.v1",
          result: {
            status: "compatible_with_changes",
            score: "0.8500",
            components: [],
            comparisons: [
              {
                field: "material",
                market_value: "ceramic",
                supplier_value: "ceramic",
                compatible: true,
                reason_code: null,
                evidence_refs: [],
              },
            ],
            reason_codes: [],
            required_changes: ["Verify hole"],
          },
          review_status: "pending",
          data_origin: "fixture",
          created_at: time,
        },
      ],
      related_idea_ids: ["idea-1"],
    };
    mockApi({
      "GET /api/v1/opportunities/man-1": () => respond(detail),
      "GET /api/v1/products/prod-1/evidence": () => respond(page([])),
      "POST /api/v1/matches/match-1/review": async (req) => {
        expect(await req.json()).toEqual({
          review_status: "accepted",
          reason: "SYNTHETIC fits well",
        });
        return respond({ ...detail.matches[0], review_status: "accepted" });
      },
    });
    mount(<OpportunityDetail id="man-1" />);
    expect(await screen.findByText("SYNTHETIC Detail Opp")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Xem bằng chứng (1)" }));
    expect(
      await screen.findByLabelText("Ngăn bằng chứng theo trường"),
    ).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", { name: "Đóng ngăn bằng chứng" }),
    );

    fireEvent.click(screen.getByRole("button", { name: "Chấp nhận phôi" }));
    fireEvent.change(screen.getByLabelText("Lý do đánh giá"), {
      target: { value: "SYNTHETIC fits well" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Xác nhận" }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
  });

  it("renders suppliers list, blanks with missing geometry warning, and blank detail revisions", async () => {
    navigate("/suppliers");
    const supplier: Schema<"SupplierItem"> = {
      id: "sup-1",
      code: "DEMO-SUP",
      name: "SYNTHETIC Supplier",
      approval_status: "approved",
      data_origin: "fixture",
      source_ref: null,
      notes: null,
      created_at: time,
      updated_at: time,
    };
    mockApi({
      "GET /api/v1/suppliers": () => respond(page([supplier])),
    });
    mount(<Suppliers />);
    expect(await screen.findByText("SYNTHETIC Supplier")).toBeInTheDocument();

    const blank: Schema<"BlankDetail"> = {
      id: "blank-1",
      supplier_id: "sup-1",
      sku: "DEMO-CERAMIC-CIRCLE",
      variant_key: "default",
      current_revision_id: "brev-1",
      supplier_code: "DEMO-SUP",
      revision: 1,
      approval_status: "approved",
      availability: "available",
      geometry_status: "unknown",
      url_kind: "unknown",
      template_readiness: [{ region_key: "front", status: "template_unknown" }],
      spec: null,
      data_origin: "fixture",
      created_at: time,
      revisions: [],
    };
    mockApi({
      "GET /api/v1/suppliers/sup-1/blanks": () => respond(page([blank])),
      "GET /api/v1/blanks/blank-1": () => respond(blank),
    });

    mount(<SupplierDetail id="sup-1" />);
    expect(await screen.findByText(/DEMO-CERAMIC-CIRCLE/)).toBeInTheDocument();
    expect(screen.getByText(/Thiếu thông số geometry/)).toBeInTheDocument();

    mount(<BlankDetailView id="blank-1" />);
    expect(
      await screen.findByText("Lịch sử phiên bản (0)"),
    ).toBeInTheDocument();
  });

  it("displays server validation error when creating development run fails", async () => {
    mockApi({
      "GET /api/v1/suppliers": () => respond(page([])),
      "POST /api/v1/development-runs": () =>
        respond(
          {
            code: "invalid_request",
            message: "Ngân sách không hợp lệ",
            request_id: "r1",
            details: null,
          },
          422,
        ),
    });
    mount(<CreateDevelopmentRun onCreated={vi.fn()} />);
    fireEvent.click(
      screen.getByRole("button", { name: "Tạo lượt phát triển" }),
    );
    await screen.findByLabelText("Thị trường");

    fireEvent.change(screen.getByLabelText("Thị trường"), {
      target: { value: "US" },
    });
    fireEvent.change(screen.getByLabelText("Ý tưởng mục tiêu"), {
      target: { value: "5" },
    });
    fireEvent.change(screen.getByLabelText("Ứng viên tối đa"), {
      target: { value: "10" },
    });
    fireEvent.change(screen.getByLabelText("Ảnh tối đa"), {
      target: { value: "2" },
    });
    fireEvent.change(screen.getByLabelText("Ngân sách tối đa (USD)"), {
      target: { value: "1.0" },
    });
    fireEvent.submit(
      screen.getByRole("button", { name: "Tạo lượt" }).closest("form")!,
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Ngân sách không hợp lệ",
    );
  });
});
