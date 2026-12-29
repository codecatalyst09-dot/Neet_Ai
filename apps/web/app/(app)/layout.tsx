import { RequireSession } from "@/components/session";
import { Shell } from "@/components/shell";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return <RequireSession><Shell>{children}</Shell></RequireSession>;
}
