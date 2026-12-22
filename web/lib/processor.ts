import * as T from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";

// Build the tiny printed details once. All repeated mechanical parts share geometry.
function artwork(face: boolean) {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 1024;
  const ctx = canvas.getContext("2d")!;
  let seed = 44;
  const random = () => (seed = Math.imul(seed, 16807) >>> 0) / 4294967296;
  if (face) {
    ctx.fillStyle = "#797979";
    ctx.font = "500 21px monospace";
    ctx.fillText("EQL   /   01", 65, 938);
    ctx.font = "14px monospace";
    ctx.fillText("RESEARCH    SYSTEMS", 65, 962);
    for (let i = 0; i < 68; i++) {
      ctx.fillRect(770 + i * 2.7, 914, random() * 2.6, 40);
    }
    ctx.strokeStyle = "#a7a7a7";
    ctx.lineWidth = 3;
    for (const x of [80, 944])
      for (const y of [80, 880]) {
        ctx.beginPath();
        ctx.moveTo(x - 10, y);
        ctx.lineTo(x + 10, y);
        ctx.moveTo(x, y - 10);
        ctx.lineTo(x, y + 10);
        ctx.stroke();
      }
    for (let i = 0; i < 2400; i++) {
      ctx.fillStyle = "rgba(230,230,230," + random() * 0.045 + ")";
      ctx.fillRect(random() * 1100 - 220, random() * 1024, random() * 350, 1);
    }
  } else {
    ctx.fillStyle = "#122019";
    ctx.fillRect(0, 0, 1024, 1024);
    for (let i = 0; i < 16; i++)
      for (let j = 0; j < 16; j++) {
        const x = i * 64,
          y = j * 64;
        ctx.fillStyle = ["#58ae81", "#466752", "#343936", "#92d3af", "#307557"][
          Math.floor(random() * 5)
        ];
        ctx.fillRect(x + 2, y + 2, 60, 60);
        ctx.fillStyle = "#1e2823";
        for (let l = 0; l < 9; l++) ctx.fillRect(x + 5, y + 4 + l * 6, 52, 3);
      }
    for (let i = 0; i < 4; i++)
      for (let j = 0; j < 4; j++) {
        ctx.strokeStyle = "#8fe6b2";
        ctx.lineWidth = 4;
        ctx.strokeRect(256 * i + 2, 256 * j + 2, 250, 250);
      }
  }
  const map = new T.CanvasTexture(canvas);
  map.colorSpace = T.SRGBColorSpace;
  map.anisotropy = 4;
  return map;
}

// A dark reflection studio with long strips of light to catch the machined edges.
function studio(renderer: T.WebGLRenderer) {
  const room = new T.Scene();
  const plane = new T.PlaneGeometry();
  for (const [x, y, z, w, h, intensity] of [
    [-4, 4, -4, 6, 2, 7],
    [3, 2, 4, 2, 6, 3],
    [5, 2, -3, 1, 9, 12],
    [-4, 0, 2, 1, 6, 9],
    [0, -4, 2, 6, 1, 2],
    [0, 5, 0, 4, 4, 1],
  ]) {
    const light = new T.Mesh(
      plane,
      new T.MeshBasicMaterial({ color: new T.Color().setScalar(intensity) }),
    );
    light.position.set(x, y, z);
    light.scale.set(w, h, 1);
    light.lookAt(0, 0, 0);
    room.add(light);
  }
  const pmrem = new T.PMREMGenerator(renderer);
  const env = pmrem.fromScene(room, 0.03, 0.1, 20, { size: 128 });
  pmrem.dispose();
  plane.dispose();
  for (const light of room.children)
    (light as T.Mesh<T.PlaneGeometry, T.MeshBasicMaterial>).material.dispose();
  return env;
}

