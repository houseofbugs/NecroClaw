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
    const y = state?.y ?? 0;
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

export function createScene3D({ container, onStats, onRenderStatus, onError } = {}) {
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
        antialias: false, // SMAA / path-tracer handles AA crisply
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

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.25));
    renderer.setSize(container.clientWidth, container.clientHeight);
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.12;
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
    const clawRefX = stepRef.claw_x_mm ?? 215.0;
    const clawRefD = stepRef.claw_d_mm ?? 185.0;
    const gantryRefD = stepRef.gantry_d_mm ?? 215.0;
    const gantryDOffset = gantryRefD - clawRefD; // +30.0 mm from claw center to gantry beam center

    function cadToThree(x, d, z) {
      return [(x - originCad[0]) * s, z * s, -(d - originCad[1]) * s];
    }

    const camera = new THREE.PerspectiveCamera(39, container.clientWidth / Math.max(1, container.clientHeight), 0.08, 80);
    camera.position.set(5.45, 5.45, 11.4);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.075;
    controls.minDistance = 0.55;
    controls.maxDistance = 24.0;
    controls.maxPolarAngle = Math.PI * 0.495;
    controls.target.set(-0.82, 2.65, 0.10);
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

    // --- Studio Key / Rim / Fill Lighting ---
    const keyLight = new THREE.DirectionalLight(0xfff1dc, 2.2);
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
    keyLight.shadow.bias = -0.0004;
    scene.add(keyLight);

    const rimLight = new THREE.DirectionalLight(0x52e6c8, 0.95);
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

    // --- Front-Right 12864 ST7920 LCD Console (verified outward normal [0, -0.8192, +0.5736]) ---
    const lcdInfo = elec.lcd_12864 || { center_mm: [320, -35, 58], tilt_deg: 55, screen_size_mm: [74, 42] };
    const lcdMountGroup = new THREE.Group();
    lcdMountGroup.position.set(lcdInfo.center_mm[0], lcdInfo.center_mm[1], lcdInfo.center_mm[2]);
    lcdGroup.add(lcdMountGroup);

    const lcdTiltRad = degToRad(90 - (lcdInfo.tilt_deg ?? 55));
    const lcdFace = new THREE.Group();
    // lcd-12864-mount.stl sits at [320, -35, 20..85.49]; outer bezel center in mount-local is [0, -2.35, 34.74]
    lcdFace.position.set(0.0, -2.35, -3.26);
    lcdFace.rotation.x = -lcdTiltRad;
    lcdMountGroup.add(lcdFace);

    const lcdKnob = new THREE.Mesh(new THREE.CylinderGeometry(7.0, 7.5, 12, 20), pbr.materials.aluRaw);
    lcdKnob.position.set(32, -6.0, -21);
    lcdFace.add(lcdKnob);
    const lcdKnobTip = new THREE.Mesh(new THREE.CylinderGeometry(2.0, 2.0, 12.8, 12), ledMat);
    lcdKnobTip.position.set(32, -6.4, -21);
    lcdFace.add(lcdKnobTip);

    let lcdTexture = null;
    const lcdScreenMat = new THREE.MeshStandardMaterial({
      color: 0xffffff,
      emissive: 0x8fb834,
      emissiveIntensity: 1.15,
      roughness: 0.18,
      metalness: 0.04,
    });
    const sw = lcdInfo.screen_size_mm ? lcdInfo.screen_size_mm[0] : 74;
    const shScreen = lcdInfo.screen_size_mm ? lcdInfo.screen_size_mm[1] : 42;
    const lcdScreen = new THREE.Mesh(new THREE.PlaneGeometry(sw, shScreen), lcdScreenMat);
    lcdScreen.rotation.x = Math.PI / 2;
    lcdScreen.position.set(0, -1.6, 8);
    lcdFace.add(lcdScreen);

    function bindLcdCanvas(canvas) {
      if (!canvas) return;
      if (lcdTexture) lcdTexture.dispose();
      lcdTexture = new THREE.CanvasTexture(canvas);
      lcdTexture.magFilter = THREE.NearestFilter;
      lcdTexture.minFilter = THREE.LinearFilter;
      lcdTexture.generateMipmaps = false;
      lcdTexture.colorSpace = THREE.SRGBColorSpace;
      lcdScreenMat.map = lcdTexture;
      lcdScreenMat.emissiveMap = lcdTexture;
      lcdScreenMat.needsUpdate = true;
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

    function createPartMaterial(name, info) {
      const m = info.material || {};
      const color = m.color || "#262a31";
      // Metal machined pulleys get brushed aluminum; everything else gets 0.2mm FDM layer-line PETG!
      if (name === "gt2-20t-pulley.stl") {
        return pbr.createAluMaterial(color, { roughness: 0.24, metalness: 0.92 });
      }
      if (name === "foot.stl") {
        return pbr.materials.rubberFoot;
      }
      return pbr.createPrintedMaterial(color, {
        roughness: m.roughness ?? 0.50,
        metalness: m.metalness ?? 0.12,
        normalScale: name.startsWith("deck-") ? 0.22 : 0.38,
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
          const url = info.url || `/api/v1/stl/${encodeURIComponent(name)}`;
          const rawGeom = await stlLoader.loadAsync(url);
          const instances = Array.isArray(info.instances) && info.instances.length
            ? info.instances
            : [{ pos_mm: info.cad_pos_mm || [0, 0, 0], rot_deg: info.print_to_cad_rot_deg || [0, 0, 0], parent: info.group || "frame" }];

          // Center geometry on its own bounding-box center so every instance & shaft spins cleanly around its origin!
          rawGeom.computeBoundingBox();
          const center = rawGeom.boundingBox.getCenter(new THREE.Vector3());
          rawGeom.translate(-center.x, -center.y, -center.z);
          rawGeom.computeVertexNormals();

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
          }
        }
      }));
    }

    // --- Hero Ray-Tracing Showcase Prizes ---
    const prizeMeshes = new Map();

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
            autoPt: rtx.isAutoPt(),
            env: pbr.getEnvironmentPreset(),
            cutaway: pbr.getCutaway(),
          });
        }
      },
    });
    rtx.setSsrSelects(pbr.envMeshes);
    rtx.setNonPhysicalHelpers([keepoutGroup]);

    const pushUiStatus = () => {
      if (onRenderStatus) {
        onRenderStatus({
          mode: rtx.getMode(),
          samples: rtx.getSamples(),
          gpuName: rtx.getGpuName(),
          autoPt: rtx.isAutoPt(),
          env: pbr.getEnvironmentPreset(),
          cutaway: pbr.getCutaway(),
        });
      }
    };

    // --- Live Simulation State Sync ---
    let latestState = null;
    let lastSig = "";
    let hadFirstState = false;
    let hasAppliedLed = false;
    const _qTmp = new THREE.Quaternion();

    function applyState(st) {
      latestState = st;
      if (!st) return;

      const clawX = xBase + (st.x ?? 0);
      const clawD = dBase + (st.d ?? 0);
      const hoistY = st.y ?? 0;
      const gripE = st.e ?? 0;
      const swingX = st.swing_x ?? 0;
      const swingD = st.swing_d ?? 0;
      const paddleDeg = st.paddle_deg ?? 0;

      // Track mechanical motion + moving prizes ONLY (do NOT include ATTRACT RGB sine pulse!)
      let prizeMotion = "";
      if (Array.isArray(st.prizes)) {
        for (const pr of st.prizes) {
          if (pr.held || pr.falling) {
            prizeMotion += `|${pr.id}:${Math.round(pr.x)}:${Math.round(pr.d)}:${Math.round(pr.z ?? 0)}`;
          }
        }
      }
      const sig = `${Math.round(clawX * 10)}|${Math.round(clawD * 10)}|${Math.round(hoistY * 10)}|${Math.round(gripE * 20)}|${Math.round(swingX * 10)}|${Math.round(swingD * 10)}|${Math.round(paddleDeg * 10)}${prizeMotion}`;
      if (sig !== lastSig) {
        lastSig = sig;
        rtx.markDirty("scene");
      }

      // Move gantry (D), carriage (X), and claw pendulum pivot (X, D, yokeHomeZ - Y)
      gantryGroup.position.y = clawD + gantryDOffset;
      carriageGroup.position.x = clawX;

      const yokeZ = yokeHomeZ - hoistY;
      clawPivotGroup.position.set(clawX, clawD, yokeZ);
      clawPivotGroup.rotation.y = degToRad(swingX);
      clawPivotGroup.rotation.x = degToRad(-swingD);

      // Update rotating spool & all 3 GT2 pulleys strictly around their STEP shaft axes!
      const radMap = {
        spool_rad: st.spool_rad ?? (hoistY / 18.0),
        pulley_x_rad: st.pulley_x_rad ?? ((st.x ?? 0) / 6.3661977),
        pulley_d_rad: st.pulley_d_rad ?? ((st.d ?? 0) / 6.3661977),
        screw_rad: st.screw_rad ?? ((gripE / 8.0) * Math.PI * 2),
      };
      for (const sp of spinners) {
        const ang = radMap[sp.source] ?? 0;
        _qTmp.setFromAxisAngle(sp.axis, ang);
        sp.pivot.quaternion.copy(_qTmp);
      }

      // Exact closed-form 4-bar linkage kinematics (zero detachment across 0..8.4 mm!)
      nutCarrierGroup.position.set(0, 0, linkage.nut_clevis_z_rel_yoke_mm + gripE);
      const { fingerRotX, linkRotX } = solveClawLinkage(gripE, linkage);
      for (let i = 0; i < 3; i++) {
        fingerPivots[i].rotation.x = fingerRotX;
        linkPivots[i].rotation.x = linkRotX;
      }

      // Chute paddle pivot
      paddlePivot.rotation.y = degToRad(paddleDeg);

      // Update hardware twin (V-wheels, F695 bearings, T8 leadscrew, plum coupler, GT2 belts, coiled cable)
      hw.updateKinematics(st, { clawX, clawD, yokeTopZ: yokeZ });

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

      // Hero showcase 3D prizes with tumbling rx, ry, rz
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
          }
          const r = pr.r ?? pr.radius ?? 16.0;
          const pz = pr.z !== undefined ? pr.z : (deckZ + r);
          mesh.visible = !pr.won || Boolean(pr.falling) || pz > 20;
          mesh.position.set(xBase + (pr.x ?? 0), dBase + (pr.d ?? 0), pz);
          mesh.rotation.order = "XYZ";
          mesh.rotation.set(pr.rx ?? 0, pr.ry ?? 0, pr.rz ?? (Number(key || 0) * 1.13));
        }
        for (const [id, mesh] of prizeMeshes.entries()) {
          if (!seen.has(id)) {
            prizesGroup.remove(mesh);
            prizeMeshes.delete(id);
          }
        }
      }

      // Snap live-tracking camera presets once on first real state so ?cam=6 hits carriage dead-on
      if (!hadFirstState) {
        hadFirstState = true;
        if (!userOrbited && ["2", "6", "7"].includes(String(initialCamParam))) {
          setPreset(initialCamParam, true);
        }
      }

      // Keep Claw POV camera synced smoothly to live claw when preset 7 is active
      if (followClawPov) {
        const cp = cadToThree(clawX, clawD, yokeZ - 70);
        const tgt = cadToThree(clawX, clawD, deckZ);
        camera.position.set(cp[0], cp[1], cp[2]);
        controls.target.set(tgt[0], tgt[1], tgt[2]);
      }
    }

    // --- Camera Presets (1..7, 0) ---
    function setPreset(id, instant = false) {
      const k = String(id);
      followClawPov = k === "7";
      const curX = xBase + (latestState?.x ?? 123);
      const curD = dBase + (latestState?.d ?? 121);
      const curYoke = yokeHomeZ - (latestState?.y ?? 0);

      const clawPos = new THREE.Vector3(...cadToThree(curX, curD, curYoke - 95));
      const lcdPos = new THREE.Vector3(...cadToThree(lcdInfo.center_mm[0], lcdInfo.center_mm[1], lcdInfo.center_mm[2]));
      // Macro gantry gear view tracks live carriage spool/outrigger/pulleys/V-wheels!
      const gearTarget = new THREE.Vector3(...cadToThree(curX - 6, curD + 16, 560));
      const gearCam = new THREE.Vector3(gearTarget.x + 0.95, gearTarget.y + 0.62, gearTarget.z + 1.28);

      const clawPovPos = new THREE.Vector3(...cadToThree(curX, curD, curYoke - 70));
      const clawPovTgt = new THREE.Vector3(...cadToThree(curX, curD, deckZ));

      const presets = {
        "0": { pos: [5.45, 5.45, 11.4], target: [-0.82, 2.65, 0.10] },
        "1": { pos: [5.45, 5.45, 11.4], target: [-0.82, 2.65, 0.10] },
        "2": { pos: [clawPos.x + 1.75, clawPos.y + 0.45, clawPos.z + 2.35], target: [clawPos.x, clawPos.y, clawPos.z] },
        "3": { pos: [lcdPos.x + 0.12, lcdPos.y + 0.95, lcdPos.z + 1.65], target: [lcdPos.x, lcdPos.y, lcdPos.z] },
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
      lcdScreenMat.emissive.setHex(isAmber ? 0xe8a22e : 0x8fb834);
      rtx.markDirty("material");
    }

    function toggleRayTrace() {
      const next = rtx.getMode() === "pathtrace" ? "realtime" : "pathtrace";
      rtx.setMode(next);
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
      pushUiStatus();
    }

    function toggleCutaway() {
      pbr.setCutaway(!pbr.getCutaway());
      rtx.markDirty("scene");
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
    function animate(now = 0) {
      if (!running) return;
      rafId = requestAnimationFrame(animate);
      // Pause rendering when tab is hidden; pace 60 FPS focused OR during active VKB stick input, 10 FPS unfocused
      if (document.hidden) return;
      const stickActive = Boolean(latestState?.vkb?.active);
      const minInterval = (document.hasFocus() || stickActive) ? 16.5 : 100.0;
      if (now - lastFrameMs < minInterval) return;
      lastFrameMs = now;
      if (camGoal) {
        camera.position.lerp(camGoal.pos, 0.14);
        controls.target.lerp(camGoal.target, 0.14);
        rtx.markDirty("camera");
        if (camera.position.distanceTo(camGoal.pos) < 0.015) camGoal = null;
      }
      if (lcdTexture) lcdTexture.needsUpdate = true;
      controls.update();
      rtx.render();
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
    toggleAutoPt() { if (active) active.toggleAutoPt(); },
    toggleEnvironment() { if (active) active.toggleEnvironment(); },
    toggleCutaway() { if (active) active.toggleCutaway(); },
    captureScreenshot() { if (active) active.captureScreenshot(); },
  };
}
