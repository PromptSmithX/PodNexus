import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Inspector } from "@/components/inspector";
import { PersonalizationTree } from "@/components/personalization-tree";
import { SourceDetail } from "@/components/sources";
import {
  evidence,
  page,
  personalization,
  product,
  productId,
  source,
  sourceId,
} from "./fixtures";
import { mockApi, mount, respond } from "./helpers";
import { fetchMock } from "./setup";

const productRoot = `/api/v1/products/${productId}`;

describe("W2C personalization tree", () => {
  it("falls back to field key instead of rendering a numeric stray heading like '2' for people_count", () => {
    mount(
      <PersonalizationTree
        data={{
          ...personalization,
          version: 2,
          personalization: {
            schema_version: 1,
            has_photo_upload: false,
            is_prompt_eligible: true,
            personalization_kind: "choices_and_text",
            has_personalization: true,
            has_live_preview: true,
            coverage: "complete_for_observed_scope",
            fields: [
              {
                is_repeatable: false,
                key: "people_count",
                label_raw: "2",
                parent_group: "people_count",
                type: "image_radio",
                required: true,
                default_value: 2,
                options: [2, 3, 4, 5, 6],
                options_status: "complete",
              },
            ],
            observed_paths: ["people_count=2"],
            unexplored_paths: [],
          },
        }}
      />,
    );
    expect(screen.getByText(/people_count \(1 trường\)/)).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "people_count" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "2" }),
    ).not.toBeInTheDocument();
  });
  it("groups by repeat_by and visible_when branches, distinguishes null vs [] options, and shows coverage", () => {
    const onField = vi.fn();
    mount(
      <PersonalizationTree
        onField={onField}
        data={{
          ...personalization,
          version: 2,
          personalization: {
            schema_version: 1,
            has_photo_upload: false,
            is_prompt_eligible: true,
            personalization_kind: "choices_and_text",
            has_personalization: true,
            has_live_preview: true,
            coverage: "complete_for_observed_scope",
            fields: [
              {
                is_repeatable: false,
                key: "people_count",
                label_raw: "Choose Number Of People",
                type: "image_radio",
                required: true,
                options: [2, 3],
                options_status: "complete",
              },
              {
                is_repeatable: false,
                key: "person.type",
                label_raw: "Member #1 Type",
                type: "select",
                repeat_by: "people_count",
                index: 1,
                options: [
                  {
                    value_raw: "human",
                    label_raw: "Human",
                    is_default: true,
                    selected: true,
                  },
                  {
                    value_raw: "pet",
                    label_raw: "Pet",
                    is_default: false,
                    selected: false,
                  },
                ],
                options_status: "complete",
              },
              {
                is_repeatable: false,
                key: "person.hair",
                label_raw: "Hair Style #1",
                type: "select",
                repeat_by: "people_count",
                index: 1,
                visible_when: { member_type: "Human" },
                options: null,
                options_status: "not_observed",
              },
              {
                is_repeatable: false,
                key: "person.breed",
                label_raw: "Pet Breed #1",
                type: "select",
                repeat_by: "people_count",
                index: 1,
                visible_when: { member_type: "Pet" },
                options: [],
                options_status: "complete",
              },
              {
                is_repeatable: false,
                key: "person.name",
                label_raw: "Enter Name #2",
                type: "text",
                repeat_by: "people_count",
                index: 2,
                max_length: 12,
                required: true,
                options: null,
                options_status: "not_observed",
                observed_in_path: "people_count=2",
              },
            ],
            observed_paths: [
              "people_count=2 -> Human",
              "people_count=2 -> Pet",
            ],
            unexplored_paths: ["people_count=3..6"],
          },
        }}
      />,
    );

    expect(
      screen.getByText(/không phải bản xem trước trực tiếp/i),
    ).toBeInTheDocument();
    expect(screen.getByText("Đủ phạm vi đã quan sát")).toBeInTheDocument();
    expect(
      screen.getByText(/Đầy đủ trong phạm vi các nhánh đã quan sát/),
    ).toBeInTheDocument();

    expect(
      screen.getByText(/Person #1 · Lặp theo: people_count/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Person #2 · Lặp theo: people_count/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Nhánh điều kiện \(đã quan sát\): member_type: Human/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Nhánh điều kiện \(đã quan sát\): member_type: Pet/),
    ).toBeInTheDocument();

    expect(screen.getAllByText("2 tùy chọn")).toHaveLength(2);
    expect(screen.getByText("Đã chọn")).toBeInTheDocument();
    expect(screen.getByText("Human (human)")).toBeInTheDocument();
    expect(
      screen.getByText("không có lựa chọn (đã quan sát)"),
    ).toBeInTheDocument();
    expect(screen.getAllByText("chưa quan sát").length).toBeGreaterThan(0);
    expect(screen.getByText("max_length: 12")).toBeInTheDocument();
    expect(screen.getByText("people_count=2 -> Human")).toBeInTheDocument();
    expect(
      screen.getByText("people_count=3..6 — chưa quan sát"),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Enter Name #2" }));
    expect(onField).toHaveBeenCalledWith("personalization.fields[person.name]");
  });

  it("renders coverage meanings for not_attempted, partial, and failed", () => {
    for (const [coverage, labelText] of [
      ["not_attempted", "Chưa thực hiện"],
      ["partial", "Một phần"],
      ["failed", "Lỗi"],
    ] as const) {
      const view = mount(
        <PersonalizationTree
          data={{
            ...personalization,
            personalization: {
              schema_version: 1,
              has_photo_upload: false,
              is_prompt_eligible: true,
              personalization_kind: "choices_and_text",
              coverage,
              fields: [],
            },
          }}
        />,
      );
      expect(screen.getByText(labelText)).toBeInTheDocument();
      view.unmount();
    }
  });
});

