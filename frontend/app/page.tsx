import { Suspense } from "react";
import { Overview } from "@/components/overview";
import { Loading } from "@/components/common";
export default function OverviewPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Overview />
    </Suspense>
  );
}
