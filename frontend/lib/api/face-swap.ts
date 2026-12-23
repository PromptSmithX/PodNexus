import { baseUrl, getApiKey } from "./client";
import type { components } from "./generated";

export type FaceSwapItem = components["schemas"]["FaceSwapItem"];
export type FaceTemplateItem = components["schemas"]["FaceTemplateItem"];
export type FaceSwapPage = {
  items: FaceSwapItem[];
  next_cursor: string | null;
  has_more?: boolean;
  limit?: number;
};

async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const key = getApiKey();
  const response = await fetch(`${baseUrl}/api/v1${path}`, {
    ...init,
    headers: { ...(key ? { "X-API-Key": key } : {}), ...init.headers },
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new Error(error?.detail ?? error?.message ?? "Không thể kết nối dịch vụ ghép mặt.");
  }
  return response.json();
}

export async function listFaceSwaps(cursor?: string): Promise<FaceSwapPage> {
  const qs = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
  return apiFetch<FaceSwapPage>(`/face-swaps${qs}`);
}

export async function createFaceSwap(
  productImageIdOrParams:
    | string
    | {
        productId: string;
        face: File;
        options?: Record<string, string>;
        nameText?: string;
      },
  face?: File,
): Promise<FaceSwapItem> {
  const form = new FormData();
  if (typeof productImageIdOrParams === "string") {
    form.append("product_image_id", productImageIdOrParams);
    if (face) form.append("face", face);
  } else {
    form.append("product_id", productImageIdOrParams.productId);
    form.append("face", productImageIdOrParams.face);
    if (productImageIdOrParams.options) {
      form.append("options", JSON.stringify(productImageIdOrParams.options));
    }
    if (productImageIdOrParams.nameText) {
      form.append("name_text", productImageIdOrParams.nameText);
    }
  }
  return apiFetch<FaceSwapItem>("/face-swaps", {
    method: "POST",
    body: form,
  });
}

export async function getFaceTemplate(productId: string): Promise<FaceTemplateItem | null> {
  const key = getApiKey();
  const response = await fetch(
    `${baseUrl}/api/v1/face-templates/${encodeURIComponent(productId)}`,
    { headers: key ? { "X-API-Key": key } : {} },
  );
  if (response.status === 404) return null;
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new Error(error?.detail ?? error?.message ?? "Không tải được mẫu thiết kế.");
  }
  return response.json();
}

export async function createOrRedrawFaceTemplate(productId: string): Promise<FaceTemplateItem> {
  return apiFetch<FaceTemplateItem>("/face-templates", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ product_id: productId }),
  });
}

export function faceTemplateImageUrl(templateId: string): string {
  return `${baseUrl}/api/v1/face-templates/${encodeURIComponent(templateId)}/template`;
}

export function faceTemplateMockupBaseUrl(templateId: string): string {
  return `${baseUrl}/api/v1/face-templates/${encodeURIComponent(templateId)}/mockup-base`;
}

export function faceSwapPrintUrl(faceSwapId: string): string {
  return `${baseUrl}/api/v1/face-swaps/${encodeURIComponent(faceSwapId)}/print`;
}

export function faceSwapWhiteUrl(faceSwapId: string): string {
  return `${baseUrl}/api/v1/face-swaps/${encodeURIComponent(faceSwapId)}/white`;
}

export function faceSwapMockupUrl(faceSwapId: string): string {
  return `${baseUrl}/api/v1/face-swaps/${encodeURIComponent(faceSwapId)}/mockup`;
}

export async function retryFaceSwap(faceSwapId: string): Promise<FaceSwapItem> {
  return apiFetch<FaceSwapItem>(`/face-swaps/${encodeURIComponent(faceSwapId)}/retry`, {
    method: "POST",
  });
}

export function faceImageUrl(faceSwapId: string): string {
  return `${baseUrl}/api/v1/face-swaps/${encodeURIComponent(faceSwapId)}/face`;
}

export function productImageContentUrl(imageId: string): string {
  return `${baseUrl}/api/v1/face-swaps/product-images/${encodeURIComponent(imageId)}/content`;
}

export function generationOutputUrl(generationId: string, index: number): string {
  return `${baseUrl}/api/v1/image-generations/${encodeURIComponent(generationId)}/outputs/${index}`;
}

export async function searchProducts(query: string): Promise<{
  items: Array<{ id: string; title: string; domain?: string }>;
}> {
  const params = new URLSearchParams({
    has_photo_upload: "true",
    limit: "50",
  });
  if (query.trim()) {
    params.set("q", query.trim());
  }
  return apiFetch(`/products?${params.toString()}`);
}

export async function getProductDetail(productId: string): Promise<{
  id: string;
  title: string;
  images: Array<{ id: string; url: string; storage_key?: string | null }>;
}> {
  const id = encodeURIComponent(productId);
  // Product detail carries no image list; photos come from the paged images endpoint.
  const [detail, page] = await Promise.all([
    apiFetch<{ id: string; title: string }>(`/products/${id}`),
    apiFetch<{
      items: Array<{ id: string; source_url: string; storage_key?: string | null }>;
    }>(`/products/${id}/images?limit=100`),
  ]);
  return {
    id: detail.id,
    title: detail.title,
    images: (page.items ?? []).map((image) => ({
      id: image.id,
      url: image.source_url,
      storage_key: image.storage_key ?? null,
    })),
  };
}
