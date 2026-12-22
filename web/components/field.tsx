"use client";

import { useEffect, useRef, useState } from "react";

// The atmosphere is a precomputed plate. Particles are projected from a volume
// and stretched along their screen-space velocity during the shutter interval.
const vertexShader = `
attribute float size;
attribute float luminosity;
uniform float aspect, speed, clockTime, zoom, pixelRatio;
uniform vec2 cameraShift, velocity;
varying vec2 direction;
varying float power, streak, softness;

void main(){
  float depth=position.z;
  vec2 p=position.xy;
  p+=vec2(sin(clockTime*.21+depth*63.),cos(clockTime*.13+position.x*9.)) * depth * .023;
  p+=cameraShift * depth;
  p*=1.+zoom*depth;
  vec2 movement=(velocity+p*speed)*depth*vec2(aspect,1.);
  float travel=length(movement);
  direction=travel>.0001? normalize(movement):vec2(1.,0.);
  softness=smoothstep(.62,1.,depth);
  float diameter=size*(1.+softness*6.);
  float extent=min(travel,40.)+diameter;
  streak=diameter/extent;
  power=luminosity * (1.-softness*.87)*sqrt(streak);
  gl_Position=vec4(p,0.,1.);
  gl_PointSize=extent*pixelRatio;
}`;
const fragmentShader = `
varying vec2 direction;
varying float power, streak, softness;
void main(){
  vec2 p=gl_PointCoord*2.-1.;
  p.y=-p.y;
  vec2 uv=vec2(dot(direction,p),dot(vec2(-direction.y,direction.x),p));
  float d=length(vec2(max(abs(uv.x)-(1.-streak),0.),uv.y))/streak;
  float alpha=(1.-smoothstep(.02,.98,d))*power;
  gl_FragColor=vec4(.91,1.,.95,alpha);
}`;