describe("W2C evidence drawer", () => {
  it("opens on field click without leaving the current tab, fetches field_path, and closes on Esc", async () => {
    mockApi({
      [productRoot]: () => respond(product),
      [`${productRoot}/evidence`]: () =>
        respond(
          page([
            {
              ...evidence,
              field_path: "title",
              raw_excerpt: "Synthetic Family Ornament",
            },
          ]),
        ),
    });

    mount(<Inspector id={productId} />);
    await screen.findByRole("heading", { name: product.title! });

    fireEvent.click(screen.getByRole("button", { name: "Tiêu đề" }));

    const dialog = await screen.findByRole("dialog", {
      name: "Bằng chứng trường dữ liệu",
    });
    expect(
      await within(dialog).findByText("Synthetic Family Ornament"),
    ).toBeInTheDocument();

    const req = fetchMock.mock.calls
      .map(([r]) => new URL((r as Request).url))
      .find((u) => u.pathname.endsWith("/evidence"));
    expect(req?.searchParams.get("field_path")).toBe("title");

    fireEvent.keyDown(dialog, {
      is_repeatable: false,
      key: "Escape",
      code: "Escape",
    });
    await waitFor(() => {
      expect(
        screen.queryByRole("dialog", { name: "Bằng chứng trường dữ liệu" }),
      ).not.toBeInTheDocument();
    });
    expect(screen.getByRole("tab", { name: "Tổng quan" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });

  it("closes when clicking the drawer close button", async () => {
    mockApi({
      [productRoot]: () => respond(product),
      [`${productRoot}/evidence`]: () => respond(page([evidence])),
    });

    mount(<Inspector id={productId} />);
    await screen.findByRole("heading", { name: product.title! });

    fireEvent.click(screen.getByRole("button", { name: "Tiêu đề" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Đóng ngăn bằng chứng" }),
    );

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });
});

describe("W2C sources schedule display", () => {
  it("shows configured cron schedule, timezone, and server-side scheduler note", async () => {
    mockApi({
      [`/api/v1/sources/${sourceId}`]: () =>
        respond({
          ...source,
          config: {
            ...source.config,
            schedule: "0 6 * * *",
            timezone: "Asia/Ho_Chi_Minh",
          },
        }),
    });

    mount(<SourceDetail id={sourceId} />);
    expect(await screen.findByText("0 6 * * *")).toBeInTheDocument();
    expect(screen.getByText("Asia/Ho_Chi_Minh")).toBeInTheDocument();
    expect(
      screen.getByText(/API không trả về trạng thái bật\/tắt/),
    ).toBeInTheDocument();
  });
});
