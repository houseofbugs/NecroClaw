/**
 * NecroClaw 3D Simulator — 2K Photorealistic Nano Banana PBR Textures,
 * Procedural Micro-Textures, Physical Dielectric PMMA Acrylic & Dual Switchable
 * 4K Workshop Panorama + Studio HDRI Environments.
 *
 * Loads seamless 2048x2048 (2K) PBR JPEG sets + 4096x2048 equirectangular workshop
 * panorama asynchronously from `/web3d/textures/` with instant procedural fallbacks.
 * Dual-compatible with Three.js r165 WebGLRenderer AND three-gpu-pathtracer@0.0.23:
 *   - Uses regular THREE.Mesh nodes only (NO InstancedMesh, NO Line/GridHelper)
 *   - Uses explicit EquirectangularReflectionMapping textures on scene.environment
 *   - Keeps transmission materials at opacity=1.0 for real dielectric refraction
 *   - Aligns workbench ESD mat / studio cyclorama top surface flush at Z_cad = 0
 *     (which maps to Y_three = 0 inside cadRoot Rx(-90°), scale=0.01).
 */

function mulberry32(seed) {
  let a = seed >>> 0;
  return function () {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function clamp(v, lo, hi) {
  return v < lo ? lo : v > hi ? hi : v;
}

function smoothstep(e0, e1, x) {
  const t = clamp((x - e0) / (e1 - e0), 0, 1);
  return t * t * (3 - 2 * t);
}

function createCanvas(w, h) {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  return c;
}

/**
 * Convert a height field (Float32Array w*h, periodic/tileable) into a
 * tangent-space normal map THREE.DataTexture.
 */
function heightToNormalTexture(THREE, heights, w, h, strength, opts = {}) {
  const data = new Uint8Array(w * h * 4);
  for (let y = 0; y < h; y++) {
    const ym = (y - 1 + h) % h;
    const yp = (y + 1) % h;
    for (let x = 0; x < w; x++) {
      const xm = (x - 1 + w) % w;
      const xp = (x + 1) % w;
      const dx = (heights[y * w + xp] - heights[y * w + xm]) * strength;
      const dy = (heights[yp * w + x] - heights[ym * w + x]) * strength;
      let nx = -dx;
      let ny = -dy;
      let nz = 1.0;
      const len = Math.sqrt(nx * nx + ny * ny + nz * nz) || 1.0;
      nx /= len;
      ny /= len;
      nz /= len;
      const idx = (y * w + x) * 4;
      data[idx] = clamp(Math.round((nx * 0.5 + 0.5) * 255), 0, 255);
      data[idx + 1] = clamp(Math.round((ny * 0.5 + 0.5) * 255), 0, 255);
      data[idx + 2] = clamp(Math.round((nz * 0.5 + 0.5) * 255), 0, 255);
      data[idx + 3] = 255;
    }
  }
  const tex = new THREE.DataTexture(data, w, h, THREE.RGBAFormat);
  tex.colorSpace = THREE.NoColorSpace;
  tex.wrapS = opts.wrapS ?? THREE.RepeatWrapping;
  tex.wrapT = opts.wrapT ?? THREE.RepeatWrapping;
  tex.magFilter = THREE.LinearFilter;
  tex.minFilter = THREE.LinearMipmapLinearFilter;
  tex.generateMipmaps = true;
  if (opts.anisotropy) tex.anisotropy = opts.anisotropy;
  if (opts.repeat) tex.repeat.set(opts.repeat[0], opts.repeat[1]);
  tex.needsUpdate = true;
  return tex;
}

function grayscaleToDataTexture(THREE, values, w, h, opts = {}) {
  const data = new Uint8Array(w * h * 4);
  for (let i = 0; i < w * h; i++) {
    const v = clamp(Math.round(values[i] * 255), 0, 255);
    const idx = i * 4;
    data[idx] = v;
    data[idx + 1] = v;
    data[idx + 2] = v;
    data[idx + 3] = 255;
  }
  const tex = new THREE.DataTexture(data, w, h, THREE.RGBAFormat);
  tex.colorSpace = THREE.NoColorSpace;
  tex.wrapS = opts.wrapS ?? THREE.RepeatWrapping;
  tex.wrapT = opts.wrapT ?? THREE.RepeatWrapping;
  tex.magFilter = THREE.LinearFilter;
  tex.minFilter = THREE.LinearMipmapLinearFilter;
  tex.generateMipmaps = true;
  if (opts.anisotropy) tex.anisotropy = opts.anisotropy;
  if (opts.repeat) tex.repeat.set(opts.repeat[0], opts.repeat[1]);
  tex.needsUpdate = true;
  return tex;
}

// ---------------------------------------------------------------------------
// 1. Procedural PBR Micro-Textures
// ---------------------------------------------------------------------------

/** Showcase Voron/Bambu X1C 0.20 mm FDM horizontal layer-line beads + satin crest roughness.
 * Tile covers exactly 64 layers * 0.20 mm = 12.8 mm vertically (repeat = [1, 1];
 * physical millimeter UVs are assigned per STL in raw print-bed space).
 */
function buildFdmTextures(THREE, maxAniso) {
  const w = 512;
  const h = 512;
  const rng = mulberry32(0x4e454352);
  const heights = new Float32Array(w * h);
  const rough = new Float32Array(w * h);

  const layers = 64; // 64 horizontal 0.20 mm beads across 512 px tile (12.8 mm)
  const rowJitter = new Float32Array(layers);
  const rowPhase = new Float32Array(layers);
  const rowRough = new Float32Array(layers);
  for (let l = 0; l < layers; l++) {
    // Tight dialed-in CoreXY uniformity — virtually zero sloppy layer shift
    rowJitter[l] = (rng() - 0.5) * 0.05; // ±0.025
    rowPhase[l] = rng() * Math.PI * 2;
    rowRough[l] = (rng() - 0.5) * 0.03;
  }

  for (let y = 0; y < h; y++) {
    const ly = (y / h) * layers;
    const lIdx = Math.floor(ly) % layers;
    const frac = ly - Math.floor(ly);
    // Authentic rounded-squished parabolic bead cross-section with crisp inter-layer valley crease
    const bead = Math.pow(Math.max(0, Math.sin(frac * Math.PI)), 0.42);
    const crest = Math.sin(frac * Math.PI);
    const j = rowJitter[lIdx];
    const ph = rowPhase[lIdx];
    const rr = rowRough[lIdx];

    for (let x = 0; x < w; x++) {
      const u = x / w;
      const microSheen =
        Math.sin(u * Math.PI * 2 * 4 + ph) * 0.012 +
        Math.sin(u * Math.PI * 2 * 13 + ph * 1.4) * 0.008;
      const grain = (rng() - 0.5) * 0.018;
      const idx = y * w + x;
      heights[idx] = clamp(bead * (0.97 + j) + microSheen + grain * 0.4, 0, 1.15);
      // Specular roughness contrast: crisp crease valley 0.66, lush satin bead crest 0.28
      rough[idx] = clamp(0.66 - crest * 0.38 + rr + microSheen * 0.25 + grain * 0.25, 0.26, 0.70);
    }
  }

  const repeat = [1.0, 1.0];
  return {
    fdmNormalMap: heightToNormalTexture(THREE, heights, w, h, 4.6, { anisotropy: maxAniso, repeat }),
    fdmRoughnessMap: grayscaleToDataTexture(THREE, rough, w, h, { anisotropy: maxAniso, repeat }),
  };
}

/** Longitudinal die-extrusion micro-grain strictly along V (y axis) for anodized 2040/2020 V-slots.
 * Zero transverse striping — matches ExtrudeGeometry wall UVs where V runs 0..lengthMm!
 */
function buildBrushedAluTextures(THREE, maxAniso) {
  const w = 512;
  const h = 512;
  const rng = mulberry32(0x414c554d);
  const heights = new Float32Array(w * h);
  const rough = new Float32Array(w * h);

  // Column-correlated continuous die-draw streaks along V (y)
  const colBase = new Float32Array(w);
  const colFine = new Float32Array(w);
  const colPhase = new Float32Array(w);
  for (let x = 0; x < w; x++) {
    colBase[x] = (rng() - 0.5) * 0.36 + Math.sin(x * 0.31) * 0.04;
    colFine[x] = (rng() - 0.5) * 0.20;
    colPhase[x] = rng() * Math.PI * 2;
  }

  for (let x = 0; x < w; x++) {
    const baseStreak = colBase[x];
    const fineStreak = colFine[x];
    const ph = colPhase[x];
    let walker = 0;
    for (let y = 0; y < h; y++) {
      walker = walker * 0.985 + (rng() - 0.5) * 0.03;
      const slowMod = Math.sin((y / h) * Math.PI * 2 + ph) * 0.018;
      const hVal = 0.5 + baseStreak + fineStreak * 0.5 + walker * 1.4 + slowMod;
      const idx = y * w + x;
      heights[idx] = clamp(hVal, 0, 1);
      // Satin anodized metal roughness tightly centered around 0.21..0.28
      rough[idx] = clamp(0.245 + baseStreak * 0.08 + walker * 0.06 + (rng() - 0.5) * 0.012, 0.20, 0.29);
    }
  }

  return {
    brushedAluNormalMap: heightToNormalTexture(THREE, heights, w, h, 0.75, { anisotropy: maxAniso }),
    brushedAluRoughnessMap: grayscaleToDataTexture(THREE, rough, w, h, { anisotropy: maxAniso }),
  };
}

/**
 * Authentic Gates-spec 6mm GT2 toothed belt PBR texture set (1024x256, 64.0 mm U-repeat,
 * 32 teeth @ 2.0 mm pitch) with 3 crisp UV V-bands:
 *   - V in [0.00..0.48]: tan/copper woven nylon 2 mm GT2 teeth (#9e6e3e crests / #2a1e14 valleys)
 *   - V in [0.48..0.56]: cut neoprene sidewall edge with braided fiberglass tension cords (#dfbe84)
 *   - V in [0.56..1.00]: satin-matte black neoprene outer back (#1b1e23) with crisp white/amber
 *     Gates-style markings ("GATES GT2 • 6MM", ">>>", timing ticks)
 */
function buildGt2BeltTextures(THREE, maxAniso) {
  const w = 1024;
  const h = 256;
  const rng = mulberry32(0x47543242);
  const heights = new Float32Array(w * h);
  const bump = new Float32Array(w * h);
  const rough = new Float32Array(w * h);

  const albedo = createCanvas(w, h);
  const ctx = albedo.getContext("2d");
  const imgData = ctx.createImageData(w, h);
  const px = imgData.data;

  const teeth = 32; // 32 GT2 teeth @ 2.0 mm pitch = 64.0 mm per U tile

  // Note on UV V orientation in Three.js:
  //   - DataTexture (normal/bump/roughness) has flipY=false -> row y maps to V = (y + 0.5) / h
  //   - CanvasTexture (albedo) has flipY=true -> canvas row cy = h - 1 - y maps to the exact same V!
  for (let y = 0; y < h; y++) {
    const v = (y + 0.5) / h;
    const cy = h - 1 - y;

    if (v < 0.48) {
      // --- Band 1: Inner Toothed Face (tan/copper woven nylon facing) ---
      const bandT = v / 0.48;
      // Softly neutralize height within 2px of band borders to prevent normal seam bleed
      const borderFade = smoothstep(0.0, 0.03, bandT) * smoothstep(1.0, 0.97, bandT);
      const weaveY = Math.sin(bandT * Math.PI * 2 * 26);

      for (let x = 0; x < w; x++) {
        const u = (x + 0.5) / w;
        const phase = (u * teeth) % 1.0;
        const dist = Math.abs(phase - 0.5);
        // Rounded trapezoidal GT2 tooth profile (0 = valley, 1 = crest)
        const tooth = smoothstep(0.32, 0.14, dist);
        const crown = smoothstep(0.18, 0.0, dist);
        const weaveX = Math.sin(u * Math.PI * 2 * 160 + bandT * 10.0);
        const fabricWeave = weaveX * weaveY * 0.5 + Math.sin(u * Math.PI * 2 * 96) * 0.25;
        const grain = (rng() - 0.5) * 0.04;

        // #2a1e14 (42, 30, 20) valleys -> #9e6e3e (158, 110, 62) crests + warm woven highlights
        const r = clamp(Math.round(42 + tooth * 116 + crown * 14 + fabricWeave * 10 + grain * 24), 18, 210);
        const g = clamp(Math.round(30 + tooth * 80 + crown * 10 + fabricWeave * 8 + grain * 18), 14, 165);
        const b = clamp(Math.round(20 + tooth * 42 + crown * 6 + fabricWeave * 5 + grain * 12), 10, 110);

        const cIdx = (cy * w + x) * 4;
        px[cIdx] = r;
        px[cIdx + 1] = g;
        px[cIdx + 2] = b;
        px[cIdx + 3] = 255;

        const dIdx = y * w + x;
        const hVal = clamp(0.10 + (tooth * 0.80 + fabricWeave * 0.035) * borderFade + grain * 0.35, 0, 1);
        heights[dIdx] = hVal;
        bump[dIdx] = hVal;
        rough[dIdx] = clamp(0.88 - tooth * 0.20 - crown * 0.04 + grain * 0.25, 0.58, 0.94);
      }
    } else if (v < 0.56) {
      // --- Band 2: Cut Neoprene Sidewall Edge + Braided Fiberglass/Aramid Tension Cords ---
      const bandT = (v - 0.48) / 0.08; // 0 = near teeth, 1 = near outer back
      // Two crisp tight parallel braided tension cord strands centered at bandT ~ 0.46 and 0.64
      const cord1 = Math.exp(-Math.pow((bandT - 0.44) / 0.11, 2));
      const cord2 = Math.exp(-Math.pow((bandT - 0.64) / 0.10, 2));
      const cordBand = clamp(cord1 + cord2 * 0.85, 0, 1);

      for (let x = 0; x < w; x++) {
        const u = (x + 0.5) / w;
        // Braided tension cord dashes every ~1.0 mm with slight twist stagger between strands
        const dash1 = smoothstep(0.15, 0.65, Math.sin(u * Math.PI * 2 * 64 + bandT * 4.5) * 0.5 + 0.5);
        const dash2 = smoothstep(0.18, 0.68, Math.sin(u * Math.PI * 2 * 64 + Math.PI + bandT * 4.5) * 0.5 + 0.5);
        const cordMask = clamp(cord1 * (0.42 + 0.58 * dash1) + cord2 * 0.85 * (0.38 + 0.62 * dash2), 0, 1);

        // Subtle dark rubber tooth-root scallops along bottom edge of sidewall
        const toothPhase = (u * teeth) % 1.0;
        const toothEdge = smoothstep(0.30, 0.16, Math.abs(toothPhase - 0.5));
        const lowerTint = bandT < 0.22 ? (1.0 - bandT / 0.22) * toothEdge * 0.35 : 0.0;
        const grain = (rng() - 0.5) * 0.05;

        // Cut neoprene #1a1d22 (26, 29, 34) -> braided fiberglass/aramid #dfbe84 (223, 190, 132)
        const baseR = 26 + lowerTint * 52;
        const baseG = 29 + lowerTint * 34;
        const baseB = 34 + lowerTint * 16;
        const r = clamp(Math.round(baseR + (223 - baseR) * cordMask + grain * 18), 16, 240);
        const g = clamp(Math.round(baseG + (190 - baseG) * cordMask + grain * 16), 18, 212);
        const b = clamp(Math.round(baseB + (132 - baseB) * cordMask + grain * 14), 20, 160);

        const cIdx = (cy * w + x) * 4;
        px[cIdx] = r;
        px[cIdx + 1] = g;
        px[cIdx + 2] = b;
        px[cIdx + 3] = 255;

        const dIdx = y * w + x;
        const hVal = clamp(0.42 + cordMask * 0.26 + grain * 0.4, 0, 1);
        heights[dIdx] = hVal;
        bump[dIdx] = hVal;
        rough[dIdx] = clamp(0.84 - cordMask * 0.26 + grain * 0.2, 0.50, 0.92);
      }
    } else {
      // --- Band 3: Satin-Matte Black Neoprene Outer Back (#1b1e23) ---
      const bandT = (v - 0.56) / 0.44;
      const ribY = Math.sin(bandT * Math.PI * 2 * 14) * 0.025;
      for (let x = 0; x < w; x++) {
        const u = (x + 0.5) / w;
        const fineGrain = Math.sin(u * Math.PI * 2 * 128 + bandT * 18.0) * 0.018;
        const grain = (rng() - 0.5) * 0.045;
        const delta = (ribY + fineGrain + grain) * 28;

        const cIdx = (cy * w + x) * 4;
        px[cIdx] = clamp(Math.round(27 + delta), 18, 44);
        px[cIdx + 1] = clamp(Math.round(30 + delta), 20, 48);
        px[cIdx + 2] = clamp(Math.round(35 + delta), 24, 54);
        px[cIdx + 3] = 255;

        const dIdx = y * w + x;
        const hVal = clamp(0.48 + ribY * 0.8 + fineGrain + grain * 0.35, 0, 1);
        heights[dIdx] = hVal;
        bump[dIdx] = hVal;
        rough[dIdx] = clamp(0.76 + grain * 0.28 - ribY * 0.4, 0.68, 0.86);
      }
    }
  }

  ctx.putImageData(imgData, 0, 0);

  // --- Overlay Crisp Repeating Gates-Style White/Amber Markings on Outer Back (V in [0.58..0.98]) ---
  // Canvas Y for V in [0.58..0.98] is cy in [5..107] (center cy = 56).
  ctx.save();
  ctx.beginPath();
  ctx.rect(0, 4, w, 104);
  ctx.clip();

  // Crisp edge timing ruler ticks every 8 mm (128 px), major ticks every 32 mm (512 px)
  for (let i = 0; i < 8; i++) {
    const tx = 16 + i * 128;
    const isMajor = i % 4 === 0;
    const isHalf = i % 2 === 0;
    ctx.fillStyle = isMajor ? "#f2a93b" : "rgba(232, 240, 248, 0.82)";
    const tickH = isMajor ? 14 : isHalf ? 10 : 7;
    const tickW = isMajor ? 5 : 3;
    // Upper edge ticks (near V=0.95) & lower edge ticks (near V=0.61)
    ctx.fillRect(tx - tickW * 0.5, 10, tickW, tickH);
    ctx.fillRect(tx - tickW * 0.5, 102 - tickH, tickW, tickH);
  }

  // Primary bold white Gates stencil + amber directional chevrons + spec code
  ctx.textBaseline = "middle";
  ctx.textAlign = "left";
  ctx.fillStyle = "#eef3f8";
  ctx.font = "900 38px 'Cascadia Code', Consolas, 'Arial Black', sans-serif";
  ctx.fillText("GATES GT2", 34, 57);

  // Amber bullet + "6MM"
  ctx.fillStyle = "#f2a93b";
  ctx.beginPath();
  ctx.arc(286, 57, 6.5, 0, Math.PI * 2);
  ctx.fill();

  ctx.fillStyle = "#eef3f8";
  ctx.font = "900 36px 'Cascadia Code', Consolas, 'Arial Black', sans-serif";
  ctx.fillText("6MM", 306, 57);

  // Crisp amber directional chevrons ">>>"
  ctx.fillStyle = "#f5a623";
  ctx.font = "900 42px 'Cascadia Code', Consolas, 'Arial Black', sans-serif";
  ctx.fillText(">>>", 420, 56);

  // Second half of 64 mm tile: crisp secondary marking + timing code so short spans stay legible
  ctx.fillStyle = "#dce6f0";
  ctx.font = "800 32px 'Cascadia Code', Consolas, sans-serif";
  ctx.fillText("POWERGRIP 2MR", 538, 57);

  // Amber chevron pair + crisp white index bar near end of tile
  ctx.fillStyle = "#f5a623";
  ctx.font = "900 40px 'Cascadia Code', Consolas, 'Arial Black', sans-serif";
  ctx.fillText(">>>", 872, 56);

  ctx.fillStyle = "#eef3f8";
  ctx.fillRect(986, 28, 12, 58);

  ctx.restore();

  // Synchronize painted-ink roughness & subtle micro-relief on outer back from rendered markings
  const backRows = 112; // cy in [0..111] -> V in [0.5625..1.0]
  const stamped = ctx.getImageData(0, 0, w, backRows).data;
  for (let cy = 0; cy < backRows; cy++) {
    const y = h - 1 - cy;
    for (let x = 0; x < w; x++) {
      const idx4 = (cy * w + x) * 4;
      const luma = (stamped[idx4] * 0.3 + stamped[idx4 + 1] * 0.59 + stamped[idx4 + 2] * 0.11) / 255.0;
      if (luma > 0.28) {
        const inkStrength = smoothstep(0.28, 0.62, luma);
        const dIdx = y * w + x;
        rough[dIdx] = clamp(rough[dIdx] * (1.0 - inkStrength) + 0.46 * inkStrength, 0.40, 0.86);
        const hInk = clamp(heights[dIdx] + inkStrength * 0.05, 0, 1);
        heights[dIdx] = hInk;
        bump[dIdx] = hInk;
      }
    }
  }

  const gt2BeltMap = new THREE.CanvasTexture(albedo);
  gt2BeltMap.colorSpace = THREE.SRGBColorSpace;
  gt2BeltMap.wrapS = THREE.RepeatWrapping;
  gt2BeltMap.wrapT = THREE.RepeatWrapping;
  gt2BeltMap.anisotropy = maxAniso;
  gt2BeltMap.needsUpdate = true;

  return {
    gt2BeltMap,
    gt2BeltRoughnessMap: grayscaleToDataTexture(THREE, rough, w, h, { anisotropy: maxAniso }),
    gt2BeltNormalMap: heightToNormalTexture(THREE, heights, w, h, 4.6, { anisotropy: maxAniso }),
    gt2BeltBumpMap: grayscaleToDataTexture(THREE, bump, w, h, { anisotropy: maxAniso }),
  };
}

/** 1024x1024 Dark TH3D green/charcoal ESD soldering workbench mat + 10mm metric grid. */
function buildEsdMatTextures(THREE, maxAniso) {
  const size = 1024;
  const rng = mulberry32(0x45534430);
  const albedo = createCanvas(size, size);
  const ctx = albedo.getContext("2d");

  const roughCanvas = createCanvas(size, size);
  const rctx = roughCanvas.getContext("2d");

  // Base anti-static matte dark TH3D forest-charcoal rubber
  const grad = ctx.createRadialGradient(size * 0.5, size * 0.48, 80, size * 0.5, size * 0.5, size * 0.72);
  grad.addColorStop(0, "#192d25");
  grad.addColorStop(0.65, "#14241e");
  grad.addColorStop(1, "#0f1b17");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, size, size);

  // Roughness base (~0.82 matte ESD rubber -> rgb ~209)
  rctx.fillStyle = "rgb(212,212,212)";
  rctx.fillRect(0, 0, size, size);

  // Subtle rubber speckle + soldering wear scuffs
  for (let i = 0; i < 6500; i++) {
    const px = rng() * size;
    const py = rng() * size;
    const r = 0.7 + rng() * 1.6;
    const light = rng() > 0.5;
    ctx.fillStyle = light ? "rgba(74, 118, 96, 0.045)" : "rgba(6, 10, 9, 0.08)";
    ctx.fillRect(px, py, r, r);
  }
  for (let i = 0; i < 18; i++) {
    const sx = size * (0.14 + rng() * 0.72);
    const sy = size * (0.16 + rng() * 0.68);
    const sr = 28 + rng() * 76;
    const g = ctx.createRadialGradient(sx, sy, 2, sx, sy, sr);
    g.addColorStop(0, rng() > 0.4 ? "rgba(8, 12, 11, 0.16)" : "rgba(95, 112, 82, 0.05)");
    g.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.arc(sx, sy, sr, 0, Math.PI * 2);
    ctx.fill();

    // Slightly smoother burnished wear patches on roughness map
    const rg = rctx.createRadialGradient(sx, sy, 2, sx, sy, sr);
    rg.addColorStop(0, "rgba(165,165,165,0.45)");
    rg.addColorStop(1, "rgba(165,165,165,0)");
    rctx.fillStyle = rg;
    rctx.beginPath();
    rctx.arc(sx, sy, sr, 0, Math.PI * 2);
    rctx.fill();
  }

  // Border inset frame (representing 960mm x 700mm mat area)
  const pad = 34;
  ctx.strokeStyle = "rgba(88, 168, 124, 0.48)";
  ctx.lineWidth = 3;
  ctx.strokeRect(pad, pad, size - pad * 2, size - pad * 2);

  // Inner 10mm technical metric grid (90x90 cells across active border or proportional)
  const cells = 96; // 960 mm / 10 mm
  const span = size - pad * 2;
  const step = span / cells;

  for (let i = 0; i <= cells; i++) {
    const p = pad + i * step;
    const isMajor = i % 10 === 0;
    const isMid = i % 5 === 0;
    if (isMajor) {
      ctx.strokeStyle = "rgba(96, 198, 138, 0.42)";
      ctx.lineWidth = 1.6;
      rctx.strokeStyle = "rgba(155,155,155,0.45)";
      rctx.lineWidth = 1.6;
    } else if (isMid) {
      ctx.strokeStyle = "rgba(74, 152, 110, 0.25)";
      ctx.lineWidth = 1.0;
      rctx.strokeStyle = "rgba(175,175,175,0.22)";
      rctx.lineWidth = 1.0;
    } else {
      ctx.strokeStyle = "rgba(62, 126, 92, 0.14)";
      ctx.lineWidth = 0.7;
      rctx.strokeStyle = "rgba(190,190,190,0.08)";
      rctx.lineWidth = 0.7;
    }
    ctx.beginPath();
    ctx.moveTo(p, pad);
    ctx.lineTo(p, size - pad);
    ctx.stroke();

    ctx.beginPath();
    ctx.moveTo(pad, p);
    ctx.lineTo(size - pad, p);
    ctx.stroke();

    if (isMajor) {
      rctx.beginPath();
      rctx.moveTo(p, pad);
      rctx.lineTo(p, size - pad);
      rctx.stroke();
      rctx.beginPath();
      rctx.moveTo(pad, p);
      rctx.lineTo(size - pad, p);
      rctx.stroke();
    }
  }

  // Ruler tick numerals along front edge (bottom of canvas maps to front +D/-D depending on UV)
  ctx.fillStyle = "rgba(130, 214, 162, 0.56)";
  ctx.font = "bold 13px 'Cascadia Code', Consolas, monospace";
  ctx.textAlign = "center";
  for (let i = 0; i <= cells; i += 10) {
    const p = pad + i * step;
    const mm = i * 10;
    ctx.fillText(String(mm), p, size - pad + 18);
    ctx.fillText(String(mm), p, pad - 10);
  }

  // Technical stencil markings
  ctx.textAlign = "left";
  ctx.fillStyle = "rgba(134, 240, 168, 0.55)";
  ctx.font = "bold 20px 'Cascadia Code', Consolas, monospace";
  ctx.fillText("NECROCLAW // TH3D STUDIO ESD-SAFE WORKBENCH", pad + 18, size - pad - 24);

  ctx.fillStyle = "rgba(255, 190, 82, 0.48)";
  ctx.font = "bold 13px 'Cascadia Code', Consolas, monospace";
  ctx.fillText("10mm METRIC GRID  •  SURFACE RESISTANCE 10⁶–10⁹ Ω  •  SILICONE HEAT-SAFE 450°C", pad + 18, size - pad - 48);

  // Subtle corner ESD ground snap icon
  const gx = pad + 34;
  const gy = pad + 34;
  ctx.strokeStyle = "rgba(255, 190, 82, 0.58)";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.arc(gx, gy, 16, 0, Math.PI * 2);
  ctx.stroke();
  ctx.fillStyle = "rgba(198, 182, 128, 0.52)";
  ctx.beginPath();
  ctx.arc(gx, gy, 6.5, 0, Math.PI * 2);
  ctx.fill();
  ctx.textAlign = "left";
  ctx.font = "bold 11px 'Cascadia Code', Consolas, monospace";
  ctx.fillStyle = "rgba(255, 190, 82, 0.55)";
  ctx.fillText("ESD GND", gx + 24, gy + 4);

  // Stenciled caliper / screw tray guide outlines along right side (outside machine footprint)
  ctx.strokeStyle = "rgba(96, 198, 138, 0.34)";
  ctx.lineWidth = 1.4;
  ctx.setLineDash([6, 4]);
  ctx.strokeRect(size - pad - 150, pad + 32, 130, 84);
  ctx.setLineDash([]);
  ctx.fillStyle = "rgba(130, 214, 162, 0.45)";
  ctx.fillText("M3/M5 PARTS", size - pad - 134, pad + 52);

  // Subtle top-right logo watermark
  ctx.textAlign = "right";
  ctx.fillStyle = "rgba(57, 255, 106, 0.24)";
  ctx.font = "bold 28px 'Cascadia Code', Consolas, monospace";
  ctx.fillText("TH3D UNDEAD LAB", size - pad - 18, pad + 180);

  const esdMatMap = new THREE.CanvasTexture(albedo);
  esdMatMap.colorSpace = THREE.SRGBColorSpace;
  esdMatMap.anisotropy = maxAniso;
  esdMatMap.needsUpdate = true;

  const esdMatRoughnessMap = new THREE.CanvasTexture(roughCanvas);
  esdMatRoughnessMap.colorSpace = THREE.NoColorSpace;
  esdMatRoughnessMap.anisotropy = maxAniso;
  esdMatRoughnessMap.needsUpdate = true;

  return { esdMatMap, esdMatRoughnessMap };
}

/** Realistic EZBoard V2 & ESP32 PCB texture (matte black/forest mask + ENIG gold traces). */
function buildPcbTexture(THREE, maxAniso) {
  const w = 1024;
  const h = 512;
  const rng = mulberry32(0x455a4232);
  const c = createCanvas(w, h);
  const ctx = c.getContext("2d");

  // Matte forest-black solder mask
  ctx.fillStyle = "#0e1b14";
  ctx.fillRect(0, 0, w, h);

  // Subtle woven FR-4 fiberglass shimmer under mask
  ctx.strokeStyle = "rgba(28, 56, 40, 0.22)";
  ctx.lineWidth = 1;
  for (let x = 0; x < w; x += 6) {
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, h);
    ctx.stroke();
  }
  for (let y = 0; y < h; y += 6) {
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(w, y);
    ctx.stroke();
  }

  // Copper/dark-green routed internal traces
  ctx.lineWidth = 2.2;
  for (let i = 0; i < 95; i++) {
    ctx.strokeStyle = i % 5 === 0 ? "rgba(182, 148, 64, 0.50)" : "rgba(42, 92, 62, 0.65)";
    let x = 60 + Math.floor(rng() * 880);
    let y = 36 + Math.floor(rng() * 440);
    ctx.beginPath();
    ctx.moveTo(x, y);
    const segs = 2 + Math.floor(rng() * 4);
    for (let s = 0; s < segs; s++) {
      const dir = Math.floor(rng() * 4);
      const len = 18 + rng() * 90;
      if (dir === 0) x += len;
      else if (dir === 1) { x += len * 0.7; y += len * 0.7; }
      else if (dir === 2) y -= len;
      else { x -= len * 0.7; y += len * 0.7; }
      ctx.lineTo(clamp(x, 24, w - 24), clamp(y, 24, h - 24));
    }
    ctx.stroke();
  }

  // Gold ENIG mounting holes
  for (const [hx, hy] of [[34, 34], [w - 34, 34], [34, h - 34], [w - 34, h - 34]]) {
    ctx.fillStyle = "#c9a44a";
    ctx.beginPath();
    ctx.arc(hx, hy, 18, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#080c0a";
    ctx.beginPath();
    ctx.arc(hx, hy, 10, 0, Math.PI * 2);
    ctx.fill();
  }

  // 4x TMC2209 Driver Zones with aluminum heatsink visuals & pin rows
  const drivers = [
    { x: 140, label: "X-DRV" },
    { x: 270, label: "Y-DRV" },
    { x: 400, label: "Z-DRV" },
    { x: 530, label: "E0-DRV" },
  ];
  for (const drv of drivers) {
    // Silkscreen box
    ctx.strokeStyle = "rgba(232, 242, 236, 0.65)";
    ctx.lineWidth = 1.6;
    ctx.strokeRect(drv.x, 82, 102, 128);
    // Silver heatsink pad
    ctx.fillStyle = "#181d20";
    ctx.fillRect(drv.x + 12, 98, 78, 78);
    ctx.fillStyle = "#9aa6ad";
    for (let f = 0; f < 6; f++) {
      ctx.fillRect(drv.x + 16 + f * 12, 104, 7, 66);
    }
    ctx.fillStyle = "#e8f2ec";
    ctx.font = "bold 12px 'Cascadia Code', Consolas, monospace";
    ctx.textAlign = "center";
    ctx.fillText(drv.label, drv.x + 51, 198);
    // Gold JST stepper header pins above driver
    for (let p = 0; p < 4; p++) {
      ctx.fillStyle = "#d4b054";
      ctx.beginPath();
      ctx.arc(drv.x + 24 + p * 18, 56, 5.2, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  // Main MCU LQFP-64 package
  const mx = 290;
  const my = 278;
  ctx.fillStyle = "#1a1f22";
  ctx.fillRect(mx, my, 126, 126);
  ctx.fillStyle = "#cfd6d9";
  for (let i = 0; i < 16; i++) {
    const off = 8 + i * 7;
    ctx.fillRect(mx + off, my - 7, 3, 7);
    ctx.fillRect(mx + off, my + 126, 3, 7);
    ctx.fillRect(mx - 7, my + off, 7, 3);
    ctx.fillRect(mx + 126, my + off, 7, 3);
  }
  ctx.fillStyle = "#7c888f";
  ctx.font = "bold 13px 'Cascadia Code', Consolas, monospace";
  ctx.textAlign = "center";
  ctx.fillText("STM32F4", mx + 63, my + 56);
  ctx.fillText("TH3D V2", mx + 63, my + 76);

  // ESP32-WROOM-32 RF shield block on right
  ctx.fillStyle = "#b7c2c8";
  ctx.fillRect(720, 118, 178, 168);
  ctx.fillStyle = "#8a959c";
  ctx.strokeStyle = "#626d73";
  ctx.lineWidth = 2;
  ctx.strokeRect(728, 126, 162, 152);
  ctx.fillStyle = "#2b3236";
  ctx.font = "bold 15px 'Cascadia Code', Consolas, monospace";
  ctx.textAlign = "center";
  ctx.fillText("ESP32-WROOM-32", 809, 198);
  ctx.font = "bold 11px 'Cascadia Code', Consolas, monospace";
  ctx.fillText("2.4GHz WiFi / BT", 809, 218);
  // PCB meander antenna area
  ctx.fillStyle = "#0a140f";
  ctx.fillRect(720, 68, 178, 48);
  ctx.strokeStyle = "#d4b054";
  ctx.lineWidth = 3.2;
  ctx.beginPath();
  for (let a = 0; a < 5; a++) {
    const ax = 738 + a * 30;
    ctx.moveTo(ax, 108);
    ctx.lineTo(ax, 78);
    ctx.lineTo(ax + 15, 78);
    ctx.lineTo(ax + 15, 108);
  }
  ctx.stroke();

  // DC-DC Buck Inductor + Electrolitic cap silhouettes
  ctx.fillStyle = "#25292d";
  ctx.fillRect(68, 286, 68, 68);
  ctx.fillStyle = "#a3adb3";
  ctx.font = "bold 13px 'Cascadia Code', Consolas, monospace";
  ctx.fillText("4R7", 102, 326);
  ctx.fillStyle = "#1f2b36";
  ctx.beginPath();
  ctx.arc(102, 412, 26, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = "#c8d2d8";
  ctx.beginPath();
  ctx.arc(102, 412, 20, 0, Math.PI * 2);
  ctx.fill();

  // Gold header strip along bottom
  for (let p = 0; p < 18; p++) {
    const px = 472 + p * 22;
    ctx.fillStyle = "#d9b458";
    ctx.fillRect(px, 444, 12, 12);
    ctx.fillStyle = "#090f0c";
    ctx.fillRect(px + 3, 447, 6, 6);
  }

  // White silkscreen branding & callouts
  ctx.textAlign = "left";
  ctx.fillStyle = "#eef6f0";
  ctx.font = "bold 24px 'Cascadia Code', Consolas, monospace";
  ctx.fillText("TH3D EZBOARD V2.0", 472, 322);
  ctx.fillStyle = "#79f09f";
  ctx.font = "bold 16px 'Cascadia Code', Consolas, monospace";
  ctx.fillText("NECROCLAW ARCADE REV-B", 472, 350);
  ctx.fillStyle = "#f2c155";
  ctx.font = "bold 13px 'Cascadia Code', Consolas, monospace";
  ctx.fillText("24V DC IN  •  TMC2209 SILENT  •  EXP1/EXP2", 472, 378);

  const pcbTexture = new THREE.CanvasTexture(c);
  pcbTexture.colorSpace = THREE.SRGBColorSpace;
  pcbTexture.anisotropy = maxAniso;
  pcbTexture.needsUpdate = true;
  return pcbTexture;
}

/** Subtle dark carbon twill texture for studio cyclorama & sleek trim. */
function buildCarbonTextures(THREE, maxAniso) {
  const size = 256;
  const c = createCanvas(size, size);
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#101418";
  ctx.fillRect(0, 0, size, size);

  const cell = 16;
  for (let y = 0; y < size; y += cell) {
    for (let x = 0; x < size; x += cell) {
      const parity = ((x / cell) + (y / cell)) % 2 === 0;
      const g = ctx.createLinearGradient(x, y, x + cell, y + cell);
      if (parity) {
        g.addColorStop(0, "#151a1f");
        g.addColorStop(0.5, "#1e252c");
        g.addColorStop(1, "#0f1317");
      } else {
        g.addColorStop(0, "#0e1115");
        g.addColorStop(0.5, "#171c22");
        g.addColorStop(1, "#12161b");
      }
      ctx.fillStyle = g;
      ctx.fillRect(x, y, cell, cell);
    }
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(16, 12);
  tex.anisotropy = maxAniso;
  tex.needsUpdate = true;
  return tex;
}

/** Back-wall glowing neon plaque canvas texture for the Maker Garage. */
function buildNeonSignTexture(THREE, maxAniso) {
  const w = 1024;
  const h = 384;
  const c = createCanvas(w, h);
  const ctx = c.getContext("2d");

  // Dark brushed anodized sign backing
  ctx.fillStyle = "#0b0e11";
  ctx.fillRect(0, 0, w, h);

  // Subtle horizontal brushed lines
  ctx.fillStyle = "rgba(255,255,255,0.018)";
  for (let y = 0; y < h; y += 3) {
    ctx.fillRect(0, y, w, 1);
  }

  // Soft neon halo bleed behind lettering
  const gGreen = ctx.createRadialGradient(w * 0.5, h * 0.42, 40, w * 0.5, h * 0.42, 420);
  gGreen.addColorStop(0, "rgba(57, 255, 106, 0.42)");
  gGreen.addColorStop(0.45, "rgba(28, 190, 74, 0.14)");
  gGreen.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = gGreen;
  ctx.fillRect(0, 0, w, h);

  const gAmber = ctx.createRadialGradient(w * 0.5, h * 0.78, 12, w * 0.5, h * 0.78, 290);
  gAmber.addColorStop(0, "rgba(255, 118, 42, 0.42)");
  gAmber.addColorStop(0.55, "rgba(255, 58, 72, 0.14)");
  gAmber.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = gAmber;
  ctx.fillRect(0, 0, w, h);

  // Outer frame border
  ctx.strokeStyle = "rgba(57, 255, 106, 0.65)";
  ctx.lineWidth = 6;
  ctx.strokeRect(18, 18, w - 36, h - 36);
  ctx.strokeStyle = "rgba(255, 62, 84, 0.55)";
  ctx.lineWidth = 2;
  ctx.strokeRect(28, 28, w - 56, h - 56);

  // Toxic green NECROCLAW neon lettering
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.shadowColor = "#39ff6a";
  ctx.shadowBlur = 32;
  ctx.fillStyle = "#c9ffd6";
  ctx.font = "900 124px 'Cascadia Code', Consolas, 'Arial Black', sans-serif";
  ctx.fillText("NECROCLAW", w * 0.5, h * 0.44);

  // Extra crisp white-green core stroke
  ctx.shadowBlur = 12;
  ctx.fillStyle = "#e8ffed";
  ctx.fillText("NECROCLAW", w * 0.5, h * 0.44);

  // TH3D Amber/Crimson subtitle
  ctx.shadowColor = "#ff5b2e";
  ctx.shadowBlur = 22;
  ctx.fillStyle = "#ffd6a0";
  ctx.font = "800 44px 'Cascadia Code', Consolas, sans-serif";
  ctx.fillText("TH3D UNDEAD MAKER GARAGE", w * 0.5, h * 0.77);

  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = maxAniso;
  tex.needsUpdate = true;
  return tex;
}

/** Digital caliper small LCD display texture. */
function buildCaliperLcdTexture(THREE) {
  const c = createCanvas(256, 96);
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#8a9984";
  ctx.fillRect(0, 0, 256, 96);
  ctx.strokeStyle = "#222923";
  ctx.lineWidth = 6;
  ctx.strokeRect(3, 3, 250, 90);
  ctx.fillStyle = "#161d17";
  ctx.font = "bold 56px 'Cascadia Code', Consolas, monospace";
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  ctx.fillText("20.00", 214, 52);
  ctx.font = "bold 18px 'Cascadia Code', Consolas, monospace";
  ctx.fillText("mm", 246, 64);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  return tex;
}

/** 1024x1024 laminated hard-maple / golden-oak butcher-block workbench top (albedo + normal + roughness). */
function buildButcherBlockTextures(THREE, maxAniso) {
  const size = 1024;
  const rng = mulberry32(0x42555443);
  const albedo = createCanvas(size, size);
  const ctx = albedo.getContext("2d");
  const heights = new Float32Array(size * size);
  const rough = new Float32Array(size * size);

  const staves = 14;
  const staveH = size / staves;

  for (let s = 0; s < staves; s++) {
    const y0 = Math.round(s * staveH);
    const y1 = Math.round((s + 1) * staveH);
    // Warm honey/amber/golden-oak stave-to-stave natural variation
    const tone = (rng() - 0.5) * 30;
    const baseR = clamp(152 + tone + (rng() - 0.5) * 14, 114, 186);
    const baseG = clamp(106 + tone * 0.72 + (rng() - 0.5) * 10, 74, 138);
    const baseB = clamp(62 + tone * 0.44 + (rng() - 0.5) * 8, 42, 88);
    const phase = rng() * Math.PI * 2;
    const ringFreq = 0.08 + rng() * 0.07;
    const fingerJointX = rng() > 0.42 ? Math.floor(size * (0.2 + rng() * 0.6)) : -999;

    // Optional small knot per stave
    const hasKnot = rng() > 0.72;
    const knotX = hasKnot ? size * (0.12 + rng() * 0.76) : -999;
    const knotY = hasKnot ? y0 + staveH * (0.25 + rng() * 0.5) : -999;
    const knotR = 7 + rng() * 9;

    for (let y = y0; y < y1 && y < size; y++) {
      const localY = y - y0;
      const seamDist = Math.min(localY, y1 - 1 - y);
      const seam = seamDist < 1.5 ? -0.45 : seamDist < 3 ? -0.14 : 0.0;
      for (let x = 0; x < size; x++) {
        const rightSide = fingerJointX > 0 && x > fingerJointX;
        const tShift = rightSide ? 11.0 : 0.0;
        const ph = rightSide ? phase + 1.9 : phase;
        const fjSeam = fingerJointX > 0 && Math.abs(x - fingerJointX) < 1.6 ? -0.35 : 0.0;

        let dxK = (x - knotX) * 0.45;
        let dyK = (y - knotY);
        const dKnot = Math.hypot(dxK, dyK);
        const knotPull = hasKnot ? Math.exp(-(dKnot * dKnot) / (knotR * knotR * 12)) * 9.0 : 0.0;
        const knotDark = hasKnot ? Math.exp(-(dKnot * dKnot) / (knotR * knotR * 1.15)) : 0.0;

        const wv = Math.sin(x * 0.008 + ph) * 6.5 + Math.sin(x * 0.021 + ph * 1.7) * 2.2;
        const rings = Math.sin((localY + wv + knotPull) * ringFreq * Math.PI) * 0.5 + 0.5;
        const earlyLate = smoothstep(0.18, 0.85, rings);
        const pores = (Math.sin(x * 0.14 + localY * 1.9 + ph) > 0.86 ? -0.12 : 0.0) + (rng() - 0.5) * 0.04;
        const shade = (earlyLate - 0.5) * 28 + pores * 34 - knotDark * 66 + tShift + (seam + fjSeam) * 42;

        const idx = y * size + x;
        heights[idx] = clamp(0.55 + (earlyLate - 0.5) * 0.18 + pores * 0.25 + seam * 0.55 + fjSeam * 0.4 - knotDark * 0.25, 0, 1);
        // Satin polyurethane varnish (0.28..0.48), slightly duller inside grain pores & seams
        rough[idx] = clamp(0.35 - earlyLate * 0.05 - pores * 0.35 + (seam < 0 ? 0.14 : 0) + knotDark * 0.12 + (rng() - 0.5) * 0.02, 0.26, 0.56);

        ctx.fillStyle = `rgb(${clamp(Math.round(baseR + shade), 24, 218)},${clamp(Math.round(baseG + shade * 0.78), 18, 174)},${clamp(Math.round(baseB + shade * 0.56), 12, 128)})`;
        ctx.fillRect(x, y, 1, 1);
      }
    }
  }

  // Subtle authentic workshop wear scratches across clearcoat
  ctx.strokeStyle = "rgba(235, 204, 160, 0.09)";
  for (let i = 0; i < 42; i++) {
    const sx = rng() * size;
    const sy = rng() * size;
    const ang = (rng() - 0.5) * 1.4;
    const len = 30 + rng() * 140;
    ctx.lineWidth = 0.8 + rng() * 1.1;
    ctx.beginPath();
    ctx.moveTo(sx, sy);
    ctx.lineTo(sx + Math.cos(ang) * len, sy + Math.sin(ang) * len);
    ctx.stroke();
  }

  const butcherBlockMap = new THREE.CanvasTexture(albedo);
  butcherBlockMap.colorSpace = THREE.SRGBColorSpace;
  butcherBlockMap.wrapS = THREE.RepeatWrapping;
  butcherBlockMap.wrapT = THREE.RepeatWrapping;
  butcherBlockMap.anisotropy = maxAniso;
  butcherBlockMap.needsUpdate = true;

  return {
    butcherBlockMap,
    butcherBlockNormalMap: heightToNormalTexture(THREE, heights, size, size, 2.1, { anisotropy: maxAniso }),
    butcherBlockRoughnessMap: grayscaleToDataTexture(THREE, rough, size, size, { anisotropy: maxAniso }),
  };
}

/** 1024x1024 painted concrete cinderblock (CMU) workshop rear wall. */
function buildShopWallTextures(THREE, maxAniso) {
  const size = 1024;
  const rng = mulberry32(0x434d5557);
  const albedo = createCanvas(size, size);
  const ctx = albedo.getContext("2d");
  const heights = new Float32Array(size * size);
  const rough = new Float32Array(size * size);

  const rows = 8;
  const cols = 4;
  const rowH = size / rows;
  const colW = size / cols;
  const mortar = 6;

  // Base recessed mortar
  ctx.fillStyle = "#1b2025";
  ctx.fillRect(0, 0, size, size);

  for (let r = 0; r < rows; r++) {
    const xOff = (r % 2) * (colW * 0.5);
    const y0 = r * rowH + mortar * 0.5;
    const bh = rowH - mortar;
    for (let c = -1; c <= cols; c++) {
      const x0 = c * colW + xOff + mortar * 0.5;
      const bw = colW - mortar;
      const v = (rng() - 0.5) * 14;
      const rr = clamp(Math.round(44 + v), 32, 62);
      const gg = clamp(Math.round(51 + v), 38, 70);
      const bb = clamp(Math.round(58 + v), 44, 78);
      ctx.fillStyle = `rgb(${rr},${gg},${bb})`;
      ctx.fillRect(x0, y0, bw, bh);
    }
  }

  // Paint roller stipple & aggregate speckle
  for (let i = 0; i < 18000; i++) {
    const px = rng() * size;
    const py = rng() * size;
    const light = rng() > 0.5;
    ctx.fillStyle = light ? "rgba(255,255,255,0.025)" : "rgba(0,0,0,0.045)";
    ctx.fillRect(px, py, 2 + rng() * 2, 2 + rng() * 2);
  }

  for (let y = 0; y < size; y++) {
    const rIdx = Math.floor(y / rowH);
    const ry = y % rowH;
    const inH = ry < mortar * 0.5 || ry > rowH - mortar * 0.5;
    const xOff = (rIdx % 2) * (colW * 0.5);
    for (let x = 0; x < size; x++) {
      const rx = ((x - xOff) % colW + colW) % colW;
      const inV = rx < mortar * 0.5 || rx > colW - mortar * 0.5;
      const isMortar = inH || inV;
      const n = (rng() - 0.5) * 0.08;
      const idx = y * size + x;
      heights[idx] = isMortar ? clamp(0.18 + n, 0, 1) : clamp(0.76 + n * 1.4, 0, 1);
      rough[idx] = isMortar ? 0.94 : clamp(0.78 + n * 0.6, 0.68, 0.88);
    }
  }

  const repeat = [3.5, 2.2];
  const shopWallMap = new THREE.CanvasTexture(albedo);
  shopWallMap.colorSpace = THREE.SRGBColorSpace;
  shopWallMap.wrapS = THREE.RepeatWrapping;
  shopWallMap.wrapT = THREE.RepeatWrapping;
  shopWallMap.repeat.set(repeat[0], repeat[1]);
  shopWallMap.anisotropy = maxAniso;
  shopWallMap.needsUpdate = true;

  return {
    shopWallMap,
    shopWallNormalMap: heightToNormalTexture(THREE, heights, size, size, 3.2, { anisotropy: maxAniso, repeat }),
    shopWallRoughnessMap: grayscaleToDataTexture(THREE, rough, size, size, { anisotropy: maxAniso, repeat }),
  };
}

/** 1024x1024 perforated dark tempered hardboard pegboard (1" hole pitch). */
function buildPegboardTextures(THREE, maxAniso) {
  const size = 512;
  const rng = mulberry32(0x50454742);
  const albedo = createCanvas(size, size);
  const ctx = albedo.getContext("2d");
  const heights = new Float32Array(size * size);
  const rough = new Float32Array(size * size);

  ctx.fillStyle = "#2d2621";
  ctx.fillRect(0, 0, size, size);
  for (let i = 0; i < 6000; i++) {
    ctx.fillStyle = rng() > 0.5 ? "rgba(180,145,112,0.025)" : "rgba(0,0,0,0.04)";
    ctx.fillRect(rng() * size, rng() * size, 2, 2);
  }

  const grid = 8; // 8x8 holes per tile
  const step = size / grid;
  const rHole = step * 0.145;
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const gx = (x % step) - step * 0.5;
      const gy = (y % step) - step * 0.5;
      const d = Math.hypot(gx, gy);
      const idx = y * size + x;
      if (d < rHole) {
        heights[idx] = 0.05;
        rough[idx] = 0.96;
      } else if (d < rHole + 2.2) {
        heights[idx] = 0.48 + ((d - rHole) / 2.2) * 0.42;
        rough[idx] = 0.72;
      } else {
        heights[idx] = 0.90 + (rng() - 0.5) * 0.025;
        rough[idx] = 0.68 + (rng() - 0.5) * 0.04;
      }
    }
  }

  for (let gy = 0; gy < grid; gy++) {
    for (let gx = 0; gx < grid; gx++) {
      const cx = (gx + 0.5) * step;
      const cy = (gy + 0.5) * step;
      ctx.fillStyle = "#0e0c0a";
      ctx.beginPath();
      ctx.arc(cx, cy, rHole, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = "rgba(92, 74, 58, 0.35)";
      ctx.lineWidth = 1.4;
      ctx.stroke();
    }
  }

  const repeat = [6.0, 2.8];
  const pegboardMap = new THREE.CanvasTexture(albedo);
  pegboardMap.colorSpace = THREE.SRGBColorSpace;
  pegboardMap.wrapS = THREE.RepeatWrapping;
  pegboardMap.wrapT = THREE.RepeatWrapping;
  pegboardMap.repeat.set(repeat[0], repeat[1]);
  pegboardMap.anisotropy = maxAniso;
  pegboardMap.needsUpdate = true;

  return {
    pegboardMap,
    pegboardNormalMap: heightToNormalTexture(THREE, heights, size, size, 3.6, { anisotropy: maxAniso, repeat }),
    pegboardRoughnessMap: grayscaleToDataTexture(THREE, rough, size, size, { anisotropy: maxAniso, repeat }),
  };
}

/** 512x512 speckled epoxy garage concrete floor. */
function buildConcreteFloorTextures(THREE, maxAniso) {
  const size = 512;
  const rng = mulberry32(0x434f4e43);
  const albedo = createCanvas(size, size);
  const ctx = albedo.getContext("2d");
  const heights = new Float32Array(size * size);
  const rough = new Float32Array(size * size);

  ctx.fillStyle = "#2b3036";
  ctx.fillRect(0, 0, size, size);

  // Subtle troweled cloudiness
  for (let i = 0; i < 65; i++) {
    const cx = rng() * size;
    const cy = rng() * size;
    const cr = 24 + rng() * 90;
    const g = ctx.createRadialGradient(cx, cy, 4, cx, cy, cr);
    g.addColorStop(0, rng() > 0.5 ? "rgba(74, 82, 92, 0.08)" : "rgba(18, 22, 26, 0.12)");
    g.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.arc(cx, cy, cr, 0, Math.PI * 2);
    ctx.fill();
  }

  // Multi-tone epoxy flakes
  const flakes = ["#5e6670", "#8b949e", "#191d22", "#3a4048", "#aab3bc"];
  for (let i = 0; i < 4800; i++) {
    ctx.fillStyle = flakes[Math.floor(rng() * flakes.length)];
    const px = rng() * size;
    const py = rng() * size;
    const s = 1.2 + rng() * 2.8;
    ctx.fillRect(px, py, s, s * (0.6 + rng() * 0.7));
  }

  // Control joint seam
  ctx.strokeStyle = "rgba(12, 15, 18, 0.65)";
  ctx.lineWidth = 4;
  ctx.beginPath();
  ctx.moveTo(0, size * 0.5);
  ctx.lineTo(size, size * 0.5);
  ctx.moveTo(size * 0.5, 0);
  ctx.lineTo(size * 0.5, size);
  ctx.stroke();

  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const joint = Math.abs(y - size * 0.5) < 2.2 || Math.abs(x - size * 0.5) < 2.2;
      const n = (rng() - 0.5) * 0.06;
      const idx = y * size + x;
      heights[idx] = joint ? 0.15 : clamp(0.62 + n, 0, 1);
      rough[idx] = joint ? 0.90 : clamp(0.42 + n * 0.8, 0.30, 0.62);
    }
  }

  const repeat = [8, 8];
  const concreteFloorMap = new THREE.CanvasTexture(albedo);
  concreteFloorMap.colorSpace = THREE.SRGBColorSpace;
  concreteFloorMap.wrapS = THREE.RepeatWrapping;
  concreteFloorMap.wrapT = THREE.RepeatWrapping;
  concreteFloorMap.repeat.set(repeat[0], repeat[1]);
  concreteFloorMap.anisotropy = maxAniso;
  concreteFloorMap.needsUpdate = true;

  return {
    concreteFloorMap,
    concreteFloorNormalMap: heightToNormalTexture(THREE, heights, size, size, 1.8, { anisotropy: maxAniso, repeat }),
    concreteFloorRoughnessMap: grayscaleToDataTexture(THREE, rough, size, size, { anisotropy: maxAniso, repeat }),
  };
}

/** Wound 1.75 mm cylindrical filament strand normal & roughness maps for bench spools. */
function buildFilamentWindingsTextures(THREE, maxAniso) {
  const w = 512;
  const h = 512;
  const rng = mulberry32(0x46494c41);
  const heights = new Float32Array(w * h);
  const rough = new Float32Array(w * h);

  const strands = 36;
  for (let y = 0; y < h; y++) {
    const sy = (y / h) * strands;
    const frac = sy - Math.floor(sy);
    const arc = Math.pow(Math.max(0, Math.sin(frac * Math.PI)), 0.5);
    const jitter = (rng() - 0.5) * 0.04;
    for (let x = 0; x < w; x++) {
      const idx = y * w + x;
      heights[idx] = clamp(arc + jitter, 0, 1);
      rough[idx] = clamp(0.56 - arc * 0.34, 0.18, 0.62);
    }
  }

  return {
    filamentNormalMap: heightToNormalTexture(THREE, heights, w, h, 3.8, { anisotropy: maxAniso, repeat: [1, 1] }),
    filamentRoughnessMap: grayscaleToDataTexture(THREE, rough, w, h, { anisotropy: maxAniso, repeat: [1, 1] }),
  };
}

/** Circular TH3D filament spool sticker label texture. */
function buildSpoolLabelTexture(THREE, colorName, accentHex) {
  const size = 256;
  const c = createCanvas(size, size);
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#14171c";
  ctx.fillRect(0, 0, size, size);

  ctx.strokeStyle = accentHex;
  ctx.lineWidth = 10;
  ctx.beginPath();
  ctx.arc(size / 2, size / 2, 108, 0, Math.PI * 2);
  ctx.stroke();

  ctx.fillStyle = "#eef2f0";
  ctx.textAlign = "center";
  ctx.font = "bold 26px 'Cascadia Code', Consolas, monospace";
  ctx.fillText("TH3D", size / 2, 68);
  ctx.fillStyle = accentHex;
  ctx.font = "bold 20px 'Cascadia Code', Consolas, monospace";
  ctx.fillText("PETG 1KG", size / 2, 192);
  ctx.fillStyle = "#c8d0d6";
  ctx.font = "bold 14px 'Cascadia Code', Consolas, monospace";
  ctx.fillText(colorName, size / 2, 214);

  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  return tex;
}

/** Soft neutral-white plush minky fleece procedural fallback (upgraded async to 2K Nano Banana PBR). */
function buildPlushMinkyFallbackTextures(THREE, maxAniso) {
  const size = 256;
  const rng = mulberry32(0x504c5553);
  const c = createCanvas(size, size);
  const ctx = c.getContext("2d");
  const img = ctx.createImageData(size, size);
  const px = img.data;
  const heights = new Float32Array(size * size);
  const rough = new Float32Array(size * size);

  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const idx = y * size + x;
      const nap =
        Math.sin(x * 0.23 + Math.sin(y * 0.11) * 2.2) * 0.12 +
        Math.cos(y * 0.27 + Math.sin(x * 0.13) * 2.0) * 0.10 +
        (rng() - 0.5) * 0.22;
      const hVal = clamp(0.55 + nap, 0.0, 1.0);
      heights[idx] = hVal;
      rough[idx] = clamp(0.84 + (0.5 - hVal) * 0.18, 0.76, 0.96);
      const v = clamp(Math.round(224 + nap * 48), 165, 252);
      const p4 = idx * 4;
      px[p4] = v;
      px[p4 + 1] = v;
      px[p4 + 2] = v;
      px[p4 + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);

  const repeat = [2.2, 2.2];
  const plushMinkyMap = new THREE.CanvasTexture(c);
  plushMinkyMap.colorSpace = THREE.SRGBColorSpace;
  plushMinkyMap.wrapS = THREE.RepeatWrapping;
  plushMinkyMap.wrapT = THREE.RepeatWrapping;
  plushMinkyMap.repeat.set(repeat[0], repeat[1]);
  plushMinkyMap.anisotropy = maxAniso;
  plushMinkyMap.needsUpdate = true;

  return {
    plushMinkyMap,
    plushMinkyNormalMap: heightToNormalTexture(THREE, heights, size, size, 2.4, { anisotropy: maxAniso, repeat }),
    plushMinkyRoughnessMap: grayscaleToDataTexture(THREE, rough, size, size, { anisotropy: maxAniso, repeat }),
  };
}

/** Corrugated kraft / matte paperboard micro-fiber PBR set for TH3D Maker Loot Boxes. */
function buildLootBoxTextures(THREE, maxAniso) {
  const size = 256;
  const rng = mulberry32(0x4c4f4f54);
  const c = createCanvas(size, size);
  const ctx = c.getContext("2d");
  const img = ctx.createImageData(size, size);
  const px = img.data;
  const heights = new Float32Array(size * size);
  const rough = new Float32Array(size * size);

  for (let y = 0; y < size; y++) {
    const flute = Math.sin((y / size) * Math.PI * 2 * 24) * 0.06;
    for (let x = 0; x < size; x++) {
      const idx = y * size + x;
      const fiber = (rng() - 0.5) * 0.14 + Math.sin(x * 0.35 + y * 0.12) * 0.03;
      const hVal = clamp(0.55 + flute + fiber, 0.0, 1.0);
      heights[idx] = hVal;
      rough[idx] = clamp(0.84 - flute * 0.4 + (rng() - 0.5) * 0.08, 0.72, 0.94);
      const lum = clamp(Math.round(234 + (flute + fiber) * 56), 196, 254);
      const p4 = idx * 4;
      px[p4] = lum;
      px[p4 + 1] = lum;
      px[p4 + 2] = lum;
      px[p4 + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);

  const lootBoxMap = new THREE.CanvasTexture(c);
  lootBoxMap.colorSpace = THREE.SRGBColorSpace;
  lootBoxMap.wrapS = THREE.RepeatWrapping;
  lootBoxMap.wrapT = THREE.RepeatWrapping;
  lootBoxMap.anisotropy = maxAniso;
  lootBoxMap.needsUpdate = true;

  return {
    lootBoxMap,
    lootBoxNormalMap: heightToNormalTexture(THREE, heights, size, size, 1.6, { anisotropy: maxAniso }),
    lootBoxRoughnessMap: grayscaleToDataTexture(THREE, rough, size, size, { anisotropy: maxAniso }),
  };
}

/** Grounded brushed-aluminum & enamel shop plaque texture ("NECROCLAW • TH3D STUDIO"). */
function buildShopPlaqueTexture(THREE, maxAniso) {
  const w = 1024;
  const h = 240;
  const c = createCanvas(w, h);
  const ctx = c.getContext("2d");

  const grad = ctx.createLinearGradient(0, 0, 0, h);
  grad.addColorStop(0, "#1d2229");
  grad.addColorStop(0.5, "#14181e");
  grad.addColorStop(1, "#0f1217");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, w, h);

  ctx.strokeStyle = "#adb6bf";
  ctx.lineWidth = 8;
  ctx.strokeRect(14, 14, w - 28, h - 28);
  ctx.strokeStyle = "#2eb85c";
  ctx.lineWidth = 3;
  ctx.strokeRect(26, 26, w - 52, h - 52);

  // Corner mounting rivet highlights
  for (const [rx, ry] of [[46, 46], [w - 46, 46], [46, h - 46], [w - 46, h - 46]]) {
    ctx.fillStyle = "#cfd6dc";
    ctx.beginPath();
    ctx.arc(rx, ry, 7, 0, Math.PI * 2);
    ctx.fill();
  }

  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillStyle = "#e6ece8";
  ctx.font = "900 84px 'Cascadia Code', Consolas, sans-serif";
  ctx.fillText("NECROCLAW", w * 0.5, h * 0.42);
  ctx.fillStyle = "#5ad47c";
  ctx.font = "bold 28px 'Cascadia Code', Consolas, monospace";
  ctx.fillText("TH3D STUDIO  •  SALVAGED ARCADE BUILD", w * 0.5, h * 0.76);

  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = maxAniso;
  tex.needsUpdate = true;
  return tex;
}

// ---------------------------------------------------------------------------
// 2. Procedural Equirectangular HDRI DataTextures (FloatType, RGBAFormat)
// ---------------------------------------------------------------------------

/**
 * Adds a smooth rectangular softbox / linear LED tube lobe in direction space.
 * Coordinates use Three.js Y-up unit sphere directions: +Y up, +Z front, +X right.
 */
function rectLightContribution(dx, dy, dz, centerDir, rightDir, upDir, halfW, halfH, edgeSoftness) {
  const front = dx * centerDir[0] + dy * centerDir[1] + dz * centerDir[2];
  if (front <= 0.05) return 0.0;
  const rx = (dx * rightDir[0] + dy * rightDir[1] + dz * rightDir[2]) / front;
  const ry = (dx * upDir[0] + dy * upDir[1] + dz * upDir[2]) / front;
  const wx = 1.0 - smoothstep(halfW - edgeSoftness, halfW + edgeSoftness, Math.abs(rx));
  const wy = 1.0 - smoothstep(halfH - edgeSoftness, halfH + edgeSoftness, Math.abs(ry));
  return wx * wy;
}

function norm3(v) {
  const l = Math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) || 1.0;
  return [v[0] / l, v[1] / l, v[2] / l];
}

function buildHdriDataTexture(THREE, preset) {
  const w = 512;
  const h = 256;
  const data = new Float32Array(w * h * 4);

  const isStudio = preset === "studio";

  // Precomputed orthonormal softbox bases
  const tube1Dir = norm3([0.0, 0.92, 0.22]);
  const tube2Dir = norm3([0.0, 0.92, -0.28]);
  const neonBackDir = norm3([0.0, 0.22, -0.97]);
  const rimLeftDir = norm3([-0.86, 0.34, -0.38]);
  const warmRightDir = norm3([0.85, 0.28, 0.44]);

  const stKeyDir = norm3([0.52, 0.68, 0.52]);
  const stKeyR = norm3([-0.707, 0.0, 0.707]);
  const stKeyU = norm3([-0.38, 0.84, -0.38]);

  const stLeftDir = norm3([-0.92, 0.28, 0.26]);
  const stLeftR = norm3([0.27, 0.0, 0.96]);
  const stLeftU = norm3([0.0, 1.0, 0.0]);

  const stRimDir = norm3([0.74, 0.36, -0.57]);
  const stRimR = norm3([0.61, 0.0, 0.79]);
  const stRimU = norm3([0.0, 1.0, 0.0]);

  for (let y = 0; y < h; y++) {
    // flipY=false: row 0 is v=0 (-Y nadir), row h-1 is v=1 (+Y zenith)
    const v = (y + 0.5) / h;
    const theta = (v - 0.5) * Math.PI;
    const cosT = Math.cos(theta);
    const dy = Math.sin(theta);

    for (let x = 0; x < w; x++) {
      const u = (x + 0.5) / w;
      const phi = (u - 0.5) * Math.PI * 2.0;
      const dx = cosT * Math.sin(phi);
      const dz = cosT * Math.cos(phi);

      let r = 0;
      let g = 0;
      let b = 0;

      if (!isStudio) {
        // --- Bright 4800K DSLR-Lit Maker Workshop Fallback HDRI (until 4K pano finishes loading) ---
        const sky = Math.max(0, dy);
        const floor = Math.max(0, -dy);
        const horizon = Math.exp(-Math.pow(dy * 3.0, 2));

        // Bright airy workshop ambient: crisp 4800K ceiling, neutral walls, warm maple bounce below
        r = 0.24 + sky * 0.22 + horizon * 0.26 + floor * 0.28;
        g = 0.245 + sky * 0.23 + horizon * 0.265 + floor * 0.22;
        b = 0.255 + sky * 0.25 + horizon * 0.27 + floor * 0.16;

        // Dual overhead 4800K T8 LED shop light tubes (crisp metallic specular reflections!)
        const t1 = rectLightContribution(dx, dy, dz, tube1Dir, [1, 0, 0], [0, -0.23, 0.97], 1.15, 0.10, 0.04);
        const t2 = rectLightContribution(dx, dy, dz, tube2Dir, [1, 0, 0], [0, 0.29, 0.95], 1.15, 0.10, 0.04);
        const led = t1 * 12.2 + t2 * 10.0;
        r += led * 0.99;
        g += led * 0.995;
        b += led * 1.00;

        // Bright daylight garage window fill on rear-left
        const rimL = rectLightContribution(dx, dy, dz, rimLeftDir, [0.40, 0, -0.92], [0, 1, 0], 0.78, 0.48, 0.18);
        r += rimL * 3.2;
        g += rimL * 3.45;
        b += rimL * 3.80;

        // Warm bench task fill from right
        const warmR = rectLightContribution(dx, dy, dz, warmRightDir, [-0.46, 0, 0.89], [0, 1, 0], 0.60, 0.36, 0.20);
        r += warmR * 2.8;
        g += warmR * 2.45;
        b += warmR * 2.00;

        // Soft neutral ceiling diffuse band separating anodized aluminum edges
        const zenithGlow = Math.pow(sky, 2.4) * 1.15;
        r += zenithGlow * 0.96;
        g += zenithGlow * 0.98;
        b += zenithGlow * 1.00;
      } else {
        // --- Dark Carbon Product Studio Cyclorama HDRI ---
        const sky = Math.max(0, dy);
        const horizon = Math.exp(-Math.pow(dy * 4.5, 2));
        const floor = Math.max(0, -dy);

        r = 0.025 + sky * 0.045 + horizon * 0.075 + floor * 0.04;
        g = 0.028 + sky * 0.05 + horizon * 0.08 + floor * 0.042;
        b = 0.034 + sky * 0.06 + horizon * 0.092 + floor * 0.048;

        // Key front-right photographic softbox
        const k = rectLightContribution(dx, dy, dz, stKeyDir, stKeyR, stKeyU, 0.58, 0.38, 0.08);
        r += k * 10.6;
        g += k * 10.2;
        b += k * 9.5;

        // Overhead specular rim strip (long horizontal ribbon for extrusions & acrylic)
        const topStrip = rectLightContribution(dx, dy, dz, [0, 1, 0], [1, 0, 0], [0, 0, 1], 1.25, 0.16, 0.07);
        r += topStrip * 7.8;
        g += topStrip * 8.2;
        b += topStrip * 8.9;

        // Tall vertical cool-white left strip softbox
        const lStrip = rectLightContribution(dx, dy, dz, stLeftDir, stLeftR, stLeftU, 0.18, 0.82, 0.07);
        r += lStrip * 5.8;
        g += lStrip * 6.9;
        b += lStrip * 8.4;

        // Warm subtle rear-right rim softbox
        const rRim = rectLightContribution(dx, dy, dz, stRimDir, stRimR, stRimU, 0.36, 0.56, 0.10);
        r += rRim * 6.4;
        g += rRim * 4.8;
        b += rRim * 3.1;
      }

      const idx = (y * w + x) * 4;
      data[idx] = clamp(r, 0, 14.0);
      data[idx + 1] = clamp(g, 0, 14.0);
      data[idx + 2] = clamp(b, 0, 14.0);
      data[idx + 3] = 1.0;
    }
  }

  const tex = new THREE.DataTexture(data, w, h, THREE.RGBAFormat, THREE.FloatType);
  tex.mapping = THREE.EquirectangularReflectionMapping;
  tex.colorSpace = THREE.LinearSRGBColorSpace;
  tex.magFilter = THREE.LinearFilter;
  tex.minFilter = THREE.LinearFilter;
  tex.generateMipmaps = false;
  tex.flipY = false;
  tex.needsUpdate = true;
  return tex;
}

// ---------------------------------------------------------------------------
// 3. Physical 3D Environment Builders (CAD mm Z-up inside cadRoot)
// ---------------------------------------------------------------------------

function makeBox(THREE, parent, sx, sy, sz, x, y, z, mat, cast = true, recv = true) {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(sx, sy, sz), mat);
  mesh.position.set(x, y, z);
  mesh.castShadow = cast;
  mesh.receiveShadow = recv;
  parent.add(mesh);
  return mesh;
}

function makeCyl(THREE, parent, rt, rb, h, segs, x, y, z, mat, rx = 0, ry = 0, rz = 0, cast = true, recv = true) {
  const mesh = new THREE.Mesh(new THREE.CylinderGeometry(rt, rb, h, segs), mat);
  mesh.position.set(x, y, z);
  mesh.rotation.set(rx, ry, rz);
  mesh.castShadow = cast;
  mesh.receiveShadow = recv;
  parent.add(mesh);
  return mesh;
}

/**
 * Builds the Late-Night TH3D Undead Maker Garage inside CAD mm coordinates
 * (ESD mat top flush at Z_cad = 0.0 under the 4 rubber foot.stl feet).
 */
function buildGarageEnvironment(THREE, textures, mats) {
  const group = new THREE.Group();
  group.name = "env_garage";
  const ssrMeshes = [];

  // --- Solid Hard-Maple / Golden-Oak Butcher-Block Workbench Top (1400 x 950 x 44 mm) ---
  // Top flush at Z = -2.0 so the 2.0 mm ESD mat sits cleanly at Z = -2.0..0.0 under the 4 feet.
  const benchW = 1400;
  const benchD = 950;
  const benchCx = 210;
  const benchCd = 220;

  const benchSlab = makeBox(THREE, group, benchW, benchD, 44, benchCx, benchCd, -24.0, mats.butcherBlock, false, true);
  ssrMeshes.push(benchSlab);

  // Solid hardwood edge trim framing the butcher-block slab
  makeBox(THREE, group, benchW + 16, 16, 46, benchCx, benchCd - benchD / 2 - 4, -24.0, mats.butcherBlockEdge, false, true);
  makeBox(THREE, group, benchW + 16, 16, 46, benchCx, benchCd + benchD / 2 + 4, -24.0, mats.butcherBlockEdge, false, true);
  makeBox(THREE, group, 16, benchD, 46, benchCx - benchW / 2 - 4, benchCd, -24.0, mats.butcherBlockEdge, false, true);
  makeBox(THREE, group, 16, benchD, 46, benchCx + benchW / 2 + 4, benchCd, -24.0, mats.butcherBlockEdge, false, true);

  // Matte-black powder-coated steel shop legs & cross stringers
  for (const lx of [benchCx - 640, benchCx + 640]) {
    for (const ld of [benchCd - 410, benchCd + 410]) {
      makeBox(THREE, group, 50, 50, 820, lx, ld, -456, mats.aluBlack, false, false);
    }
  }
  makeBox(THREE, group, 1320, 42, 42, benchCx, benchCd - 410, -72, mats.aluBlack, false, false);
  makeBox(THREE, group, 1320, 42, 42, benchCx, benchCd + 410, -72, mats.aluBlack, false, false);

  // Speckled epoxy garage concrete floor beneath bench
  const garageFloor = makeBox(THREE, group, 4400, 3800, 20, benchCx, benchCd + 200, -876, mats.garageFloor, false, true);
  garageFloor.name = "garage_concrete_floor";

  // --- ESD Soldering Mat (960 x 700 x 2.0 mm, TOP FLUSH AT Z = 0.0) ---
  const esdTop = makeBox(THREE, group, 960, 700, 2.0, 210, 210, -1.0, mats.esdMat, false, true);
  esdTop.name = "garage_esd_mat";
  ssrMeshes.push(esdTop);

  // Grounding wire snap + curled dark wire heading to rear-left edge
  makeCyl(THREE, group, 7, 7, 3.0, 20, -222, 514, 1.5, mats.brass, Math.PI / 2, 0, 0, false, true);
  const gndCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(-222, 514, 2.2),
    new THREE.Vector3(-290, 560, 2.5),
    new THREE.Vector3(-390, 625, 2.0),
    new THREE.Vector3(-480, 680, -4.0),
  ]);
  const gndWire = new THREE.Mesh(new THREE.TubeGeometry(gndCurve, 24, 1.8, 8, false), mats.rubberFoot);
  group.add(gndWire);

  // --- Painted Cinderblock Shop Wall + Perforated Pegboard Tool Organizer ---
  const backWall = new THREE.Mesh(new THREE.PlaneGeometry(3600, 2050), mats.shopWall);
  backWall.position.set(benchCx, 735, 165);
  backWall.rotation.x = Math.PI / 2;
  backWall.receiveShadow = true;
  group.add(backWall);

  // Vertical industrial rack uprights flanking bench rear edge
  for (const rx of [-430, 850]) {
    makeBox(THREE, group, 30, 30, 1080, rx, 706, 510, mats.aluBlack, true, true);
  }
  makeBox(THREE, group, 1320, 26, 26, benchCx, 706, 980, mats.aluBlack, true, true);

  // Perforated hardboard pegboard (1240 x 580 x 8 mm at D = 718 mm, Z = 160..740 mm)
  const pegW = 1240;
  const pegH = 580;
  const pegZ = 450;
  makeBox(THREE, group, pegW, 8, pegH, benchCx, 718, pegZ, mats.pegboard, false, true);
  // Slim hardwood/alu frame trim around pegboard
  makeBox(THREE, group, pegW + 24, 18, 16, benchCx, 715, pegZ + pegH / 2 + 8, mats.butcherBlockEdge, true, true);
  makeBox(THREE, group, pegW + 24, 18, 16, benchCx, 715, pegZ - pegH / 2 - 8, mats.butcherBlockEdge, true, true);
  makeBox(THREE, group, 16, 18, pegH, benchCx - pegW / 2 - 8, 715, pegZ, mats.butcherBlockEdge, true, true);
  makeBox(THREE, group, 16, 18, pegH, benchCx + pegW / 2 + 8, 715, pegZ, mats.butcherBlockEdge, true, true);

  // Grounded Brushed-Aluminum & Enamel Shop Plaque ("NECROCLAW • TH3D STUDIO")
  const plaqueTex = textures.shopPlaqueTexture;
  makeBox(THREE, group, 376, 10, 96, benchCx, 709, 672, mats.aluBlack, true, true);
  const plaqueFace = new THREE.Mesh(
    new THREE.PlaneGeometry(360, 84),
    new THREE.MeshStandardMaterial({
      map: plaqueTex,
      roughness: 0.34,
      metalness: 0.62,
    }),
  );
  plaqueFace.position.set(benchCx, 703.2, 672);
  plaqueFace.rotation.x = Math.PI / 2;
  group.add(plaqueFace);

  // Hanging 3D Pegboard Tools (left side: wrenches & L-square; right side: flush cutters & spare GT2 belt)
  const wrenchSpecs = [
    { x: -330, h: 170, w: 14 },
    { x: -292, h: 152, w: 13 },
    { x: -256, h: 134, w: 12 },
    { x: -222, h: 118, w: 11 },
  ];
  for (const ws of wrenchSpecs) {
    makeCyl(THREE, group, 2.2, 2.2, 22, 8, ws.x, 704, 595, mats.chrome, 0, 0, 0, true, false);
    makeBox(THREE, group, ws.w, 5, ws.h, ws.x, 698, 595 - ws.h * 0.5 + 8, mats.chrome, true, true);
    makeCyl(THREE, group, ws.w * 0.95, ws.w * 0.95, 5, 14, ws.x, 698, 595 + 6, mats.chrome, Math.PI / 2, 0, 0, true, false);
    makeCyl(THREE, group, ws.w * 0.85, ws.w * 0.85, 5, 14, ws.x, 698, 595 - ws.h + 8, mats.chrome, Math.PI / 2, 0, 0, true, false);
  }
  // Steel carpenter L-square
  makeBox(THREE, group, 140, 3, 22, -245, 705, 360, mats.steel, true, true);
  makeBox(THREE, group, 22, 3, 190, -304, 705, 276, mats.steel, true, true);

  // Right side: orange/black flush side-cutters + coiled spare GT2 belt
  makeCyl(THREE, group, 2.2, 2.2, 22, 8, 635, 704, 575, mats.chrome, 0, 0, 0, true, false);
  makeBox(THREE, group, 12, 6, 86, 622, 698, 535, mats.petgOrange, true, true).rotation.y = 0.16;
  makeBox(THREE, group, 12, 6, 86, 648, 698, 535, mats.petgOrange, true, true).rotation.y = -0.16;
  makeBox(THREE, group, 26, 5, 36, 635, 698, 586, mats.steel, true, true);
  const beltLoop = new THREE.Mesh(new THREE.TorusGeometry(46, 4.5, 10, 28), mats.gt2Belt);
  beltLoop.position.set(740, 697, 520);
  beltLoop.rotation.x = Math.PI / 2;
  beltLoop.castShadow = true;
  group.add(beltLoop);

  // Upper hardwood & steel bracket shop shelf (Z = 780 mm) w/ 3 Akro-Mils parts bins + IPA bottle
  makeBox(THREE, group, 1180, 190, 22, benchCx, 638, 780, mats.butcherBlock, true, true);
  for (const bx of [-290, benchCx, 710]) {
    makeBox(THREE, group, 16, 175, 16, bx, 645, 761, mats.aluBlack, true, true);
    makeBox(THREE, group, 16, 16, 140, bx, 718, 700, mats.aluBlack, true, true);
  }
  const binBlue = new THREE.MeshStandardMaterial({ color: 0x1e5c9a, roughness: 0.42, metalness: 0.06 });
  const binRed = new THREE.MeshStandardMaterial({ color: 0x9e2a2e, roughness: 0.42, metalness: 0.06 });
  makeBox(THREE, group, 98, 122, 74, -220, 636, 828, binBlue, true, true);
  makeBox(THREE, group, 98, 122, 74, -108, 636, 828, binRed, true, true);
  makeBox(THREE, group, 98, 122, 74, 4, 636, 828, binBlue, true, true);
  // Translucent amber/white IPA spray bottle on right end of shelf
  makeCyl(THREE, group, 26, 28, 128, 20, 695, 628, 855, mats.petgDark, Math.PI / 2, 0, 0, true, true);
  makeCyl(THREE, group, 10, 12, 28, 16, 695, 628, 932, mats.aluRaw, Math.PI / 2, 0, 0, true, true);
  makeBox(THREE, group, 16, 44, 18, 695, 620, 950, mats.petgCrimson, true, true);

  // --- Physical Overhead Dual-Tube LED Shop Light Fixture (Z = 980 mm) ---
  const fixGroup = new THREE.Group();
  fixGroup.position.set(benchCx, 230, 980);
  // Suspension chains/rods up to ceiling
  makeCyl(THREE, fixGroup, 2.2, 2.2, 260, 8, -360, 0, 148, mats.steel, Math.PI / 2, 0, 0, false, false);
  makeCyl(THREE, fixGroup, 2.2, 2.2, 260, 8, 360, 0, 148, mats.steel, Math.PI / 2, 0, 0, false, false);
  // White/steel reflector hood
  makeBox(THREE, fixGroup, 880, 136, 16, 0, 0, 18, mats.darkSteel, false, false);
  makeBox(THREE, fixGroup, 880, 14, 24, 0, -68, 8, mats.aluBlack, false, false);
  makeBox(THREE, fixGroup, 880, 14, 24, 0, 68, 8, mats.aluBlack, false, false);
  makeBox(THREE, fixGroup, 16, 150, 26, -440, 0, 9, mats.aluBlack, false, false);
  makeBox(THREE, fixGroup, 16, 150, 26, 440, 0, 9, mats.aluBlack, false, false);
  // Twin glowing T8 LED tubes (visible in acrylic/metal reflections + real path-tracer light!)
  const ledTubeMat = new THREE.MeshStandardMaterial({
    color: 0xffffff,
    emissive: 0xf0f6ff,
    emissiveIntensity: 8.8,
    roughness: 0.12,
    metalness: 0.0,
  });
  makeCyl(THREE, fixGroup, 12, 12, 856, 16, 0, -30, -2, ledTubeMat, 0, 0, Math.PI / 2, false, false);
  makeCyl(THREE, fixGroup, 12, 12, 856, 16, 0, 30, -2, ledTubeMat, 0, 0, Math.PI / 2, false, false);
  group.add(fixGroup);

  // --- Subtle Maker Props on Bench (Regular THREE.Mesh, NO InstancedMesh) ---
  // 1) Left-Rear: Salvaged donor Ender-3 2040 L-frame carcass
  const ender = new THREE.Group();
  ender.position.set(-295, 420, -2.0);
  ender.rotation.z = 0.28;
  // Base 2040 side rail + cross bar + upright 2040 post + corner gusset
  const eBase = makeBox(THREE, ender, 40, 250, 20, 0, 0, 10, mats.aluBlack, true, true);
  const eCross = makeBox(THREE, ender, 210, 40, 20, 85, -105, 10, mats.aluBlack, true, true);
  const eUp = makeBox(THREE, ender, 20, 40, 330, -10, 65, 175, mats.aluBlack, true, true);
  const eTop = makeBox(THREE, ender, 210, 20, 20, 85, 65, 340, mats.aluBlack, true, true);
  // Machined raw alu cut end-cap highlights
  makeBox(THREE, ender, 40, 2, 20, 0, -125, 10, mats.aluRaw, false, false);
  makeBox(THREE, ender, 20, 40, 2, -10, 65, 340, mats.aluRaw, false, false);
  // Small orange printed bracket sitting on rail
  makeBox(THREE, ender, 44, 44, 8, -10, 22, 24, mats.petgOrange, true, true);
  ssrMeshes.push(eBase, eCross, eUp, eTop);
  group.add(ender);

  // 2) Right-Rear: Dual Filament Spool Rack (TH3D Crimson + Toxic Green PLA/PETG)
  const rack = new THREE.Group();
  rack.position.set(655, 455, -2.0);
  rack.rotation.z = -0.34;
  // Minimal extruded rack uprights + axle bar
  makeBox(THREE, rack, 18, 120, 14, -105, 0, 7, mats.aluBlack, true, true);
  makeBox(THREE, rack, 18, 120, 14, 105, 0, 7, mats.aluBlack, true, true);
  makeBox(THREE, rack, 18, 22, 230, -105, 0, 120, mats.aluBlack, true, true);
  makeBox(THREE, rack, 18, 22, 230, 105, 0, 120, mats.aluBlack, true, true);
  makeCyl(THREE, rack, 8, 8, 242, 16, 0, 0, 198, mats.steel, 0, 0, Math.PI / 2, true, true);

  function addSpool(ox, filamentMat, labelTex) {
    const sp = new THREE.Group();
    sp.position.set(ox, 0, 198);
    // Two matte charcoal flanges
    makeCyl(THREE, sp, 96, 96, 5, 32, -32, 0, 0, mats.petgDark, 0, 0, Math.PI / 2, true, true);
    makeCyl(THREE, sp, 96, 96, 5, 32, 32, 0, 0, mats.petgDark, 0, 0, Math.PI / 2, true, true);
    // Wound 1.75mm filament strand drum
    makeCyl(THREE, sp, 78, 78, 58, 40, 0, 0, 0, filamentMat, 0, 0, Math.PI / 2, true, true);
    // Center bore hub
    makeCyl(THREE, sp, 28, 28, 66, 20, 0, 0, 0, mats.aluBlack, 0, 0, Math.PI / 2, true, true);
    // Circular TH3D spool sticker decal on outer flange
    if (labelTex) {
      const decalMat = new THREE.MeshStandardMaterial({ map: labelTex, roughness: 0.42, metalness: 0.08 });
      const decalGeo = new THREE.CircleGeometry(72, 32);
      const d1 = new THREE.Mesh(decalMat ? decalGeo : decalGeo, decalMat);
      d1.position.set(35.0, 0, 0);
      d1.rotation.y = Math.PI / 2;
      const d2 = new THREE.Mesh(decalGeo, decalMat);
      d2.position.set(-35.0, 0, 0);
      d2.rotation.y = -Math.PI / 2;
      sp.add(d1, d2);
    }
    rack.add(sp);
  }
  addSpool(-42, mats.filamentRedSpool, textures.spoolLabelRed);
  addSpool(42, mats.filamentGreenSpool, textures.spoolLabelGreen);
  group.add(rack);

  // 3) Front-Right: Digital Vernier Calipers resting flush on ESD mat / wood bench (clear of LCD bracket!)
  const cal = new THREE.Group();
  cal.position.set(665, 92, 0.0);
  cal.rotation.z = -0.58;
  // Main brushed steel beam
  const beam = makeBox(THREE, cal, 235, 16, 3.2, 0, 0, 1.6, mats.steel, true, true);
  // Fixed & sliding jaws
  makeBox(THREE, cal, 18, 54, 3.2, -108, -22, 1.6, mats.steel, true, true);
  makeBox(THREE, cal, 16, 54, 3.2, -62, -22, 1.6, mats.steel, true, true);
  makeBox(THREE, cal, 14, 24, 3.2, -108, 16, 1.6, mats.steel, true, true);
  makeBox(THREE, cal, 14, 24, 3.2, -62, 16, 1.6, mats.steel, true, true);
  // Digital display housing
  makeBox(THREE, cal, 74, 38, 10, -40, 2, 7.0, mats.petgDark, true, true);
  const lcdPlane = new THREE.Mesh(
    new THREE.PlaneGeometry(46, 17),
    new THREE.MeshStandardMaterial({ map: textures.caliperLcdTexture, roughness: 0.25, metalness: 0.05 }),
  );
  lcdPlane.position.set(-40, 3, 12.1);
  cal.add(lcdPlane);
  // Small yellow zero button
  makeCyl(THREE, cal, 3.6, 3.6, 2.5, 12, -16, -9, 12.2, mats.petgAmber, Math.PI / 2, 0, 0, false, false);
  ssrMeshes.push(beam);
  group.add(cal);

  // 4) Front-Left: Metric Hex / Allen Key Stand
  const hexStand = new THREE.Group();
  hexStand.position.set(-195, 58, 0.0);
  hexStand.rotation.z = 0.42;
  makeBox(THREE, hexStand, 118, 36, 18, 0, 0, 9, mats.petgDark, true, true);
  makeBox(THREE, hexStand, 118, 6, 4, 0, -15, 19, mats.petgCrimson, false, false);
  const hexSizes = [
    { x: -42, r: 1.5, h: 52, arm: 18 },
    { x: -25, r: 2.0, h: 66, arm: 22 },
    { x: -8, r: 2.5, h: 82, arm: 26 },
    { x: 10, r: 3.0, h: 98, arm: 30 },
    { x: 29, r: 4.0, h: 116, arm: 36 },
    { x: 48, r: 5.0, h: 132, arm: 42 },
  ];
  for (const k of hexSizes) {
    makeCyl(THREE, hexStand, k.r, k.r, k.h, 6, k.x, 2, 18 + k.h / 2, mats.chrome, Math.PI / 2, 0, 0, true, true);
    makeCyl(THREE, hexStand, k.r, k.r, k.arm, 6, k.x, 2 + k.arm / 2 - k.r, 18 + k.h, mats.chrome, 0, 0, 0, true, true);
  }
  group.add(hexStand);

  return { group, ssrMeshes };
}

