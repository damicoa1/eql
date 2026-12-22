// Bake the high-frequency surface once. Runtime parallax, light and dust live in Field.
import sharp from "sharp";
import { Buffer } from "node:buffer";
import { URL, fileURLToPath } from "node:url";

const width = 3200,
  height = 1600,
  pixels = Buffer.alloc(width * height * 3);
let seed = 4803;
function random() {
  seed = (Math.imul(seed, 1664525) + 1013904223) | 0;
  return (seed >>> 0) / 4294967296;
}
const field = Float32Array.from({ length: 512 * 512 }, () => random() - 0.5);
function noise(x, y) {
  const i = Math.floor(x),
    j = Math.floor(y);
  let a = x - i,
    b = y - j;
  a *= a * (3 - 2 * a);
  b *= b * (3 - 2 * b);
  const u = i & 511,
    v = (i + 1) & 511,
    k = (j & 511) * 512,
    l = ((j + 1) & 511) * 512;
  return (
    (field[k + u] * (1 - a) + field[k + v] * a) * (1 - b) +
    (field[l + u] * (1 - a) + field[l + v] * a) * b
  );
}
function cloud(x, y, steps = 7, fall = 0.56) {
  let weight = 1,
    n = 0;
  for (let i = 0; i < steps; i++) {
    n += weight * noise(x, y);
    const r = x * 1.7 + y * 1.15 + 51;
    y = 1.7 * y - x * 1.15 - 13;
    x = r;
    weight *= fall;
  }
  return n;
}
const exp = Math.exp,
  abs = Math.abs,
  pow = Math.pow;
const clamp = (x) => Math.max(0, Math.min(1, x));
const bell = (x) => exp(-x * x);
const edge = (x) => 0.363 + 1.84 * x * x + 0.07 * x;
const sun = -0.33,
  altitude = edge(sun) - 0.002;
const last = new Float32Array(width);
for (let j = 0; j < height; j++) {
  let prev = 0;
  for (let i = 0; i < width; i++) {
    const x = i / width - 0.5,
      y = j / height,
      dx = x - sun,
      dy = (y - altitude) * 0.5,
      r = Math.hypot(dx, dy);
    const d = y - edge(x),
      z = abs(d),
      light = 0.21 + 0.91 * bell(dx * 4.7) + 0.27 * bell((x - 0.38) * 6);
    const veil = cloud(x * 6, y * 4, 6);
    const mist = cloud(x * 17 + veil, y * 8, 6);
    let surface = 0;
    const radiance =
      0.45 * exp(-r * 6) + 0.53 * exp(-r * 18) + 2.5 * exp(-r * 68);
    const limb =
      light *
      (0.24 * exp(-z * 9) +
        0.31 * exp(-z * 33) +
        0.44 * exp(-z * 135) +
        0.84 * exp(-z * 535));
    if (d > 0) {
      // Compress the landscape in distance near the limb.
      const u = x * 55 + 8,
        v = Math.sqrt(d) * 15 + 17;
      const elevation = cloud(
        u + 2 * noise(u * 0.38, v * 0.6),
        v + 1.6 * noise(u * 0.7 + 11, v * 0.4),
        7,
        0.68,
      );
      const slope = (elevation - last[i]) * 0.95 + (elevation - prev) * 0.55;
      prev = elevation;
      last[i] = elevation;
      const glints = pow(clamp(0.12 + slope * 2.7), 2.2);
      surface =
        (0.13 + elevation * 0.18 + glints * 0.72) *
        exp(-d * 10) *
        light *
        (1 + mist * 0.8);
    }
    const halo = d < 0 ? 1 : 0.08 + 0.64 * exp(-d * 16);
    const angle = Math.atan2(dy, dx);
    const rays =
      0.13 * cloud(Math.cos(angle) * 33, Math.sin(angle) * 33, 4) + 0.85;
    const fog = clamp(0.4 + veil * 0.65 + mist * 0.5);
    const smoke =
      (0.02 + 0.16 * fog * fog) * bell((x * 0.85 + y * 0.7 - 0.3) * 4);
    const space =
      (smoke + 0.012 + 0.08 * bell((x - 0.28) * 6) * fog) * clamp(-d * 22);
    const sunbeam = radiance * halo * (0.72 + fog * 0.62) * rays;
    const flare =
      0.42 * exp(-abs(dy) * 195 - abs(dx) * 8) +
      0.27 * exp(-abs(dy) * 1500 - abs(dx) * 5);
    const lightness =
      space + surface + limb * (0.85 + mist * 0.18) + sunbeam + flare;
    const texture =
      (random() + random() - 1) * (0.013 + 0.047 * Math.min(1, lightness));
    for (let c = 0; c < 3; c++) {
      const exposed =
        lightness +
        (0.12 * sunbeam + 0.14 * flare + 0.03 * surface) * (1 - c) +
        0.018 * space * (c - 1);
      pixels[(j * width + i) * 3 + c] = Math.round(
        clamp(0.009 + texture + 1 - exp(-exposed * 1.35)) * 255,
      );
    }
  }
}
await sharp(pixels, { raw: { width, height, channels: 3 } })
  .webp({ quality: 91 })
  .toFile(fileURLToPath(new URL("../public/horizon.webp", import.meta.url)));
