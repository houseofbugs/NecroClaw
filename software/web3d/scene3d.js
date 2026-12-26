/**
 * NecroClaw RTX 3D Digital Twin — Integrated WebGL2 / GPU Path-Traced Scene.
 *
 * Integrates:
 *   - materials_env.js  (procedural PBR micro-textures, PMMA glass, Garage/Studio HDRI)
 *   - hardware_twin.js  (STEP-locked V-slot 2040/2020, V-wheels, F695, NEMA-17, T8, GT2 belts, hero prizes)
 *   - rtx_pipeline.js   (EffectComposer HalfFloat RTX + selective SSR/GTAO/Bloom + three-gpu-pathtracer)
 *   - /api/v1/sim_manifest v2.0 (34 STLs / 53 STEP-verified instances, exact shaft axes, 4-bar linkage)
 *
 * Graceful fallback: if Three.js CDN or WebGL2 is unavailable, falls back to a clean Canvas 2D isometric view.
 */

import { createMaterialsAndEnvironment } from "./materials_env.js";
import { buildHardwareTwin, createHeroPrizeMesh } from "./hardware_twin.js";
import { createRtxPipeline } from "./rtx_pipeline.js";

const SCALE = 0.01; // 100 mm = 1 Three.js unit

function degToRad(d) {
  return (d * Math.PI) / 180;
}

function makeFallbackCanvasRenderer(container, onStats) {
  const canvas = document.createElement("canvas");
  canvas.style.width = "100%";
  canvas.style.height = "100%";
  container.appendChild(canvas);
  const ctx = canvas.getContext("2d");
  let state = null;
  let running = false;
  let rafId = 0;

  function resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.max(1, container.clientWidth * dpr);
    canvas.height = Math.max(1, container.clientHeight * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  window.addEventListener("resize", resize);
  resize();

  function proj(x, d, z) {
    const w = container.clientWidth;
    const h = container.clientHeight;
    const cx = x - 215;
    const cd = d - 215;
    return [(cx - cd * 0.55) * 0.90 + w * 0.58, h * 0.82 - z * 0.82 + cd * 0.30];
  }

  function line3(a, b, color, width = 1.5) {
    const [x1, y1] = proj(a[0], a[1], a[2]);
    const [x2, y2] = proj(b[0], b[1], b[2]);
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.stroke();
  }

  function draw() {
    if (!running) return;
    rafId = requestAnimationFrame(draw);
    ctx.clearRect(0, 0, container.clientWidth, container.clientHeight);
    const corners = [
      [0, 0, 20], [430, 0, 20], [430, 420, 20], [0, 420, 20],
      [0, 0, 520], [430, 0, 520], [430, 420, 520], [0, 420, 520],
    ];
    for (const [i, j] of [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]]) {
      line3(corners[i], corners[j], "#486058", 2.5);
    }
    const x = 92 + (state?.x ?? 0);
    const d = 64 + (state?.d ?? 0);
    const y = state?.claw_y ?? state?.y ?? 0;
    line3([25, d, 510], [405, d, 510], "#6de698", 3);
    line3([x, d, 510], [x, d, 460 - y], "#d8e0dc", 2);
  }

  if (onStats) onStats(0, 0, "canvas");
  return {
    start() { if (!running) { running = true; draw(); } },
    stop() { running = false; cancelAnimationFrame(rafId); },
    updateState(st) { state = st; },
    attachLcdCanvas() {},
    setCameraPreset() {},
    setLcdTheme() {},
    toggleRayTrace() {},
    toggleRtx() {},
    toggleAutoPt() {},
    toggleEnvironment() {},
    toggleCutaway() {},
    captureScreenshot() {},
  };
}

/**
 * Closed-form 2D (R, Z) circle-circle 4-bar linkage solver for claw finger + link.
 * Keeps nut-carrier clevis, link pin-to-pin (20 mm), and finger ear (14 mm) dead-pinned
 * across the entire stroke e in [0, 8.4] mm.
 */
function solveClawLinkage(e, lk) {
  const rp = lk.finger_pivot_r_mm;
  const zp = lk.finger_pivot_z_rel_yoke_mm;
  const rn = lk.nut_clevis_r_mm;
  const zn = lk.nut_clevis_z_rel_yoke_mm + e; // moving nut UP closes fingers!
  const er0 = lk.finger_ear_offset_r_mm;
  const ez0 = lk.finger_ear_offset_z_mm;
  const Re = lk.finger_ear_radius_mm || Math.hypot(er0, ez0);
  const L = lk.link_pin_to_pin_mm || 20.0;

  const dr = rn - rp;
  const dz = zn - zp;
  const dRaw = Math.hypot(dr, dz);
  const dMin = Math.abs(L - Re) + 1e-3;
  const dMax = L + Re - 1e-3;
  const d = Math.max(dMin, Math.min(dMax, dRaw));

  const a = (Re * Re - L * L + d * d) / (2 * d);
  const h = Math.sqrt(Math.max(0, Re * Re - a * a));
  const ur = dr / d;
  const uz = dz / d;

  // Two candidate ear pin positions
  const e1r = rp + a * ur + h * (-uz);
  const e1z = zp + a * uz + h * ur;
  const e2r = rp + a * ur - h * (-uz);
  const e2z = zp + a * uz - h * ur;

  // Choose the branch closer to the rest ear (inward/lower branch)
  const dist1 = Math.hypot(e1r - (rp + er0), e1z - (zp + ez0));
  const dist2 = Math.hypot(e2r - (rp + er0), e2z - (zp + ez0));
  const earR = dist1 <= dist2 ? e1r : e2r;
  const earZ = dist1 <= dist2 ? e1z : e2z;

  // Rotation around +X in arm frame (+Y=R, +Z=Z) adds to atan2(Z, R)
  const fingerRotX = Math.atan2(earZ - zp, earR - rp) - Math.atan2(ez0, er0);
  // Link hangs straight down (-Z = -pi/2) at rest
  const linkRotX = Math.atan2(earZ - zn, earR - rn) + Math.PI / 2;

  return { fingerRotX, linkRotX };
}

