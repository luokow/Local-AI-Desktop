// Shared grayscale texture for the rail and all three input surfaces.
// Run from local-chat with node tools/generate-material-grain.mjs.
import { createRequire } from 'node:module';
import { resolve,dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const sharp = createRequire(resolve('package.json'))('sharp');
const file = resolve(dirname(fileURLToPath(import.meta.url)), '../src/QwenLocalChat.WinUI/Assets/GlassGrain.png');
// One small, shared grayscale texture, including on systems with transparency off.
const size = 640;
const noise = Buffer.alloc(size * size);
let seed = 0x17463;
for (let i = 0; i < noise.length; ++i) {
  seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
  noise[i] = seed >>> 24;
}
await sharp(noise, {raw: {width:size, height:size, channels:1}}).toColourspace('b-w')
  .png().toFile(file);