/**
 * Builds the seamless Dark Carbon Product Studio Cyclorama with 3 physical
 * emissive softbox area-light panels for sharp studio CAD reflections.
 */
function buildStudioEnvironment(THREE, mats) {
  const group = new THREE.Group();
  group.name = "env_studio";
  const ssrMeshes = [];

  // Swept L-profile cyclorama (flat floor Z=0 from D=-850..540, R=500mm curve up to D=1040, Z=1450)
  const cycShape = [];
  const floorStartD = -950;
  const curveStartD = 540;
  const radius = 500;
  const wallTopZ = 1480;
  const arcSegs = 28;

  cycShape.push([floorStartD, 0]);
  cycShape.push([curveStartD, 0]);
  for (let i = 1; i <= arcSegs; i++) {
    const a = (i / arcSegs) * (Math.PI / 2);
    cycShape.push([curveStartD + Math.sin(a) * radius, radius - Math.cos(a) * radius]);
  }
  cycShape.push([curveStartD + radius, wallTopZ]);

  const widthX = 3800;
  const halfX = widthX / 2;
  const cx = 210;
  const positions = [];
  const uvs = [];
  const indices = [];

  let arcLen = 0;
  const lens = [0];
  for (let i = 1; i < cycShape.length; i++) {
    const dd = cycShape[i][0] - cycShape[i - 1][0];
    const dz = cycShape[i][1] - cycShape[i - 1][1];
    arcLen += Math.hypot(dd, dz);
    lens.push(arcLen);
  }

  for (let i = 0; i < cycShape.length; i++) {
    const [d, z] = cycShape[i];
    const v = lens[i] / 1200;
    positions.push(cx - halfX, d, z);
    uvs.push(0, v);
    positions.push(cx + halfX, d, z);
    uvs.push(widthX / 1200, v);
  }
  for (let i = 0; i < cycShape.length - 1; i++) {
    const a = i * 2;
    const b = i * 2 + 1;
    const c = (i + 1) * 2;
    const d = (i + 1) * 2 + 1;
    // Normal facing +Z on flat floor, -D on curved rear wall
    indices.push(a, b, d, a, d, c);
  }

  const cycGeo = new THREE.BufferGeometry();
  cycGeo.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  cycGeo.setAttribute("uv", new THREE.Float32BufferAttribute(uvs, 2));
  cycGeo.setIndex(indices);
  cycGeo.computeVertexNormals();

  const cycMesh = new THREE.Mesh(cycGeo, mats.carbonCyclorama);
  cycMesh.name = "studio_cyclorama";
  cycMesh.position.z = -2.4; // Sit 2.4 mm below plinth top (Z=0.0) to eliminate coplanar Z-fighting
  cycMesh.receiveShadow = true;
  group.add(cycMesh);
  ssrMeshes.push(cycMesh);

  // Subtle satin powder-coated circular plinth turntable flush at Z = 0.0 (no linear alu streaks)
  const plinthMat = new THREE.MeshPhysicalMaterial({
    color: 0x1c2228,
    metalness: 0.45,
    roughness: 0.42,
    clearcoat: 0.22,
    clearcoatRoughness: 0.35,
  });
  const plinth = makeCyl(THREE, group, 345, 355, 2.0, 64, 210, 210, -1.0, plinthMat, Math.PI / 2, 0, 0, false, true);
  ssrMeshes.push(plinth);

  // 3 Physical Emissive Softbox Area-Light Panels (aimed in local CAD Z-up space)
  function addSoftbox(px, py, pz, w, h, colorHex, intensity, lookAtTarget) {
    const sb = new THREE.Group();
    sb.position.set(px, py, pz);
    // Compute local orthonormal basis so +Z (diffuser face) aims directly at lookAtTarget
    const zAxis = new THREE.Vector3(
      lookAtTarget[0] - px,
      lookAtTarget[1] - py,
      lookAtTarget[2] - pz,
    ).normalize();
    const refUp = Math.abs(zAxis.z) < 0.95 ? new THREE.Vector3(0, 0, 1) : new THREE.Vector3(0, 1, 0);
    const xAxis = new THREE.Vector3().crossVectors(refUp, zAxis).normalize();
    const yAxis = new THREE.Vector3().crossVectors(zAxis, xAxis).normalize();
    const basis = new THREE.Matrix4().makeBasis(xAxis, yAxis, zAxis);
    sb.quaternion.setFromRotationMatrix(basis);

    // Thin black housing behind diffuser
    makeBox(THREE, sb, w + 28, h + 28, 22, 0, 0, -14, mats.aluBlack, false, false);
    const diffMat = new THREE.MeshStandardMaterial({
      color: colorHex,
      emissive: new THREE.Color(colorHex),
      emissiveIntensity: intensity,
      roughness: 0.15,
      metalness: 0.0,
    });
    const face = new THREE.Mesh(new THREE.PlaneGeometry(w, h), diffMat);
    face.position.z = 0;
    sb.add(face);
    group.add(sb);
    return sb;
  }

  // Note: lookAt uses local space inside cadRoot cleanly!
  // 1) Overhead key softbox
  addSoftbox(210, 120, 1080, 920, 420, 0xf8fbff, 3.8, [210, 210, 240]);
  // 2) Tall left cool-white strip softbox
  addSoftbox(-820, 140, 440, 240, 760, 0xd8ecff, 3.4, [210, 210, 280]);
  // 3) Rear-right warm rim softbox
  addSoftbox(1140, 560, 520, 380, 620, 0xffe0b8, 3.2, [210, 210, 260]);

  return { group, ssrMeshes };
}

