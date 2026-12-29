"use client";

import { useRouter } from "next/navigation";
import { useState, type ComponentProps } from "react";
import { useSWRConfig } from "swr";
import type { MockTest, TestConfig } from "@neet/shared-types";
import { Button } from "@/components/ui";
import { toast } from "@/components/ui/toast";
import { api, messageOf } from "@/lib/api";

export function useCreateTest() {
  const router = useRouter();
  const { mutate } = useSWRConfig();
  const [busy, setBusy] = useState(false);
  async function create(config: TestConfig) {
    setBusy(true);
    try {
      const t = await api<MockTest>("/mock-tests/generate", { json: config });
      void mutate((k) => typeof k === "string" && k.startsWith("/mock-tests"), undefined, { revalidate: false });
      router.push(`/tests/${t.id}`);
    } catch (e) {
      toast.fail(messageOf(e));
      setBusy(false);
    }
  }
  return { create, busy };
}

export function CreateTestButton({ config, ...p }: { config: TestConfig } & ComponentProps<typeof Button>) {
  const { create, busy } = useCreateTest();
  return <Button loading={busy} onClick={() => void create(config)} {...p} />;
}
