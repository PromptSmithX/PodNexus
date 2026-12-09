import { Suspense } from "react";
import { Loading } from "@/components/common";
import { Ideas } from "@/components/ideas";

export default function Page() {
  return (
    <Suspense fallback={<Loading />}>
      <Ideas />
    </Suspense>
  );
}
