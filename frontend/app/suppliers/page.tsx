import { Suspense } from "react";
import { Loading } from "@/components/common";
import { Suppliers } from "@/components/suppliers";

export default function Page() {
  return (
    <Suspense fallback={<Loading />}>
      <Suppliers />
    </Suspense>
  );
}
