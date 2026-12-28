"use client";

/**
 * Mission 45: a table that is larger than its place is pushed inside it. With the keyboard that needs a place to stand on:
 * such an area takes the focus and has the name of its table; one that fits is left out of the way of the Tab key.
 */
import { useEffect } from "react";

function mark() {
  for (const area of document.querySelectorAll<HTMLElement>(".table-wrap")) {
    const wide = area.scrollWidth > area.clientWidth + 1;
    const larger = wide || (area.scrollHeight > area.clientHeight + 1 && getComputedStyle(area).overflowY !== "visible");
    if (larger === area.hasAttribute("data-scrolls")) continue;
    if (larger) {
      const name = area.querySelector("caption")?.textContent?.trim() || area.closest("section, .card")?.querySelector("h2, h3")?.textContent?.trim() || "Table";
      area.setAttribute("data-scrolls", "");
      area.setAttribute("role", "region");
      area.setAttribute("aria-label", `${name}, scrolls${wide ? " sideways" : ""}`);
      area.tabIndex = 0;
    } else for (const a of ["data-scrolls", "role", "aria-label", "tabindex"]) area.removeAttribute(a);
  }
}

export function ScrollAreas() {
  useEffect(() => {
    let frame = 0;
    const later = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(mark);
    };
    // a table also grows without a new element: a font that arrives, words that change, a part that opens
    const sizes = new ResizeObserver(later);
    const seen = new WeakSet<Element>();
    const watch = () => {
      for (const t of document.querySelectorAll(".table-wrap, .table-wrap > table")) if (!seen.has(t)) (seen.add(t), sizes.observe(t));
      later();
    };
    const changes = new MutationObserver(watch);
    changes.observe(document.body, { childList: true, subtree: true });
    window.addEventListener("resize", later);
    watch();
    return () => (changes.disconnect(), sizes.disconnect(), window.removeEventListener("resize", later), cancelAnimationFrame(frame));
  }, []);
  return null;
}