function populate(base: T.Group, core: T.Group, lid: T.Group) {
  const alloy = new T.MeshStandardMaterial({
    color: 0x8fe6b2,
    metalness: 0.87,
    roughness: 0.24,
  });
  const contacts = new T.InstancedMesh(
    new T.BoxGeometry(0.055, 0.22, 0.055),
    alloy,
    32 ** 2,
  );
  const matrix = new T.Matrix4();
  for (let i = 0; i < 32; i++)
    for (let j = 0; j < 32; j++) {
      contacts.setMatrixAt(
        i * 32 + j,
        matrix.makeTranslation((i - 15.5) * 0.13, -0.11, (j - 15.5) * 0.13),
      );
    }
  base.add(contacts);
  const tile = new T.InstancedMesh(
    new T.BoxGeometry(0.073, 0.068, 0.178),
    new T.MeshStandardMaterial({
      color: 0x58615c,
      metalness: 0.69,
      roughness: 0.29,
    }),
    4 * 36,
  );
  const leads = new T.InstancedMesh(
    new T.BoxGeometry(0.077, 0.074, 0.044),
    alloy,
    4 * 72,
  );
  const paths = new T.InstancedMesh(
    new T.BoxGeometry(0.008, 0.008, 0.46),
    alloy,
    4 * 144,
  );
  const bridge = new T.InstancedMesh(
    new T.BoxGeometry(0.025, 0.03, 0.024),
    alloy,
    4 * 80,
  );
  for (let side = 0; side < 4; side++) {
    const turn = new T.Matrix4().makeRotationY((side * Math.PI) / 2);
    function place(x: number, y: number, z: number) {
      return matrix.makeTranslation(x, y, z).premultiply(turn);
    }
    for (let i = 0; i < 36; i++) {
      const x = (i - 17.5) * 0.112;
      tile.setMatrixAt(side * 36 + i, place(x, 0.24, 1.967));
      for (let k = 0; k < 2; k++)
        leads.setMatrixAt(
          side * 72 + i * 2 + k,
          place(x, 0.245, 1.967 + (k - 0.5) * 0.157),
        );
    }
    for (let i = 0; i < 144; i++)
      paths.setMatrixAt(
        side * 144 + i,
        place((i - 71.5) * 0.028, 0.209, 1.949),
      );
    for (let i = 0; i < 80; i++)
      bridge.setMatrixAt(side * 80 + i, place((i - 39.5) * 0.04, 0.269, 1.6));
  }
  base.add(tile, leads, paths);
  core.add(bridge);
  const print = new T.Mesh(
    new T.PlaneGeometry(3.28, 3.28),
    new T.MeshBasicMaterial({
      map: artwork(true),
      transparent: true,
      depthWrite: false,
    }),
  );
  print.rotation.x = -Math.PI / 2;
  print.position.y = 0.883;
  lid.add(print);
  const wafer = new T.MeshStandardMaterial({
    map: artwork(false),
    metalness: 0.58,
    roughness: 0.24,
    emissive: 0x43ed8d,
    emissiveIntensity: 0.28,
  });
  wafer.emissiveMap = wafer.map;
  for (let i = 0; i < 4; i++) {
    const die = new T.Mesh(new T.PlaneGeometry(1.476, 1.476), wafer);
    die.rotation.x = -Math.PI / 2;
    die.position.set(i % 2 ? 0.77 : -0.77, 0.534, i < 2 ? -0.77 : 0.77);
    core.add(die);
  }
  const ring = new T.Mesh(
    new T.BoxGeometry(3.31, 0.016, 3.31),
    new T.MeshBasicMaterial({ color: 0x8fe6b2 }),
  );
  ring.position.y = 0.365;
  core.add(ring);
  // Project a small additive halo at every edge of the silicon.
  const glow = new T.ShaderMaterial({
    vertexShader: `varying vec2 v; void main(){v=uv;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`,
    fragmentShader: `varying vec2 v; void main(){vec2 d=abs(2.*v-1.);float g=exp(-10.*abs(max(d.x,d.y)-.63));gl_FragColor=vec4(.18,1.,.49,.38*g);}`,
    side: T.DoubleSide,
    transparent: true,
    depthWrite: false,
    blending: T.AdditiveBlending,
  });
  const spill = new T.Mesh(new T.PlaneGeometry(5.25, 5.25), glow);
  spill.position.y = 0.37;
  spill.rotation.x = -Math.PI / 2;
  core.add(spill);
}

