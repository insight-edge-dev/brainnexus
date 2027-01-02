"use client";

/** One search for the whole application (Mission 45): pages of the own menu, brands and clients, pieces of content. Ctrl+K or "/" opens it. */
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { areasFor, viewOf } from "../../lib/areas";
import { contentApi, contentHref } from "../../lib/content-client";
import { platformApi } from "../../lib/multiclient-client";
import { SCREENS, pathOf } from "../../lib/company-client";
import { portalKind, portalNav } from "../../lib/portal";
import { Icon, type IconName } from "../ui/Icon";
import { useShellStatus } from "./ShellStatus";
import { useModal } from "../../lib/use-modal";

type Hit = { key: string; label: string; sub: string; href: string; icon: IconName };
const WAIT_MS = 250;

export function QuickFind() {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = e.target instanceof HTMLElement && (e.target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName));
      if ((e.key.toLowerCase() === "k" && (e.ctrlKey || e.metaKey)) || (e.key === "/" && !typing && !e.ctrlKey && !e.metaKey && !e.altKey)) {
        e.preventDefault();
        setOpen(true);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
  return (
    <>
      <button type="button" className="find-button" onClick={() => setOpen(true)} aria-haspopup="dialog" data-testid="find-open">
        <Icon name="search" size={16} /> <span>Search pages, brands and content</span> <kbd aria-hidden="true">Ctrl K</kbd>
      </button>
      {open ? <FindDialog onClose={() => setOpen(false)} /> : null}
    </>
  );
}

function FindDialog({ onClose }: { onClose: () => void }) {
  const { mode, shown } = useShellStatus();
  const router = useRouter();
  const ref = useRef<HTMLDialogElement>(null);
  const [q, setQ] = useState("");
  const [at, setAt] = useState(0);
  const [found, setFound] = useState<{ q: string; hits: Hit[]; failed: boolean }>({ q: "", hits: [], failed: false });
  const me = shown.portal;
  const kind = portalKind(me), view = viewOf(me);
  const admin = me?.platform_role === "platform_admin";

  useModal(ref);

  const pages = useMemo<Hit[]>(() => {
    const nav = portalNav(kind);
    const seen = new Set<string>();
    const area = (href: string) => (view ? areasFor(view, nav).find((a) => a.items.some((i) => i.href === href))?.label : undefined);
    const own: Hit[] = nav.flatMap((g) => g.items.flatMap((i) => (i.href && !seen.has(i.href) ? (seen.add(i.href), [{ key: i.href, label: i.label, sub: area(i.href) ?? g.label, href: i.href, icon: i.icon }]) : [])));
    // the screens behind one entry of the menu are found by their own names
    return seen.has(pathOf("overview")) ? [...own, ...SCREENS.filter((x) => !seen.has(pathOf(x.id))).map((x) => ({ key: x.id, label: x.name, sub: "Company intelligence", href: pathOf(x.id), icon: "search" as const }))] : own;
  }, [kind, view]);

  const words = q.trim();
  useEffect(() => {
    if (words.length < 2 || mode !== "connected-sandbox") return;
    let live = true;
    const t = window.setTimeout(async () => {
      const [content, clients] = await Promise.allSettled([contentApi.list({ q: words, limit: 6, offset: 0 }), admin ? platformApi.clients({ q: words, limit: 5 }) : Promise.resolve(null)]);
      if (!live) return;
      setFound({
        q: words,
        failed: content.status === "rejected" || clients.status === "rejected",
        hits: [
          ...(clients.status === "fulfilled" && clients.value ? clients.value.items.map((c): Hit => ({ key: `c-${c.tenant_id}`, label: c.display_name || c.name || c.tenant_id, sub: "Client", href: `/platform/clients/${encodeURIComponent(c.tenant_id)}`, icon: "users" })) : []),
          ...(content.status === "fulfilled" ? content.value.items.map((c): Hit => ({ key: c.content_id, label: c.title, sub: [admin ? c.client_name : null, c.brand_name, c.status_label].filter(Boolean).join(" · "), href: contentHref(c.content_id, admin ? c.tenant_id : null), icon: "file" })) : []),
        ],
      });
    }, WAIT_MS);
    return () => {
      live = false;
      window.clearTimeout(t);
    };
  }, [words, admin, mode]);

  const low = words.toLowerCase();
  const hits = [...pages.filter((p) => !low || `${p.label} ${p.sub}`.toLowerCase().includes(low)).slice(0, low ? 6 : 8), ...(found.q === words && low ? found.hits : [])];
  const waiting = words.length >= 2 && mode === "connected-sandbox" && found.q !== words;
  const picked = Math.min(at, Math.max(0, hits.length - 1));
  const go = (h: Hit | undefined) => {
    if (!h) return;
    onClose();
    router.push(h.href);
  };
  return (
    <dialog ref={ref} className="modal find" aria-label="Search" onCancel={(e) => { e.preventDefault(); onClose(); }} onClick={(e) => { if (e.target === ref.current) onClose(); }} data-testid="find">
      <input
        className="input" type="search" autoFocus role="combobox" aria-expanded="true" aria-controls="find-hits" aria-activedescendant={hits[picked] ? `find-${picked}` : undefined}
        aria-label="Search pages, brands and content" placeholder="Search pages, brands and content" value={q} data-testid="find-input"
        onChange={(e) => { setQ(e.target.value); setAt(0); }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") setAt(Math.min(hits.length - 1, picked + 1));
          else if (e.key === "ArrowUp") setAt(Math.max(0, picked - 1));
          else if (e.key === "Enter") go(hits[picked]);
          else return;
          e.preventDefault();
        }}
      />
      <ul id="find-hits" role="listbox" aria-label="Results" className="find-hits">
        {hits.map((h, i) => (
          <li key={h.key} id={`find-${i}`} role="option" aria-selected={i === picked} onMouseMove={() => setAt(i)} onClick={() => go(h)} data-testid="find-hit">
            <Icon name={h.icon} size={16} /> <span className="find-label">{h.label}</span> <span className="muted small">{h.sub}</span>
          </li>
        ))}
      </ul>
      <p className="find-foot muted small" role="status">
        {waiting ? "Searching…" : hits.length === 0 ? "Nothing found." : found.failed && found.q === words ? "Content could not be searched just now; the pages are complete." : "Arrow keys to choose, Enter to open, Escape to close."}
      </p>
    </dialog>
  );
}
