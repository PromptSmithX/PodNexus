import { baseUrl, getApiKey } from "./client";
import type { components } from "./generated";

export type Generation = components["schemas"]["GenerationItem"];
export type MuseStatus = components["schemas"]["MuseStatus"];
export type GenerationPage = {
  items: Generation[];
  next_cursor: string | null;
  has_more: boolean;
  limit: number;
};

export async function imageRequest<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const key = getApiKey();
  const response = await fetch(`${baseUrl}/api/v1${path}`, {
    ...init,
    headers: { ...(key ? { "X-API-Key": key } : {}), ...init.headers },
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new Error(error?.message ?? "Không thể kết nối dịch vụ tạo ảnh.");
  }
  return response.json();
}

export async function outputBlob(id: string, index: number): Promise<Blob> {
  const key = getApiKey();
  const response = await fetch(
    `${baseUrl}/api/v1/image-generations/${encodeURIComponent(id)}/outputs/${index}`,
    {
      headers: key ? { "X-API-Key": key } : {},
    },
  );
  if (!response.ok) throw new Error("Không thể tải ảnh.");
  return response.blob();
}
