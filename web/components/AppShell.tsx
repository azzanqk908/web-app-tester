"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { getStoredApiKey } from "@/lib/api";

export default function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() || "/";
  const [hasKey, setHasKey] = useState<boolean | null>(null);

  useEffect(() => {
    setHasKey(!!getStoredApiKey());
    function onStorage() { setHasKey(!!getStoredApiKey()); }
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, [pathname]);

  const isActive = (href: string) =>
    href === "/" ? pathname === "/" : pathname.startsWith(href);

  return (
    <div className="min-h-screen flex flex-col">
      <header className="bg-navy text-white">
        <div className="max-w-5xl mx-auto px-6 py-3 flex items-center justify-between">
          <Link href="/" className="text-lg font-bold tracking-tight">web-app-tester</Link>
          <nav className="flex items-center gap-5 text-sm">
            <Link
              href="/"
              className={isActive("/") ? "text-white font-semibold" : "text-slate-300 hover:text-white"}
            >Applications</Link>
            <Link
              href="/jobs"
              className={isActive("/jobs") ? "text-white font-semibold" : "text-slate-300 hover:text-white"}
            >All reports</Link>
            <Link
              href="/settings"
              className={isActive("/settings") ? "text-white font-semibold" : "text-slate-300 hover:text-white"}
            >Settings</Link>
          </nav>
        </div>
      </header>
      {hasKey === false && pathname !== "/settings" && (
        <div className="bg-amber-100 text-amber-900 text-sm">
          <div className="max-w-5xl mx-auto px-6 py-2 flex items-center justify-between">
            <span>
              No Anthropic API key set — jobs will fail.
            </span>
            <Link href="/settings" className="underline font-medium">Set it now →</Link>
          </div>
        </div>
      )}
      <main className="flex-1 max-w-5xl mx-auto w-full px-6 py-8">{children}</main>
    </div>
  );
}
