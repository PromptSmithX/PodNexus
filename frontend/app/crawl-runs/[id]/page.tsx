import { Suspense } from "react";
import { RunDetail } from "@/components/runs";
import { Loading } from "@/components/common";
export default async function RunPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return (
    <Suspense fallback={<Loading />}>
      <RunDetail id={id} />
    </Suspense>
  );
}
