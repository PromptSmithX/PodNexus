"use client";
import Link from "next/link";
import { RunCenter } from "./run-center";
import { useQuery } from "@tanstack/react-query";
import { phase2 } from "@/lib/api/phase2";
import { date, Empty } from "./common";
import { DevelopmentCounters } from "./development-runs";
import { ProviderStatus } from "./ai-settings";
import { FixtureBanner, QueryContent } from "./phase2-common";

export function DevelopmentOverview() {
  const runs = useQuery({
    queryKey: ["phase2", "latest-run"],
    queryFn: ({ signal }) => phase2.runs({ limit: 1 }, signal),
  });
  const suppliers = useQuery({
    queryKey: ["phase2", "supplier-presence"],
    queryFn: ({ signal }) => phase2.suppliers({ limit: 1 }, signal),
  });
  const latest = runs.data?.items[0];
  return (
    <section className="mt-8 space-y-5 border-t pt-6">
      <h2 className="text-xl font-semibold">Phát triển sản phẩm</h2>
      <RunCenter />
      <ProviderStatus />
      <QueryContent query={suppliers}>
        {(data) =>
          data.items.length ? null : (
            <p role="alert" className="error-panel">
              Chưa có catalog nhà cung cấp.{" "}
              <Link className="text-link" href="/suppliers">
                Nhập catalog phôi
              </Link>
            </p>
          )
        }
      </QueryContent>
      <QueryContent query={runs}>
        {() =>
          latest ? (
            <>
              <FixtureBanner origin={latest.data_origin} />
              <Link
                className="text-link"
                href={`/development-runs/${latest.id}`}
              >
                Lượt gần nhất · {date(latest.created_at)}
              </Link>
              <DevelopmentCounters counters={latest.counters} />
              {!latest.finished_at && (
                <p>Dữ liệu hoàn thành chưa có; kiểm tra tiến độ lượt chạy.</p>
              )}
              <p className="text-sm text-neutral-500">
                Số liệu thuộc lượt gần nhất, không phải tổng toàn hệ thống. Độ
                mới dữ liệu: {date(latest.finished_at)}.
              </p>
            </>
          ) : (
            <Empty>Chưa có lượt phát triển.</Empty>
          )
        }
      </QueryContent>
    </section>
  );
}
