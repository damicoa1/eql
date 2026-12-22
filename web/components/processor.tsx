"use client";
import { useEffect, useRef, useState } from "react";

export function Processor() {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [status, setStatus] = useState<"loading" | "ready" | "still">(
    "loading",
  );
  const [split, toggle] = useState(true);
  const [paused, pause] = useState(false);
  const [degrees, rotate] = useState(0);
  const target = useRef({
    yaw: 0,
    pitch: 0,
    gap: 1,
    paused: false,
    wake: () => {},
  });
  useEffect(() => {
    const el = canvas.current!;
    const control = target.current;
    const media = matchMedia("(prefers-reduced-motion: reduce)");
    const abort = new AbortController();
    let visible = true,
      frame = 0,
      dispose = () => {};
    const stop = () => {
      cancelAnimationFrame(frame);
      frame = 0;
    };
    function fallback() {
      stop();
      abort.abort();
      setStatus("still");
    }
    el.addEventListener("webglcontextlost", fallback);
    async function mount() {
      if (
        !el.getContext("webgl2", {
          alpha: true,
          antialias: true,
          powerPreference: "low-power",
        })
      ) {
        fallback();
        return;
      }
      const { loadProcessor } = await import("@/lib/processor");
      const scene = await loadProcessor(el, abort.signal);
      if (abort.signal.aborted) {
        scene.dispose();
        return;
      }
      let last = 0,
        t = 0,
        pitch = 0,
        yaw = media.matches ? 0 : -0.23,
        gap = media.matches ? 1 : 0.65;
      function draw(now: number) {
        frame = 0;
        if (!visible || abort.signal.aborted) return;
        const moving = !media.matches && !control.paused;
        const dt = Math.min(0.055, (now - last) / 1000);
        if (dt < 0.03 && moving) {
          wake();
          return;
        }
        last = now;
        if (moving) t += dt;
        const ease = moving ? 1 - Math.exp(-dt * 7) : 1;
        yaw += (control.yaw - yaw) * ease;
        pitch += (control.pitch - pitch) * ease;
        gap += (control.gap - gap) * ease;
        scene.draw(t, yaw, pitch, gap);
        if (moving) wake();
      }
      function wake() {
        if (!frame && visible) frame = requestAnimationFrame(draw);
      }
      control.wake = wake;
      const size = new ResizeObserver(() => {
        scene.resize();
        wake();
      });
      size.observe(el);
      const observer = new IntersectionObserver(([entry]) => {
        visible = entry.isIntersecting;
        if (visible) wake();
        else stop();
      });
      observer.observe(el);
      media.addEventListener("change", wake);
      dispose = () => {
        observer.disconnect();
        size.disconnect();
        media.removeEventListener("change", wake);
        scene.dispose();
      };
      scene.draw(0, yaw, pitch, gap);
      setStatus("ready");
      wake();
    }
    const initial = new IntersectionObserver(
      ([entry]) => {
        if (!entry.isIntersecting) return;
        initial.disconnect();
        mount().catch(() => {
          if (!abort.signal.aborted) fallback();
        });
      },
      { rootMargin: "320px" },
    );
    initial.observe(el);
    return () => {
      initial.disconnect();
      abort.abort();
      stop();
      el.removeEventListener("webglcontextlost", fallback);
      control.wake = () => {};
      dispose();
    };
  }, []);
  const drag = useRef({ x: 0, y: 0 });
  function turn(yaw: number, pitch: number) {
    target.current.yaw = yaw;
    target.current.pitch = Math.max(-0.39, Math.min(0.85, pitch));
    rotate(((Math.round((yaw * 180) / Math.PI) % 360) + 360) % 360);
    target.current.wake();
  }
  return (
    <div className="device" data-state={status}>
      <div className="deviceFrame">
        <canvas
          ref={canvas}
          role={status === "ready" ? "slider" : "img"}
          tabIndex={status === "ready" ? 0 : -1}
          aria-label={
            status === "ready"
              ? "Rotate processor. Use left and right arrows."
              : "Exploded view of a processor"
          }
          aria-valuemin={0}
          aria-valuemax={360}
          aria-valuenow={degrees}
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId);
            drag.current = {
              x: e.clientX - target.current.yaw * 120,
              y: e.clientY - target.current.pitch * 200,
            };
          }}
          onPointerMove={(e) => {
            if (e.currentTarget.hasPointerCapture(e.pointerId))
              turn(
                (e.clientX - drag.current.x) / 120,
                (e.clientY - drag.current.y) / 200,
              );
          }}
          onKeyDown={(e) => {
            if (e.key === "Home" || e.key === "End") turn(0, 0);
            else if (e.key === "ArrowLeft" || e.key === "ArrowRight")
              turn(
                target.current.yaw +
                  ((e.key === "ArrowRight" ? 1 : -1) * Math.PI) / 12,
                target.current.pitch,
              );
            else return;
            e.preventDefault();
          }}
        />
      </div>
      {status === "ready" && (
        <div className="deviceActions">
          <span>↔ Drag to rotate</span>
          <button
            onClick={() => {
              target.current.gap = split ? 0 : 1;
              toggle(!split);
              target.current.wake();
            }}
          >
            <svg
              width="16"
              height="16"
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              aria-hidden
            >
              <path d="M1 5l7-3 7 3-7 3zM1 8l7 3 7-3M1 11l7 3 7-3" />
            </svg>
            {split ? "Assemble" : "Separate"}
          </button>
          <button
            className="devicePause"
            aria-label={paused ? "Resume rotation" : "Pause rotation"}
            onClick={() => {
              target.current.paused = !paused;
              pause(!paused);
              target.current.wake();
            }}
          >
            <svg
              width="12"
              height="12"
              viewBox="0 0 12 12"
              fill="currentColor"
              aria-hidden
            >
              <path d={paused ? "M2 1l9 5-9 5z" : "M2 1h2v10H2zM8 1h2v10H8z"} />
            </svg>
          </button>
        </div>
      )}
    </div>
  );
}
