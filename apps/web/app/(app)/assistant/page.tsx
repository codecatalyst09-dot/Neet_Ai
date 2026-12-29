import type { Metadata } from "next";
import { Suspense } from "react";
import { Assistant } from "@/components/assistant";
import { Loading } from "@/components/ui";

export const metadata: Metadata = { title: "Ask about a solution" };
export default function AssistantPage() {
  return <Suspense fallback={<Loading />}><Assistant /></Suspense>;
}
