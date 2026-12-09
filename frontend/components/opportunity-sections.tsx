"use client";

import type { Schema } from "@/lib/api/queries";
import { Badge, Empty, value } from "./common";
import { unknown } from "./phase2-common";
import { Button } from "./ui/button";

const basisLabels: Record<Schema<"ObservationBasis">, string> = {
  observed: "Quan sát",
  inferred: "Suy luận",
  unknown: "Chưa rõ",
  human_verified: "Đã xác minh",
  conflict: "Xung đột",
};

export function OpportunityScoreSection({
  score,
  onInspectEvidence,
}: {
  score: Schema<"OpportunityScoreV1"> | null;
  onInspectEvidence: (field: string) => void;
}) {
  return (
    <section className="panel space-y-3">
      <h2 className="text-lg font-semibold">Phân rã điểm cơ hội</h2>
      {score ? (
        <>
          <p className="text-sm">
            Phiên bản: {score.scoring_version} · Điểm: {score.score ?? unknown}{" "}
            · Độ phủ: {score.coverage}{" "}
            {score.status === "insufficient_evidence" && (
              <Badge status="insufficient_evidence" />
            )}
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b">
                  <th className="p-2">Thành phần</th>
                  <th className="p-2">Trọng số</th>
                  <th className="p-2">Giá trị</th>
                  <th className="p-2">Lý do thiếu</th>
                  <th className="p-2">Bằng chứng</th>
                </tr>
              </thead>
              <tbody>
                {score.components.map((comp) => (
                  <tr key={comp.name} className="border-t">
                    <td className="p-2 font-medium">{comp.name}</td>
                    <td className="p-2">{comp.weight}</td>
                    <td className="p-2">{comp.value ?? unknown}</td>
                    <td className="p-2 text-xs">
                      {comp.missing_reason ?? "—"}
                    </td>
                    <td className="p-2">
                      <Button
                        type="button"
                        variant="ghost"
                        onClick={() => onInspectEvidence(comp.name)}
                      >
                        Xem bằng chứng ({comp.evidence_ids.length})
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : (
        <Empty>Chưa có dữ liệu chấm điểm.</Empty>
      )}
    </section>
  );
}

export function OpportunityAnalysisSection({
  analysis,
}: {
  analysis: Schema<"AnalysisItem"> | null;
}) {
  return (
    <section className="panel space-y-3">
      <h2 className="text-lg font-semibold">
        Phân tích AI (Quan sát vs Suy luận)
      </h2>
      {analysis ? (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <Badge status={analysis.status} />
            <span>
              {analysis.provider} · {analysis.model ?? unknown}
            </span>
            <span>
              Chi phí: {analysis.cost_usd ?? unknown} ({analysis.cost_status})
            </span>
          </div>
          {analysis.result ? (
            <>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead>
                    <tr className="border-b">
                      <th className="p-2">Trường</th>
                      <th className="p-2">Giá trị</th>
                      <th className="p-2">Cơ sở</th>
                      <th className="p-2">Độ tin cậy</th>
                    </tr>
                  </thead>
                  <tbody>
                    {analysis.result.physical_hypotheses.map((hyp, i) => (
                      <tr key={`${hyp.field}-${i}`} className="border-t">
                        <td className="p-2 font-medium">{hyp.field}</td>
                        <td className="p-2">{value(hyp.value)}</td>
                        <td className="p-2">
                          <Badge status={hyp.basis} />{" "}
                          <span className="text-xs">
                            {basisLabels[hyp.basis]}
                          </span>
                        </td>
                        <td className="p-2">{hyp.confidence}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="text-sm">
                Niche: {analysis.result.creative_features.niche ?? unknown} ·
                Dịp:{" "}
                {analysis.result.creative_features.occasions.join(", ") ||
                  unknown}
              </p>
              {analysis.result.uncertainties.length > 0 && (
                <p className="text-xs text-amber-800">
                  Điểm chưa chắc chắn:{" "}
                  {analysis.result.uncertainties.join(" · ")}
                </p>
              )}
            </>
          ) : (
            <p className="text-sm text-neutral-500">
              Chưa có kết quả phân tích có cấu trúc.
            </p>
          )}
        </div>
      ) : (
        <Empty>Chưa chạy phân tích sản phẩm.</Empty>
      )}
    </section>
  );
}
