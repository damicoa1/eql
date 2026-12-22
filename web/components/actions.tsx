"use client";
import { useEffect, useRef, useState } from "react";

export function Copy({
  text,
  label,
  children,
  className = "",
}: {
  text: string;
  label: string;
  children?: React.ReactNode;
  className?: string;
}) {
  const [state, setState] = useState<"ready" | "copied" | "failed">("ready");
  const timeout = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timeout.current), []);
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setState("copied");
    } catch {
      setState("failed");
    }
    clearTimeout(timeout.current);
    timeout.current = setTimeout(() => setState("ready"), 2000);
  }
  return (
    <button
      className={"copy " + className}
      title={label}
      aria-label={label}
      onClick={copy}
    >
      <svg
        width="16"
        height="16"
        viewBox="0 0 16 16"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.15"
        aria-hidden="true"
      >
        {state === "copied" ? (
          <path d="m2 8 4 4 8-9" />
        ) : (
          <>
            <rect x="5.5" y="5.5" width="8" height="8" rx="1" />
            <path d="M4 10H3a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v1" />
          </>
        )}
      </svg>
      {children}
      <span role="status" className={state === "failed" ? "copy-error" : "sr"}>
        {state === "failed"
          ? "Copy unavailable. Select the text manually."
          : state === "copied"
            ? "Copied"
            : ""}
      </span>
    </button>
  );
}
