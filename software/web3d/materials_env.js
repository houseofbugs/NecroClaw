/**
 * NecroClaw 3D Simulator — Procedural PBR Micro-Textures, Physical Dielectric
 * PMMA Acrylic & Dual Switchable HDRI + Physical 3D Environments.
 *
 * 100% self-contained (Canvas/DataTexture only — zero external .hdr or images).
 * Dual-compatible with Three.js r165 WebGLRenderer AND three-gpu-pathtracer@0.0.23:
 *   - Uses regular THREE.Mesh nodes only (NO InstancedMesh, NO Line/GridHelper)
 *   - Uses explicit equirectangular FloatType RGBA DataTexture on scene.environment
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

/** 0.2 mm FDM horizontal layer-line ridges + subtle micro-extrusion roughness. */
function buildFdmTextures(THREE, maxAniso) {
  const w = 512;
  const h = 512;
  const rng = mulberry32(0x4e454352);
  const heights = new Float32Array(w * h);
  const rough = new Float32Array(w * h);

  const layers = 64; // 64 horizontal 0.2 mm beads across 512 px tile
  const rowJitter = new Float32Array(layers);
  const rowPhase = new Float32Array(layers);
  const rowRough = new Float32Array(layers);
  for (let l = 0; l < layers; l++) {
    rowJitter[l] = (rng() - 0.5) * 0.16;
    rowPhase[l] = rng() * Math.PI * 2;
    rowRough[l] = (rng() - 0.5) * 0.08;
  }

  for (let y = 0; y < h; y++) {
    const ly = (y / h) * layers;
    const lIdx = Math.floor(ly) % layers;
    const frac = ly - Math.floor(ly);
    // Squished semicircular extruded bead profile (sharp crease valley, broad crest)
    const bead = Math.pow(Math.max(0, Math.sin(frac * Math.PI)), 0.55);
    const valley = Math.pow(1.0 - Math.abs(frac - 0.5) * 2.0, 2.0);
    const j = rowJitter[lIdx];
    const ph = rowPhase[lIdx];
    const rr = rowRough[lIdx];

    for (let x = 0; x < w; x++) {
      const u = x / w;
      const microWave =
        Math.sin(u * Math.PI * 2 * 3 + ph) * 0.045 +
        Math.sin(u * Math.PI * 2 * 11 + ph * 1.7) * 0.025 +
        Math.sin(u * Math.PI * 2 * 29 + y * 0.19) * 0.014;
      const grain = (rng() - 0.5) * 0.045;
      const idx = y * w + x;
      heights[idx] = clamp(bead * (0.86 + j) + microWave + grain * 0.6, 0, 1.2);
      // Creases slightly rougher (0.64), bead crests slightly satin/glossier (0.40)
      rough[idx] = clamp(0.64 - valley * 0.22 + rr + microWave * 0.3 + grain * 0.4, 0.34, 0.78);
    }
  }

  const repeat = [2.4, 2.4];
  return {
    fdmNormalMap: heightToNormalTexture(THREE, heights, w, h, 3.1, { anisotropy: maxAniso, repeat }),
    fdmRoughnessMap: grayscaleToDataTexture(THREE, rough, w, h, { anisotropy: maxAniso, repeat }),
  };
}

/** Fine directional brushed grain for anodized black 2040/2020 & machined alu. */
function buildBrushedAluTextures(THREE, maxAniso) {
  const w = 512;
  const h = 512;
  const rng = mulberry32(0x414c554d);
  const heights = new Float32Array(w * h);
  const rough = new Float32Array(w * h);

  // Build row-correlated streaks with slow longitudinal modulation
  for (let y = 0; y < h; y++) {
    const baseStreak = (rng() - 0.5) * 0.58 + Math.sin(y * 0.42) * 0.08 + Math.sin(y * 1.7) * 0.06;
    const fineStreak = (rng() - 0.5) * 0.30;
    const ph = rng() * Math.PI * 2;
    let walker = 0;
    for (let x = 0; x < w; x++) {
      walker = walker * 0.96 + (rng() - 0.5) * 0.09;
      const taper = Math.sin((x / w) * Math.PI * 2 * 2 + ph) * 0.06;
      const hVal = 0.5 + baseStreak + fineStreak * 0.7 + walker * 2.2 + taper;
      const idx = y * w + x;
      heights[idx] = clamp(hVal, 0, 1);
      // Brushed metal roughness centered ~0.28..0.38 so metalness=0.88 pops crisply
      rough[idx] = clamp(0.31 + (baseStreak + walker) * 0.16 + (rng() - 0.5) * 0.03, 0.18, 0.46);
    }
  }

  return {
    brushedAluNormalMap: heightToNormalTexture(THREE, heights, w, h, 2.2, { anisotropy: maxAniso }),
    brushedAluRoughnessMap: grayscaleToDataTexture(THREE, rough, w, h, { anisotropy: maxAniso }),
  };
}

