import type { Metadata } from "next";
import { Brand } from "@/components/brand";
import { ButtonLink, Empty } from "@/components/ui";

export const metadata: Metadata = { title: "Page not found" };

export default function NotFound() {
  return (
    <main className="mx-auto flex min-h-dvh max-w-xl flex-col justify-center gap-8 px-4 py-12">
      <Brand />
      <Empty title="This page doesn't exist" action={<ButtonLink href="/dashboard" variant="primary">Go to the dashboard</ButtonLink>}>The link may be old, or the address has a typing mistake.</Empty>
    </main>
  );
}
