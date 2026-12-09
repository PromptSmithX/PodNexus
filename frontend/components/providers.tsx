"use client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, useSyncExternalStore, type ReactNode } from "react";
import { demoStore } from "@/lib/api/client";

export function DemoBanner() {
  const demo = useSyncExternalStore(
    demoStore.subscribe,
    demoStore.getSnapshot,
    demoStore.getServerSnapshot,
  );
  return demo ? (
    <div role="status" className="notice mb-6">
      Demo mode — môi trường API đang chạy ở chế độ demo. Dữ liệu fixture được
      đánh dấu riêng.
    </div>
  ) : null;
}
export function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            retry: false,
            staleTime: 15_000,
            refetchOnWindowFocus: false,
          },
        },
      }),
  );
  return (
    <QueryClientProvider client={client}>
      <DemoBanner />
      {children}
    </QueryClientProvider>
  );
}
