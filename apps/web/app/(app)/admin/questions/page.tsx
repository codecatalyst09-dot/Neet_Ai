import { Suspense } from "react";
import { QuestionBank } from "@/components/admin/questions";
import { Loading } from "@/components/ui";

export default function Page() {
  return <Suspense fallback={<Loading />}><QuestionBank /></Suspense>;
}