/** 2 mm pitch moulded GT2 neoprene tooth ridges + fiberglass weave (UV-scrollable). */
function buildGt2BeltTextures(THREE, maxAniso) {
  const w = 512;
  const h = 128;
  const rng = mulberry32(0x47543242);
  const heights = new Float32Array(w * h);
  const bump = new Float32Array(w * h);

  const teeth = 16; // 16 GT2 teeth per tile along U (X)
  for (let y = 0; y < h; y++) {
    const v = y / h;
    // Slight molded sidewall lip fade at extreme edges
    const edgeBevel = smoothstep(0.0, 0.06, v) * smoothstep(1.0, 0.94, v);
    const weaveY = Math.sin(v * Math.PI * 2 * 18) * 0.04;
    for (let x = 0; x < w; x++) {
      const phase = ((x / w) * teeth) % 1.0;
      // Rounded trapezoidal GT2 tooth profile
      const dist = Math.abs(phase - 0.5);
      const tooth = smoothstep(0.31, 0.13, dist);
      const weaveX = Math.sin((x / w) * Math.PI * 2 * 48 + y * 0.15) * 0.03;
      const rubberGrain = (rng() - 0.5) * 0.05;
      const hVal = clamp((0.12 + tooth * 0.80) * edgeBevel + weaveX + weaveY + rubberGrain, 0, 1);
      const idx = y * w + x;
      heights[idx] = hVal;
      bump[idx] = hVal;
    }
  }

  return {
    gt2BeltNormalMap: heightToNormalTexture(THREE, heights, w, h, 4.4, { anisotropy: maxAniso }),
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
        // --- Late-Night TH3D Undead Maker Garage HDRI ---
        const sky = Math.max(0, dy);
        const floor = Math.max(0, -dy);
        const horizon = Math.exp(-Math.pow(dy * 3.8, 2));

        // Base ambient dome (moody cool slate ceiling, warm dark floor bounce)
        r = 0.045 + sky * 0.08 + horizon * 0.09 + floor * 0.14;
        g = 0.062 + sky * 0.11 + horizon * 0.12 + floor * 0.12;
        b = 0.075 + sky * 0.14 + horizon * 0.11 + floor * 0.09;

        // Dual overhead LED shop light tubes (8x–13x HDR float radiance)
        const t1 = rectLightContribution(dx, dy, dz, tube1Dir, [1, 0, 0], [0, -0.23, 0.97], 1.15, 0.08, 0.04);
        const t2 = rectLightContribution(dx, dy, dz, tube2Dir, [1, 0, 0], [0, 0.29, 0.95], 1.15, 0.08, 0.04);
        const led = t1 * 12.2 + t2 * 9.8;
        r += led * 0.94;
        g += led * 1.0;
        b += led * 1.08;

        // Toxic-green wall neon tube strip behind bench (-Z in Three.js)
        const neonG = rectLightContribution(dx, dy, dz, neonBackDir, [1, 0, 0], [0, 0.97, 0.22], 0.95, 0.12, 0.09);
        r += neonG * 0.75;
        g += neonG * 5.2;
        b += neonG * 1.6;

        // Warm amber/crimson side bench accent strip
        const neonA = rectLightContribution(dx, dy, dz, warmRightDir, [-0.46, 0, 0.89], [0, 1, 0], 0.42, 0.24, 0.16);
        r += neonA * 4.4;
        g += neonA * 1.95;
        b += neonA * 0.65;

        // Cool cyan-teal rim window on rear-left
        const rimL = rectLightContribution(dx, dy, dz, rimLeftDir, [0.40, 0, -0.92], [0, 1, 0], 0.62, 0.36, 0.18);
        r += rimL * 1.15;
        g += rimL * 2.55;
        b += rimL * 3.1;

        // Subtle overhead fill halo so dark anodized extrusions separate cleanly
        const zenithGlow = Math.pow(sky, 4.0) * 0.55;
        r += zenithGlow * 0.75;
        g += zenithGlow * 0.88;
        b += zenithGlow * 1.05;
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

  // --- Heavy Industrial Workbench Top (1400 x 950 mm, steel core + oak trim) ---
  // Centered around machine (X=210, D=220). Top of steel slab at Z = -2.0 so
  // the 2.0 mm ESD mat sits at Z = -2.0..0.0 with zero z-fighting.
  const benchW = 1400;
  const benchD = 950;
  const benchCx = 210;
  const benchCd = 220;

  const benchSlab = makeBox(THREE, group, benchW, benchD, 36, benchCx, benchCd, -20.0, mats.darkSteel, false, true);
  ssrMeshes.push(benchSlab);

  // Oak front/side/rear butcher-block edge trim (Z = -40..-1.6, flush bezel around mat)
  makeBox(THREE, group, benchW + 24, 24, 40, benchCx, benchCd - benchD / 2 - 12, -21.8, mats.oakTrim, false, true);
  makeBox(THREE, group, benchW + 24, 24, 40, benchCx, benchCd + benchD / 2 + 12, -21.8, mats.oakTrim, false, true);
  makeBox(THREE, group, 24, benchD, 40, benchCx - benchW / 2 - 12, benchCd, -21.8, mats.oakTrim, false, true);
  makeBox(THREE, group, 24, benchD, 40, benchCx + benchW / 2 + 12, benchCd, -21.8, mats.oakTrim, false, true);

  // Steel frame skirt + 4 heavy bench legs extending downward
  for (const lx of [benchCx - 640, benchCx + 640]) {
    for (const ld of [benchCd - 410, benchCd + 410]) {
      makeBox(THREE, group, 48, 48, 820, lx, ld, -448, mats.aluBlack, false, false);
    }
  }
  makeBox(THREE, group, 1320, 40, 40, benchCx, benchCd - 410, -68, mats.aluBlack, false, false);
  makeBox(THREE, group, 1320, 40, 40, benchCx, benchCd + 410, -68, mats.aluBlack, false, false);

  // Dark concrete workshop floor far beneath bench (prevents void under bench)
  const garageFloor = makeBox(THREE, group, 4200, 3600, 20, benchCx, benchCd + 200, -868, mats.garageFloor, false, true);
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

  // --- Rear Industrial Wall + Glowing TH3D / NECROCLAW Neon Sign ---
  // Wall sits behind workbench at D = 735 mm, facing front (-D CAD / +Z Three.js)
  const backWallMat = new THREE.MeshStandardMaterial({
    color: 0x12181c,
    roughness: 0.88,
    metalness: 0.14,
    side: THREE.FrontSide,
  });
  const backWall = new THREE.Mesh(new THREE.PlaneGeometry(3600, 2050), backWallMat);
  backWall.position.set(benchCx, 735, 165);
  // PlaneGeometry default normal is +Z; rotate so normal faces -Y (toward viewer front D=0)
  backWall.rotation.x = Math.PI / 2;
  backWall.receiveShadow = true;
  group.add(backWall);

  // Vertical industrial rack uprights flanking bench rear edge
  for (const rx of [-360, 780]) {
    makeBox(THREE, group, 30, 30, 1080, rx, 706, 510, mats.aluBlack, true, true);
  }
  makeBox(THREE, group, 1180, 26, 26, benchCx, 706, 980, mats.aluBlack, true, true);

  // Subtle wall-mounted LED cove bounce bar along top rear of wall
  const rearStripMat = new THREE.MeshStandardMaterial({
    color: 0x39ff6a,
    emissive: 0x39ff6a,
    emissiveIntensity: 3.4,
    roughness: 0.2,
    metalness: 0.0,
  });
  makeBox(THREE, group, 1100, 8, 8, benchCx, 726, 86, rearStripMat, false, false);

  // Main Glowing "NECROCLAW / TH3D" Neon Sign Plaque (D = 716 mm, facing front -D)
  const signTex = textures.neonSignTexture;
  const signW = 920;
  const signH = 345;
  const signZ = 655;
  const signBack = makeBox(THREE, group, signW + 24, 18, signH + 24, benchCx, 720, signZ, mats.aluBlack, true, false);
  ssrMeshes.push(signBack);

  const signFaceMat = new THREE.MeshStandardMaterial({
    map: signTex,
    emissive: new THREE.Color(0xffffff),
    emissiveMap: signTex,
    emissiveIntensity: 2.35,
    roughness: 0.35,
    metalness: 0.15,
  });
  const signFace = new THREE.Mesh(new THREE.PlaneGeometry(signW, signH), signFaceMat);
  signFace.position.set(benchCx, 709.5, signZ);
  signFace.rotation.x = Math.PI / 2;
  group.add(signFace);

  // Physical HDR neon glass tube border rails around sign (toxic green top/bot + crimson sides)
  const tubeGreenMat = new THREE.MeshStandardMaterial({
    color: 0x7aff9a,
    emissive: 0x39ff6a,
    emissiveIntensity: 5.5,
    roughness: 0.12,
    metalness: 0.0,
  });
  const tubeAmberMat = new THREE.MeshStandardMaterial({
    color: 0xffb366,
    emissive: 0xff5428,
    emissiveIntensity: 5.2,
    roughness: 0.12,
    metalness: 0.0,
  });
  makeCyl(THREE, group, 4.5, 4.5, signW + 8, 12, benchCx, 704, signZ + signH / 2 + 2, tubeGreenMat, 0, 0, Math.PI / 2, false, false);
  makeCyl(THREE, group, 4.5, 4.5, signW + 8, 12, benchCx, 704, signZ - signH / 2 - 2, tubeGreenMat, 0, 0, Math.PI / 2, false, false);
  makeCyl(THREE, group, 4.5, 4.5, signH + 6, 12, benchCx - signW / 2 - 2, 704, signZ, tubeAmberMat, Math.PI / 2, 0, 0, false, false);
  makeCyl(THREE, group, 4.5, 4.5, signH + 6, 12, benchCx + signW / 2 + 2, 704, signZ, tubeAmberMat, Math.PI / 2, 0, 0, false, false);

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

  function addSpool(ox, filamentMat) {
    const sp = new THREE.Group();
    sp.position.set(ox, 0, 198);
    // Two matte charcoal flanges
    makeCyl(THREE, sp, 96, 96, 5, 32, -32, 0, 0, mats.petgDark, 0, 0, Math.PI / 2, true, true);
    makeCyl(THREE, sp, 96, 96, 5, 32, 32, 0, 0, mats.petgDark, 0, 0, Math.PI / 2, true, true);
    // Wound glossy filament drum
    makeCyl(THREE, sp, 78, 78, 58, 32, 0, 0, 0, filamentMat, 0, 0, Math.PI / 2, true, true);
    // Center bore hub
    makeCyl(THREE, sp, 28, 28, 66, 20, 0, 0, 0, mats.aluBlack, 0, 0, Math.PI / 2, true, true);
    rack.add(sp);
  }
  addSpool(-42, mats.petgCrimson);
  addSpool(42, mats.filamentGreen);
  group.add(rack);

  // 3) Front-Right: Digital Vernier Calipers resting flush on ESD mat / steel top
  const cal = new THREE.Group();
  cal.position.set(575, 45, 0.0);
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
  cycMesh.receiveShadow = true;
  group.add(cycMesh);
  ssrMeshes.push(cycMesh);

  // Subtle recessed dark-steel circular plinth turntable halo flush at Z = 0.0..1.2
  const plinth = makeCyl(THREE, group, 345, 355, 2.0, 64, 210, 210, -1.0, mats.darkSteel, Math.PI / 2, 0, 0, false, true);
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
  addSoftbox(210, 120, 1080, 920, 420, 0xf8fbff, 7.2, [210, 210, 240]);
  // 2) Tall left cool-white strip softbox
  addSoftbox(-820, 140, 440, 240, 760, 0xd8ecff, 6.2, [210, 210, 280]);
  // 3) Rear-right warm rim softbox
  addSoftbox(1140, 560, 520, 380, 620, 0xffe0b8, 5.8, [210, 210, 260]);

  return { group, ssrMeshes };
}

// ---------------------------------------------------------------------------
// 4. Main Exported Factory
// ---------------------------------------------------------------------------

export function createMaterialsAndEnvironment({ THREE, renderer, scene, cadRoot }) {
  const maxAniso = renderer?.capabilities?.getMaxAnisotropy
    ? Math.min(8, renderer.capabilities.getMaxAnisotropy())
    : 4;

  // Build all procedural textures (zero external fetches)
  const { fdmNormalMap, fdmRoughnessMap } = buildFdmTextures(THREE, maxAniso);
  const { brushedAluNormalMap, brushedAluRoughnessMap } = buildBrushedAluTextures(THREE, maxAniso);
  const { gt2BeltNormalMap, gt2BeltBumpMap } = buildGt2BeltTextures(THREE, maxAniso);
  const { esdMatMap, esdMatRoughnessMap } = buildEsdMatTextures(THREE, maxAniso);
  const pcbTexture = buildPcbTexture(THREE, maxAniso);
  const carbonTexture = buildCarbonTextures(THREE, maxAniso);
  const neonSignTexture = buildNeonSignTexture(THREE, maxAniso);
  const caliperLcdTexture = buildCaliperLcdTexture(THREE);

  const garageHdri = buildHdriDataTexture(THREE, "garage");
  const studioHdri = buildHdriDataTexture(THREE, "studio");

  const textures = {
    fdmNormalMap,
    fdmRoughnessMap,
    brushedAluNormalMap,
    brushedAluRoughnessMap,
    gt2BeltNormalMap,
    gt2BeltBumpMap,
    esdMatMap,
    esdMatRoughnessMap,
    pcbTexture,
    carbonTexture,
    neonSignTexture,
    caliperLcdTexture,
    garageHdri,
    studioHdri,
  };

  // Tracked collections for cutaway toggle & disposal
  const acrylicMeshes = new Set();
  const acrylicMaterials = new Set();
  const createdMaterials = new Set();
  let isCutaway = false;
  let currentPreset = "garage";

  function trackMat(mat) {
    createdMaterials.add(mat);
    return mat;
  }

  /**
   * Creates a 3D-printed PETG/PLA MeshPhysicalMaterial with crisp 0.2 mm FDM
   * horizontal layer-line normals & micro-extrusion roughness variation.
   */
  function createPrintedMaterial(hexColor, opts = {}) {
    const useFdmMap = opts.useFdmMap !== false;
    const mat = new THREE.MeshPhysicalMaterial({
      color: new THREE.Color(hexColor ?? 0x262a31),
      metalness: opts.metalness ?? 0.08,
      // Multiply by fdmRoughnessMap (~0.40..0.64) -> satin PETG sheen
      roughness: opts.roughness ?? (useFdmMap ? 0.94 : 0.48),
      normalMap: useFdmMap ? fdmNormalMap : null,
      normalScale: new THREE.Vector2(opts.normalScale ?? 0.38, opts.normalScale ?? 0.38),
      roughnessMap: useFdmMap ? fdmRoughnessMap : null,
      clearcoat: opts.clearcoat ?? 0.16,
      clearcoatRoughness: opts.clearcoatRoughness ?? 0.40,
      envMapIntensity: opts.envMapIntensity ?? 1.05,
    });
    if (opts.emissive !== undefined) mat.emissive = new THREE.Color(opts.emissive);
    if (opts.emissiveIntensity !== undefined) mat.emissiveIntensity = opts.emissiveIntensity;
    if (opts.side !== undefined) mat.side = opts.side;
    return trackMat(mat);
  }

  /**
   * Creates a brushed anodized or raw machined aluminum MeshPhysicalMaterial
   * with directional micro-grain normals, roughness, and anisotropy.
   */
  function createAluMaterial(hexColor, opts = {}) {
    const mat = new THREE.MeshPhysicalMaterial({
      color: new THREE.Color(hexColor ?? 0x1b2026),
      metalness: opts.metalness ?? 0.88,
      // Multiply by brushedAluRoughnessMap (~0.24..0.38)
      roughness: opts.roughness ?? 0.96,
      normalMap: brushedAluNormalMap,
      normalScale: new THREE.Vector2(opts.normalScale ?? 0.28, opts.normalScale ?? 0.28),
      roughnessMap: brushedAluRoughnessMap,
      // Omit anisotropy / USE_ANISOTROPY: tangentless ExtrudeGeometry bevel UVs
      // hit normalize(vec3(0)) -> NaN in D3D11 HLSL HalfFloatType buffers.
      envMapIntensity: opts.envMapIntensity ?? 1.38,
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
    aluBlack: createAluMaterial(0x1b2026, { metalness: 0.84, roughness: 1.05, normalScale: 0.30 }),
    aluRaw: createAluMaterial(0xcfd8dc, { metalness: 0.94, roughness: 0.82, normalScale: 0.22 }),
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
      color: 0x1e2124,
      metalness: 0.04,
      roughness: 0.82,
      normalMap: gt2BeltNormalMap,
      normalScale: new THREE.Vector2(0.85, 0.85),
      bumpMap: gt2BeltBumpMap,
      bumpScale: 0.65,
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
      roughnessMap: esdMatRoughnessMap,
      roughness: 1.0,
      metalness: 0.04,
      envMapIntensity: 0.88,
    })),
    darkSteel: createAluMaterial(0x1f252a, { metalness: 0.76, roughness: 1.25, normalScale: 0.24 }),
    oakTrim: trackMat(new THREE.MeshStandardMaterial({
      color: 0x5c3e26,
      metalness: 0.0,
      roughness: 0.68,
    })),
    garageFloor: trackMat(new THREE.MeshStandardMaterial({
      color: 0x121518,
      metalness: 0.06,
      roughness: 0.86,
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

  // Dual environment switcher
  function setEnvironmentPreset(preset = "garage") {
    const p = preset === "studio" ? "studio" : "garage";
    currentPreset = p;

    garage.group.visible = p === "garage";
    studio.group.visible = p === "studio";

    if (scene) {
      scene.environment = p === "studio" ? studioHdri : garageHdri;
      if ("environmentIntensity" in scene) {
        scene.environmentIntensity = p === "studio" ? 1.15 : 1.05;
      }
      if (p === "studio") {
        scene.background = new THREE.Color(0x090b0f);
        scene.fog = null;
      } else {
        scene.background = new THREE.Color(0x070a0d);
        scene.fog = new THREE.FogExp2(0x070a0d, 0.015);
      }
    }

    return p;
  }

  function getEnvironmentPreset() {
    return currentPreset;
  }

  // Activate default "garage" immediately
  setEnvironmentPreset("garage");

  const envMeshes = [...garage.ssrMeshes, ...studio.ssrMeshes];

  function dispose() {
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
    acrylicMeshes.clear();
    acrylicMaterials.clear();
    for (const tex of Object.values(textures)) {
      if (tex && typeof tex.dispose === "function") tex.dispose();
    }
  }

  return {
    textures,
    materials,
    envGroup,
    envMeshes,
    garageMeshes: garage.ssrMeshes,
    studioMeshes: studio.ssrMeshes,
    createPrintedMaterial,
    createAluMaterial,
    createAcrylicMaterial,
    registerAcrylicMesh,
    setEnvironmentPreset,
    getEnvironmentPreset,
    setCutaway,
    getCutaway,
    dispose,
  };
}
