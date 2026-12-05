import { useCallback, useRef, useState } from "react";

/** Width of an element that may mount later (callback ref, so late mounts are measured too). */
export function useWidth<T extends HTMLElement>(fallback = 600) {
  const [w, setW] = useState(fallback);
  const ro = useRef<ResizeObserver | null>(null);
  const ref = useCallback((el: T | null) => {
    ro.current?.disconnect();
    if (!el) return;
    ro.current = new ResizeObserver(([e]) => setW(Math.max(200, Math.floor(e.contentRect.width))));
    ro.current.observe(el);
  }, []);
  return [ref, w] as const;
}
