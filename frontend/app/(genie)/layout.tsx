import { AppShell } from "@/components/app-shell";

/** Everything here needs a login. The shell loads the profile first, or leads to the login. */
export default function GenieLayout({ children }: { children: React.ReactNode }) {
  return <AppShell>{children}</AppShell>;
}
