import { screen, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { PersonalizationTree } from "@/components/personalization-tree";
import { ProductCard, productQuery } from "@/components/products";
import type { Schema } from "@/lib/api/queries";
import { personalization, product } from "./fixtures";
import { mount } from "./helpers";

it("renders the normalized branch hierarchy, remote swatches and repeat range", () => {
  const common = {
    required: true,
    max_length: null,
    default_value: null,
    placeholder: null,
    is_repeatable: true,
    repeat_min: 2,
    repeat_max: 10,
    repeat_by_field_id: null,
    display_order: 0,
  };
  const fields: Schema<"NormalizedPersonalizationField">[] = [
    {
      ...common,
      id: "member",
      field_key: "member",
      label: "Member",
      field_type: "choice",
      parent_option_id: null,
      options: [
        {
          id: "human",
          field_id: "member",
          option_key: "human",
          label: "HUMAN",
          image_url: null,
          color_hex: null,
          is_default: true,
          display_order: 0,
        },
      ],
    },
    {
      ...common,
      id: "gender",
      field_key: "gender",
      label: "Gender",
      field_type: "choice",
      parent_option_id: "human",
      parent_option_label: "HUMAN",
      options: [
        {
          id: "man",
          field_id: "gender",
          option_key: "man",
          label: "MAN",
          image_url: null,
          color_hex: null,
          is_default: true,
          display_order: 0,
        },
      ],
    },
    {
      ...common,
      id: "skin",
      field_key: "skin",
      label: "Skin",
      field_type: "image_swatch",
      parent_option_id: "man",
      parent_option_label: "MAN",
      options: [
        {
          id: "tone",
          field_id: "skin",
          option_key: "tone",
          label: "Tone",
          image_url: "https://cdn.teeinblue.com/synthetic/tone.png",
          color_hex: null,
          is_default: false,
          display_order: 0,
        },
      ],
    },
  ];
  mount(
    <PersonalizationTree
      data={{ ...personalization, fields, is_prompt_eligible: true }}
    />,
  );
  const humanBranch = screen.getByText("HUMAN").closest("li")!;
  const manBranch = within(humanBranch).getByText("MAN").closest("li")!;
  expect(within(manBranch).getByText("Skin")).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Tone" })).toHaveAttribute(
    "src",
    "https://cdn.teeinblue.com/synthetic/tone.png",
  );
  expect(screen.getAllByText("x2..10")).toHaveLength(3);
  expect(screen.getByText("Hợp lệ tạo prompt")).toBeInTheDocument();
});

it("shows the photo exclusion badge and parses ornament filters", () => {
  mount(
    <ProductCard
      product={{
        ...product,
        product_tags: ["Family", "Acrylic"],
        has_photo_upload: true,
        is_prompt_eligible: false,
      }}
    />,
  );
  expect(screen.getByText("Upload Photo (Loại)")).toBeInTheDocument();
  expect(screen.getByText("Family · Acrylic")).toBeInTheDocument();
  expect(
    productQuery(
      new URLSearchParams(
        "has_photo_upload=true&is_prompt_eligible=false&personalization_kind=photo_upload&tag=Family",
      ),
    ),
  ).toMatchObject({
    has_photo_upload: true,
    is_prompt_eligible: false,
    personalization_kind: "photo_upload",
    tag: "Family",
  });
});
