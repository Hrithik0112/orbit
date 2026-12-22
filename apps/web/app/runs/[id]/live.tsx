"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

export function LiveRun({ id, cursor, active }: { id: string; cursor: number; active: boolean }) {
  const router = useRouter();
  useEffect(() => {
    if (!active) return;
    const source = new EventSource(`/api/runs/${id}/stream?after=${cursor}`);
    let timer: ReturnType<typeof setTimeout> | undefined;
    const refresh = () => {
      if (!timer) timer = setTimeout(() => {
        timer = undefined;
        router.refresh();
      }, 250);
    };
    source.onmessage = refresh;
    source.addEventListener("finished", () => {
      source.close();
      refresh();
    });
    return () => {
      source.close();
      if (timer) clearTimeout(timer);
    };
  }, [active, cursor, id, router]);
  return null;
}
