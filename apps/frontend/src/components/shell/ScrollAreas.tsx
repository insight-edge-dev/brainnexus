"use client";

/**
 * Mission 45: a table that is wider than its place is pushed sideways. With the keyboard that needs a place to stand on:
 * such an area takes the focus and has the name of its table; one that fits is left out of the way of the Tab key.
 */
import { useEffect } from "react";

function mark() {
  for (const area of document.querySelectorAll<HTMLElement>(".table-wrap")) {
    const wide = area.scrollWidth > area.clientWidth + 1;
    if (wide === area.hasAttribute("data-scrolls")) continue;
    if (wide) {
      const name = area.querySelector("caption")?.textContent?.trim() || area.closest("section, .card")?.querySelector("h2, h3")?.textContent?.trim() || "Table";
      area.setAttribute("data-scrolls", "");
      area.setAttribute("role", "region");
      area.setAttribute("aria-label", `${name}, scrolls sideways`);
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
    const changes = new MutationObserver(later);
    changes.observe(document.body, { childList: true, subtree: true });
    window.addEventListener("resize", later);
    later();
    return () => (changes.disconnect(), window.removeEventListener("resize", later), cancelAnimationFrame(frame));
  }, []);
  return null;
}