export async function loadProcessor(
  canvas: HTMLCanvasElement,
  signal: AbortSignal,
) {
  const response = await fetch("/processor.glb", { signal });
  if (!response.ok) throw Error("Model unavailable");
  const { scene: model } = await new GLTFLoader().parseAsync(
    await response.arrayBuffer(),
    "/",
  );
  signal.throwIfAborted();
  const renderer = new T.WebGLRenderer({
    canvas,
    alpha: true,
    antialias: true,
    powerPreference: "low-power",
  });
  const scene = new T.Scene(),
    camera = new T.PerspectiveCamera(28, 1, 0.1, 50);
  const env = studio(renderer);
  scene.environment = env.texture;
  const rig = new T.Group(),
    lid = new T.Group(),
    core = new T.Group(),
    base = new T.Group();
  scene.add(rig);
  rig.add(base, core, lid);
  for (const part of [...model.children]) {
    (part.name.startsWith("Base")
      ? base
      : part.name.startsWith("Core")
        ? core
        : lid
    ).add(part);
  }
  populate(base, core, lid);
  const rim = new T.DirectionalLight(0xf1fff6, 2.1);
  rim.position.set(-4, 3, -4);
  scene.add(rim);
  const cold = new T.DirectionalLight(0xffffff, 1.7);
  cold.position.set(3, 2, 4);
  scene.add(cold);
  const light = new T.PointLight(0x58f09a, 2.8, 5, 2);
  light.position.set(0, 0.85, 0.45);
  rig.add(light);

  const lines = [];
  for (let i = 0; i < 32; i++) {
    const x = (i - 15.5) * 0.098;
    for (const s of [-1, 1])
      lines.push(
        x,
        0,
        1.56 * s,
        x,
        1,
        1.56 * s,
        1.56 * s,
        0,
        x,
        1.56 * s,
        1,
        x,
      );
  }
  const geo = new T.BufferGeometry();
  geo.setAttribute("position", new T.Float32BufferAttribute(lines, 3));
  const wires = new T.LineSegments(
    geo,
    new T.ShaderMaterial({
      uniforms: { time: { value: 0 }, alpha: { value: 1 } },
      vertexShader: `varying vec3 p; void main(){p=position;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`,
      fragmentShader: `varying vec3 p; uniform float time,alpha;
    void main(){
      float seed=fract(sin(dot(p.xz,vec2(16.31,91.4)))*4353.62);
      float t=fract(p.y*.41-time*(.2+.5*seed)+seed*15.);
      float streak=smoothstep(.85,1.,t);
      gl_FragColor=vec4(.56,.90,.70,alpha*(.045+streak*.82));
    }`,
      transparent: true,
      depthWrite: false,
      blending: T.AdditiveBlending,
    }),
  );
  rig.add(wires);
  function resize() {
    const { clientWidth: w, clientHeight: h } = canvas;
    if (!h || !w) return;
    renderer.setPixelRatio(Math.min(devicePixelRatio, 1.8));
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.position.z = Math.max(13.8, 15.65 / camera.aspect);
    camera.updateProjectionMatrix();
  }
  resize();
  return {
    resize,
    draw(t: number, yaw: number, pitch: number, gap: number) {
      rig.rotation.set(
        0.51 + pitch + 0.028 * Math.sin(0.55 * t),
        -0.63 + yaw + 0.07 * Math.sin(0.42 * t),
        -0.12,
        "ZXY",
      );
      rig.position.y = 0.21 + 0.045 * Math.sin(t * 0.78);
      lid.position.y = -0.38 + 1.31 * gap;
      core.position.y = -0.38;
      base.position.y = -0.38 - 1.05 * gap;
      wires.position.y = -0.38 - 1.05 * gap + 0.25;
      wires.scale.y = 2.36 * gap + 0.32;
      wires.material.uniforms.time.value = t;
      wires.material.uniforms.alpha.value = gap;
      light.intensity = gap * (2.5 + 0.3 * Math.sin(2 * t));
      light.position.y = 0.17 + 0.65 * gap;
      scene.environmentRotation.y = 0.22 * Math.sin(t * 0.36);
      renderer.render(scene, camera);
    },
    dispose() {
      scene.traverse((obj) => {
        if (obj instanceof T.InstancedMesh) obj.dispose();
        if (obj instanceof T.Mesh || obj instanceof T.LineSegments) {
          obj.geometry.dispose();
          obj.material.map?.dispose();
          obj.material.dispose();
        }
      });
      env.dispose();
      renderer.dispose();
    },
  };
}
