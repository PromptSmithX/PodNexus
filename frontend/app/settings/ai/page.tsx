import { Suspense } from "react";
import { Loading } from "@/components/common";
import { AISettings } from "@/components/ai-settings";
export default function Page() {
  return (
    <Suspense fallback={<Loading />}>
      <AISettings />
    </Suspense>
  );
}