export function Field({ experiment }: { experiment: number }) {
  const shot = useRef(experiment);
  useEffect(() => {
    shot.current = experiment;
  }, [experiment]);
  const ref = useRef<HTMLDivElement>(null);
  const [paused, setPaused] = useState(false);
  const stop = useRef(false);
  useEffect(() => {
    const layer = ref.current!;
    const canvas = layer.querySelector("canvas")!;
    const motion = matchMedia("(prefers-reduced-motion: reduce)");
    let cancelled = false,
      visible = true,
      release = () => {};
    let targetX = 0,
      targetY = 0,
      x = 0,
      y = 0,
      scrollDepth = 0,
      elapsed = 0,
      frame = 0,
      last = 0,
      currentShot = shot.current,
      trigger = -2,
      previousZoom = 0;
    let render:
      | ((
          time: number,
          dx: number,
          dy: number,
          zoom: number,
          speed: number,
        ) => void)
      | undefined;
    function move(e: PointerEvent) {
      if (e.pointerType !== "mouse" || motion.matches || stop.current) return;
      targetX = e.clientX / innerWidth - 0.5;
      targetY = e.clientY / innerHeight - 0.5;
    }
    function draw(now: number) {
      frame = 0;
      if (!visible || cancelled) return;
      const reduce = motion.matches;
      const delta = Math.min(50, now - last);
      if (delta > 30 || reduce || stop.current) {
        last = now;
        if (!stop.current && !reduce) elapsed += delta * 0.001;
        const ease = reduce || stop.current ? 0 : 1 - Math.exp(-delta / 240);
        const dx = (targetX - x) * ease,
          dy = (targetY - y) * ease;
        if (currentShot !== shot.current) {
          currentShot = shot.current;
          if (!reduce && !stop.current) trigger = elapsed;
        }
        const scrollDelta =
          (Math.min(1, Math.max(0, window.scrollY / 720)) - scrollDepth) * ease;
        scrollDepth += scrollDelta;
        x += dx;
        y += dy;
        // A short camera push on experiment changes. Ease back to the resting frame.
        const pulse = Math.min(1, (elapsed - trigger) / 1.2);
        const zoom = reduce
          ? 0
          : Math.pow(Math.max(0, 1 - elapsed / 1.9), 4) * 0.23 +
            0.095 * Math.sin(Math.PI * pulse) * Math.pow(1 - pulse, 2) * 2.5;
        const speed = zoom - previousZoom;
        previousZoom = zoom;
        const drift = reduce ? 0 : Math.sin(elapsed * 0.22);
        layer.style.setProperty(
          "--pan",
          (reduce ? 0 : x * 18 + drift * 6) + "px",
        );
        layer.style.setProperty(
          "--tilt",
          (reduce ? 0 : y * 12 + drift * 3 + scrollDepth * 62) + "px",
        );
        layer.style.setProperty("--zoom", String(1 + zoom * 0.32));
        render?.(elapsed, dx, dy + scrollDelta, zoom, speed);
      }
      if (!reduce && !stop.current) schedule();
    }
    function schedule() {
      if (!frame && !cancelled && visible) frame = requestAnimationFrame(draw);
    }
    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      schedule();
    });
    observer.observe(layer);
    const button = layer.querySelector("button")!;
    function toggle() {
      stop.current = !stop.current;
      setPaused(stop.current);
      schedule();
    }
    button.addEventListener("click", toggle);
    window.addEventListener("pointermove", move, { passive: true });
    motion.addEventListener("change", schedule);
    async function mount() {
      if (!canvas.getContext("webgl2", { alpha: true, antialias: false }))
        return;
      const T = await import("three");
      if (cancelled) return;
      const renderer = new T.WebGLRenderer({
        canvas,
        alpha: true,
        antialias: false,
      });
      const scene = new T.Scene(),
        camera = new T.Camera();
      const geo = new T.BufferGeometry();
      const positions = [],
        sizes = [],
        lights = [];
      let seed = 728;
      function random() {
        seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
        return seed / 4294967296;
      }
      for (let i = 0; i < 1850; i++) {
        const z = Math.pow(random(), 5);
        positions.push(random() * 2.25 - 1.125, random() * 2.25 - 1.125, z);
        sizes.push(0.9 + Math.pow(random(), 4) * 3.2 + z * 3);
        lights.push(0.16 + random() * 0.63);
      }
      geo.setAttribute("position", new T.Float32BufferAttribute(positions, 3));
      geo.setAttribute("size", new T.Float32BufferAttribute(sizes, 1));
      geo.setAttribute("luminosity", new T.Float32BufferAttribute(lights, 1));
      const uniforms = {
        clockTime: { value: 0 },
        zoom: { value: 0 },
        speed: { value: 0 },
        aspect: { value: 1 },
        pixelRatio: { value: Math.min(devicePixelRatio, 1.65) },
        cameraShift: { value: new T.Vector2() },
        velocity: { value: new T.Vector2() },
      };
      const material = new T.ShaderMaterial({
        uniforms,
        vertexShader,
        fragmentShader,
        depthTest: false,
        depthWrite: false,
        transparent: true,
        blending: T.AdditiveBlending,
      });
      const stars = new T.Points(geo, material);
      stars.frustumCulled = false;
      scene.add(stars);
      renderer.setPixelRatio(uniforms.pixelRatio.value);
      render = (t, dx, dy, zoom, speed) => {
        uniforms.clockTime.value = t;
        uniforms.zoom.value = zoom;
        uniforms.speed.value = speed * 650;
        uniforms.cameraShift.value.set(
          x * 0.18,
          -y * 0.15 - scrollDepth * 0.16,
        );
        uniforms.velocity.value.set(dx * 260, -dy * 260);
        renderer.render(scene, camera);
      };
      const resize = new ResizeObserver(() => {
        const w = canvas.clientWidth,
          h = canvas.clientHeight;
        uniforms.aspect.value = w / Math.max(1, h);
        geo.setDrawRange(0, Math.min(1850, Math.round(w * 1.32)));
        renderer.setSize(w, h, false);
        schedule();
      });
      resize.observe(canvas);
      release = () => {
        resize.disconnect();
        material.dispose();
        geo.dispose();
        renderer.dispose();
      };
    }
    mount().catch(() => {
      canvas.hidden = true;
    });
    return () => {
      cancelled = true;
      observer.disconnect();
      cancelAnimationFrame(frame);
      window.removeEventListener("pointermove", move);
      motion.removeEventListener("change", schedule);
      button.removeEventListener("click", toggle);
      release();
    };
  }, []);
  return (
    <div ref={ref} className="scene">
      <div className="planet" aria-hidden />
      <canvas aria-hidden />
      <button
        className="motionSwitch"
        aria-label={
          paused ? "Play background motion" : "Pause background motion"
        }
        title={paused ? "Play background motion" : "Pause background motion"}
      >
        <svg
          width="14"
          height="14"
          viewBox="0 0 16 16"
          fill="currentColor"
          aria-hidden
        >
          <path d={paused ? "M4 2.5v11L13 8z" : "M4 3h3v10H4zM9 3h3v10H9z"} />
        </svg>
      </button>
    </div>
  );
}
