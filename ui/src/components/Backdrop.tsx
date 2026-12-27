import { useEffect, useRef } from "react";

/** Nền hạt dither. Cảnh vẽ bằng màu của game: trời, mây lúc hoàng hôn, khối đất cỏ và gai.
 *  Mỗi điểm là một ô 5px; ma trận Bayer quyết định ô nào sáng. */
const CELL = 5;
const BAYER = [0, 32, 8, 40, 2, 34, 10, 42, 48, 16, 56, 24, 50, 18, 58, 26, 12, 44, 4, 36, 14, 46, 6, 38, 60, 28, 52, 20, 62, 30, 54, 22, 3, 35, 11, 43, 1, 33, 9, 41, 51, 19, 59, 27, 49, 17, 57, 25, 15, 47, 7, 39, 13, 45, 5, 37, 63, 31, 55, 23, 61, 29, 53, 21];
type RGB = [number, number, number];
const NIGHT: RGB = [58, 104, 156], SKY: RGB = [140, 208, 245], CLOUD: RGB = [240, 242, 246], DUSK: RGB = [236, 126, 84];
const GRASS: RGB = [92, 206, 88], DIRT: RGB = [150, 104, 70], SPIKE: RGB = [176, 184, 196];
/** Mặt đất từ trái sang phải: [điểm bắt đầu, độ cao]; độ cao 0 là hố gai. */
const LAND: [number, number][] = [[0, 0.17], [0.12, 0.1], [0.27, 0.2], [0.37, 0], [0.62, 0.2], [0.72, 0.12], [0.88, 0.23]];

const hash = (x: number, y: number) => { const n = Math.sin(x * 127.1 + y * 311.7) * 43758.5453; return n - Math.floor(n); };
const ease = (t: number) => t * t * (3 - 2 * t);
function noise(x: number, y: number) {
  const i = Math.floor(x), j = Math.floor(y), u = ease(x - i), v = ease(y - j);
  const a = hash(i, j), b = hash(i + 1, j), c = hash(i, j + 1), d = hash(i + 1, j + 1);
  return a + (b - a) * u + (c - a) * v + (a - b - c + d) * u * v;
}
const mix = (a: RGB, b: RGB, t: number): RGB => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
const clamp = (x: number) => Math.min(1, Math.max(0, x));

function paint(g: CanvasRenderingContext2D, home: boolean, time: number, glow: number) {
  const { width: w, height: h } = g.canvas, out = g.createImageData(w, h), px = out.data, wide = w / h;
  for (let y = 0; y < h; y++) {
    const v = y / h;
    for (let x = 0; x < w; x++) {
      const u = x / w, edge = Math.abs(u - 0.5) * 2;
      let light: number, color: RGB;
      const land = home ? LAND.findLast((l) => u >= l[0])! : null;
      const top = land ? 1 - land[1] : 2;
      const tooth = land && !land[1] ? 0.985 - 0.13 * (1 - Math.abs((((u - 0.37) / 0.25) * 5) % 1 - 0.5) * 2) : 2;
      if (land && land[1] && v > top) {
        const deep = v - top;
        color = deep < 0.026 ? GRASS : DIRT;
        light = deep < 0.026 ? 0.95 : 0.62 - deep * 1.4;
      } else if (v > tooth) {
        // Mặt trái của gai sáng hơn mặt phải, như trong game
        const lit = (((u - 0.37) / 0.25) * 5) % 1 < 0.5;
        color = lit ? CLOUD : SPIKE; light = lit ? 0.95 : 0.68;
      } else {
        const n = noise(u * 3.2 * wide + time * 0.05, v * 5 - time * 0.012) * 0.66 + noise(u * 8 * wide - time * 0.03, v * 11) * 0.34;
        const cloud = clamp((n - 0.44) * 3.4);
        color = mix(mix(NIGHT, SKY, clamp(v * 1.25)), mix(CLOUD, DUSK, clamp((v - 0.42) * 2.6)), cloud);
        if (home) {
          // Trời sáng dần xuống chân trời; chừa chỗ tối quanh tiêu đề và thanh chat
          const low = clamp((v - 0.52) * 2.4), clear = clamp(Math.hypot((u - 0.475) / 0.3, (v - 0.4) / 0.24) - 0.85);
          light = (low * 0.42 + cloud * (0.12 + low * 0.3) * (1 - clamp((v - 0.8) * 6)) + edge ** 3 * cloud * 0.4) * clear;
        } else light = edge ** 3.4 * (0.05 + cloud * 0.8);
      }
      light = light * (1 + glow * 0.8) + glow * 0.3 * edge ** 1.5;
      if (light <= (BAYER[(y & 7) * 8 + (x & 7)] + 0.5) / 64) continue;
      const i = (y * w + x) * 4;
      px[i] = color[0]; px[i + 1] = color[1]; px[i + 2] = color[2]; px[i + 3] = 165 + glow * 80;
    }
  }
  g.putImageData(out, 0, 0);
}

/** `burst` tăng thêm 1 thì nền sáng lên một lần. */
export function Backdrop({ home, burst }: { home: boolean; burst: number }) {
  const ref = useRef<HTMLCanvasElement>(null), lit = useRef(0), seen = useRef(burst);
  useEffect(() => {
    if (burst !== seen.current) { seen.current = burst; lit.current = performance.now(); }
  }, [burst]);
  useEffect(() => {
    const c = ref.current!, g = c.getContext("2d")!, calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let raf = 0, last = -1e9;
    const size = () => { c.width = Math.ceil(innerWidth / CELL); c.height = Math.ceil(innerHeight / CELL); last = -1e9; if (calm) paint(g, home, 40, 0); };
    const tick = (now: number) => {
      const age = lit.current ? (now - lit.current) / 2600 : 1, glow = age < 1 ? Math.sin(Math.PI * Math.sqrt(age)) : 0;
      if (now - last > (glow ? 45 : 140)) { last = now; paint(g, home, 40 + now / 1000, glow); }
      raf = requestAnimationFrame(tick);
    };
    size();
    addEventListener("resize", size);
    if (!calm) raf = requestAnimationFrame(tick);
    return () => { cancelAnimationFrame(raf); removeEventListener("resize", size); };
  }, [home]);
  return <canvas ref={ref} className="backdrop" aria-hidden="true" />;
}
