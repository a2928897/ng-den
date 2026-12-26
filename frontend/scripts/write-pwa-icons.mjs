import { deflateSync } from 'node:zlib';
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', 'public', 'icons');
mkdirSync(root, { recursive: true });

const sizes = [72, 96, 128, 144, 152, 180, 192, 384, 512];

for (const size of sizes) {
  writeFileSync(join(root, `icon-${size}x${size}.png`), encodePng(size, false));
}
writeFileSync(join(root, 'icon-192x192-maskable.png'), encodePng(192, true));
writeFileSync(join(root, 'icon-512x512-maskable.png'), encodePng(512, true));

function encodePng(size, maskable) {
  const rgba = Buffer.alloc(size * size * 4);
  for (let y = 0; y < size; y += 1) {
    for (let x = 0; x < size; x += 1) {
      const [r, g, b, a] = sample(x + 0.5, y + 0.5, size, maskable);
      const i = (y * size + x) * 4;
      rgba[i] = r;
      rgba[i + 1] = g;
      rgba[i + 2] = b;
      rgba[i + 3] = a;
    }
  }

  const raw = Buffer.alloc((size * 4 + 1) * size);
  for (let y = 0; y < size; y += 1) {
    const row = y * (size * 4 + 1);
    raw[row] = 0;
    rgba.copy(raw, row + 1, y * size * 4, (y + 1) * size * 4);
  }

  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(size, 0);
  ihdr.writeUInt32BE(size, 4);
  ihdr[8] = 8;
  ihdr[9] = 6;

  return Buffer.concat([
    Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]),
    chunk('IHDR', ihdr),
    chunk('IDAT', deflateSync(raw, { level: 9 })),
    chunk('IEND', Buffer.alloc(0)),
  ]);
}

function sample(x, y, size, maskable) {
  const nx = x / size;
  const ny = y / size;
  const inset = maskable ? 0.18 : 0.08;
  const bg = [18, 21, 27, 255];
  const ink = [20, 24, 32, 255];
  const gold = [224, 181, 106, 255];
  const cream = [243, 239, 230, 255];

  if (!maskable && !inRoundedRect(nx, ny, 0.04, 0.04, 0.96, 0.96, 0.22)) {
    return [0, 0, 0, 0];
  }

  let color = mix(bg, ink, smoothstep(0.15, 0.95, ny));

  const cx = 0.5;
  const cy = 0.48;
  const dx = nx - cx;
  const dy = ny - cy;
  const dist = Math.hypot(dx, dy);
  const ring = 0.28 - inset * 0.15;
  const ringWidth = 0.035;

  if (Math.abs(dist - ring) < ringWidth) {
    color = gold;
  }

  const houseTop = 0.34 + inset * 0.2;
  const houseBottom = 0.7 - inset * 0.15;
  const houseLeft = 0.34 + inset * 0.25;
  const houseRight = 0.66 - inset * 0.25;
  const roofPeak = 0.28 + inset * 0.15;
  const inRoof =
    ny >= roofPeak &&
    ny <= houseTop + 0.04 &&
    Math.abs(nx - 0.5) <= ((ny - roofPeak) / (houseTop + 0.04 - roofPeak)) * ((houseRight - houseLeft) / 2 + 0.04);
  const inBody = nx >= houseLeft && nx <= houseRight && ny >= houseTop && ny <= houseBottom;
  if (inRoof || inBody) {
    color = cream;
  }

  const doorLeft = 0.455;
  const doorRight = 0.545;
  const doorTop = 0.52;
  if (nx >= doorLeft && nx <= doorRight && ny >= doorTop && ny <= houseBottom) {
    color = gold;
  }

  return color.map((channel) => Math.round(channel));
}

function inRoundedRect(x, y, left, top, right, bottom, radius) {
  const cx = Math.min(Math.max(x, left + radius), right - radius);
  const cy = Math.min(Math.max(y, top + radius), bottom - radius);
  const dx = x - cx;
  const dy = y - cy;
  if (x >= left + radius && x <= right - radius && y >= top && y <= bottom) {
    return true;
  }
  if (y >= top + radius && y <= bottom - radius && x >= left && x <= right) {
    return true;
  }
  return dx * dx + dy * dy <= radius * radius;
}

function mix(a, b, t) {
  return a.map((channel, i) => channel + (b[i] - channel) * t);
}

function smoothstep(edge0, edge1, x) {
  const t = Math.min(1, Math.max(0, (x - edge0) / (edge1 - edge0)));
  return t * t * (3 - 2 * t);
}

function chunk(type, data) {
  const typeBuf = Buffer.from(type);
  const length = Buffer.alloc(4);
  length.writeUInt32BE(data.length, 0);
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(Buffer.concat([typeBuf, data])), 0);
  return Buffer.concat([length, typeBuf, data, crc]);
}

function crc32(buf) {
  let crc = 0xffffffff;
  for (const byte of buf) {
    crc ^= byte;
    for (let i = 0; i < 8; i += 1) {
      crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0);
    }
  }
  return (crc ^ 0xffffffff) >>> 0;
}
