"use client";

import { useRef } from "react";

export function Recording() {
  const dialog = useRef<HTMLDialogElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  return (
    <>
      <button
        type="button"
        className="watch"
        onClick={() => {
          dialog.current?.showModal();
          const player = video.current!;
          player.currentTime = 0;
          player.play().catch(() => {
            /* Native controls remain available. */
          });
        }}
      >
        <svg
          width="15"
          height="15"
          viewBox="0 0 16 16"
          fill="currentColor"
          aria-hidden
        >
          <path d="M4 2.5v11L13 8z" />
        </svg>
        Watch 15s demo
      </button>
      <dialog
        className="recording"
        aria-label="Recorded eql chat session"
        ref={dialog}
        onClose={() => video.current?.pause()}
        onClick={(e) => {
          if (e.target === dialog.current) dialog.current.close();
        }}
      >
        <div>
          <div className="filmBar">
            eql chat · 15s{" "}
            <button
              aria-label="Close recording"
              onClick={() => dialog.current?.close()}
            >
              ×
            </button>
          </div>
          <video
            muted
            controls
            playsInline
            preload="none"
            ref={video}
            src="/chat-session.mp4"
            aria-label="Silent replay of an offline equation experiment"
          >
            <a href="/chat-session.mp4">Open the recording</a>
          </video>
          <div className="filmBar">
            <span>Recorded CLI output</span>{" "}
            <a href="/chat-session.txt" target="_blank" rel="noreferrer">
              Transcript ↗
            </a>
          </div>
        </div>
      </dialog>
    </>
  );
}
