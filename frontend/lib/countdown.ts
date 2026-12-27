"use client";

import { useEffect, useState } from "react";

/** Seconds that are left, starting when this is first shown. */
export function useCountdown(seconds: number | null | undefined): number {
  const [passed, setPassed] = useState(0);
  const total = seconds ?? 0;
  useEffect(() => {
    if (passed >= total) return;
    const timer = setTimeout(() => setPassed((now) => now + 1), 1000);
    return () => clearTimeout(timer);
  }, [passed, total]);
  return Math.max(0, total - passed);
}

/** Whether this moment has passed. Shows the change without a click. */
export function useExpired(at: string | undefined): boolean {
  const [expired, setExpired] = useState(() => at !== undefined && Date.parse(at) <= Date.now());
  useEffect(() => {
    if (at === undefined || expired) return;
    const timer = setTimeout(() => setExpired(true), Math.max(0, Date.parse(at) - Date.now()));
    return () => clearTimeout(timer);
  }, [at, expired]);
  return expired;
}
