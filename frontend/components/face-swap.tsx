"use client";

import { useCallback, useEffect, useState } from "react";
import { getApiKey } from "@/lib/api/client";
import {
  createFaceSwap,
  createOrRedrawFaceTemplate,
  faceImageUrl,
  faceSwapMockupUrl,
  faceSwapPrintUrl,
  faceSwapWhiteUrl,
  faceTemplateImageUrl,
  faceTemplateMockupBaseUrl,
  generationOutputUrl,
  getFaceTemplate,
  getProductDetail,
  listFaceSwaps,
  productImageContentUrl,
  retryFaceSwap,
  searchProducts,
  type FaceSwapItem,
  type FaceTemplateItem,
} from "@/lib/api/face-swap";
import { AdvancedToggle } from "@/components/ui/advanced-toggle";
import { Button } from "@/components/ui/button";

type ProductSummary = { id: string; title: string; domain?: string };
type ProductImageItem = { id: string; url: string; storage_key?: string | null };

type TemplateChoice = {
  key: string;
  label: string;
  hex?: string | null;
  description?: string;
};

type TemplateOption = {
  field_key: string;
  kind?: string;
  label: string;
  choices?: TemplateChoice[];
};

type TemplateTextField = {
  field_key: string;
  label: string;
  placeholder?: string;
  max_length?: number;
};

const STATUS_LABELS: Record<string, string> = {
  prompting: "Đang chuẩn bị",
  generating: "Đang ghép mặt",
  finishing: "Đang xuất file in",
  succeeded: "Hoàn thành",
  failed: "Lỗi",
};

const STATUS_BADGE: Record<string, string> = {
  prompting: "badge-warn",
  generating: "badge-warn",
  finishing: "badge-warn",
  succeeded: "badge-ok",
  failed: "badge-error",
};

const TEMPLATE_STATUS_LABELS: Record<string, string> = {
  planning: "Đang lên kế hoạch mẫu...",
  drawing: "Đang vẽ thiết kế mẫu...",
  mockup: "Đang chuẩn bị nền mockup...",
};

const CHECKERBOARD_STYLE = {
  backgroundImage:
    "linear-gradient(45deg, #f1f3f6 25%, transparent 25%), linear-gradient(-45deg, #f1f3f6 25%, transparent 25%), linear-gradient(45deg, transparent 75%, #f1f3f6 75%), linear-gradient(-45deg, transparent 75%, #f1f3f6 75%)",
  backgroundSize: "16px 16px",
  backgroundPosition: "0 0, 0 8px, 8px -8px, -8px 0",
};

function isColorOption(opt: TemplateOption): boolean {
  const hay = `${opt.kind ?? ""} ${opt.label} ${opt.field_key}`.toLowerCase();
  if (hay.includes("skin") || hay.includes("da")) return false;
  return (
    opt.kind === "background_color" ||
    hay.includes("color") ||
    hay.includes("colour") ||
    hay.includes("màu")
  );
}

function isSkinToneOption(opt: TemplateOption): boolean {
  const hay = `${opt.kind ?? ""} ${opt.label} ${opt.field_key}`.toLowerCase();
  return opt.kind === "skin_tone" || hay.includes("skin") || hay.includes("da");
}

function friendlyOptionLabel(opt: TemplateOption): string {
  if (isSkinToneOption(opt)) return "Tông da";
  if (isColorOption(opt)) return "Màu nền";
  return opt.label;
}

function useAuthBlobUrl(url: string, enabled = true, reloadKey?: string | boolean): string | null {
  const [blobUrl, setBlobUrl] = useState<string | null>(null);

  useEffect(() => {
    if (!enabled) {
      setBlobUrl(null);
      return;
    }
    let active = true;
    let created: string | null = null;
    const key = getApiKey();
    fetch(url, { headers: key ? { "X-API-Key": key } : {} })
      .then((res) => (res.ok ? res.blob() : null))
      .then((blob) => {
        if (!active || !blob) return;
        created = URL.createObjectURL(blob);
        setBlobUrl(created);
      })
      .catch(() => {});

    return () => {
      active = false;
      if (created) URL.revokeObjectURL(created);
    };
  }, [url, enabled, reloadKey]);

  return blobUrl;
}

