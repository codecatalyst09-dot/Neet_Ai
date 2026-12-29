import type { Metadata } from "next";
import { Suspense } from "react";
import { Builder } from "@/components/test-builder";
import { Loading } from "@/components/ui";

export const metadata: Metadata = { title: "New test" };
export default function NewTestPage() {
  return <Suspense fallback={<Loading />}><Builder /></Suspense>;
}
