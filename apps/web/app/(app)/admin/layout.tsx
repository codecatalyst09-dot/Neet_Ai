import { RequireSession } from "@/components/session";

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  return <RequireSession role="admin">{children}</RequireSession>;
}