function AuthImage({
  src,
  alt,
  className,
  enabled = true,
  reloadKey,
}: {
  src: string;
  alt: string;
  className?: string;
  enabled?: boolean;
  reloadKey?: string | boolean;
}) {
  const blobUrl = useAuthBlobUrl(src, enabled, reloadKey);
  if (!blobUrl) {
    return <div aria-label={alt} className={`${className ?? ""} animate-pulse bg-[#f1f3f6]`} />;
  }
  return <img src={blobUrl} alt={alt} className={className} />;
}

function AuthDownloadLink({
  href,
  downloadName,
  label,
  primary = false,
}: {
  href: string;
  downloadName: string;
  label: string;
  primary?: boolean;
}) {
  const blobUrl = useAuthBlobUrl(href);
  if (!blobUrl) return null;
  return (
    <a
      href={blobUrl}
      download={downloadName}
      className={
        primary
          ? "inline-flex items-center justify-center rounded-lg bg-[#4f46e5] px-4 py-2.5 text-sm font-medium text-white shadow-sm transition-colors hover:bg-[#4338ca]"
          : "inline-flex items-center justify-center rounded-lg border border-[#e6e8ec] bg-white px-3 py-1.5 text-xs font-medium text-[#14181f] transition-colors hover:bg-[#f1f3f6]"
      }
    >
      {label}
    </a>
  );
}

function HistoryThumbCard({
  item,
  selected,
  onSelect,
}: {
  item: FaceSwapItem;
  selected: boolean;
  onSelect: () => void;
}) {
  const previewSrc =
    item.status === "succeeded" && item.mockup_ready
      ? faceSwapMockupUrl(item.id)
      : item.status === "succeeded" && item.print_ready
        ? faceSwapPrintUrl(item.id)
        : item.image_generation_id && item.output_count > 0
          ? generationOutputUrl(item.image_generation_id, 0)
          : faceImageUrl(item.id);

  return (
    <button
      type="button"
      onClick={onSelect}
      className={`group overflow-hidden rounded-xl border bg-white text-left transition-all ${
        selected
          ? "border-[#4f46e5] ring-2 ring-[#4f46e5]/20"
          : "border-[#e6e8ec] hover:border-[#cfd5df]"
      }`}
    >
      <div className="aspect-square w-full overflow-hidden bg-[#f1f3f6]">
        <AuthImage
          src={previewSrc}
          alt={item.name_text ? `Kết quả ${item.name_text}` : "Kết quả ghép mặt"}
          className="h-full w-full object-cover transition-transform group-hover:scale-[1.02]"
        />
      </div>
      <div className="space-y-1.5 p-3">
        <div className="flex items-center justify-between gap-2">
          <span className="truncate text-sm font-medium text-[#14181f]">
            {item.name_text || "Không tên"}
          </span>
          <span className={`badge ${STATUS_BADGE[item.status] ?? "badge-neutral"}`}>
            {STATUS_LABELS[item.status] ?? item.status}
          </span>
        </div>
        <p className="text-[11px] text-[#5f6672]">
          {new Date(item.created_at).toLocaleDateString("vi-VN")}
        </p>
      </div>
    </button>
  );
}

