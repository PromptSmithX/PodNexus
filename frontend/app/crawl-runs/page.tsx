import { Suspense } from "react";
import { Runs } from "@/components/runs";
import { Loading } from "@/components/common";
export default function RunsPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Runs />
    </Suspense>
  );
}
