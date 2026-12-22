"use client";
import Link from "next/link";
import { useState, useRef, useEffect } from "react";
import { Copy } from "./actions";

type Item = { href: string; title: string; group: string; key: string };
type NavProps = { items: Item[]; active: string };
function Nav({
  items,
  active,
  close,
  query = "",
}: NavProps & { close?: () => void; query?: string }) {
  const groups = Array.from(new Set(items.map((item) => item.group)));
  const lab = items.some((i) => i.key === active && i.group === "eql lab");
  const filtered = items.filter((i) =>
    (i.title + " " + i.group + " " + i.key)
      .toLowerCase()
      .includes(query.trim().toLowerCase()),
  );
  return (
    <nav aria-label="Documentation">
      <div className="tabs">
        <Link href="/docs" onClick={close} className={!lab ? "chosen" : ""}>
          eql
        </Link>
        <span>/</span>
        <Link href="/docs/lab" onClick={close} className={lab ? "chosen" : ""}>
          lab
        </Link>
      </div>
      {!filtered.length && (
        <p className="empty">No matching guides. Try another term.</p>
      )}
      {groups.map((group) => {
        const entries = filtered.filter((i) => i.group === group);
        return entries.length ? (
          <div className="group" key={group}>
            <p>{group}</p>
            {entries.map((item) => (
              <Link
                href={item.href}
                key={item.href}
                aria-current={item.key === active ? "page" : undefined}
                onClick={close}
              >
                {item.title}
              </Link>
            ))}
          </div>
        ) : null;
      })}
    </nav>
  );
}
export function Sidebar({ items, active }: NavProps) {
  const aside = useRef<HTMLElement>(null);
  useEffect(() => {
    const link = aside.current?.querySelector<HTMLElement>(
      '[aria-current="page"]',
    );
    if (
      link &&
      aside.current &&
      link.offsetTop > aside.current.clientHeight - 44
    )
      aside.current.scrollTop = link.offsetTop - aside.current.clientHeight / 2;
  }, [active]);
  return (
    <aside className="sidebar" ref={aside}>
      <Nav items={items} active={active} />
    </aside>
  );
}
export function Browse({
  items,
  active,
  markdown,
}: NavProps & { markdown: string }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [query, setQuery] = useState("");
  function close() {
    dialog.current?.close();
  }
  return (
    <div className="browse">
      <button
        onClick={() => {
          setQuery("");
          dialog.current?.showModal();
        }}
        aria-haspopup="dialog"
      >
        <svg width="16" height="16" viewBox="0 0 16 16" stroke="currentColor">
          <path d="M2 3h12M2 8h12M2 13h12" />
        </svg>
        Browse
      </button>
      <Copy label="Copy for LLM" text={markdown} />
      <dialog ref={dialog} aria-label="Browse documentation">
        <div className="drawer-top">
          <strong>Browse</strong>
          <button aria-label="Close navigation" onClick={close}>
            ×
          </button>
        </div>
        <label>
          <svg
            viewBox="0 0 16 16"
            width="16"
            height="16"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.5"
          >
            <circle cx="6.8" cy="6.8" r="5.4" />
            <path d="m11 11 4 4" />
          </svg>
          <input
            type="search"
            aria-label="Search documentation"
            placeholder="Search documentation…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        <Nav items={items} active={active} close={close} query={query} />
      </dialog>
    </div>
  );
}
export function Outline({
  headings,
}: {
  headings: { text: string; id: string }[];
}) {
  const [active, setActive] = useState(headings[0]?.id);
  useEffect(() => {
    const update = () => {
      const end =
        window.scrollY + window.innerHeight >=
        document.documentElement.scrollHeight - 2;
      const selected = headings.filter(
        (h) =>
          (document.getElementById(h.id)?.getBoundingClientRect().top ??
            Infinity) < 120,
      );
      setActive(
        (end ? headings.at(-1) : selected.at(-1))?.id || headings[0]?.id,
      );
    };
    update();
    window.addEventListener("scroll", update, { passive: true });
    return () => window.removeEventListener("scroll", update);
  }, [headings]);
  return headings.length ? (
    <nav className="outline" aria-label="On this page">
      <p>on this page</p>
      {headings.map(({ text, id }) => (
        <a
          key={id}
          href={"#" + id}
          aria-current={active === id ? "location" : undefined}
        >
          {text}
        </a>
      ))}
    </nav>
  ) : null;
}