export function FaceSwapWorkbench() {
  const [query, setQuery] = useState("");
  const [products, setProducts] = useState<ProductSummary[]>([]);
  const [productsLoaded, setProductsLoaded] = useState(false);
  const [selectedProduct, setSelectedProduct] = useState<{
    id: string;
    title: string;
    images: ProductImageItem[];
  } | null>(null);
  const [template, setTemplate] = useState<FaceTemplateItem | null>(null);
  const [templateLoading, setTemplateLoading] = useState(false);
  const [selectedOptions, setSelectedOptions] = useState<Record<string, string>>({});
  const [nameText, setNameText] = useState("");
  const [faceFile, setFaceFile] = useState<File | null>(null);
  const [facePreview, setFacePreview] = useState<string | null>(null);
  const [history, setHistory] = useState<FaceSwapItem[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [previewTab, setPreviewTab] = useState<"mockup" | "print">("mockup");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadHistory = useCallback(async () => {
    try {
      const page = await listFaceSwaps();
      setHistory(page.items);
      setActiveId((prev) => prev ?? page.items[0]?.id ?? null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không tải được lịch sử ghép mặt.");
    }
  }, []);

  useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  useEffect(() => {
    searchProducts("")
      .then((res) => {
        setProducts(res.items);
        setProductsLoaded(true);
      })
      .catch(() => {
        setProductsLoaded(true);
      });
  }, []);

  useEffect(() => {
    const active = history.some(
      (item) =>
        item.status === "prompting" ||
        item.status === "generating" ||
        item.status === "finishing",
    );
    if (!active) return;
    const timer = setInterval(() => {
      void loadHistory();
    }, 3000);
    return () => clearInterval(timer);
  }, [history, loadHistory]);

  useEffect(() => {
    if (
      !selectedProduct ||
      !template ||
      !["planning", "drawing", "mockup"].includes(template.status)
    ) {
      return;
    }
    const timer = setInterval(() => {
      void getFaceTemplate(selectedProduct.id).then((tpl) => {
        if (tpl) setTemplate(tpl);
      });
    }, 3000);
    return () => clearInterval(timer);
  }, [selectedProduct, template]);

  useEffect(() => {
    if (!template || template.status !== "ready") return;
    const defaults: Record<string, string> = {};
    for (const opt of (template.options ?? []) as TemplateOption[]) {
      const first = opt.choices?.[0];
      if (first) defaults[opt.field_key] = first.key;
    }
    setSelectedOptions(defaults);
  }, [template?.id, template?.status]);

  async function handleSearch(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      const res = await searchProducts(query);
      setProducts(res.items);
      setProductsLoaded(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không tìm được sản phẩm.");
    }
  }

  async function handleSelectProduct(productId: string) {
    if (!productId) {
      setSelectedProduct(null);
      setTemplate(null);
      return;
    }
    setError(null);
    setTemplateLoading(true);
    try {
      const [detail, tpl] = await Promise.all([
        getProductDetail(productId),
        getFaceTemplate(productId),
      ]);
      setSelectedProduct(detail);
      setTemplate(tpl);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không tải được chi tiết sản phẩm.");
    } finally {
      setTemplateLoading(false);
    }
  }

  async function handleCreateTemplate(confirmRedraw = false) {
    if (!selectedProduct) return;
    if (confirmRedraw && !window.confirm("Bạn có chắc muốn vẽ lại thiết kế mẫu?")) {
      return;
    }
    setError(null);
    try {
      const tpl = await createOrRedrawFaceTemplate(selectedProduct.id);
      setTemplate(tpl);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không tạo được thiết kế mẫu.");
    }
  }

  function handleFaceChange(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0] ?? null;
    setFaceFile(file);
    if (facePreview) URL.revokeObjectURL(facePreview);
    setFacePreview(file ? URL.createObjectURL(file) : null);
  }

  async function handleSubmit() {
    if (!selectedProduct || !template || template.status !== "ready" || !faceFile) return;
    setSubmitting(true);
    setError(null);
    try {
      const created = await createFaceSwap({
        productId: selectedProduct.id,
        face: faceFile,
        options: selectedOptions,
        nameText: nameText.trim() || undefined,
      });
      setHistory((prev) => [created, ...prev]);
      setActiveId(created.id);
      setPreviewTab("mockup");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể tạo ảnh sản phẩm.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleRetry(id: string) {
    setError(null);
    try {
      await retryFaceSwap(id);
      await loadHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể thử lại.");
    }
  }

  const templateOptions = (template?.options ?? []) as TemplateOption[];
  const textFields = (template?.text_fields ?? []) as TemplateTextField[];
  const activeItem = history.find((h) => h.id === activeId) ?? history[0] ?? null;
  const activeMeta = activeItem?.print_meta as
    | { w?: number; h?: number; dpi?: number; inches?: number }
    | null
    | undefined;

  return (
    <div className="space-y-8">
      <header>
        <h1 className="text-2xl font-bold tracking-tight text-[#14181f]">Ghép mặt</h1>
        <p className="mt-1 text-sm text-[#5f6672]">
          Chọn sản phẩm, tải ảnh khuôn mặt và xuất file in sẵn sàng.
        </p>
      </header>

      {error && (
        <div role="alert" className="error-panel text-sm">
          {error}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,400px)_1fr]">
        {/* Left column: Simple 3-step controls */}
        <section className="panel space-y-6">
          {/* Step 1: Product */}
          <div className="space-y-3">
            <h2 className="text-sm font-semibold text-[#14181f]">1. Chọn sản phẩm</h2>
            <form onSubmit={handleSearch} className="flex gap-2">
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Tìm tên sản phẩm..."
                className="flex-1 text-sm"
              />
              <Button type="submit" variant="outline" size="default">
                Tìm
              </Button>
            </form>

            {productsLoaded && products.length === 0 ? (
              <p className="text-xs text-[#5f6672]">
                Chưa có sản phẩm nào có ảnh mẫu.
              </p>
            ) : (
              <select
                aria-label="Chọn sản phẩm"
                value={selectedProduct?.id ?? ""}
                onChange={(e) => void handleSelectProduct(e.target.value)}
                className="text-sm"
              >
                <option value="">— Chọn một sản phẩm —</option>
                {products.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.title}
                  </option>
                ))}
              </select>
            )}

            {selectedProduct && templateLoading && (
              <p className="text-xs text-[#5f6672]">Đang tải thiết kế mẫu...</p>
            )}

            {selectedProduct && !templateLoading && !template && (
              <div className="rounded-xl border border-[#e6e8ec] bg-[#fafbfc] p-4 space-y-2.5">
                <p className="text-xs text-[#5f6672]">
                  Sản phẩm này chưa có thiết kế mẫu. Tạo một lần để dùng cho các đơn sau.
                </p>
                <Button size="sm" onClick={() => void handleCreateTemplate(false)}>
                  Tạo thiết kế mẫu
                </Button>
              </div>
            )}

            {selectedProduct &&
              template &&
              ["planning", "drawing", "mockup"].includes(template.status) && (
                <div className="flex items-center gap-2 rounded-xl bg-[#eef2ff] px-3.5 py-2.5 text-xs font-medium text-[#4f46e5]">
                  <span className="h-2 w-2 animate-pulse rounded-full bg-[#4f46e5]" />
                  {TEMPLATE_STATUS_LABELS[template.status] ?? "Đang xử lý mẫu..."}
                </div>
              )}

            {selectedProduct && template?.status === "failed" && (
              <div className="space-y-2 rounded-xl border border-red-200 bg-red-50 p-3.5">
                <p className="text-xs text-red-700">
                  {template.error?.message ?? "Tạo thiết kế mẫu thất bại."}
                </p>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => void handleCreateTemplate(false)}
                >
                  Thử lại
                </Button>
              </div>
            )}
          </div>

          {/* Step 2: Face upload */}
          {template?.status === "ready" && (
            <div className="space-y-3 border-t border-[#e6e8ec] pt-5">
              <h2 className="text-sm font-semibold text-[#14181f]">2. Tải ảnh khuôn mặt</h2>
              <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-[#cfd5df] bg-[#fafbfc] p-5 text-center transition-colors hover:border-[#4f46e5] hover:bg-[#eef2ff]/40">
                <input
                  type="file"
                  accept="image/*"
                  aria-label="Ảnh khuôn mặt"
                  onChange={handleFaceChange}
                  className="sr-only"
                />
                {facePreview ? (
                  <>
                    <img
                      src={facePreview}
                      alt="Xem trước khuôn mặt"
                      className="h-24 w-24 rounded-xl object-cover shadow-sm"
                    />
                    <span className="text-xs font-medium text-[#4f46e5]">
                      Đổi ảnh khác
                    </span>
                  </>
                ) : (
                  <>
                    <span className="text-sm font-medium text-[#14181f]">
                      Chọn ảnh khuôn mặt
                    </span>
                    <span className="text-xs text-[#5f6672]">
                      PNG, JPG hoặc WebP rõ mặt
                    </span>
                  </>
                )}
              </label>
            </div>
          )}

          {/* Step 3: Simple Options */}
          {template?.status === "ready" && (
            <div className="space-y-4 border-t border-[#e6e8ec] pt-5">
              <h2 className="text-sm font-semibold text-[#14181f]">3. Tùy chỉnh</h2>

              {templateOptions.map((opt) => (
                <div key={opt.field_key} className="space-y-2">
                  <span className="block text-xs font-medium text-[#5f6672]">
                    {friendlyOptionLabel(opt)}
                  </span>

                  {isColorOption(opt) ? (
                    <div className="flex flex-wrap gap-2.5">
                      {(opt.choices ?? []).map((ch) => {
                        const active = selectedOptions[opt.field_key] === ch.key;
                        return (
                          <button
                            key={ch.key}
                            type="button"
                            title={ch.label}
                            aria-label={ch.label}
                            onClick={() =>
                              setSelectedOptions((prev) => ({
                                ...prev,
                                [opt.field_key]: ch.key,
                              }))
                            }
                            className={`h-8 w-8 rounded-full border-2 transition-all ${
                              active
                                ? "scale-110 border-[#4f46e5] ring-2 ring-[#4f46e5]/25"
                                : "border-[#e6e8ec] hover:scale-105"
                            }`}
                            style={{ backgroundColor: ch.hex ?? "#cbd5e1" }}
                          />
                        );
                      })}
                    </div>
                  ) : isSkinToneOption(opt) ? (
                    <div className="flex flex-wrap gap-2">
                      {(opt.choices ?? []).map((ch) => {
                        const active = selectedOptions[opt.field_key] === ch.key;
                        return (
                          <button
                            key={ch.key}
                            type="button"
                            title={ch.description || ch.label}
                            onClick={() =>
                              setSelectedOptions((prev) => ({
                                ...prev,
                                [opt.field_key]: ch.key,
                              }))
                            }
                            className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors ${
                              active
                                ? "border-[#4f46e5] bg-[#eef2ff] text-[#4f46e5]"
                                : "border-[#e6e8ec] bg-white text-[#4b5563] hover:bg-[#f1f3f6]"
                            }`}
                          >
                            {ch.description
                              ? ch.description.replace(/\s*skin\s*tone$/i, "")
                              : ch.label}
                          </button>
                        );
                      })}
                    </div>
                  ) : (
                    <select
                      value={selectedOptions[opt.field_key] ?? ""}
                      onChange={(e) =>
                        setSelectedOptions((prev) => ({
                          ...prev,
                          [opt.field_key]: e.target.value,
                        }))
                      }
                      className="text-sm"
                    >
                      {(opt.choices ?? []).map((ch) => (
                        <option key={ch.key} value={ch.key}>
                          {ch.label}
                        </option>
                      ))}
                    </select>
                  )}
                </div>
              ))}

              {textFields.map((tf) => {
                const maxLen = tf.max_length ?? 30;
                return (
                  <div key={tf.field_key} className="space-y-1.5">
                    <div className="flex items-center justify-between">
                      <label htmlFor={`txt-${tf.field_key}`} className="text-xs font-medium text-[#5f6672]">
                        {tf.label || "Tên in lên sản phẩm"}
                      </label>
                      <span className="text-[11px] text-[#8a93a2]">
                        {nameText.length}/{maxLen}
                      </span>
                    </div>
                    <input
                      id={`txt-${tf.field_key}`}
                      type="text"
                      value={nameText}
                      maxLength={maxLen}
                      placeholder={tf.placeholder ?? "Ví dụ: Minh, Emma..."}
                      onChange={(e) => setNameText(e.target.value)}
                      className="text-sm"
                    />
                  </div>
                );
              })}

              <Button
                className="w-full py-2.5"
                disabled={!faceFile || submitting}
                onClick={() => void handleSubmit()}
              >
                {submitting ? "Đang gửi yêu cầu..." : "Tạo ảnh sản phẩm"}
              </Button>
            </div>
          )}

          {/* Advanced template controls tucked away */}
          {selectedProduct && template?.status === "ready" && (
            <div className="border-t border-[#e6e8ec] pt-4">
              <AdvancedToggle label="Quản lý mẫu thiết kế (nâng cao)">
                <div className="space-y-3">
                  <div className="flex flex-wrap items-center gap-3">
                    <div className="rounded-lg border border-[#e6e8ec] p-1.5" style={CHECKERBOARD_STYLE}>
                      <AuthImage
                        src={faceTemplateImageUrl(template.id)}
                        alt="Thiết kế mẫu"
                        className="h-20 w-20 object-contain"
                      />
                    </div>
                    {template.mockup_status === "ready" && (
                      <AuthImage
                        src={faceTemplateMockupBaseUrl(template.id)}
                        alt="Mockup gốc"
                        className="h-20 w-20 rounded-lg border border-[#e6e8ec] object-cover"
                      />
                    )}
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => void handleCreateTemplate(true)}
                  >
                    Vẽ lại thiết kế mẫu
                  </Button>
                </div>
              </AdvancedToggle>
            </div>
          )}
        </section>

        {/* Right column: Big clean preview */}
        <section className="panel flex flex-col justify-between gap-5">
          {activeItem ? (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-2.5">
                  <h2 className="text-base font-semibold text-[#14181f]">
                    {activeItem.name_text ? `Mẫu: ${activeItem.name_text}` : "Xem trước kết quả"}
                  </h2>
                  <span className={`badge ${STATUS_BADGE[activeItem.status] ?? "badge-neutral"}`}>
                    {STATUS_LABELS[activeItem.status] ?? activeItem.status}
                  </span>
                </div>

                {activeItem.status === "succeeded" && activeItem.print_ready && (
                  <div className="inline-flex rounded-lg bg-[#f1f3f6] p-1">
                    <button
                      type="button"
                      onClick={() => setPreviewTab("mockup")}
                      className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                        previewTab === "mockup"
                          ? "bg-white text-[#14181f] shadow-xs"
                          : "text-[#5f6672] hover:text-[#14181f]"
                      }`}
                    >
                      Mockup
                    </button>
                    <button
                      type="button"
                      onClick={() => setPreviewTab("print")}
                      className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                        previewTab === "print"
                          ? "bg-white text-[#14181f] shadow-xs"
                          : "text-[#5f6672] hover:text-[#14181f]"
                      }`}
                    >
                      File in
                    </button>
                  </div>
                )}
              </div>

              <div className="flex min-h-[360px] flex-1 items-center justify-center overflow-hidden rounded-xl border border-[#e6e8ec] bg-[#fafbfc] p-4">
                {activeItem.status === "succeeded" && activeItem.print_ready ? (
                  previewTab === "mockup" && activeItem.mockup_ready ? (
                    <AuthImage
                      src={faceSwapMockupUrl(activeItem.id)}
                      alt="Mockup sản phẩm"
                      className="max-h-[460px] w-auto rounded-lg object-contain shadow-sm"
                    />
                  ) : (
                    <div className="rounded-lg p-3" style={CHECKERBOARD_STYLE}>
                      <AuthImage
                        src={faceSwapPrintUrl(activeItem.id)}
                        alt="File in PNG"
                        className="max-h-[440px] w-auto object-contain"
                      />
                    </div>
                  )
                ) : activeItem.status === "failed" ? (
                  <div className="space-y-3 text-center">
                    <p className="text-sm text-red-700">
                      {activeItem.error?.message ?? "Tạo ảnh thất bại."}
                    </p>
                    <Button size="sm" variant="outline" onClick={() => void handleRetry(activeItem.id)}>
                      Thử lại
                    </Button>
                  </div>
                ) : activeItem.image_generation_id && activeItem.output_count > 0 ? (
                  <AuthImage
                    src={generationOutputUrl(activeItem.image_generation_id, 0)}
                    alt="Đang xử lý kết quả"
                    className="max-h-[420px] w-auto rounded-lg object-contain"
                  />
                ) : (
                  <div className="space-y-2 text-center text-sm text-[#5f6672]">
                    <div className="mx-auto h-8 w-8 animate-spin rounded-full border-2 border-[#e6e8ec] border-t-[#4f46e5]" />
                    <p>{STATUS_LABELS[activeItem.status] ?? "Đang xử lý..."}</p>
                  </div>
                )}
              </div>

              {activeItem.status === "succeeded" && activeItem.print_ready && (
                <div className="space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <AuthDownloadLink
                      href={faceSwapPrintUrl(activeItem.id)}
                      downloadName={`artwork-${activeItem.id}.png`}
                      label="Tải file in PNG"
                      primary
                    />
                    <span className="text-xs text-[#5f6672]">
                      {new Date(activeItem.created_at).toLocaleString("vi-VN")}
                    </span>
                  </div>

                  <AdvancedToggle label="Chi tiết nâng cao">
                    <div className="space-y-3 text-xs text-[#5f6672]">
                      {activeMeta?.w && activeMeta?.h && (
                        <p>
                          Kích thước in: <strong className="text-[#14181f]">{activeMeta.w} × {activeMeta.h} px</strong> · {activeMeta.dpi ?? 300} DPI · {activeMeta.inches ?? 4} in
                        </p>
                      )}
                      <div className="flex flex-wrap gap-2">
                        <AuthDownloadLink
                          href={faceSwapWhiteUrl(activeItem.id)}
                          downloadName={`white-layer-${activeItem.id}.png`}
                          label="Tải lớp mực trắng (PNG)"
                        />
                      </div>
                      {activeItem.gemini_prompt && (
                        <div>
                          <p className="font-medium text-[#14181f]">Prompt đã gửi AI:</p>
                          <p className="mt-1 rounded-lg bg-white p-2.5 border border-[#e6e8ec]">
                            {activeItem.gemini_prompt}
                          </p>
                        </div>
                      )}
                    </div>
                  </AdvancedToggle>
                </div>
              )}
            </>
          ) : (
            <div className="flex min-h-[360px] flex-1 flex-col items-center justify-center rounded-xl border border-dashed border-[#cfd5df] bg-[#fafbfc] p-8 text-center">
              <p className="text-sm font-medium text-[#14181f]">Chưa có ảnh xem trước</p>
              <p className="mt-1 text-xs text-[#5f6672]">
                Chọn sản phẩm và tải ảnh khuôn mặt ở cột bên trái để bắt đầu.
              </p>
            </div>
          )}
        </section>
      </div>

      {/* History grid */}
      {history.length > 0 && (
        <section className="space-y-4">
          <h2 className="text-base font-semibold text-[#14181f]">Lịch sử gần đây</h2>
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
            {history.map((item) => (
              <HistoryThumbCard
                key={item.id}
                item={item}
                selected={activeItem?.id === item.id}
                onSelect={() => {
                  setActiveId(item.id);
                  setPreviewTab("mockup");
                }}
              />
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