// ---------------------------------------------------------------------------
// 4. Main Exported Factory
// ---------------------------------------------------------------------------

export function createMaterialsAndEnvironment({ THREE, renderer, scene, cadRoot }) {
  // Unlock full GPU hardware anisotropy (up to 16x) for razor-sharp grazing-angle textures!
  const maxAniso = renderer?.capabilities?.getMaxAnisotropy
    ? Math.min(16, renderer.capabilities.getMaxAnisotropy())
    : 4;

  // Build instant synchronous procedural textures (zero black frames + graceful offline fallback)
  const { fdmNormalMap, fdmRoughnessMap } = buildFdmTextures(THREE, maxAniso);
  const { brushedAluNormalMap, brushedAluRoughnessMap } = buildBrushedAluTextures(THREE, maxAniso);
  const { gt2BeltMap, gt2BeltRoughnessMap, gt2BeltNormalMap, gt2BeltBumpMap } = buildGt2BeltTextures(THREE, maxAniso);
  const { esdMatMap, esdMatRoughnessMap } = buildEsdMatTextures(THREE, maxAniso);
  const pcbTexture = buildPcbTexture(THREE, maxAniso);
  const carbonTexture = buildCarbonTextures(THREE, maxAniso);
  const neonSignTexture = buildNeonSignTexture(THREE, maxAniso);
  const caliperLcdTexture = buildCaliperLcdTexture(THREE);

  const { butcherBlockMap, butcherBlockNormalMap, butcherBlockRoughnessMap } = buildButcherBlockTextures(THREE, maxAniso);
  const { shopWallMap, shopWallNormalMap, shopWallRoughnessMap } = buildShopWallTextures(THREE, maxAniso);
  const { pegboardMap, pegboardNormalMap, pegboardRoughnessMap } = buildPegboardTextures(THREE, maxAniso);
  const { concreteFloorMap, concreteFloorNormalMap, concreteFloorRoughnessMap } = buildConcreteFloorTextures(THREE, maxAniso);
  const { filamentNormalMap, filamentRoughnessMap } = buildFilamentWindingsTextures(THREE, maxAniso);
  const { plushMinkyMap, plushMinkyNormalMap, plushMinkyRoughnessMap } = buildPlushMinkyFallbackTextures(THREE, maxAniso);
  const { lootBoxMap, lootBoxNormalMap, lootBoxRoughnessMap } = buildLootBoxTextures(THREE, maxAniso);
  const spoolLabelRed = buildSpoolLabelTexture(THREE, "CRIMSON RED", "#e03a48");
  const spoolLabelGreen = buildSpoolLabelTexture(THREE, "UNDEAD GREEN", "#39e668");
  const shopPlaqueTexture = buildShopPlaqueTexture(THREE, maxAniso);
  const garageHdri = buildHdriDataTexture(THREE, "garage");
  const studioHdri = buildHdriDataTexture(THREE, "studio");

  const textures = {
    fdmNormalMap,
    fdmRoughnessMap,
    brushedAluNormalMap,
    brushedAluRoughnessMap,
    gt2BeltMap,
    gt2BeltRoughnessMap,
    gt2BeltNormalMap,
    gt2BeltBumpMap,
    esdMatMap,
    esdMatNormalMap: null,
    esdMatRoughnessMap,
    pcbTexture,
    carbonTexture,
    neonSignTexture,
    caliperLcdTexture,
    butcherBlockMap,
    butcherBlockNormalMap,
    butcherBlockRoughnessMap,
    shopWallMap,
    shopWallNormalMap,
    shopWallRoughnessMap,
    pegboardMap,
    pegboardNormalMap,
    pegboardRoughnessMap,
    concreteFloorMap,
    concreteFloorNormalMap,
    concreteFloorRoughnessMap,
    filamentNormalMap,
    filamentRoughnessMap,
    plushMinkyMap,
    plushMinkyNormalMap,
    plushMinkyRoughnessMap,
    lootBoxMap,
    lootBoxNormalMap,
    lootBoxRoughnessMap,
    spoolLabelRed,
    spoolLabelGreen,
    shopPlaqueTexture,
    garageHdri,
    studioHdri,
    workshopPano: null,
  };

  // Tracked collections for cutaway toggle, RTX transmission toggle, async 2K upgrades & disposal
  const acrylicMeshes = new Set();
  const acrylicMaterials = new Set();
  const transmissiveEntries = new Map();
  const createdMaterials = new Set();
  const plushMaterials = new Set();
  const allAllocatedTextures = new Set(Object.values(textures).filter(Boolean));
  let isCutaway = false;
  let rtxMaterialQuality = true;
  let currentPreset = "garage";
  let isDisposed = false;
  let workshopPanoTex = null;
  let workshopPanoHdr = null;
  let rtxPathTraceMode = false;

  /**
   * Converts an HTMLImageElement panorama into a FloatType RGBA Equirectangular
   * THREE.DataTexture (flipY=false, linear HDR with gentle overhead highlight lift)
   * so BOTH WebGLRenderer IBL and three-gpu-pathtracer@0.0.23 preprocessEnvMap
   * (which requires envMap.image.data TypedArray) work seamlessly.
   */
  function buildHdrDataTextureFromImage(img, w = 1024, h = 512) {
    if (!img) return null;
    try {
      const c = createCanvas(w, h);
      const ctx = c.getContext("2d");
      ctx.drawImage(img, 0, 0, w, h);
      const src = ctx.getImageData(0, 0, w, h).data;
      const dst = new Float32Array(w * h * 4);
      for (let cy = 0; cy < h; cy++) {
        // flipY=false: row 0 = -Y nadir (canvas bottom), row h-1 = +Y zenith (canvas top)
        const dy = h - 1 - cy;
        for (let x = 0; x < w; x++) {
          const sIdx = (cy * w + x) * 4;
          const dIdx = (dy * w + x) * 4;
          const sr = src[sIdx] / 255.0;
          const sg = src[sIdx + 1] / 255.0;
          const sb = src[sIdx + 2] / 255.0;
          let lr = sr <= 0.04045 ? sr / 12.92 : Math.pow((sr + 0.055) / 1.055, 2.4);
          let lg = sg <= 0.04045 ? sg / 12.92 : Math.pow((sg + 0.055) / 1.055, 2.4);
          let lb = sb <= 0.04045 ? sb / 12.92 : Math.pow((sb + 0.055) / 1.055, 2.4);
          // Mild HDR lift on bright workshop ceiling tubes/windows for realistic reflections & MIS
          const luma = lr * 0.2126 + lg * 0.7152 + lb * 0.0722;
          if (luma > 0.72) {
            const t = (luma - 0.72) / 0.28;
            const lift = 1.0 + t * t * 3.8;
            lr *= lift;
            lg *= lift;
            lb *= lift;
          }
          dst[dIdx] = lr;
          dst[dIdx + 1] = lg;
          dst[dIdx + 2] = lb;
          dst[dIdx + 3] = 1.0;
        }
      }
      const hdrTex = new THREE.DataTexture(dst, w, h, THREE.RGBAFormat, THREE.FloatType);
      hdrTex.mapping = THREE.EquirectangularReflectionMapping;
      hdrTex.colorSpace = THREE.LinearSRGBColorSpace;
      hdrTex.wrapS = THREE.RepeatWrapping;
      hdrTex.wrapT = THREE.ClampToEdgeWrapping;
      hdrTex.magFilter = THREE.LinearFilter;
      hdrTex.minFilter = THREE.LinearFilter;
      hdrTex.generateMipmaps = false;
      hdrTex.flipY = false;
      hdrTex.needsUpdate = true;
      allAllocatedTextures.add(hdrTex);
      return hdrTex;
    } catch {
      return null;
    }
  }

  function applyTransmissiveState(mat, cfg) {
    if (!mat || !cfg) return;
    const useDielectric = Boolean(rtxPathTraceMode) || (Boolean(rtxMaterialQuality) && !cfg.pathTraceOnly);
    if (useDielectric) {
      mat.transmission = cfg.rtxTransmission;
      mat.opacity = 1.0;
      mat.transparent = true;
      mat.depthWrite = true;
    } else {
      mat.transmission = 0.0;
      mat.opacity = cfg.fastOpacity;
      mat.transparent = true;
      mat.depthWrite = false;
    }
    mat.needsUpdate = true;
  }

  function registerTransmissiveMaterial(
    mat,
    { rtxTransmission = 0.86, fastOpacity = 0.18, pathTraceOnly = false } = {},
  ) {
    if (!mat) return mat;
    const cfg = { rtxTransmission, fastOpacity, pathTraceOnly: Boolean(pathTraceOnly) };
    transmissiveEntries.set(mat, cfg);
    applyTransmissiveState(mat, cfg);
    return mat;
  }

  function setRtxMaterialQuality(rtxEnabled, isPathTrace = false) {
    rtxMaterialQuality = Boolean(rtxEnabled);
    rtxPathTraceMode = Boolean(isPathTrace);
    for (const [mat, cfg] of transmissiveEntries.entries()) {
      applyTransmissiveState(mat, cfg);
    }
    return rtxMaterialQuality;
  }

  function trackMat(mat) {
    createdMaterials.add(mat);
    return mat;
  }

  /**
   * Creates a Voron/Bambu X1C-grade 3D-printed PETG/PLA MeshPhysicalMaterial
   * with crisp 0.20 mm FDM horizontal layer-line normals & satin bead crests.
   */
  function createPrintedMaterial(hexColor, opts = {}) {
    const useFdmMap = opts.useFdmMap !== false;
    const mat = new THREE.MeshPhysicalMaterial({
      color: new THREE.Color(hexColor ?? 0x262a31),
      metalness: opts.metalness ?? 0.08,
      // Multiply by fdmRoughnessMap (0.26..0.66) -> lush satin bead crests + matte valleys
      roughness: opts.roughness ?? (useFdmMap ? 0.88 : 0.44),
      normalMap: useFdmMap ? fdmNormalMap : null,
      normalScale: new THREE.Vector2(opts.normalScale ?? 0.62, opts.normalScale ?? 0.62),
      roughnessMap: useFdmMap ? fdmRoughnessMap : null,
      clearcoat: opts.clearcoat ?? 0.36,
      clearcoatRoughness: opts.clearcoatRoughness ?? 0.24,
      envMapIntensity: opts.envMapIntensity ?? 1.28,
    });
    if (opts.emissive !== undefined) mat.emissive = new THREE.Color(opts.emissive);
    if (opts.emissiveIntensity !== undefined) mat.emissiveIntensity = opts.emissiveIntensity;
    if (opts.side !== undefined) mat.side = opts.side;
    return trackMat(mat);
  }

  /**
   * Creates a brushed anodized or raw CNC-machined aluminum MeshPhysicalMaterial
   * with subtle longitudinal die-extrusion micro-grain (zero transverse bands).
   */
  function createAluMaterial(hexColor, opts = {}) {
    const mat = new THREE.MeshPhysicalMaterial({
      color: new THREE.Color(hexColor ?? 0x242a33),
      metalness: opts.metalness ?? 0.92,
      // Multiply by brushedAluRoughnessMap (~0.21..0.28) -> crisp satin anodized metal
      roughness: opts.roughness ?? 0.85,
      normalMap: brushedAluNormalMap,
      normalScale: new THREE.Vector2(opts.normalScale ?? 0.08, opts.normalScale ?? 0.08),
      roughnessMap: brushedAluRoughnessMap,
      clearcoat: opts.clearcoat ?? 0.16,
      clearcoatRoughness: opts.clearcoatRoughness ?? 0.24,
      // Omit anisotropy / USE_ANISOTROPY: tangentless ExtrudeGeometry bevel UVs
      // hit normalize(vec3(0)) -> NaN in D3D11 HLSL HalfFloatType buffers.
      envMapIntensity: opts.envMapIntensity ?? 1.65,
    });
    if (opts.side !== undefined) mat.side = opts.side;
    return trackMat(mat);
  }

  /**
   * Physical Smoked PMMA Cast Acrylic dielectric material.
   * CRITICAL: opacity stays 1.0 when transmission > 0 so true physical
   * refraction works identically in WebGLRenderer AND WebGLPathTracer!
   */
  function createAcrylicMaterial(opacityScale = 1.0, opts = {}) {
    const scaleClamped = clamp(Number.isFinite(opacityScale) ? opacityScale : 1.0, 0.2, 2.0);
    // Modulate absorption distance mildly if caller passes a scale while keeping opacity=1.0
    const attDist = opts.attenuationDistance ?? clamp(45.0 / Math.max(0.55, scaleClamped), 26.0, 72.0);
    const mat = new THREE.MeshPhysicalMaterial({
      color: new THREE.Color(opts.color ?? 0xe8f4f9),
      transmission: opts.transmission ?? 0.86,
      ior: opts.ior ?? 1.49,
      thickness: opts.thickness ?? 3.0,
      roughness: opts.roughness ?? 0.03,
      metalness: 0.0,
      envMapIntensity: opts.envMapIntensity ?? 1.6,
      attenuationColor: new THREE.Color(opts.attenuationColor ?? 0x9ec8dc),
      attenuationDistance: attDist,
      opacity: 1.0,
      transparent: true,
      depthWrite: true,
      clearcoat: opts.clearcoat ?? 0.65,
      clearcoatRoughness: opts.clearcoatRoughness ?? 0.02,
      side: opts.side ?? THREE.FrontSide,
    });
    acrylicMaterials.add(mat);
    registerTransmissiveMaterial(mat, {
      rtxTransmission: opts.transmission ?? 0.86,
      fastOpacity: clamp(0.18 * scaleClamped, 0.12, 0.24),
    });
    return trackMat(mat);
  }

  function registerAcrylicMesh(mesh) {
    if (!mesh) return mesh;
    acrylicMeshes.add(mesh);
    mesh.visible = !isCutaway;
    if (mesh.material && mesh.material.isMaterial) {
      acrylicMaterials.add(mesh.material);
    }
    return mesh;
  }

  function setCutaway(enabled) {
    isCutaway = Boolean(enabled);
    for (const m of acrylicMeshes) {
      if (m) m.visible = !isCutaway;
    }
    return isCutaway;
  }

  function getCutaway() {
    return isCutaway;
  }

  /**
   * Creates a soft velvety 2K Nano Banana minky plush fabric MeshPhysicalMaterial
   * with physical sheen — auto-upgrades in-place as soon as 2K JPEGs finish loading.
   */
  function createPlushMaterial(hexColor = 0xff6b9d, opts = {}) {
    const baseColor = new THREE.Color(hexColor ?? 0xff6b9d);
    const sheenTint = baseColor.clone().lerp(new THREE.Color(0xffffff), 0.55);
    const mat = new THREE.MeshPhysicalMaterial({
      color: baseColor,
      map: textures.plushMinkyMap,
      normalMap: textures.plushMinkyNormalMap,
      normalScale: new THREE.Vector2(opts.normalScale ?? 0.95, opts.normalScale ?? 0.95),
      roughnessMap: textures.plushMinkyRoughnessMap,
      roughness: opts.roughness ?? 1.0,
      metalness: 0.0,
      sheen: opts.sheen ?? 0.88,
      sheenRoughness: opts.sheenRoughness ?? 0.62,
      sheenColor: sheenTint,
      envMapIntensity: opts.envMapIntensity ?? 0.88,
    });
    plushMaterials.add(mat);
    return trackMat(mat);
  }

  /**
   * Creates a realistic kraft cardboard or matte-black TH3D Studio electronics prize
   * box MeshPhysicalMaterial with corrugated paperboard fiber PBR micro-detail.
   */
  function createLootBoxMaterial(hexColor = 0xc69664, opts = {}) {
    const baseColor = new THREE.Color(hexColor ?? 0xc69664);
    const mat = new THREE.MeshPhysicalMaterial({
      color: baseColor,
      map: textures.lootBoxMap,
      normalMap: textures.lootBoxNormalMap,
      normalScale: new THREE.Vector2(opts.normalScale ?? 0.42, opts.normalScale ?? 0.42),
      roughnessMap: textures.lootBoxRoughnessMap,
      roughness: opts.roughness ?? 0.96,
      metalness: opts.metalness ?? 0.02,
      clearcoat: opts.clearcoat ?? 0.08,
      clearcoatRoughness: opts.clearcoatRoughness ?? 0.62,
      envMapIntensity: opts.envMapIntensity ?? 0.92,
    });
    return trackMat(mat);
  }

  // Shared core PBR materials dictionary
  const materials = {
    petgDark: createPrintedMaterial(0x23282f, { clearcoat: 0.14, clearcoatRoughness: 0.44 }),
    petgCrimson: createPrintedMaterial(0xc42838, { clearcoat: 0.24, clearcoatRoughness: 0.34 }),
    petgAmber: createPrintedMaterial(0xe39b1e, { clearcoat: 0.22, clearcoatRoughness: 0.34 }),
    petgOrange: createPrintedMaterial(0xe06e22, { clearcoat: 0.20, clearcoatRoughness: 0.36 }),
    filamentGreen: trackMat(new THREE.MeshPhysicalMaterial({
      color: 0x36e664,
      metalness: 0.06,
      roughness: 0.28,
      clearcoat: 0.55,
      clearcoatRoughness: 0.20,
      envMapIntensity: 1.2,
    })),
    aluBlack: createAluMaterial(0x242a33, { metalness: 0.92, roughness: 0.85, normalScale: 0.08, clearcoat: 0.16, clearcoatRoughness: 0.24, envMapIntensity: 1.65 }),
    aluRaw: createAluMaterial(0xdce3ea, { metalness: 0.96, roughness: 0.65, normalScale: 0.06, clearcoat: 0.10, clearcoatRoughness: 0.22, envMapIntensity: 1.65 }),
    steel: createAluMaterial(0xc4ced4, { metalness: 0.95, roughness: 0.68, normalScale: 0.16 }),
    chrome: trackMat(new THREE.MeshPhysicalMaterial({
      color: 0xe6edf2,
      metalness: 1.0,
      roughness: 0.08,
      envMapIntensity: 1.55,
    })),
    brass: createAluMaterial(0xd4a846, { metalness: 0.94, roughness: 0.78, normalScale: 0.18 }),
    pomWheel: trackMat(new THREE.MeshPhysicalMaterial({
      color: 0x16191e,
      metalness: 0.04,
      roughness: 0.34,
      clearcoat: 0.28,
      clearcoatRoughness: 0.32,
      envMapIntensity: 1.05,
    })),
    rubberFoot: trackMat(new THREE.MeshStandardMaterial({
      color: 0x121518,
      metalness: 0.0,
      roughness: 0.92,
    })),
    gt2Belt: trackMat(new THREE.MeshStandardMaterial({
      color: 0xffffff,
      map: gt2BeltMap,
      roughnessMap: gt2BeltRoughnessMap,
      metalness: 0.05,
      roughness: 1.0,
      normalMap: gt2BeltNormalMap,
      normalScale: new THREE.Vector2(0.85, 0.85),
      bumpMap: gt2BeltBumpMap,
      bumpScale: 0.48,
    })),
    pcbEzBoard: trackMat(new THREE.MeshPhysicalMaterial({
      map: pcbTexture,
      metalness: 0.18,
      roughness: 0.44,
      clearcoat: 0.32,
      clearcoatRoughness: 0.28,
      envMapIntensity: 1.15,
    })),
    esdMat: trackMat(new THREE.MeshStandardMaterial({
      map: esdMatMap,
      normalMap: null,
      normalScale: new THREE.Vector2(0.32, 0.32),
      roughnessMap: esdMatRoughnessMap,
      roughness: 1.0,
      metalness: 0.04,
      envMapIntensity: 0.92,
    })),
    plushMinky: createPlushMaterial(0xf4f4f6),
    lootBoxKraft: createLootBoxMaterial(0xc89966),
    lootBoxBlack: createLootBoxMaterial(0x232730, { clearcoat: 0.14, clearcoatRoughness: 0.48 }),
    filamentRedSpool: trackMat(new THREE.MeshPhysicalMaterial({
      color: 0xcc2e3a,
      metalness: 0.04,
      roughness: 0.90,
      normalMap: filamentNormalMap,
      normalScale: new THREE.Vector2(0.85, 0.85),
      roughnessMap: filamentRoughnessMap,
      clearcoat: 0.38,
      clearcoatRoughness: 0.22,
      envMapIntensity: 1.25,
    })),
    filamentGreenSpool: trackMat(new THREE.MeshPhysicalMaterial({
      color: 0x36d95f,
      metalness: 0.04,
      roughness: 0.90,
      normalMap: filamentNormalMap,
      normalScale: new THREE.Vector2(0.85, 0.85),
      roughnessMap: filamentRoughnessMap,
      clearcoat: 0.42,
      clearcoatRoughness: 0.20,
      envMapIntensity: 1.25,
    })),
    butcherBlock: trackMat(new THREE.MeshPhysicalMaterial({
      map: butcherBlockMap,
      normalMap: butcherBlockNormalMap,
      normalScale: new THREE.Vector2(0.45, 0.45),
      roughnessMap: butcherBlockRoughnessMap,
      roughness: 1.0,
      metalness: 0.0,
      clearcoat: 0.28,
      clearcoatRoughness: 0.34,
      envMapIntensity: 1.0,
    })),
    butcherBlockEdge: trackMat(new THREE.MeshStandardMaterial({
      color: 0x805632,
      roughness: 0.48,
      metalness: 0.0,
    })),
    shopWall: trackMat(new THREE.MeshStandardMaterial({
      map: shopWallMap,
      normalMap: shopWallNormalMap,
      normalScale: new THREE.Vector2(0.65, 0.65),
      roughnessMap: shopWallRoughnessMap,
      roughness: 1.0,
      metalness: 0.04,
    })),
    pegboard: trackMat(new THREE.MeshStandardMaterial({
      map: pegboardMap,
      normalMap: pegboardNormalMap,
      normalScale: new THREE.Vector2(0.85, 0.85),
      roughnessMap: pegboardRoughnessMap,
      roughness: 1.0,
      metalness: 0.02,
    })),
    darkSteel: createAluMaterial(0x1f252a, { metalness: 0.76, roughness: 1.25, normalScale: 0.24 }),
    oakTrim: trackMat(new THREE.MeshStandardMaterial({
      color: 0x6e4a2c,
      metalness: 0.0,
      roughness: 0.56,
    })),
    garageFloor: trackMat(new THREE.MeshStandardMaterial({
      map: concreteFloorMap,
      normalMap: concreteFloorNormalMap,
      normalScale: new THREE.Vector2(0.40, 0.40),
      roughnessMap: concreteFloorRoughnessMap,
      roughness: 1.0,
      metalness: 0.08,
    })),
    carbonCyclorama: trackMat(new THREE.MeshStandardMaterial({
      map: carbonTexture,
      color: 0x808c96,
      metalness: 0.28,
      roughness: 0.52,
      envMapIntensity: 0.95,
    })),
    acrylic: createAcrylicMaterial(1.0),
  };

  // Build physical environments attached directly to cadRoot (mm Z-up, Z=0 flush)
  const envGroup = new THREE.Group();
  envGroup.name = "necroclaw_env_root";
  const garage = buildGarageEnvironment(THREE, textures, materials);
  const studio = buildStudioEnvironment(THREE, materials);
  envGroup.add(garage.group, studio.group);

  if (cadRoot) {
    cadRoot.add(envGroup);
  } else if (scene) {
    scene.add(envGroup);
  }

  // Dual environment switcher (bright 4800K DSLR workshop vs dark carbon studio)
  function applyEnvironmentLighting(p) {
    if (!scene) return;
    if (p === "studio") {
      scene.environment = studioHdri;
      if ("environmentIntensity" in scene) {
        scene.environmentIntensity = 0.78;
      }
      scene.background = new THREE.Color(0x090b0f);
      if ("backgroundBlurriness" in scene) scene.backgroundBlurriness = 0.0;
      if ("backgroundIntensity" in scene) scene.backgroundIntensity = 1.0;
      scene.fog = null;
    } else {
      // Bright, realistic 4800K DSLR-lit Maker Workshop — FloatType DataTexture IBL
      // guarantees three-gpu-pathtracer@0.0.23 preprocessEnvMap compatibility!
      scene.environment = workshopPanoHdr || garageHdri;
      if ("environmentIntensity" in scene) {
        scene.environmentIntensity = workshopPanoHdr ? 1.15 : 1.18;
      }
      scene.background = workshopPanoTex || new THREE.Color(0xcbd2da);
      if ("backgroundBlurriness" in scene) {
        scene.backgroundBlurriness = workshopPanoTex ? 0.06 : 0.0;
      }
      if ("backgroundIntensity" in scene) {
        scene.backgroundIntensity = workshopPanoTex ? 0.78 : 1.0;
      }
      scene.fog = null;
    }
  }

  function setEnvironmentPreset(preset = "garage") {
    const p = preset === "studio" ? "studio" : "garage";
    currentPreset = p;

    garage.group.visible = p === "garage";
    studio.group.visible = p === "studio";

    applyEnvironmentLighting(p);

    return p;
  }

  function getEnvironmentPreset() {
    return currentPreset;
  }

  // Activate default "garage" immediately
  setEnvironmentPreset("garage");

  // --- Async 2K Nano Banana PBR JPEG + 4K Workshop Panorama Loader (graceful fallback) ---
  const TEX_BASE = "/web3d/textures/";
  const texLoader = typeof THREE.TextureLoader === "function" ? new THREE.TextureLoader() : null;

  function load2kTexture(filename, { isColor = false, repeat = null, isEquirect = false } = {}, onLoad) {
    if (!texLoader) return;
    texLoader.load(
      `${TEX_BASE}${filename}`,
      (tex) => {
        if (isDisposed) {
          tex.dispose();
          return;
        }
        tex.colorSpace = isColor ? THREE.SRGBColorSpace : THREE.NoColorSpace;
        tex.anisotropy = maxAniso;
        tex.generateMipmaps = true;
        tex.minFilter = THREE.LinearMipmapLinearFilter;
        tex.magFilter = THREE.LinearFilter;
        if (isEquirect) {
          tex.mapping = THREE.EquirectangularReflectionMapping;
          tex.wrapS = THREE.RepeatWrapping;
          tex.wrapT = THREE.ClampToEdgeWrapping;
        } else {
          tex.wrapS = THREE.RepeatWrapping;
          tex.wrapT = THREE.RepeatWrapping;
          if (repeat) tex.repeat.set(repeat[0], repeat[1]);
        }
        tex.needsUpdate = true;
        allAllocatedTextures.add(tex);
        if (typeof onLoad === "function") onLoad(tex);
      },
      undefined,
      () => {
        // Silent graceful fallback to procedural texture if file is unavailable
      },
    );
  }

  function load2kPbrSet(prefix, repeat, targetMat, texKeys, normalScaleVec = null) {
    load2kTexture(`${prefix}_albedo.jpg`, { isColor: true, repeat }, (t) => {
      textures[texKeys.map] = t;
      if (targetMat) {
        targetMat.map = t;
        targetMat.needsUpdate = true;
      }
    });
    load2kTexture(`${prefix}_normal.jpg`, { isColor: false, repeat }, (t) => {
      textures[texKeys.normal] = t;
      if (targetMat) {
        targetMat.normalMap = t;
        if (normalScaleVec) targetMat.normalScale.set(normalScaleVec[0], normalScaleVec[1]);
        targetMat.needsUpdate = true;
      }
    });
    load2kTexture(`${prefix}_roughness.jpg`, { isColor: false, repeat }, (t) => {
      textures[texKeys.rough] = t;
      if (targetMat) {
        targetMat.roughnessMap = t;
        targetMat.roughness = 1.0;
        targetMat.needsUpdate = true;
      }
    });
  }

  // Kick off async 2K PBR upgrades in parallel (zero render blocking!)
  load2kPbrSet(
    "butcher_block_maple",
    [1.4, 1.0],
    materials.butcherBlock,
    { map: "butcherBlockMap", normal: "butcherBlockNormalMap", rough: "butcherBlockRoughnessMap" },
    [0.52, 0.52],
  );
  load2kPbrSet(
    "esd_mat_green",
    [1.0, 1.0],
    materials.esdMat,
    { map: "esdMatMap", normal: "esdMatNormalMap", rough: "esdMatRoughnessMap" },
    [0.30, 0.30],
  );
  load2kPbrSet(
    "cmu_cinderblock_wall",
    [3.5, 2.2],
    materials.shopWall,
    { map: "shopWallMap", normal: "shopWallNormalMap", rough: "shopWallRoughnessMap" },
    [0.78, 0.78],
  );
  load2kPbrSet(
    "pegboard_brown",
    [4.5, 2.2],
    materials.pegboard,
    { map: "pegboardMap", normal: "pegboardNormalMap", rough: "pegboardRoughnessMap" },
    [0.92, 0.92],
  );
  load2kPbrSet(
    "epoxy_concrete_floor",
    [7.0, 7.0],
    materials.garageFloor,
    { map: "concreteFloorMap", normal: "concreteFloorNormalMap", rough: "concreteFloorRoughnessMap" },
    [0.45, 0.45],
  );

  // 2K Nano Banana Plush Minky Fabric -> upgrades shared plushMinky + all createPlushMaterial() toys!
  const plushRepeat = [2.2, 2.2];
  load2kTexture("plush_minky_fabric_albedo.jpg", { isColor: true, repeat: plushRepeat }, (t) => {
    textures.plushMinkyMap = t;
    for (const m of plushMaterials) {
      m.map = t;
      m.needsUpdate = true;
    }
  });
  load2kTexture("plush_minky_fabric_normal.jpg", { isColor: false, repeat: plushRepeat }, (t) => {
    textures.plushMinkyNormalMap = t;
    for (const m of plushMaterials) {
      m.normalMap = t;
      m.needsUpdate = true;
    }
  });
  load2kTexture("plush_minky_fabric_roughness.jpg", { isColor: false, repeat: plushRepeat }, (t) => {
    textures.plushMinkyRoughnessMap = t;
    for (const m of plushMaterials) {
      m.roughnessMap = t;
      m.needsUpdate = true;
    }
  });

  // 4096x2048 Bright 4800K DSLR Maker Workshop Equirectangular Panorama
  load2kTexture("maker_workshop_pano.jpg", { isColor: true, isEquirect: true }, (t) => {
    workshopPanoTex = t;
    textures.workshopPano = t;
    const hdr = buildHdrDataTextureFromImage(t.image, 1024, 512);
    if (hdr) {
      workshopPanoHdr = hdr;
      textures.workshopPanoHdr = hdr;
    }
    if (currentPreset === "garage") {
      applyEnvironmentLighting("garage");
    }
  });

  const envMeshes = [...garage.ssrMeshes, ...studio.ssrMeshes];

  function dispose() {
    isDisposed = true;
    envGroup.traverse((obj) => {
      if (obj.geometry && typeof obj.geometry.dispose === "function") {
        obj.geometry.dispose();
      }
      if (obj.material) {
        const list = Array.isArray(obj.material) ? obj.material : [obj.material];
        for (const m of list) {
          if (!createdMaterials.has(m) && typeof m.dispose === "function") {
            m.dispose();
          }
        }
      }
    });
    if (envGroup.parent) envGroup.parent.remove(envGroup);
    for (const m of createdMaterials) {
      m.dispose();
    }
    createdMaterials.clear();
    plushMaterials.clear();
    acrylicMeshes.clear();
    acrylicMaterials.clear();
    transmissiveEntries.clear();
    for (const tex of allAllocatedTextures) {
      if (tex && typeof tex.dispose === "function") tex.dispose();
    }
    allAllocatedTextures.clear();
  }

  return {
    textures,
    materials,
    plushMinky: materials.plushMinky,
    envGroup,
    envMeshes,
    garageMeshes: garage.ssrMeshes,
    studioMeshes: studio.ssrMeshes,
    createPrintedMaterial,
    createAluMaterial,
    createAcrylicMaterial,
    createPlushMaterial,
    createLootBoxMaterial,
    registerAcrylicMesh,
    registerTransmissiveMaterial,
    setRtxMaterialQuality,
    getRtxMaterialQuality: () => rtxMaterialQuality,
    setEnvironmentPreset,
    getEnvironmentPreset,
    setCutaway,
    getCutaway,
    dispose,
  };
}