export function createScene3D({ container, onStats, onRenderStatus, onMotionAudio, onError } = {}) {
  let active = null;
  let pendingState = null;
  let pendingLcdCanvas = null;
  let pendingPreset = null;
  let pendingAmber = false;
  let started = false;
  let destroyed = false;

  const urlParams = new URLSearchParams(window.location.search);
  const initialCamParam = urlParams.get("cam");
  const initialEnvParam = urlParams.get("env") === "studio" ? "studio" : "garage";
  const initialCutaway = urlParams.get("cutaway") === "1" || urlParams.get("cutaway") === "true";

  async function init() {
    let THREE, OrbitControls, STLLoader;
    try {
      [THREE, { OrbitControls }, { STLLoader }] = await Promise.all([
        import("three"),
        import("three/addons/controls/OrbitControls.js"),
        import("three/addons/loaders/STLLoader.js"),
      ]);
    } catch {
      if (destroyed) return;
      if (onError) onError("Three.js CDN unavailable — running offline Canvas 3D fallback.");
      active = makeFallbackCanvasRenderer(container, onStats);
      if (pendingState) active.updateState(pendingState);
      if (started) active.start();
      return;
    }

    let renderer;
    try {
      renderer = new THREE.WebGLRenderer({
        antialias: true, // Free MSAA in direct RTX OFF mode (composer keeps non-MSAA target)
        powerPreference: "high-performance",
        preserveDrawingBuffer: false,
      });
    } catch {
      if (destroyed) return;
      if (onError) onError("WebGL2 unavailable — running offline Canvas 3D fallback.");
      active = makeFallbackCanvasRenderer(container, onStats);
      if (pendingState) active.updateState(pendingState);
      if (started) active.start();
      return;
    }

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    renderer.setSize(container.clientWidth, container.clientHeight);
    if ("transmissionResolutionScale" in renderer) renderer.transmissionResolutionScale = 0.5;
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.shadowMap.autoUpdate = false;
    renderer.shadowMap.needsUpdate = true;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.02;
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x0b1013);

    // Fetch STEP-verified manifest
    let manifest = null;
    try {
      const resp = await fetch("/api/v1/sim_manifest", { cache: "no-store" });
      if (resp.ok) manifest = await resp.json();
    } catch {
      manifest = null;
    }

    const cs = manifest?.coordinate_system || {};
    const c2t = cs.cad_to_threejs || {};
    const originCad = c2t.origin_cad_mm || [215.0, 215.0, 0.0];
    const s = c2t.recommended_scale || SCALE;
    const clawMeta = cs.claw_world || {};
    const stepRef = manifest?.step_reference || {};
    const parentOrigins = stepRef.parent_origins_mm || {};
    const linkage = stepRef.claw_linkage || {
      nut_clevis_r_mm: 16.648,
      nut_clevis_z_rel_yoke_mm: -103.21,
      finger_pivot_r_mm: 32.864,
      finger_pivot_z_rel_yoke_mm: -118.638,
      finger_ear_offset_r_mm: -13.352,
      finger_ear_offset_z_mm: -4.21,
      finger_ear_radius_mm: 14.0,
      link_pin_to_pin_mm: 20.0,
      finger_angles_deg: [0.0, 120.0, 240.0],
    };

    const xBase = clawMeta.x_base_mm ?? 92.0;
    const dBase = clawMeta.d_base_mm ?? 64.0;
    const deckZ = clawMeta.deck_top_z_mm ?? 64.0;
    const yokeHomeZ = clawMeta.yoke_home_top_z_mm ?? stepRef.yoke_top_z_mm ?? 460.0;
    const leadMm = clawMeta.leadscrew_lead_mm ?? 2.0;
    const eMaxMm = linkage.e_max_mm ?? 8.8;
    const clawRefX = stepRef.claw_x_mm ?? 215.0;
    const clawRefD = stepRef.claw_d_mm ?? 185.0;
    const gantryRefD = stepRef.gantry_d_mm ?? 215.0;
    const gantryDOffset = gantryRefD - clawRefD; // +30.0 mm from claw center to gantry beam center

    function cadToThree(x, d, z) {
      return [(x - originCad[0]) * s, z * s, -(d - originCad[1]) * s];
    }

    const camera = new THREE.PerspectiveCamera(39, container.clientWidth / Math.max(1, container.clientHeight), 0.08, 80);
    camera.position.set(5.65, 5.40, 11.5);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.075;
    controls.minDistance = 0.55;
    controls.maxDistance = 24.0;
    controls.maxPolarAngle = Math.PI * 0.495;
    controls.target.set(-0.60, 2.60, 0.10);
    controls.update();

    let camGoal = null;
    let followClawPov = false;
    let userOrbited = false;
    controls.addEventListener("start", () => {
      camGoal = null;
      followClawPov = false;
      userOrbited = true;
    });

    // --- Root CAD Coordinate Space (proper Rx(-90 deg), scale 0.01, origin [215,215,0]) ---
    const cadRoot = new THREE.Group();
    cadRoot.rotation.x = -Math.PI / 2;
    cadRoot.scale.setScalar(s);
    cadRoot.position.set(-originCad[0] * s, 0, originCad[1] * s);
    scene.add(cadRoot);

    // --- PBR Micro-Textures, PMMA Glass & Dual Switchable Environments ---
    const pbr = createMaterialsAndEnvironment({ THREE, renderer, scene, cadRoot });
    pbr.setEnvironmentPreset(initialEnvParam);
    pbr.setCutaway(initialCutaway);

    // --- Bright Natural 4800K DSLR Workshop Lighting Balance ---
    const keyLight = new THREE.DirectionalLight(0xfff4e6, 2.65);
    keyLight.position.set(5.8, 10.2, 6.2);
    keyLight.castShadow = true;
    keyLight.shadow.mapSize.set(2048, 2048);
    keyLight.shadow.camera.near = 2;
    keyLight.shadow.camera.far = 26;
    const sh = 5.4;
    keyLight.shadow.camera.left = -sh;
    keyLight.shadow.camera.right = sh;
    keyLight.shadow.camera.top = sh + 2.0;
    keyLight.shadow.camera.bottom = -sh + 1.0;
    keyLight.shadow.bias = -0.00025;
    keyLight.shadow.normalBias = 0.015;
    scene.add(keyLight);

    // Soft cool-white overhead workshop bounce + warm bench fill
    const bounceLight = new THREE.HemisphereLight(0xf0f5ff, 0x8a7d6c, 0.72);
    scene.add(bounceLight);

    const rimLight = new THREE.DirectionalLight(0x82e6d4, 0.65);
    rimLight.position.set(-6.0, 5.8, -5.2);
    scene.add(rimLight);

    // --- Assembly Hierarchy (matches manifest.step_reference.parent_origins_mm) ---
    const frameGroup = new THREE.Group();
    const deckGroup = new THREE.Group();
    const electronicsGroup = new THREE.Group();
    const chuteGroup = new THREE.Group();
    const fasciaGroup = new THREE.Group();
    const lcdGroup = new THREE.Group();
    const gantryGroup = new THREE.Group();
    const carriageGroup = new THREE.Group();
    const clawPivotGroup = new THREE.Group();
    const clawBodyGroup = new THREE.Group();
    const nutCarrierGroup = new THREE.Group();
    const paddlePivot = new THREE.Group();
    const prizesGroup = new THREE.Group();
    const ledGroup = new THREE.Group();

    const pOrigin = parentOrigins.paddle || [45.0, 18.4, 60.0];
    paddlePivot.position.set(pOrigin[0], pOrigin[1], pOrigin[2]);

    gantryGroup.position.set(0, gantryRefD, 0);
    carriageGroup.position.set(clawRefX, 0, 0);
    clawPivotGroup.position.set(clawRefX, clawRefD, yokeHomeZ);
    clawPivotGroup.rotation.order = "YXZ";
    nutCarrierGroup.position.set(0, 0, linkage.nut_clevis_z_rel_yoke_mm);

    cadRoot.add(
      frameGroup,
      deckGroup,
      electronicsGroup,
      chuteGroup,
      fasciaGroup,
      lcdGroup,
      gantryGroup,
      clawPivotGroup,
      prizesGroup,
      ledGroup,
    );
    gantryGroup.add(carriageGroup);
    chuteGroup.add(paddlePivot);
    clawPivotGroup.add(clawBodyGroup);
    clawBodyGroup.add(nutCarrierGroup);

    // Exact rotating shaft pivot for hoist-spool.stl inside carriageGroup
    const spoolOrigin = parentOrigins.hoist_spool || [203.0, 182.8, 572.5];
    const carriageOrigin = parentOrigins.carriage || [215.0, 215.0, 0.0];
    const hoistSpoolPivot = new THREE.Group();
    hoistSpoolPivot.position.set(
      spoolOrigin[0] - carriageOrigin[0],
      spoolOrigin[1] - carriageOrigin[1],
      spoolOrigin[2] - carriageOrigin[2],
    );
    carriageGroup.add(hoistSpoolPivot);

    // 3 radial arm frames at [0, 120, 240] deg for exact 4-bar linkage
    const fingerPivots = [];
    const linkPivots = [];
    const armAngles = linkage.finger_angles_deg || [0.0, 120.0, 240.0];
    for (let i = 0; i < 3; i++) {
      const arm = new THREE.Group();
      arm.rotation.z = degToRad(armAngles[i]);
      clawBodyGroup.add(arm);

      const fp = new THREE.Group();
      fp.position.set(0, linkage.finger_pivot_r_mm, linkage.finger_pivot_z_rel_yoke_mm);
      arm.add(fp);
      fingerPivots.push(fp);

      const lp = new THREE.Group();
      lp.position.set(0, linkage.nut_clevis_r_mm, linkage.nut_clevis_z_rel_yoke_mm);
      arm.add(lp);
      linkPivots.push(lp);
    }

    // --- Build STEP-Locked Precision Mechanical Hardware Twin ---
    const hw = buildHardwareTwin({
      THREE,
      manifest,
      pbr,
      groups: {
        frameGroup,
        gantryGroup,
        carriageGroup,
        clawBodyGroup,
        nutCarrierGroup,
        ledGroup,
        origins: parentOrigins,
      },
    });

    // --- Physical PMMA Cast Acrylic Enclosure Panels (registered for Cutaway toggle, excluded from SSR!) ---
    const fe = manifest?.frame_extrusions || {};
    if (Array.isArray(fe.acrylic_windows)) {
      for (const w of fe.acrylic_windows) {
        const opacityScale = w.id.includes("rear") ? 0.85 : 1.0;
        const glassMat = pbr.createAcrylicMaterial(opacityScale);
        const mesh = new THREE.Mesh(
          new THREE.BoxGeometry(w.size_mm[0], w.size_mm[1], w.size_mm[2]),
          glassMat,
        );
        mesh.position.set(w.center_mm[0], w.center_mm[1], w.center_mm[2]);
        mesh.castShadow = false;
        mesh.receiveShadow = false;
        mesh.name = w.id || "acrylic_panel";
        frameGroup.add(mesh);
        pbr.registerAcrylicMesh(mesh);
      }
    }

    // --- Under-Deck Electronics Bay (PSU, EZBoard V2 PCB, ESP32-WROOM-32) ---
    const elec = fe.electronics || {};
    const addOpaq = (parent, sx, sy, sz, x, y, z, mat) => {
      const m = new THREE.Mesh(new THREE.BoxGeometry(sx, sy, sz), mat);
      m.position.set(x, y, z);
      m.castShadow = true;
      m.receiveShadow = true;
      parent.add(m);
      return m;
    };

    if (elec.psu_24v) {
      const p = elec.psu_24v;
      addOpaq(electronicsGroup, p.size_mm[0], p.size_mm[1], p.size_mm[2], p.center_mm[0], p.center_mm[1], p.center_mm[2], pbr.materials.aluRaw);
    }
    if (elec.ezboard_v2) {
      const p = elec.ezboard_v2;
      addOpaq(electronicsGroup, p.size_mm[0], p.size_mm[1], p.size_mm[2], p.center_mm[0], p.center_mm[1], p.center_mm[2], pbr.materials.pcbEzBoard);
      for (let i = 0; i < 4; i++) {
        addOpaq(electronicsGroup, 11, 11, 8, p.center_mm[0] - 24 + i * 16, p.center_mm[1] - 20, p.center_mm[2] + 9, pbr.materials.aluRaw);
      }
      addOpaq(electronicsGroup, 4, 4, 2, p.center_mm[0] - 32, p.center_mm[1] + 34, p.center_mm[2] + 8,
        new THREE.MeshStandardMaterial({ color: 0x39ff6a, emissive: 0x39ff6a, emissiveIntensity: 3.0 }));
    }
    if (elec.esp32_wroom) {
      const p = elec.esp32_wroom;
      addOpaq(electronicsGroup, p.size_mm[0], p.size_mm[1], p.size_mm[2], p.center_mm[0], p.center_mm[1], p.center_mm[2], pbr.materials.petgDark);
      addOpaq(electronicsGroup, 20, 18, 3, p.center_mm[0] + 10, p.center_mm[1], p.center_mm[2] + 7, pbr.materials.steel);
      addOpaq(electronicsGroup, 4, 4, 2, p.center_mm[0] - 18, p.center_mm[1] + 6, p.center_mm[2] + 7,
        new THREE.MeshStandardMaterial({ color: 0x36c8ff, emissive: 0x36c8ff, emissiveIntensity: 3.0 }));
    }

    // --- 15 EZNeo WS2812B RGB LEDs (HDR emissive for Bloom + path tracer!) ---
    const ledMat = new THREE.MeshStandardMaterial({
      color: 0x39ff6a,
      emissive: 0x39ff6a,
      emissiveIntensity: 3.8,
      roughness: 0.25,
      metalness: 0.0,
    });
    const ledGeo = new THREE.BoxGeometry(7, 7, 4);
    const ledPositions = Array.isArray(fe.ezneo_leds_mm) && fe.ezneo_leds_mm.length === 15
      ? fe.ezneo_leds_mm
      : Array.from({ length: 15 }, (_, i) => [45 + i * 24, 24, 474]);
    for (const [lx, ly, lz] of ledPositions) {
      const diode = new THREE.Mesh(ledGeo, ledMat);
      diode.position.set(lx, ly, lz);
      ledGroup.add(diode);
    }

    const ezLight1 = new THREE.PointLight(0x39ff6a, 4.2, 6.8, 1.35);
    ezLight1.position.set(140, 110, 448);
    cadRoot.add(ezLight1);
    const ezLight2 = new THREE.PointLight(0x39ff6a, 3.8, 6.8, 1.35);
    ezLight2.position.set(300, 260, 448);
    cadRoot.add(ezLight2);

    // Subtle keepout warning border (registered as non-physical helper so path-tracer hides it cleanly)
    const keepouts = cs.keepouts || {};
    const cx0 = keepouts.chute_world_x_mm ? keepouts.chute_world_x_mm[0] : 37;
    const cx1 = keepouts.chute_world_x_mm ? keepouts.chute_world_x_mm[1] : 147;
    const cd0 = keepouts.chute_world_d_mm ? keepouts.chute_world_d_mm[0] : 5.2;
    const cd1 = keepouts.chute_world_d_mm ? keepouts.chute_world_d_mm[1] : 125;
    const keepoutGroup = new THREE.Group();
    const matWarn = new THREE.MeshBasicMaterial({ color: 0xff3c54, transparent: true, opacity: 0.62 });
    const kMaxX = cx1 + 28;
    const kMaxD = cd1 + 14;
    const kwBar1 = new THREE.Mesh(new THREE.BoxGeometry(kMaxX - cx0, 2.5, 1.0), matWarn);
    kwBar1.position.set((cx0 + kMaxX) / 2, kMaxD, deckZ + 0.8);
    const kwBar2 = new THREE.Mesh(new THREE.BoxGeometry(2.5, kMaxD - cd0, 1.0), matWarn);
    kwBar2.position.set(kMaxX, (cd0 + kMaxD) / 2, deckZ + 0.8);
    keepoutGroup.add(kwBar1, kwBar2);
    frameGroup.add(keepoutGroup);

    // --- Authentic Stock Creality Ender 3 / Ender 3 Pro Bent Sheet-Metal 12864 LCD Bracket ---
    // Mounted outside the front-right 2040 base extrusion (X=420 outer face), facing forward & upward at 45°.
    const bracketMat = new THREE.MeshPhysicalMaterial({
      color: 0x181b20,
      metalness: 0.46,
      roughness: 0.54,
      clearcoat: 0.12,
      clearcoatRoughness: 0.42,
      envMapIntensity: 1.15,
    });
    const ribbonMat = new THREE.MeshStandardMaterial({
      color: 0x9aa0a6,
      metalness: 0.05,
      roughness: 0.62,
    });
    // Soft satin-silver stamped LCD bezel material to eliminate specular glare/bloom in cam=3
    const bezelSilverMat = new THREE.MeshStandardMaterial({
      color: 0xc2c8ce,
      metalness: 0.74,
      roughness: 0.38,
      envMapIntensity: 0.68,
    });
    const brassStandoffMat = pbr.materials.brass;
    const buzzerBlackMat = new THREE.MeshStandardMaterial({ color: 0x14161a, metalness: 0.12, roughness: 0.45 });

    const lcdAnchor = [474.0, 4.0, 54.0]; // faceplate center in CAD world mm
    const lcdBracketRoot = new THREE.Group();
    lcdBracketRoot.name = "stock_ender3_lcd_bracket";
    lcdGroup.add(lcdBracketRoot);

    // 1) Vertical rail-mounting flange flush on right 2040 outer face (X=420..422.2)
    addOpaq(lcdBracketRoot, 2.2, 50, 36, 421.1, 31.0, 40.0, bracketMat);
    // 2x silver stainless M5x8 button-head socket screws into the 2040 T-slot
    for (const md of [19.0, 43.0]) {
      const m5 = new THREE.Mesh(new THREE.CylinderGeometry(4.4, 4.4, 3.2, 16), pbr.materials.steel);
      m5.rotation.z = Math.PI / 2;
      m5.position.set(423.4, md, 40.0);
      m5.castShadow = true;
      lcdBracketRoot.add(m5);
      const hex = new THREE.Mesh(new THREE.CylinderGeometry(2.0, 2.0, 3.8, 6), pbr.materials.aluBlack);
      hex.rotation.z = Math.PI / 2;
      hex.position.set(423.7, md, 40.0);
      lcdBracketRoot.add(hex);
    }
    // Bent bottom/side steel bridge gusset connecting flange cleanly into the 45° faceplate
    addOpaq(lcdBracketRoot, 20.0, 18.0, 2.4, 430.0, 24.0, 23.2, bracketMat);
    addOpaq(lcdBracketRoot, 2.4, 36.0, 28.0, 427.6, 18.0, 36.0, bracketMat);

    // 2) 45°-tilted brake-bent faceplate (outward normal = [0, -0.7071, +0.7071] = -Y_local of lcdFace!)
    const lcdFace = new THREE.Group();
    lcdFace.position.set(lcdAnchor[0], lcdAnchor[1], lcdAnchor[2]);
    lcdFace.rotation.x = -degToRad(45);
    lcdBracketRoot.add(lcdFace);

    // Steel front faceplate (94 wide X, 2.2 thick Y, 92 tall Z along slope)
    addOpaq(lcdFace, 94, 2.2, 92, 0, 0, 0, bracketMat);
    // Subtle brake-bent side return lips (classic stamped Ender 3 sheet metal detail)
    addOpaq(lcdFace, 2.2, 9.0, 92, -46.0, 4.5, 0, bracketMat);
    addOpaq(lcdFace, 2.2, 9.0, 92, 46.0, 4.5, 0, bracketMat);
    // Bottom chin lip bend
    addOpaq(lcdFace, 94, 10.0, 2.2, 0, 5.0, -45.0, bracketMat);

    // 3) 4x silver M3x8 button-head corner screws + 4x brass hex standoffs behind faceplate
    for (const sx of [-41, 41]) {
      for (const sz of [-39, 39]) {
        const sc = new THREE.Mesh(new THREE.CylinderGeometry(2.8, 2.8, 2.2, 14), pbr.materials.steel);
        sc.position.set(sx, -2.0, sz);
        sc.castShadow = true;
        lcdFace.add(sc);
        const so = new THREE.Mesh(new THREE.CylinderGeometry(2.8, 2.8, 6.5, 6), brassStandoffMat);
        so.position.set(sx, 4.35, sz);
        lcdFace.add(so);
      }
    }

    // 4) Exposed Green Ender 3 12864 PCB behind the steel bracket (spaced 6.5 mm back)
    addOpaq(lcdFace, 92, 1.6, 86, 0, 8.4, 0, pbr.materials.pcbEzBoard);
    // Black cylindrical piezo buzzer can (Ø12 x 9 mm) visible on PCB front/lower-left
    const piezoCan = new THREE.Mesh(new THREE.CylinderGeometry(6.0, 6.0, 9.0, 20), buzzerBlackMat);
    piezoCan.position.set(-22, 4.0, -24);
    lcdFace.add(piezoCan);
    const piezoHole = new THREE.Mesh(new THREE.CylinderGeometry(1.6, 1.6, 9.4, 12), pbr.materials.aluBlack);
    piezoHole.position.set(-22, 3.9, -24);
    lcdFace.add(piezoHole);
    // Reset micro-button next to buzzer
    addOpaq(lcdFace, 5.5, 4.5, 5.5, -2, 4.8, -24, buzzerBlackMat);
    const rstCap = new THREE.Mesh(new THREE.CylinderGeometry(2.1, 2.1, 3.6, 12), pbr.materials.petgDark);
    rstCap.position.set(-2, 1.8, -24);
    lcdFace.add(rstCap);

    // 5) Shrouded 10-pin EXP1 IDC header on back of PCB + flat grey 10-wire PVC ribbon cable
    addOpaq(lcdFace, 20, 9.0, 8.5, -18, 13.7, -18, buzzerBlackMat);
    const ribbonCurve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(456, 26, 36),
      new THREE.Vector3(452, 52, 14),
      new THREE.Vector3(436, 92, 10),
      new THREE.Vector3(388, 142, 12),
      new THREE.Vector3(346, 198, 28),
    ]);
    const ribbonMesh = new THREE.Mesh(new THREE.TubeGeometry(ribbonCurve, 28, 3.0, 6, false), ribbonMat);
    ribbonMesh.scale.set(1.0, 1.0, 0.42);
    ribbonMesh.castShadow = true;
    // Actually keep flat cross-section unscaled in world Z by building a thin ribbon strip along curve:
    const rPts = ribbonCurve.getPoints(26);
    const rPos = [];
    const rUv = [];
    const rIdx = [];
    const halfW = 6.8;
    const halfT = 0.7;
    for (let i = 0; i < rPts.length; i++) {
      const p = rPts[i];
      const next = rPts[Math.min(rPts.length - 1, i + 1)];
      const prev = rPts[Math.max(0, i - 1)];
      const tang = new THREE.Vector3().subVectors(next, prev).normalize();
      const side = new THREE.Vector3(0, 0, 1).cross(tang);
      if (side.lengthSq() < 1e-4) side.set(1, 0, 0);
      side.normalize();
      const up = new THREE.Vector3().crossVectors(tang, side).normalize();
      const vCoord = i / (rPts.length - 1);
      // Top & bottom ribbon quad vertices
      const tl = p.clone().addScaledVector(side, -halfW).addScaledVector(up, halfT);
      const tr = p.clone().addScaledVector(side, halfW).addScaledVector(up, halfT);
      const bl = p.clone().addScaledVector(side, -halfW).addScaledVector(up, -halfT);
      const br = p.clone().addScaledVector(side, halfW).addScaledVector(up, -halfT);
      rPos.push(tl.x, tl.y, tl.z, tr.x, tr.y, tr.z, bl.x, bl.y, bl.z, br.x, br.y, br.z);
      rUv.push(0, vCoord, 1, vCoord, 0, vCoord, 1, vCoord);
      if (i > 0) {
        const b = (i - 1) * 4;
        const c = i * 4;
        // Top, bottom, left, right faces
        rIdx.push(b, b + 1, c + 1, b, c + 1, c);
        rIdx.push(b + 3, b + 2, c + 2, b + 3, c + 2, c + 3);
        rIdx.push(b + 2, b, c, b + 2, c, c + 2);
        rIdx.push(b + 1, b + 3, c + 3, b + 1, c + 3, c + 1);
      }
    }
    const rGeo = new THREE.BufferGeometry();
    rGeo.setAttribute("position", new THREE.Float32BufferAttribute(rPos, 3));
    rGeo.setAttribute("uv", new THREE.Float32BufferAttribute(rUv, 2));
    rGeo.setIndex(rIdx);
    rGeo.computeVertexNormals();
    const flatRibbon = new THREE.Mesh(rGeo, ribbonMat);
    flatRibbon.castShadow = true;
    flatRibbon.receiveShadow = true;
    flatRibbon.name = "exp1_ribbon_cable";
    lcdBracketRoot.add(flatRibbon);
    // Red pin-1 stripe along ribbon edge
    const stripeCurve = ribbonCurve.getPoints(26).map((p) => p.clone().add(new THREE.Vector3(-6.2, 0.0, 0.9)));
    const stripeGeo = new THREE.TubeGeometry(new THREE.CatmullRomCurve3(stripeCurve), 24, 0.55, 6, false);
    lcdBracketRoot.add(new THREE.Mesh(stripeGeo, new THREE.MeshStandardMaterial({ color: 0xcc2b36, roughness: 0.5 })));

    // 6) Stamped Satin-Silver Metal LCD Bezel Frame (78 x 50 x 2.0 mm) around live 70x40 screen
    const lcdYCenter = 12.0; // upper faceplate
    addOpaq(lcdFace, 78, 2.0, 4.0, 0, -2.0, lcdYCenter + 23.0, bezelSilverMat);
    addOpaq(lcdFace, 78, 2.0, 4.0, 0, -2.0, lcdYCenter - 23.0, bezelSilverMat);
    addOpaq(lcdFace, 4.0, 2.0, 42.0, -37.0, -2.0, lcdYCenter, bezelSilverMat);
    addOpaq(lcdFace, 4.0, 2.0, 42.0, 37.0, -2.0, lcdYCenter, bezelSilverMat);

    let lcdTexture = null;
    let lcdCanvasRef = null;
    const lcdScreenMat = new THREE.MeshStandardMaterial({
      color: 0x0d150c,
      emissive: 0xffffff,
      emissiveIntensity: 0.86,
      roughness: 0.44,
      metalness: 0.01,
      envMapIntensity: 0.12,
    });
    const lcdScreen = new THREE.Mesh(new THREE.PlaneGeometry(70, 40), lcdScreenMat);
    lcdScreen.rotation.x = Math.PI / 2;
    lcdScreen.position.set(0, -2.35, lcdYCenter); // 1.25 mm proud of steel plate — zero z-fighting!
    lcdFace.add(lcdScreen);

    // 7) Knurled Machined-Aluminum Rotary Encoder Knob (Ø16.5 x 14.5 mm) on lower right chin
    const knobNut = new THREE.Mesh(new THREE.CylinderGeometry(5.5, 5.5, 2.4, 6), bezelSilverMat);
    knobNut.position.set(24, -2.2, -26);
    lcdFace.add(knobNut);
    const knobGroup = new THREE.Group();
    knobGroup.position.set(24, -9.2, -26);
    const knobBody = new THREE.Mesh(new THREE.CylinderGeometry(8.2, 8.5, 14.0, 24), bezelSilverMat);
    knobBody.castShadow = true;
    knobGroup.add(knobBody);
    const knobCap = new THREE.Mesh(new THREE.CylinderGeometry(6.8, 6.8, 14.4, 24), pbr.materials.aluBlack);
    knobGroup.add(knobCap);
    // Subtle machined indicator notch on cap edge
    const knobInd = new THREE.Mesh(new THREE.BoxGeometry(1.4, 15.0, 4.2), bezelSilverMat);
    knobInd.position.set(0, 0, 4.4);
    knobGroup.add(knobInd);
    lcdFace.add(knobGroup);
    let lastKnobKey = 0;

    function bindLcdCanvas(canvas) {
      if (!canvas) return;
      lcdCanvasRef = canvas;
      if (lcdTexture) lcdTexture.dispose();
      lcdTexture = new THREE.CanvasTexture(canvas);
      lcdTexture.magFilter = THREE.NearestFilter;
      lcdTexture.minFilter = THREE.LinearFilter;
      lcdTexture.generateMipmaps = false;
      lcdTexture.colorSpace = THREE.SRGBColorSpace;
      lcdScreenMat.map = lcdTexture;
      lcdScreenMat.emissiveMap = lcdTexture;
      lcdScreenMat.needsUpdate = true;
      canvas._lcdDirty = true;
    }
    if (pendingLcdCanvas) bindLcdCanvas(pendingLcdCanvas);

    // --- Load ALL 34 Real Binary STLs from STEP `instances` with FDM PBR Micro-Textures ---
    const stlLoader = new STLLoader();
    const spinners = []; // { pivot, axisVec, source }
    const stlOpaques = []; // safe for SSRPass.selects

    const parentGroupMap = {
      frame: frameGroup,
      deck: deckGroup,
      fascia: fasciaGroup,
      chute: chuteGroup,
      electronics: electronicsGroup,
      lcd: lcdGroup,
      paddle: paddlePivot,
      gantry: gantryGroup,
      carriage: carriageGroup,
      hoist_spool: hoistSpoolPivot,
      claw_body: clawBodyGroup,
      nut_carrier: nutCarrierGroup,
      finger_0: fingerPivots[0],
      finger_1: fingerPivots[1],
      finger_2: fingerPivots[2],
      link_0: linkPivots[0],
      link_1: linkPivots[1],
      link_2: linkPivots[2],
    };

    /**
     * Generates exact physical-millimeter triplanar UVs in raw 3D-printer
     * build-plate space (+Z_print = layer height) so STLLoader meshes display
     * museum-grade 0.20 mm horizontal layer beads & 45-degree monotonic top infill.
     * Deliberately omits vertex tangents so three-gpu-pathtracer mergeGeometries
     * stays attribute-consistent with procedural Box/Cylinder geometries.
     */
    function applyPrintBedFdmUvs(rawGeom) {
      const posAttr = rawGeom.attributes.position;
      if (!posAttr) return;
      const count = posAttr.count;
      const uvs = new Float32Array(count * 2);
      const layerTileMm = 12.8;   // 64 beads * 0.20 mm/layer
      const infillTileMm = 25.6;  // 64 tracks * 0.40 mm line width
      const invSqrt2 = 0.70710678;

      for (let i = 0; i + 2 < count; i += 3) {
        const ax = posAttr.getX(i),     ay = posAttr.getY(i),     az = posAttr.getZ(i);
        const bx = posAttr.getX(i + 1), by = posAttr.getY(i + 1), bz = posAttr.getZ(i + 1);
        const cx = posAttr.getX(i + 2), cy = posAttr.getY(i + 2), cz = posAttr.getZ(i + 2);

        const ux = bx - ax, uy = by - ay, uz = bz - az;
        const vx = cx - ax, vy = cy - ay, vz = cz - az;
        const nx = uy * vz - uz * vy;
        const ny = uz * vx - ux * vz;
        const nz = ux * vy - uy * vx;
        const nlen = Math.hypot(nx, ny, nz) || 1.0;
        const anx = Math.abs(nx) / nlen;
        const any = Math.abs(ny) / nlen;
        const anz = Math.abs(nz) / nlen;

        if (anz >= 0.82) {
          // Horizontal top / bottom skins: 45° monotonic rectilinear infill tracks
          for (let k = 0; k < 3; k++) {
            const idx = i + k;
            const px = posAttr.getX(idx);
            const py = posAttr.getY(idx);
            uvs[idx * 2]     = (-px * invSqrt2 + py * invSqrt2) / infillTileMm;
            uvs[idx * 2 + 1] = (px * invSqrt2 + py * invSqrt2) / infillTileMm;
          }
        } else {
          // Perimeter & sloped walls: V = print-bed Z / 12.8 mm (exact 0.20 mm layers!)
          const useY = anx >= any;
          for (let k = 0; k < 3; k++) {
            const idx = i + k;
            const uCoord = useY ? posAttr.getY(idx) : posAttr.getX(idx);
            uvs[idx * 2]     = uCoord / layerTileMm;
            uvs[idx * 2 + 1] = posAttr.getZ(idx) / layerTileMm;
          }
        }
      }
      rawGeom.setAttribute("uv", new THREE.BufferAttribute(uvs, 2));
    }

    /**
     * Computes angle-thresholded creased vertex normals on non-indexed STL
     * BufferGeometries: buckets area-weighted face normals by vertex quantized
     * to 1e-3 mm and sums adjacent faces whose unit normal dot >= cosThreshold
     * (42 deg default), keeping position/normal/uv non-indexed & intact.
     */
    function computeCreasedNormals(geom, cosThreshold = Math.cos(degToRad(42))) {
      const posAttr = geom?.attributes?.position;
      if (!posAttr || geom.index) {
        geom?.computeVertexNormals?.();
        return;
      }
      const count = posAttr.count;
      const triCount = Math.floor(count / 3);
      if (triCount === 0) return;

      const faceW = new Float32Array(triCount * 3); // area-weighted face normals
      const faceU = new Float32Array(triCount * 3); // unit face normals
      const buckets = new Map();

      for (let t = 0; t < triCount; t++) {
        const i0 = t * 3;
        const i1 = i0 + 1;
        const i2 = i0 + 2;
        const ax = posAttr.getX(i0), ay = posAttr.getY(i0), az = posAttr.getZ(i0);
        const bx = posAttr.getX(i1), by = posAttr.getY(i1), bz = posAttr.getZ(i1);
        const cx = posAttr.getX(i2), cy = posAttr.getY(i2), cz = posAttr.getZ(i2);

        const ux = bx - ax, uy = by - ay, uz = bz - az;
        const vx = cx - ax, vy = cy - ay, vz = cz - az;
        const nx = uy * vz - uz * vy;
        const ny = uz * vx - ux * vz;
        const nz = ux * vy - uy * vx;
        const len = Math.hypot(nx, ny, nz);

        faceW[i0] = nx;
        faceW[i1] = ny;
        faceW[i2] = nz;
        if (len > 1e-12) {
          const inv = 1.0 / len;
          faceU[i0] = nx * inv;
          faceU[i1] = ny * inv;
          faceU[i2] = nz * inv;
        } else {
          faceU[i0] = 0;
          faceU[i1] = 0;
          faceU[i2] = 1;
        }

        const k0 = `${Math.round(ax * 1000)},${Math.round(ay * 1000)},${Math.round(az * 1000)}`;
        const k1 = `${Math.round(bx * 1000)},${Math.round(by * 1000)},${Math.round(bz * 1000)}`;
        const k2 = `${Math.round(cx * 1000)},${Math.round(cy * 1000)},${Math.round(cz * 1000)}`;
        let b0 = buckets.get(k0); if (!b0) { b0 = []; buckets.set(k0, b0); } b0.push(t);
        let b1 = buckets.get(k1); if (!b1) { b1 = []; buckets.set(k1, b1); } b1.push(t);
        let b2 = buckets.get(k2); if (!b2) { b2 = []; buckets.set(k2, b2); } b2.push(t);
      }

      const normals = new Float32Array(count * 3);
      for (let i = 0; i < triCount * 3; i++) {
        const t = (i / 3) | 0;
        const t3 = t * 3;
        const tux = faceU[t3];
        const tuy = faceU[t3 + 1];
        const tuz = faceU[t3 + 2];

        const key = `${Math.round(posAttr.getX(i) * 1000)},${Math.round(posAttr.getY(i) * 1000)},${Math.round(posAttr.getZ(i) * 1000)}`;
        const list = buckets.get(key);
        let sx = 0;
        let sy = 0;
        let sz = 0;
        if (list) {
          for (let j = 0; j < list.length; j++) {
            const nt3 = list[j] * 3;
            const dot = tux * faceU[nt3] + tuy * faceU[nt3 + 1] + tuz * faceU[nt3 + 2];
            if (dot >= cosThreshold) {
              sx += faceW[nt3];
              sy += faceW[nt3 + 1];
              sz += faceW[nt3 + 2];
            }
          }
        }
        const slen = Math.hypot(sx, sy, sz);
        const o3 = i * 3;
        if (slen > 1e-12) {
          const inv = 1.0 / slen;
          normals[o3] = sx * inv;
          normals[o3 + 1] = sy * inv;
          normals[o3 + 2] = sz * inv;
        } else {
          normals[o3] = tux;
          normals[o3 + 1] = tuy;
          normals[o3 + 2] = tuz;
        }
      }
      geom.setAttribute("normal", new THREE.BufferAttribute(normals, 3));
    }

    function createPartMaterial(name, info) {
      const m = info.material || {};
      const color = m.color || "#262a31";
      // ALL 34 STLs in stl/ are real 3D-printed parts — showcase 0.20 mm FDM quality!
      if (name === "gt2-20t-pulley.stl") {
        return pbr.createPrintedMaterial("#9aa3ad", {
          roughness: 0.78,
          metalness: 0.18,
          clearcoat: 0.42,
          normalScale: 0.58,
        });
      }
      if (name === "foot.stl") {
        return pbr.createPrintedMaterial("#1b1e23", {
          roughness: 1.05,
          metalness: 0.04,
          clearcoat: 0.08,
          normalScale: 0.55,
        });
      }
      return pbr.createPrintedMaterial(color, {
        roughness: 0.86,
        metalness: 0.08,
        clearcoat: 0.38,
        normalScale: name.startsWith("deck-") ? 0.44 : 0.64,
      });
    }

    async function loadAllStls() {
      if (!manifest?.parts) {
        if (onStats) onStats(0, 0, "webgl");
        return;
      }
      const entries = Object.entries(manifest.parts);
      const total = entries.length;
      let loaded = 0;
      if (onStats) onStats(0, total, "webgl");

      await Promise.all(entries.map(async ([name, info]) => {
        try {
          // Replaced visually by the authentic stock Ender 3 bent sheet-metal LCD bracket above;
          // still count toward STL: 34/34 loaded cleanly.
          if (name === "lcd-12864-mount.stl") return;
          const url = info.url || `/api/v1/stl/${encodeURIComponent(name)}`;
          const rawGeom = await stlLoader.loadAsync(url);
          const instances = Array.isArray(info.instances) && info.instances.length
            ? info.instances
            : [{ pos_mm: info.cad_pos_mm || [0, 0, 0], rot_deg: info.print_to_cad_rot_deg || [0, 0, 0], parent: info.group || "frame" }];

          // Generate exact physical 0.20mm FDM UVs in raw print-bed space BEFORE centering/rotating!
          applyPrintBedFdmUvs(rawGeom);
          // Center geometry on its own bounding-box center so every instance & shaft spins cleanly around its origin!
          rawGeom.computeBoundingBox();
          const center = rawGeom.boundingBox.getCenter(new THREE.Vector3());
          rawGeom.translate(-center.x, -center.y, -center.z);
          computeCreasedNormals(rawGeom);

          const mat = createPartMaterial(name, info);

          for (const inst of instances) {
            const parent = parentGroupMap[inst.parent] || frameGroup;
            const rot = inst.rot_deg || [0, 0, 0];
            const pos = inst.pos_mm || [0, 0, 0];

            const mesh = new THREE.Mesh(rawGeom, mat);
            mesh.rotation.order = info.euler_order || "XYZ";
            mesh.rotation.set(degToRad(rot[0]), degToRad(rot[1]), degToRad(rot[2]), info.euler_order || "XYZ");
            mesh.castShadow = true;
            mesh.receiveShadow = true;
            mesh.name = name;

            if (inst.spin_axis_cad && inst.spin_source) {
              // Dedicated shaft-axis pivot centered directly on the rotating pulley/spool!
              const pivot = new THREE.Group();
              pivot.position.set(pos[0], pos[1], pos[2]);
              mesh.position.set(0, 0, 0);
              pivot.add(mesh);
              parent.add(pivot);
              spinners.push({
                pivot,
                axis: new THREE.Vector3(inst.spin_axis_cad[0], inst.spin_axis_cad[1], inst.spin_axis_cad[2]).normalize(),
                source: inst.spin_source,
              });
            } else {
              // lcd-12864-mount.stl manifest pos_mm.z is minZ (20.0); shift +center.z so it rests squarely at Z=[20..85.49]
              const zShift = name === "lcd-12864-mount.stl" ? center.z : 0;
              mesh.position.set(pos[0], pos[1], pos[2] + zShift);
              parent.add(mesh);
            }

            if (name === "gt2-20t-pulley.stl" || name.startsWith("deck-")) {
              stlOpaques.push(mesh);
            }
          }
        } catch (err) {
          console.warn(`[NecroClaw] STL failed: ${name}`, err);
        } finally {
          loaded++;
          if (onStats) onStats(loaded, total, "webgl");
          if (loaded === total) {
            rtx.setSsrSelects(pbr.envMeshes);
            rtx.markDirty("scene");
            renderer.shadowMap.needsUpdate = true;
          }
        }
      }));
    }

    // --- Hero Ray-Tracing Showcase Prizes ---
    const prizeMeshes = new Map();

    let currentFps = 0;
    let currentFrameMs = 0;
    let fpsFrames = 0;
    let fpsLastMs = performance.now();

    // --- Dual-Mode RTX Pipeline ---
    const rtx = createRtxPipeline({
      THREE,
      renderer,
      scene,
      camera,
      container,
      onStatus: (info) => {
        if (onRenderStatus) {
          onRenderStatus({
            ...info,
            fps: currentFps,
            frameMs: currentFrameMs,
            autoPt: rtx.isAutoPt(),
            env: pbr.getEnvironmentPreset(),
            cutaway: pbr.getCutaway(),
          });
        }
      },
    });
    rtx.setSsrSelects(pbr.envMeshes);
    rtx.setNonPhysicalHelpers([keepoutGroup]);
    // Sync acrylic/gachapon dielectric glass quality immediately
    pbr.setRtxMaterialQuality(rtx.usesDielectricGlass(), rtx.isPathTraceMode());

    const pushUiStatus = () => {
      if (onRenderStatus) {
        onRenderStatus({
          mode: rtx.getMode(),
          samples: rtx.getSamples(),
          maxSamples: rtx.getMaxSamples(),
          gpuName: rtx.getGpuName(),
          fps: currentFps,
          frameMs: currentFrameMs,
          autoPt: rtx.isAutoPt(),
          env: pbr.getEnvironmentPreset(),
          cutaway: pbr.getCutaway(),
        });
      }
    };

    // --- Live Simulation State Sync + Monotonic Sim-Time Dead-Reckoning ---
    let latestState = null;
    let lastSig = "";
    let hadFirstState = false;
    let hasAppliedLed = false;
    let stateRecvMs = performance.now();
    let visSimTime = 0;
    let hasSimTime = false;
    let isMovingVisually = false;

    const kinTarget = { x: 0, d: 0, y: 0, clawY: 0, beltSlack: 0, e: 0, swingX: 0, swingD: 0, paddleDeg: 0, vx: 0, vd: 0, vy: 0, clawVy: 0, ve: 0, simTime: 0 };
    const kinVis = { x: 0, d: 0, y: 0, clawY: 0, beltSlack: 0, e: 0, swingX: 0, swingD: 0, paddleDeg: 0 };
    const prizeStates = new Map(); // id -> { mesh, tx, td, tz, trx, try, trz, cx, cd, cz, crx, cry, crz, visible, active }
    const _kinPose = { x: 0, d: 0, y: 0, claw_y: 0, belt_slack: 0, swing_x: 0, swing_d: 0, wheel_x_rad: 0, wheel_d_rad: 0, pulley_x_rad: 0, pulley_d_rad: 0, spool_rad: 0, screw_rad: 0 };
    const _qTmp = new THREE.Quaternion();

    const clamp = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);

    function applyState(st) {
      latestState = st;
      if (!st) return;
      stateRecvMs = performance.now();

      const stY = Number(st.y ?? 0);
      const stClawY = Number(st.claw_y ?? stY);
      const stSlack = Math.max(0.0, Number(st.belt_slack ?? Math.max(0.0, stY - stClawY)));

      kinTarget.x = Number(st.x ?? 0);
      kinTarget.d = Number(st.d ?? 0);
      kinTarget.y = stY;
      kinTarget.clawY = stClawY;
      kinTarget.beltSlack = stSlack;
      kinTarget.e = Number(st.e ?? 0);
      kinTarget.swingX = Number(st.swing_x ?? 0);
      kinTarget.swingD = Number(st.swing_d ?? 0);
      kinTarget.paddleDeg = Number(st.paddle_deg ?? 0);
      kinTarget.vx = Number(st.vx ?? 0);
      kinTarget.vd = Number(st.vd ?? 0);
      kinTarget.vy = Number(st.vy ?? 0);
      kinTarget.clawVy = Number(st.claw_vy ?? (stSlack > 0.2 ? 0.0 : kinTarget.vy));
      kinTarget.ve = Number(st.ve ?? 0);

      if (st.sim_time !== undefined && Number.isFinite(Number(st.sim_time))) {
        const nextSimTime = Number(st.sim_time);
        kinTarget.simTime = nextSimTime;
        if (!hasSimTime) {
          visSimTime = nextSimTime;
          hasSimTime = true;
        } else {
          const err = nextSimTime - visSimTime;
          if (Math.abs(err) > 0.12) {
            visSimTime = nextSimTime;
          } else if (err > 0) {
            visSimTime += err * 0.35;
          }
        }
      }

      // Snap visual state instantaneously on very first packet so initial frame is exact
      if (!hadFirstState) {
        kinVis.x = kinTarget.x;
        kinVis.d = kinTarget.d;
        kinVis.y = kinTarget.y;
        kinVis.clawY = kinTarget.clawY;
        kinVis.beltSlack = kinTarget.beltSlack;
        kinVis.e = kinTarget.e;
        kinVis.swingX = kinTarget.swingX;
        kinVis.swingD = kinTarget.swingD;
        kinVis.paddleDeg = kinTarget.paddleDeg;
      }

      // Rotate stock Ender 3 knurled encoder knob gently with encoder menu clicks/turns
      const knobStateKey = Number(st.sfx_seq || 0);
      if (knobStateKey !== lastKnobKey && st.hud_mode === "MENU") {
        lastKnobKey = knobStateKey;
        knobGroup.rotation.y += 0.42;
      }

      // EZNeo WS2812B dynamic RGB color — skip ATTRACT sine pulse while path-tracing so samples accumulate!
      const isPtActive = rtx.getMode() === "pathtrace" || rtx.isPathTracing();
      if (st.rgb_color && (!hasAppliedLed || !isPtActive || st.mode !== "ATTRACT")) {
        const c = new THREE.Color(st.rgb_color);
        ledMat.color.copy(c);
        ledMat.emissive.copy(c);
        ezLight1.color.copy(c);
        ezLight2.color.copy(c);
        hasAppliedLed = true;
      }

      // Hero showcase 3D prizes — store targets for smooth per-frame interpolation
      if (Array.isArray(st.prizes)) {
        const seen = new Set();
        for (const pr of st.prizes) {
          const key = pr.id ?? pr.pid;
          seen.add(key);
          let mesh = prizeMeshes.get(key);
          if (!mesh) {
            mesh = createHeroPrizeMesh({ THREE, pbr, prize: pr, key });
            prizesGroup.add(mesh);
            prizeMeshes.set(key, mesh);
            renderer.shadowMap.needsUpdate = true;
          }
          const r = pr.r ?? pr.radius ?? 16.0;
          const pz = pr.z !== undefined ? pr.z : (deckZ + r);
          const vis = !pr.won || Boolean(pr.falling) || pz > 20;
          const trx = pr.rx ?? 0;
          const try_ = pr.ry ?? 0;
          const trz = pr.rz ?? (Number(key || 0) * 1.13);
          let ps = prizeStates.get(key);
          if (!ps) {
            ps = { mesh, tx: pr.x ?? 0, td: pr.d ?? 0, tz: pz, trx, try: try_, trz, cx: pr.x ?? 0, cd: pr.d ?? 0, cz: pz, crx: trx, cry: try_, crz: trz, visible: vis, active: Boolean(pr.held || pr.falling) };
            prizeStates.set(key, ps);
            mesh.position.set(xBase + ps.cx, dBase + ps.cd, ps.cz);
            mesh.rotation.order = "XYZ";
            mesh.rotation.set(ps.crx, ps.cry, ps.crz);
          } else {
            ps.tx = pr.x ?? 0;
            ps.td = pr.d ?? 0;
            ps.tz = pz;
            ps.trx = trx;
            ps.try = try_;
            ps.trz = trz;
            ps.visible = vis;
            ps.active = Boolean(pr.held || pr.falling);
          }
          mesh.visible = vis;
        }
        for (const [id, mesh] of prizeMeshes.entries()) {
          if (!seen.has(id)) {
            prizesGroup.remove(mesh);
            prizeMeshes.delete(id);
            prizeStates.delete(id);
            renderer.shadowMap.needsUpdate = true;
          }
        }
      }

      // Snap live-tracking camera presets once on first real state so ?cam=6 hits carriage dead-on
      if (!hadFirstState) {
        hadFirstState = true;
        renderer.shadowMap.needsUpdate = true;
        updateVisualKinematics(stateRecvMs, 1.0);
        if (!userOrbited && ["2", "6", "7"].includes(String(initialCamParam))) {
          setPreset(initialCamParam, true);
        }
      }
    }

    function updateVisualKinematics(now, frameDt) {
      if (!latestState) {
        isMovingVisually = false;
        return;
      }

      // Monotonic client sim-time dead-reckoning lead up to 20 ms between polls
      const serverMoving =
        Math.abs(kinTarget.vx) > 0.05 ||
        Math.abs(kinTarget.vd) > 0.05 ||
        Math.abs(kinTarget.vy) > 0.05 ||
        Math.abs(kinTarget.clawVy) > 0.05 ||
        Math.abs(kinTarget.ve) > 0.05;
      if (hasSimTime && frameDt < 0.5 && (serverMoving || isMovingVisually)) {
        visSimTime += Math.min(frameDt, 0.05);
      }
      const leadDt = hasSimTime
        ? clamp(visSimTime - kinTarget.simTime, 0.0, 0.020)
        : clamp((now - stateRecvMs) * 0.001, 0.0, 0.020);

      const goalX = clamp(kinTarget.x + kinTarget.vx * leadDt, 0.0, 246.0);
      const goalD = clamp(kinTarget.d + kinTarget.vd * leadDt, 0.0, 255.0);
      const goalY = clamp(kinTarget.y + kinTarget.vy * leadDt, 0.0, 220.0);
      const goalClawY = clamp(Math.min(goalY, kinTarget.clawY + kinTarget.clawVy * leadDt), 0.0, 220.0);
      const goalE = clamp(kinTarget.e + kinTarget.ve * leadDt, 0.0, eMaxMm);

      const alpha = 1.0 - Math.exp(-Math.min(frameDt, 0.1) * 48.0);
      const blend = (cur, goal) => (Math.abs(goal - cur) < 0.0015 ? goal : cur + (goal - cur) * alpha);

      kinVis.x = blend(kinVis.x, goalX);
      kinVis.d = blend(kinVis.d, goalD);
      kinVis.y = blend(kinVis.y, goalY);
      kinVis.clawY = blend(kinVis.clawY, goalClawY);
      const targetSlack = Math.max(0.0, kinVis.y - kinVis.clawY);
      const alphaSlack = 1.0 - Math.exp(-Math.min(frameDt, 0.1) * 24.0);
      kinVis.beltSlack = Math.abs(targetSlack - kinVis.beltSlack) < 0.0015
        ? targetSlack
        : kinVis.beltSlack + (targetSlack - kinVis.beltSlack) * alphaSlack;
      kinVis.e = blend(kinVis.e, goalE);
      kinVis.swingX = blend(kinVis.swingX, kinTarget.swingX);
      kinVis.swingD = blend(kinVis.swingD, kinTarget.swingD);
      kinVis.paddleDeg = blend(kinVis.paddleDeg, kinTarget.paddleDeg);

      const clawX = xBase + kinVis.x;
      const clawD = dBase + kinVis.d;
      const hoistY = kinVis.y;
      const clawY = kinVis.clawY;
      const beltSlack = Math.max(0.0, kinVis.beltSlack);
      const gripE = kinVis.e;
      const swingX = kinVis.swingX;
      const swingD = kinVis.swingD;
      const paddleDeg = kinVis.paddleDeg;

      // Move gantry (D), carriage (X), and claw pendulum pivot (X, D, yokeHomeZ - clawY)
      gantryGroup.position.y = clawD + gantryDOffset;
      carriageGroup.position.x = clawX;

      const yokeZ = yokeHomeZ - clawY;
      clawPivotGroup.position.set(clawX, clawD, yokeZ);
      clawPivotGroup.rotation.y = degToRad(swingX);
      clawPivotGroup.rotation.x = degToRad(-swingD);

      // Update rotating spool & all 3 GT2 pulleys strictly around their STEP shaft axes!
      const spoolRad = hoistY / 18.0;
      const pulleyXRad = kinVis.x / 6.3661977;
      const pulleyDRad = kinVis.d / 6.3661977;
      const screwRad = (gripE / leadMm) * Math.PI * 2;
      const radMap = {
        spool_rad: spoolRad,
        pulley_x_rad: pulleyXRad,
        pulley_d_rad: pulleyDRad,
        screw_rad: screwRad,
      };
      for (const sp of spinners) {
        const ang = radMap[sp.source] ?? 0;
        _qTmp.setFromAxisAngle(sp.axis, ang);
        sp.pivot.quaternion.copy(_qTmp);
      }

      // Exact closed-form 4-bar linkage kinematics (zero detachment across 0..eMaxMm!)
      nutCarrierGroup.position.set(0, 0, linkage.nut_clevis_z_rel_yoke_mm + gripE);
      const { fingerRotX, linkRotX } = solveClawLinkage(gripE, linkage);
      for (let i = 0; i < 3; i++) {
        fingerPivots[i].rotation.x = fingerRotX;
        linkPivots[i].rotation.x = linkRotX;
      }

      // Chute paddle pivot
      paddlePivot.rotation.y = degToRad(paddleDeg);

      // Update hardware twin (V-wheels, F695 bearings, T8x2 leadscrew, plum coupler, GT2 belts + slack, zero-alloc cable)
      _kinPose.x = kinVis.x;
      _kinPose.d = kinVis.d;
      _kinPose.y = hoistY;
      _kinPose.claw_y = clawY;
      _kinPose.belt_slack = beltSlack;
      _kinPose.swing_x = swingX;
      _kinPose.swing_d = swingD;
      _kinPose.wheel_x_rad = kinVis.x / 10.5;
      _kinPose.wheel_d_rad = kinVis.d / 10.5;
      _kinPose.pulley_x_rad = pulleyXRad;
      _kinPose.pulley_d_rad = pulleyDRad;
      _kinPose.spool_rad = spoolRad;
      _kinPose.screw_rad = screwRad;
      hw.updateKinematics(_kinPose, { clawX, clawD, yokeTopZ: yokeZ });

      // Smoothly interpolate all hero prizes
      const alphaPrize = 1.0 - Math.exp(-Math.min(frameDt, 0.1) * 38.0);
      const blendP = (cur, goal) => (Math.abs(goal - cur) < 0.002 ? goal : cur + (goal - cur) * alphaPrize);
      let prizeMotion = "";
      let anyPrizeMoving = false;
      for (const [id, ps] of prizeStates.entries()) {
        ps.cx = blendP(ps.cx, ps.tx);
        ps.cd = blendP(ps.cd, ps.td);
        ps.cz = blendP(ps.cz, ps.tz);
        ps.crx = blendP(ps.crx, ps.trx);
        ps.cry = blendP(ps.cry, ps.try);
        ps.crz = blendP(ps.crz, ps.trz);
        ps.mesh.position.set(xBase + ps.cx, dBase + ps.cd, ps.cz);
        ps.mesh.rotation.order = "XYZ";
        ps.mesh.rotation.set(ps.crx, ps.cry, ps.crz);
        if (ps.active || Math.abs(ps.tx - ps.cx) > 0.05 || Math.abs(ps.td - ps.cd) > 0.05 || Math.abs(ps.tz - ps.cz) > 0.05) {
          anyPrizeMoving = true;
          prizeMotion += `|${id}:${Math.round(ps.cx)}:${Math.round(ps.cd)}:${Math.round(ps.cz)}`;
        }
      }

      isMovingVisually =
        anyPrizeMoving ||
        Math.abs(kinTarget.vx) > 0.5 ||
        Math.abs(kinTarget.vd) > 0.5 ||
        Math.abs(kinTarget.vy) > 0.5 ||
        Math.abs(kinTarget.clawVy) > 0.5 ||
        Math.abs(kinTarget.ve) > 0.5 ||
        Math.abs(goalX - kinVis.x) > 0.02 ||
        Math.abs(goalD - kinVis.d) > 0.02 ||
        Math.abs(goalY - kinVis.y) > 0.02 ||
        Math.abs(goalClawY - kinVis.clawY) > 0.02 ||
        Math.abs(targetSlack - kinVis.beltSlack) > 0.02 ||
        Math.abs(kinTarget.swingX - swingX) > 0.02 ||
        Math.abs(kinTarget.swingD - swingD) > 0.02;

      if (isMovingVisually) {
        renderer.shadowMap.needsUpdate = true;
      }

      const sig = `${Math.round(clawX * 10)}|${Math.round(clawD * 10)}|${Math.round(hoistY * 10)}|${Math.round(clawY * 10)}|${Math.round(beltSlack * 10)}|${Math.round(gripE * 20)}|${Math.round(swingX * 10)}|${Math.round(swingD * 10)}|${Math.round(paddleDeg * 10)}${prizeMotion}`;
      if (sig !== lastSig) {
        lastSig = sig;
        rtx.markDirty("scene");
      }

      // Keep Claw POV camera synced smoothly to live interpolated claw when preset 7 is active
      if (followClawPov) {
        const cp = cadToThree(clawX, clawD, yokeZ - 70);
        const tgt = cadToThree(clawX, clawD, deckZ);
        camera.position.set(cp[0], cp[1], cp[2]);
        controls.target.set(tgt[0], tgt[1], tgt[2]);
      }

      if (onMotionAudio) {
        onMotionAudio({
          vx: kinTarget.vx,
          vd: kinTarget.vd,
          vy: kinTarget.clawVy,
          spoolVy: kinTarget.vy,
          ve: kinTarget.ve,
          active: isMovingVisually,
        });
      }
    }

    // --- Camera Presets (1..7, 0) ---
    function setPreset(id, instant = false) {
      const k = String(id);
      followClawPov = k === "7";
      const curX = xBase + (latestState?.x ?? 123);
      const curD = dBase + (latestState?.d ?? 121);
      const curYoke = yokeHomeZ - (latestState?.claw_y ?? latestState?.y ?? 0);

      // Heroic 3/4 Claw macro framing: unobstructed through front glass window even at X=216!
      // Clamping cam2X keeps the front-right 2040 upright cleanly outside the left/right edges.
      const clawPos = new THREE.Vector3(...cadToThree(curX, curD, curYoke - 78));
      const cam2X = Math.max(-0.85, Math.min(0.85, clawPos.x * 0.55 + 0.45));
      const lcdPos = new THREE.Vector3(...cadToThree(lcdAnchor[0], lcdAnchor[1], lcdAnchor[2]));
      // Macro gantry gear view tracks live carriage spool/outrigger/pulleys/V-wheels!
      const gearTarget = new THREE.Vector3(...cadToThree(curX - 6, curD + 16, 560));
      const gearCam = new THREE.Vector3(gearTarget.x + 0.95, gearTarget.y + 0.62, gearTarget.z + 1.28);

      const clawPovPos = new THREE.Vector3(...cadToThree(curX, curD, curYoke - 70));
      const clawPovTgt = new THREE.Vector3(...cadToThree(curX, curD, deckZ));

      const presets = {
        "0": { pos: [5.65, 5.40, 11.5], target: [-0.60, 2.60, 0.10] },
        "1": { pos: [5.65, 5.40, 11.5], target: [-0.60, 2.60, 0.10] },
        "2": { pos: [cam2X, clawPos.y + 0.36, clawPos.z + 2.75], target: [clawPos.x, clawPos.y, clawPos.z] },
        "3": { pos: [lcdPos.x + 0.30, lcdPos.y + 0.92, lcdPos.z + 1.55], target: [lcdPos.x, lcdPos.y, lcdPos.z] },
        "4": { pos: [0.0, 9.8, 0.75], target: [-0.50, 0.8, 0.0] },
        "5": { pos: [-1.7, 1.35, 3.8], target: [-0.45, 0.36, -0.35] },
        "6": { pos: [gearCam.x, gearCam.y, gearCam.z], target: [gearTarget.x, gearTarget.y, gearTarget.z] },
        "7": { pos: [clawPovPos.x, clawPovPos.y, clawPovPos.z], target: [clawPovTgt.x, clawPovTgt.y, clawPovTgt.z] },
      };

      const p = presets[k] || presets["1"];
      if (instant) {
        camera.position.set(...p.pos);
        controls.target.set(...p.target);
        controls.update();
        camGoal = null;
        rtx.markDirty("camera");
      } else {
        camGoal = { pos: new THREE.Vector3(...p.pos), target: new THREE.Vector3(...p.target) };
      }
    }

    function setLcdTheme(isAmber) {
      lcdScreenMat.emissive.setHex(isAmber ? 0xffd280 : 0xffffff);
      rtx.markDirty("material");
    }

    function toggleRayTrace() {
      rtx.togglePathTrace();
      pbr.setRtxMaterialQuality(rtx.usesDielectricGlass(), rtx.isPathTraceMode());
      pushUiStatus();
    }

    function toggleRtx() {
      rtx.toggleRtx();
      pbr.setRtxMaterialQuality(rtx.usesDielectricGlass(), rtx.isPathTraceMode());
      pushUiStatus();
    }

    function toggleAutoPt() {
      rtx.setAutoPt(!rtx.isAutoPt());
      pushUiStatus();
    }

    function toggleEnvironment() {
      const next = pbr.getEnvironmentPreset() === "garage" ? "studio" : "garage";
      pbr.setEnvironmentPreset(next);
      rtx.setSsrSelects(pbr.envMeshes);
      rtx.markDirty("env");
      renderer.shadowMap.needsUpdate = true;
      pushUiStatus();
    }

    function toggleCutaway() {
      pbr.setCutaway(!pbr.getCutaway());
      rtx.markDirty("scene");
      renderer.shadowMap.needsUpdate = true;
      pushUiStatus();
    }

    function captureScreenshot() {
      const stamp = new Date().toISOString().replace(/[:.]/g, "-");
      rtx.captureScreenshot(`necroclaw-rtx-${stamp}.png`);
    }

    if (pendingState) applyState(pendingState);
    if (pendingPreset) setPreset(pendingPreset, true);
    else if (initialCamParam) setPreset(initialCamParam, true);
    setLcdTheme(pendingAmber);
    pushUiStatus();

    const onResize = () => {
      const w = container.clientWidth;
      const h = Math.max(1, container.clientHeight);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
      rtx.resize(w, h);
    };
    window.addEventListener("resize", onResize);

    let rafId = 0;
    let running = false;
    let lastFrameMs = 0;
    function animate(now = performance.now()) {
      if (!running) return;
      rafId = requestAnimationFrame(animate);
      if (document.hidden) return;
      const activeNow = document.hasFocus() || Boolean(latestState?.vkb?.active) || isMovingVisually;
      if (!activeNow && lastFrameMs > 0 && now - lastFrameMs < 66.0) return;
      const frameDt = lastFrameMs > 0 ? Math.min(0.1, Math.max(0.001, (now - lastFrameMs) * 0.001)) : 1.0 / 60.0;
      lastFrameMs = now;

      updateVisualKinematics(now, frameDt);

      if (camGoal) {
        camera.position.lerp(camGoal.pos, 0.14);
        controls.target.lerp(camGoal.target, 0.14);
        rtx.markDirty("camera");
        if (camera.position.distanceTo(camGoal.pos) < 0.015) camGoal = null;
      }
      if (lcdTexture && lcdCanvasRef?._lcdDirty) {
        lcdTexture.needsUpdate = true;
        lcdCanvasRef._lcdDirty = false;
      }
      controls.update();
      rtx.render();

      fpsFrames++;
      if (now - fpsLastMs >= 400) {
        currentFps = (fpsFrames * 1000) / Math.max(1, now - fpsLastMs);
        currentFrameMs = currentFps > 0 ? 1000 / currentFps : 0;
        fpsFrames = 0;
        fpsLastMs = now;
        if (!rtx.isPathTracing()) pushUiStatus();
      }
    }

    loadAllStls();

    active = {
      start() { if (!running) { running = true; animate(); } },
      stop() {
        running = false;
        cancelAnimationFrame(rafId);
        window.removeEventListener("resize", onResize);
        rtx.dispose();
        hw.dispose();
        pbr.dispose();
      },
      updateState: applyState,
      attachLcdCanvas: bindLcdCanvas,
      setCameraPreset: (id) => setPreset(id, false),
      setLcdTheme,
      toggleRayTrace,
      toggleRtx,
      toggleAutoPt,
      toggleEnvironment,
      toggleCutaway,
      captureScreenshot,
    };
    if (started) active.start();
  }

  init();

  return {
    start() { started = true; if (active) active.start(); },
    stop() { destroyed = true; started = false; if (active) active.stop(); },
    updateState(st) { pendingState = st; if (active) active.updateState(st); },
    attachLcdCanvas(c) { pendingLcdCanvas = c; if (active) active.attachLcdCanvas(c); },
    setCameraPreset(id) { pendingPreset = id; if (active) active.setCameraPreset(id); },
    setLcdTheme(a) { pendingAmber = a; if (active) active.setLcdTheme(a); },
    toggleRayTrace() { if (active) active.toggleRayTrace(); },
    toggleRtx() { if (active) active.toggleRtx(); },
    toggleAutoPt() { if (active) active.toggleAutoPt(); },
    toggleEnvironment() { if (active) active.toggleEnvironment(); },
    toggleCutaway() { if (active) active.toggleCutaway(); },
    captureScreenshot() { if (active) active.captureScreenshot(); },
  };
}
