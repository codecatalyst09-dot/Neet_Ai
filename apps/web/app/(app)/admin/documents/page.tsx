import { Suspense } from "react";
import { Documents } from "@/components/admin/documents";
import { Loading } from "@/components/ui";

export default function Page() {
  return <Suspense fallback={<Loading />}><Documents /></Suspense>;
}
