"use client";
import { useState } from "react";
import Image from "next/image";
import Link from "next/link";
import * as Tabs from "@radix-ui/react-tabs";
import { useMutation, useQuery } from "@tanstack/react-query";
import { queries, type Schema } from "@/lib/api/queries";
import { downloadJson } from "@/lib/download";
import {
  Badge,
  Empty,
  ErrorState,
  ExternalLink,
  ImagePlaceholder,
  Loading,
  SalesClaims,
  date,
  money,
  rating,
  CollectionTitle,
  value,
} from "./common";
import { Button } from "./ui/button";
import { EvidenceDrawer } from "./evidence-drawer";
import {
  Evidence,
  Images,
  MarketHistory,
  Personalization,
} from "./inspector-data";

type FieldClick = (field: string) => void;
function FieldButton({
  path,
  children,
  onField,
}: {
  path: string;
  children: React.ReactNode;
  onField: FieldClick;
}) {
  return (
    <button
      className="text-link text-left"
      onClick={() => onField(path)}
      title={`Xem bằng chứng: ${path}`}
    >
      {children}
    </button>
  );
}
function Overview({
  product: p,
  onField,
}: {
  product: Schema<"ProductDetail">;
  onField: FieldClick;
}) {
  const market = p.latest_market_snapshot;
  const rows = [
    ["title", "Tiêu đề", p.title],
    ["personalization_kind", "Cá nhân hóa", p.personalization_kind],
    ["has_photo_upload", "Upload Photo (Loại)", p.has_photo_upload],
    ["is_prompt_eligible", "Hợp lệ tạo prompt", p.is_prompt_eligible],
    ["vendor", "Thương hiệu", p.vendor],
    ["source_product_type", "Loại gốc", p.source_product_type],
    ["external_product_id", "ID tại nguồn", p.external_product_id],
    ["description_text", "Mô tả", p.description_text],
    ["market_signals.price", "Giá", money(market?.price, market?.currency)],
    [
      "market_signals.compare_at_price",
      "Giá so sánh",
      money(market?.compare_at_price, market?.currency),
    ],
    ["market_signals.rating_value", "Đánh giá", rating(market?.rating_value)],
    ["market_signals.review_count", "Lượt nhận xét", market?.review_count],
    ["market_signals.available", "Còn hàng", market?.available],
  ];
  return (
    <div className="space-y-5">
      <section className="panel">
        <h2 className="section-title">Thông tin sản phẩm</h2>
        <dl className="detail-list">
          {rows.map(([path, name, input]) => (
            <div className="contents" key={String(path)}>
              <dt>
                <FieldButton path={String(path)} onField={onField}>
                  {String(name)}
                </FieldButton>
              </dt>
              <dd className="whitespace-pre-wrap">{value(input)}</dd>
            </div>
          ))}
        </dl>
        <SalesClaims market={market} />
        <p className="mt-4 text-sm">
          Phạm vi đánh giá: {value(market?.rating_scope)} · Lượt đánh giá:{" "}
          {value(market?.rating_count)}
        </p>
        <p className="mt-3 text-sm">
          Tags:{" "}
          {p.product_tags == null ? value(null) : p.product_tags.join(", ") || "Danh sách rỗng"}
        </p>
      </section>
      <section className="panel">
        <h2 className="section-title">Ảnh đại diện</h2>
        <div className="max-w-48">
          <ProductThumbnail product={p} size={400} />
        </div>
        {(p.hero_image?.source_url ?? p.thumbnail_url) && (
          <ExternalLink href={(p.hero_image?.source_url ?? p.thumbnail_url)!}>
            Xem ảnh tại nguồn
          </ExternalLink>
        )}
      </section>
      <section className="panel">
        <h2 className="section-title">Bộ sưu tập</h2>
        {p.collections.length ? (
          <ul className="space-y-2">
            {p.collections.map((c) => (
              <li key={c.id}>
                <Link
                  className="text-link"
                  href={`/products?collection_id=${c.id}&data_origin=${c.data_origin}`}
                >
                  <CollectionTitle collection={c} />
                </Link>{" "}
                <Badge status={c.data_origin} />
              </li>
            ))}
          </ul>
        ) : (
          <Empty>Chưa ghi nhận bộ sưu tập.</Empty>
        )}
      </section>
      <section className="panel">
        <h2 className="section-title">Bối cảnh thị trường</h2>
        <dl className="detail-list">
          {(["country", "locale", "currency", "variant"] as const).map(
            (key) => (
              <div key={key} className="contents">
                <dt>{key}</dt>
                <dd>{value(p.market_context[key])}</dd>
              </div>
            ),
          )}
        </dl>
      </section>
      <section className="panel">
        <h2 className="section-title">Biến thể</h2>
        {p.variants.length ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Khóa / tiêu đề</th>
                  <th>SKU / tùy chọn</th>
                  <th>Giá / khả dụng</th>
                </tr>
              </thead>
              <tbody>
                {p.variants.map((v) => (
                  <tr key={v.variant_key}>
                    <td>
                      {v.variant_key}
                      <p>{value(v.title)}</p>
                    </td>
                    <td>
                      {value(v.sku)}
                      <p>{value(v.options)}</p>
                    </td>
                    <td>
                      {money(v.price, v.currency)}
                      <p>{value(v.available)}</p>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>Chưa thu thập biến thể.</Empty>
        )}
      </section>
      <section className="panel">
        <h2 className="section-title">Chất lượng & phiên bản</h2>
        <p>
          Parser: {value(p.parser_version)} · Selector:{" "}
          {value(p.selector_version)}
        </p>
        <p className="mt-3">
          Trường thiếu:{" "}
          {p.missing_fields.join(", ") || "Không ghi nhận trường thiếu"}
        </p>
        {p.merge_conflict && (
          <p className="notice mt-3">Xung đột định danh cần kiểm tra.</p>
        )}
        {p.diagnostics.map((d, i) => (
          <p className="notice mt-3" key={i}>
            <FieldButton path={d.field} onField={onField}>
              {d.field}
            </FieldButton>
            : {d.code} · {d.message} · {value(d.selector_or_json_path)}
          </p>
        ))}
      </section>
    </div>
  );
}
const specFields = [
  ["product_type", "Loại sản phẩm"],
  ["material", "Chất liệu"],
  ["shape", "Hình dạng"],
  ["shape_mode", "Kiểu hình dạng"],
  ["width_mm", "Rộng (mm)"],
  ["height_mm", "Cao (mm)"],
  ["diameter_mm", "Đường kính (mm)"],
  ["thickness_mm", "Dày (mm)"],
  ["print_technology", "Kỹ thuật in"],
  ["print_sides", "Số mặt in"],
  ["has_hanging_hole", "Lỗ treo"],
  ["is_faux_3d", "Hiệu ứng 3D giả"],
] as const;
function Specs({
  product: p,
  onField,
}: {
  product: Schema<"ProductDetail">;
  onField: FieldClick;
}) {
  const spec = p.physical_spec;
  return (
    <div className="space-y-5">
      <p className="notice">
        Thông số đối thủ chỉ để tìm phôi, không phải quy cách in.
      </p>
      {!spec ? (
        <Empty>Chưa thu thập thông số vật lý.</Empty>
      ) : (
        <>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Thuộc tính / bằng chứng</th>
                  <th>Giá trị gốc</th>
                  <th>Chuẩn hóa</th>
                  <th>Quan sát</th>
                </tr>
              </thead>
              <tbody>
                {specFields.map(([field, title]) => (
                  <tr key={field}>
                    <td>
                      <FieldButton
                        path={`physical_spec.${field}`}
                        onField={onField}
                      >
                        {title}
                      </FieldButton>
                    </td>
                    <td>{value(spec.field_evidence?.[field]?.raw_value)}</td>
                    <td>{value(spec[field])}</td>
                    <td>
                      {spec.field_evidence?.[field] ? (
                        <Badge
                          status={spec.field_evidence[field].observation}
                        />
                      ) : (
                        "Chưa có bằng chứng"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <section className="panel">
            <h2 className="section-title">Kích thước gốc → mm</h2>
            {spec.size_variants?.length ? (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Nhãn gốc</th>
                      <th>Giá trị / đơn vị gốc</th>
                      <th>Rộng × cao / đường kính / dày (mm)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {spec.size_variants.map((s, i) => (
                      <tr key={i}>
                        <td>
                          <FieldButton
                            onField={onField}
                            path={`physical_spec.size_variants[${i}]`}
                          >
                            {s.label_raw}
                          </FieldButton>
                        </td>
                        <td>
                          {value(s.value_raw)} {value(s.unit_raw)}
                        </td>
                        <td>
                          {value(s.width_mm)} × {value(s.height_mm)} /{" "}
                          {value(s.diameter_mm)} / {value(s.thickness_mm)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p>Chưa thu thập kích thước.</p>
            )}
          </section>
          <section className="panel">
            <h2 className="section-title">Nội dung gốc</h2>
            <p className="whitespace-pre-wrap">
              {value(spec.specification_raw)}
            </p>
            <p className="mt-4 whitespace-pre-wrap">
              {value(spec.description_raw)}
            </p>
          </section>
          {spec.warnings?.map((warning, i) => (
            <p className="notice" key={i}>
              {warning}
            </p>
          ))}
          {p.diagnostics
            .filter((d) => d.field.startsWith("physical_spec"))
            .map((d, i) => (
              <p className="notice" key={i}>
                {d.code}: {d.message}
              </p>
            ))}
        </>
      )}
    </div>
  );
}
const tabs = [
  ["overview", "Tổng quan"],
  ["specs", "Thông số vật lý"],
  ["images", "Hình ảnh"],
  ["personalization", "Cá nhân hóa"],
  ["history", "Lịch sử thị trường"],
  ["evidence", "Bằng chứng"],
] as const;
function ProductThumbnail({
  product,
  size,
}: {
  product: Schema<"ProductDetail">;
  size: number;
}) {
  if (product.thumbnail_url && !product.hero_image?.storage_key) {
    return (
      <Image
        src={product.thumbnail_url}
        alt={product.title ?? "Ornament"}
        width={size}
        height={size}
        unoptimized
        className="aspect-square w-full rounded object-contain"
      />
    );
  }
  return <ImagePlaceholder image={product.hero_image} title={product.title} />;
}
export function Inspector({ id }: { id: string }) {
  const [tab, setTab] = useState("overview");
  const [field, setField] = useState("");
  const [drawerField, setDrawerField] = useState<string | null>(null);
  const result = useQuery({
    queryKey: ["product", id],
    queryFn: ({ signal }) => queries.product(id, signal),
  });
  const exportJson = useMutation({
    mutationFn: async () => {
      const data = await queries.export(id);
      downloadJson(data, `product-${id}.json`);
    },
  });
  const onField = (path: string) => {
    setDrawerField(path);
  };
  if (result.isPending) return <Loading />;
  if (result.isError)
    return (
      <ErrorState
        error={result.error}
        retry={() => {
          void result.refetch();
        }}
      />
    );
  const p = result.data;
  return (
    <>
      <Link className="text-link mb-5 inline-block text-sm" href="/products">
        ← Sản phẩm thị trường
      </Link>
      <header className="mb-7 flex flex-wrap items-start gap-6">
        <div className="w-36 shrink-0">
          <ProductThumbnail product={p} size={300} />
        </div>
        <div className="min-w-52 flex-1">
          <h1 className="text-2xl font-semibold" lang="en">
            {value(p.title)}
          </h1>
          <p className="mt-2 text-sm">
            {p.source_domain} ·{" "}
            <ExternalLink href={p.canonical_url}>URL canonical</ExternalLink>
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Badge status={p.data_origin} />
            <Badge status={p.extraction_status} />
          </div>
          <p className="mt-3 text-xs text-neutral-500">
            Đầu tiên: {date(p.first_seen_at)} · Lần cuối: {date(p.last_seen_at)}
          </p>
        </div>
        <Button
          className="ml-auto shrink-0 self-start"
          disabled={exportJson.isPending}
          onClick={() => exportJson.mutate()}
        >
          {exportJson.isPending ? "Đang xuất…" : "Export JSON"}
        </Button>
      </header>
      {exportJson.isError && (
        <div className="mb-5">
          <ErrorState
            error={exportJson.error}
            retry={() => exportJson.mutate()}
          />
        </div>
      )}
      <Tabs.Root value={tab} onValueChange={setTab}>
        <Tabs.List aria-label="Chi tiết sản phẩm" className="tabs-list">
          {tabs.map(([key, title]) => (
            <Tabs.Trigger key={key} value={key} className="tabs-trigger">
              {title}
            </Tabs.Trigger>
          ))}
        </Tabs.List>
        <Tabs.Content value="overview">
          <Overview product={p} onField={onField} />
        </Tabs.Content>
        <Tabs.Content value="specs">
          <Specs product={p} onField={onField} />
        </Tabs.Content>
        <Tabs.Content value="images">
          <Images id={id} />
        </Tabs.Content>
        <Tabs.Content value="personalization">
          <Personalization id={id} onField={onField} />
        </Tabs.Content>
        <Tabs.Content value="history">
          <MarketHistory id={id} />
        </Tabs.Content>
        <Tabs.Content value="evidence">
          <Evidence
            key={field}
            id={id}
            field={field}
            clear={() => setField("")}
          />
        </Tabs.Content>
      </Tabs.Root>
      <EvidenceDrawer
        productId={id}
        fieldPath={drawerField}
        open={drawerField !== null}
        onOpenChange={(open) => {
          if (!open) setDrawerField(null);
        }}
        onOpenFullTab={(path) => {
          setDrawerField(null);
          setField(path);
          setTab("evidence");
        }}
      />
    </>
  );
}
