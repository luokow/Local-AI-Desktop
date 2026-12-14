/**
 * Regenerate the two reviewed built-in appearance marks.
 *
 * Usage
 *   node tools/generate-lemon-gilt-brand-assets.mjs
 *   node tools/generate-lemon-gilt-brand-assets.mjs --preview-dir D:\\codex\\artifacts\\local-ai-lemon-gilt-20261212\\marks
 *
 * The images deliberately remain SVG-derived raster marks.  The renderer only
 * needs a local sharp dependency and gives the same pixels on every run.
 */
import { mkdir, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import sharp from "sharp";

const scriptDirectory = dirname(fileURLToPath(import.meta.url));
const root = resolve(scriptDirectory, "..");
const assets = resolve(root, "src", "QwenLocalChat.WinUI", "Assets");
const size = 256;

const lemonSvg = `
<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 256 256">
  <rect x="8" y="8" width="240" height="240" rx="53" fill="#FFF7E9"/>
  <rect x="9" y="9" width="238" height="238" rx="52" fill="none" stroke="#E7C66F" stroke-width="3"/>
  <g transform="rotate(-25 128 134)">
    <ellipse cx="123" cy="139" rx="65" ry="50" fill="#F3BD30" stroke="#81510A" stroke-width="8"/>
    <path d="M74 145c12 24 36 36 61 36 29 0 51-15 63-38" fill="none" stroke="#FFD96B" stroke-width="10" stroke-linecap="round" opacity=".95"/>
    <path d="M89 111c14-19 43-28 67-17" fill="none" stroke="#FFF0A2" stroke-width="9" stroke-linecap="round" opacity=".92"/>
    <path d="M118 94c6-23 24-43 47-48 13-3 28 1 38 11-18 17-41 25-64 23z" fill="#355B37" stroke="#214228" stroke-width="7" stroke-linejoin="round"/>
    <path d="M145 83c16-10 31-18 48-24" fill="none" stroke="#A7C861" stroke-width="6" stroke-linecap="round"/>
    <path d="M105 95c6-8 14-12 23-15" fill="none" stroke="#8B5607" stroke-width="6" stroke-linecap="round"/>
  </g>
</svg>`;

const giltSvg = `
<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 256 256">
  <rect x="8" y="8" width="240" height="240" rx="53" fill="#151514"/>
  <rect x="9" y="9" width="238" height="238" rx="52" fill="none" stroke="#4D4736" stroke-width="3"/>
  <g fill="none" stroke="#F4CB75" stroke-linecap="round" stroke-linejoin="round">
    <path d="M41 202h174" stroke-width="12"/>
    <path d="M55 188h146" stroke-width="9"/>
    <path d="M69 177h118" stroke-width="8"/>
    <path d="M78 155h100" stroke-width="11"/>
    <path d="M65 151l18-18h90l18 18" stroke-width="9"/>
    <path d="M83 130h90" stroke-width="7"/>
    <path d="M91 113h74" stroke-width="10"/>
    <path d="M79 109l19-17h60l19 17" stroke-width="8"/>
    <path d="M98 89h60" stroke-width="7"/>
    <path d="M105 72h46" stroke-width="9"/>
    <path d="M94 68l20-17h29l20 17" stroke-width="7"/>
    <path d="M127 36v17" stroke-width="7"/>
    <path d="M69 155v22M100 155v22M127 155v22M155 155v22M187 155v22" stroke-width="8"/>
    <path d="M93 113v17M127 113v17M161 113v17" stroke-width="7"/>
  </g>
  <g fill="#151514">
    <rect x="112" y="143" width="30" height="34" rx="4"/>
    <rect x="116" y="101" width="22" height="29" rx="3"/>
    <rect x="119" y="61" width="16" height="27" rx="3"/>
  </g>
</svg>`;

const iconSvg = (svg, width) => svg.replace(`width="${size}" height="${size}"`, `width="${width}" height="${width}"`);

async function renderMark(name, svg) {
  await sharp(Buffer.from(svg)).png().toFile(resolve(assets, name));
}

async function renderPreview(previewDirectory) {
  await mkdir(previewDirectory, { recursive: true });
  const layout = [
    { title: "柠夏 · 黄侧栏", mark: lemonSvg, rail: "#F3BD30", canvas: "#FFFBEC", ink: "#2D240E" },
    { title: "鎏金 · 黑侧栏", mark: giltSvg, rail: "#151514", canvas: "#242321", ink: "#FFF5DC" },
  ];
  const surface = await sharp({
    create: { width: 1200, height: 360, channels: 4, background: "#ECE8DF" },
  }).composite(await Promise.all(layout.map(async (theme, column) => {
    const x = 40 + column * 580;
    const card = `
      <svg xmlns="http://www.w3.org/2000/svg" width="540" height="280" viewBox="0 0 540 280">
        <rect width="540" height="280" rx="22" fill="${theme.canvas}"/>
        <path d="M0 22Q0 0 22 0h150v280H22Q0 280 0 258z" fill="${theme.rail}"/>
        <text x="32" y="246" font-family="Segoe UI, Microsoft YaHei" font-size="17" fill="${theme.ink}">${theme.title}</text>
        <text x="206" y="40" font-family="Segoe UI, Microsoft YaHei" font-size="18" fill="${theme.ink}">16 / 24 / 32 像素实尺</text>
        <rect x="206" y="76" width="292" height="130" rx="14" fill="${theme.rail === '#151514' ? '#302F2B' : '#FFFDF7'}" opacity=".72"/>
      </svg>`;
    const base = await sharp(Buffer.from(card)).png().toBuffer();
    const marks = await Promise.all([16, 24, 32].map(async (markSize, index) => ({
      input: await sharp(Buffer.from(iconSvg(theme.mark, markSize))).png().toBuffer(),
      left: 240 + index * 82,
      top: 126 - Math.floor(markSize / 2),
    })));
    return { input: await sharp(base).composite(marks).png().toBuffer(), left: x, top: 40 };
  }))).png().toFile(resolve(previewDirectory, "brand-lemon-gilt-sizes.png"));
  return surface;
}

const previewIndex = process.argv.indexOf("--preview-dir");
if (previewIndex !== -1 && !process.argv[previewIndex + 1]) {
  throw new Error("--preview-dir requires a directory path");
}

await renderMark("BrandLemon.png", lemonSvg);
await renderMark("BrandGilt.png", giltSvg);
if (previewIndex !== -1) await renderPreview(resolve(process.argv[previewIndex + 1]));
console.log("Generated BrandLemon.png and BrandGilt.png.");
