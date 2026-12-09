import { Suspense } from "react";
import { Loading } from "@/components/common";
import { DevelopmentRuns } from "@/components/development-runs";
export default function Page() {
  return (
    <Suspense fallback={<Loading />}>
      <DevelopmentRuns />
    </Suspense>
  );
}
