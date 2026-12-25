/**
 * NecroClaw 3D Simulator — GPU-Accelerated WebGL2/Three.js Assembly Renderer.
 *
 * Fetches /api/v1/sim_manifest (sim3d_assets.py) and loads all 34 binary STLs
 * from /api/v1/stl/<part_name> using STLLoader, with seamless per-part
 * procedural fallbacks and an offline Canvas 2D isometric fallback if CDN or
 * WebGL2 is unavailable.
 *
 * Coordinate mapping (CAD right-handed Z-up mm -> Three.js right-handed Y-up):
 *   Proper rotation Rx(-90 deg), det=+1 (zero mirroring):
 *     three = [(cad_x - 210.0) * 0.01, cad_z * 0.01, -(cad_d - 210.0) * 0.01]
 *   Front (D=0) faces +Z toward viewer; chute (X=[37,147]) sits front-left (-X).
 */

const SCALE = 0.01; // 100 mm = 1 Three.js unit

const DEFAULT_ORIGIN_CAD = [210.0, 210.0, 0.0];
const DEFAULT_CLAW = {
  x_base_mm: 92.0,
  d_base_mm: 64.0,
  deck_top_z_mm: 64.0,
  gantry_z_mm: 510.0,
  yoke_home_top_z_mm: 456.0,
  finger_open_deg: 0.0,
  finger_closed_deg: 28.0,
  spool_radius_mm: 18.0,
  leadscrew_lead_mm: 8.0,
  finger_pivot_radius_mm: 35.0,
  finger_count: 3,
};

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
    const cx = x - 210;
    const cd = d - 210;
    const isoX = (cx - cd * 0.55) * 0.90 + w * 0.58;
    const isoY = h * 0.82 - z * 0.82 + cd * 0.30;
    return [isoX, isoY];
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
    const w = container.clientWidth;
    const h = container.clientHeight;
    ctx.clearRect(0, 0, w, h);

    const corners = [
      [0, 0, 20], [420, 0, 20], [420, 420, 20], [0, 420, 20],
      [0, 0, 500], [420, 0, 500], [420, 420, 500], [0, 420, 500],
    ];
    for (const [i, j] of [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]]) {
      line3(corners[i], corners[j], "#486058", 2.5);
    }
    for (const [i, j] of [[0,1],[1,2],[2,3],[3,0]]) {
      line3([corners[i][0], corners[i][1], 64], [corners[j][0], corners[j][1], 64], "#39ff6a", 1.2);
    }

    const rgb = state?.rgb_color || "#39ff6a";
    for (let i = 0; i < 7; i++) {
      const [px, py] = proj(45 + i * 55, 24, 474);
      ctx.fillStyle = rgb;
      ctx.beginPath();
      ctx.arc(px, py, 3.2, 0, Math.PI * 2);
      ctx.fill();
    }

    if (Array.isArray(state?.prizes)) {
      for (const pr of state.prizes) {
        if (pr.won) continue;
        const [px, py] = proj(92 + pr.x, 64 + pr.d, pr.z ?? 80);
        ctx.fillStyle = pr.color || "#39ff6a";
        ctx.beginPath();
        ctx.arc(px, py, 9, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    const x = 92 + (state?.x ?? 0);
    const d = 64 + (state?.d ?? 0);
    const y = state?.y ?? 0;
    const e = state?.e ?? 0;
    line3([25, d, 510], [400, d, 510], "#6de698", 3);
    line3([x, d, 510], [x, d, 456 - y], "#d8e0dc", 2);
    const [cx, cy] = proj(x, d, 456 - y);
    const spread = 24 - (e / 8.4) * 12;
    ctx.strokeStyle = "#e39b1e";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(cx - 10, cy + 48);
    ctx.lineTo(cx - spread, cy + 84);
    ctx.moveTo(cx + 10, cy + 48);
    ctx.lineTo(cx + spread, cy + 84);
    ctx.stroke();
    ctx.fillStyle = "#262a31";
    ctx.fillRect(cx - 14, cy + 8, 28, 36);
  }

  if (onStats) onStats(0, 0, "canvas");

  return {
    start() {
      if (running) return;
      running = true;
      draw();
    },
    stop() {
      running = false;
      cancelAnimationFrame(rafId);
    },
    updateState(st) { state = st; },
    attachLcdCanvas() {},
    setCameraPreset() {},
    setLcdTheme() {},
  };
}

export function createScene3D({ container, onStats, onError } = {}) {
  let active = null;
  let pendingState = null;
  let pendingLcdCanvas = null;
  let pendingPreset = null;
  let pendingAmber = false;
  let started = false;
  let destroyed = false;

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
      if (onError) onError("Three.js CDN unavailable — running offline 3D Canvas fallback.");
      active = makeFallbackCanvasRenderer(container, onStats);
      if (pendingState) active.updateState(pendingState);
      if (started) active.start();
      return;
    }

    let renderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance", alpha: false });
    } catch {
      if (destroyed) return;
      if (onError) onError("WebGL2 unavailable — running offline 3D Canvas fallback.");
      active = makeFallbackCanvasRenderer(container, onStats);
      if (pendingState) active.updateState(pendingState);
      if (started) active.start();
      return;
    }

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(container.clientWidth, container.clientHeight);
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.18;
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x0b1013);
    scene.fog = new THREE.FogExp2(0x0b1013, 0.034);

    // Fetch manifest early so coordinate system drives everything cleanly
    let manifest = null;
    try {
      const resp = await fetch("/api/v1/sim_manifest", { cache: "no-store" });
      if (resp.ok) manifest = await resp.json();
    } catch {
      manifest = null;
    }

    const cs = manifest?.coordinate_system || {};
    const c2t = cs.cad_to_threejs || {};
    const originCad = c2t.origin_cad_mm || DEFAULT_ORIGIN_CAD;
    const s = c2t.recommended_scale || SCALE;
    const clawMeta = Object.assign({}, DEFAULT_CLAW, cs.claw_world || {});
    const travel = cs.travel_mm || { x: [0, 246], d: [0, 255], y: [0, 195], e: [0, 8.4] };
    const keepouts = cs.keepouts || {};

    const xBase = clawMeta.x_base_mm;
    const dBase = clawMeta.d_base_mm;
    const deckZ = clawMeta.deck_top_z_mm;
    const gantryZ = clawMeta.gantry_z_mm;
    const yokeHomeZ = clawMeta.yoke_home_top_z_mm;
    const eMax = travel.e ? travel.e[1] : 8.4;
    const fingerOpenDeg = clawMeta.finger_open_deg ?? 0.0;
    const fingerClosedDeg = clawMeta.finger_closed_deg ?? 28.0;
    const spoolRadius = clawMeta.spool_radius_mm ?? 18.0;
    const fingerPivotR = clawMeta.finger_pivot_radius_mm ?? 35.0;

    function cadToThree(x, d, z) {
      return [
        (x - originCad[0]) * s,
        z * s,
        -(d - originCad[1]) * s,
      ];
    }

    const camera = new THREE.PerspectiveCamera(40, container.clientWidth / Math.max(1, container.clientHeight), 0.1, 60);
    // Hero 3/4 view framed so full cabinet + feet + 3D 12864 LCD + top gantry fit cleanly above #bottom-bar
    camera.position.set(5.4, 5.5, 11.4);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.07;
    controls.minDistance = 1.1;
    controls.maxDistance = 18.0;
    controls.maxPolarAngle = Math.PI * 0.495;
    controls.target.set(-0.85, 2.55, 0.15);
    controls.update();

    let camGoal = null;
    controls.addEventListener("start", () => { camGoal = null; });

    // --- Studio Workshop Lighting ---
    scene.add(new THREE.HemisphereLight(0x8bb0c6, 0x16201c, 0.92));

    const keyLight = new THREE.DirectionalLight(0xfff1dc, 2.15);
    keyLight.position.set(5.6, 9.6, 6.4);
    keyLight.castShadow = true;
    keyLight.shadow.mapSize.set(2048, 2048);
    keyLight.shadow.camera.near = 2;
    keyLight.shadow.camera.far = 24;
    const sh = 4.6;
    keyLight.shadow.camera.left = -sh;
    keyLight.shadow.camera.right = sh;
    keyLight.shadow.camera.top = sh + 1.8;
    keyLight.shadow.camera.bottom = -sh + 1.2;
    keyLight.shadow.bias = -0.0005;
    scene.add(keyLight);

    const rimLight = new THREE.DirectionalLight(0x4de2c4, 1.10);
    rimLight.position.set(-6.2, 5.4, -5.0);
    scene.add(rimLight);

    const frontFill = new THREE.PointLight(0xffb562, 1.5, 5.6, 1.5);
    frontFill.position.set(0.3, 0.65, 3.0);
    scene.add(frontFill);

    // Subtle reflective workbench floor & grid
    const floor = new THREE.Mesh(
      new THREE.CircleGeometry(18, 64),
      new THREE.MeshStandardMaterial({ color: 0x11171b, metalness: 0.36, roughness: 0.72 }),
    );
    floor.rotation.x = -Math.PI / 2;
    floor.receiveShadow = true;
    scene.add(floor);

    const grid = new THREE.GridHelper(16, 32, 0x264438, 0x172327);
    grid.position.y = 0.002;
    scene.add(grid);

    const ringMat = new THREE.MeshBasicMaterial({ color: 0x39ff6a, transparent: true, opacity: 0.24, side: THREE.DoubleSide });
    const ring = new THREE.Mesh(new THREE.RingGeometry(2.72, 2.80, 64), ringMat);
    ring.rotation.x = -Math.PI / 2;
    ring.position.y = 0.004;
    scene.add(ring);

    // --- Root CAD Space (Rx(-90 deg), proper right-handed rotation) ---
    const cadRoot = new THREE.Group();
    cadRoot.rotation.x = -Math.PI / 2;
    cadRoot.scale.setScalar(s);
    cadRoot.position.set(-originCad[0] * s, 0, originCad[1] * s);
    scene.add(cadRoot);

    // Shared PBR materials
    function makeMat(info, fallback) {
      if (!info) return fallback;
      const opacity = info.opacity ?? 1.0;
      return new THREE.MeshStandardMaterial({
        color: new THREE.Color(info.color || fallback.color),
        metalness: info.metalness ?? fallback.metalness,
        roughness: info.roughness ?? fallback.roughness,
        transparent: opacity < 0.99,
        opacity,
        depthWrite: opacity >= 0.99,
      });
    }

    const matAluBlack = new THREE.MeshStandardMaterial({ color: 0x1e2228, metalness: 0.78, roughness: 0.34 });
    const matPetg = new THREE.MeshStandardMaterial({ color: 0x262a31, metalness: 0.12, roughness: 0.56 });
    const matCrimson = new THREE.MeshStandardMaterial({ color: 0xc42938, metalness: 0.14, roughness: 0.45 });
    const matAmber = new THREE.MeshStandardMaterial({ color: 0xe39b1e, metalness: 0.16, roughness: 0.40 });
    const matOrange = new THREE.MeshStandardMaterial({ color: 0xe07224, metalness: 0.14, roughness: 0.43 });
    const matSteel = new THREE.MeshStandardMaterial({ color: 0xc8d2d6, metalness: 0.90, roughness: 0.22 });
    const matBrass = new THREE.MeshStandardMaterial({ color: 0xcfa447, metalness: 0.88, roughness: 0.26 });
    const matDeck = new THREE.MeshStandardMaterial({ color: 0x262c34, metalness: 0.18, roughness: 0.66 });
    const matBelt = new THREE.MeshStandardMaterial({ color: 0xdedede, metalness: 0.06, roughness: 0.80 });
    const matLedG = new THREE.MeshBasicMaterial({ color: 0x39ff6a });
    const matLedB = new THREE.MeshBasicMaterial({ color: 0x36c8ff });
    const matStepper = new THREE.MeshStandardMaterial({ color: 0x171a1f, metalness: 0.45, roughness: 0.42 });

    function addBox(parent, sx, sy, sz, x, y, z, mat, cast = true, recv = true) {
      const m = new THREE.Mesh(new THREE.BoxGeometry(sx, sy, sz), mat);
      m.position.set(x, y, z);
      m.castShadow = cast;
      m.receiveShadow = recv;
      parent.add(m);
      return m;
    }

    // --- Assembly Hierarchy ---
    const frameGroup = new THREE.Group();
    const deckGroup = new THREE.Group();
    const electronicsGroup = new THREE.Group();
    const chuteGroup = new THREE.Group();
    const fasciaGroup = new THREE.Group();
    const lcdGroup = new THREE.Group();
    const gantryGroup = new THREE.Group(); // translates in D by clawD
    const carriageGroup = new THREE.Group(); // child of gantryGroup, translates in X by clawX
    const spoolGroup = new THREE.Group(); // child of carriageGroup, rotates around X by spool_rad
    const clawPivotGroup = new THREE.Group(); // anchored at (clawX, clawD, yokeHomeZ - y)
    const clawBodyGroup = new THREE.Group();
    const nutCarrierGroup = new THREE.Group(); // translates in Z by -e
    const screwGroup = new THREE.Group(); // rotates in Z by screw_rad
    const paddlePivot = new THREE.Group(); // pivots in Y/X by paddle_deg
    const prizesGroup = new THREE.Group();
    const ledGroup = new THREE.Group();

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
    carriageGroup.add(spoolGroup);
    clawPivotGroup.add(clawBodyGroup);
    clawBodyGroup.add(nutCarrierGroup, screwGroup);
    chuteGroup.add(paddlePivot);

    // --- 12x 2040 Frame Extrusions, Gantry 2020 Beam, Acrylic, Electronics, Steppers ---
    const fe = manifest?.frame_extrusions || {};

    if (Array.isArray(fe.members_2040) && fe.members_2040.length) {
      for (const m of fe.members_2040) {
        const [sx, sy, sz] = m.size_mm;
        const [cx, cy, cz] = m.center_mm;
        addBox(frameGroup, sx, sy, sz, cx, cy, cz, makeMat(m.material, matAluBlack), true, true);
      }
    } else {
      // Minimal fallback frame
      for (const [x, y] of [[10, 20], [410, 20], [10, 400], [410, 400]]) {
        addBox(frameGroup, 20, 40, 420, x, y, 270, matAluBlack);
      }
      addBox(frameGroup, 20, 420, 40, 10, 210, 40, matAluBlack);
      addBox(frameGroup, 20, 420, 40, 410, 210, 40, matAluBlack);
      addBox(frameGroup, 420, 20, 40, 210, 10, 490, matAluBlack);
      addBox(frameGroup, 420, 20, 40, 210, 410, 490, matAluBlack);
    }

    // Gantry 2020 X-beam (rides inside gantryGroup along D at Z=gantryZ)
    const gb = fe.gantry_beam_2020;
    if (gb) {
      addBox(gantryGroup, gb.size_mm[0], gb.size_mm[1], gb.size_mm[2], gb.center_mm[0], 0, gb.center_mm[2], makeMat(gb.material, matAluBlack), true, true);
    } else {
      addBox(gantryGroup, 345, 20, 20, 215, 0, gantryZ, matAluBlack);
    }

    // Smoked translucent acrylic panels (crystal-clear interior visibility)
    if (Array.isArray(fe.acrylic_windows)) {
      for (const w of fe.acrylic_windows) {
        const mat = new THREE.MeshPhysicalMaterial({
          color: new THREE.Color(w.material?.color || "#9ec5d8"),
          metalness: 0.05,
          roughness: 0.08,
          transparent: true,
          opacity: w.material?.opacity ?? 0.11,
          depthWrite: false,
          side: THREE.DoubleSide,
        });
        addBox(frameGroup, w.size_mm[0], w.size_mm[1], w.size_mm[2], w.center_mm[0], w.center_mm[1], w.center_mm[2], mat, false, false);
      }
    }

    // Subtle glowing Chute Keepout outline on the deck top (Z=64.8)
    const cx0 = keepouts.chute_world_x_mm ? keepouts.chute_world_x_mm[0] : 37;
    const cx1 = keepouts.chute_world_x_mm ? keepouts.chute_world_x_mm[1] : 147;
    const cd0 = keepouts.chute_world_d_mm ? keepouts.chute_world_d_mm[0] : 5.2;
    const cd1 = keepouts.chute_world_d_mm ? keepouts.chute_world_d_mm[1] : 125;
    const matWarn = new THREE.MeshBasicMaterial({ color: 0xff3c54, transparent: true, opacity: 0.65 });
    const kMaxX = cx1 + 28; // visual apron including shelf
    const kMaxD = cd1 + 14;
    addBox(frameGroup, kMaxX - cx0, 2.5, 1.0, (cx0 + kMaxX) / 2, kMaxD, deckZ + 0.8, matWarn, false, false);
    addBox(frameGroup, 2.5, kMaxD - cd0, 1.0, kMaxX, (cd0 + kMaxD) / 2, deckZ + 0.8, matWarn, false, false);

    // Deck tile procedural fallbacks (hidden once corresponding deck STL loads)
    const deckFallbacks = new Map();
    if (Array.isArray(fe.deck_tiles)) {
      for (const dt of fe.deck_tiles) {
        const mesh = addBox(deckGroup, dt.size_mm[0], dt.size_mm[1], dt.size_mm[2], dt.center_mm[0], dt.center_mm[1], dt.center_mm[2], matDeck, false, true);
        if (dt.stl) deckFallbacks.set(dt.stl, mesh);
      }
    }

    // Electronics bay (PSU, EZBoard V2, ESP32-WROOM-32)
    const elec = fe.electronics || {};
    if (elec.psu_24v) {
      const p = elec.psu_24v;
      addBox(electronicsGroup, p.size_mm[0], p.size_mm[1], p.size_mm[2], p.center_mm[0], p.center_mm[1], p.center_mm[2], makeMat(p.material, matSteel));
    }
    if (elec.ezboard_v2) {
      const p = elec.ezboard_v2;
      addBox(electronicsGroup, p.size_mm[0], p.size_mm[1], p.size_mm[2], p.center_mm[0], p.center_mm[1], p.center_mm[2], makeMat(p.material, matDeck));
      // TMC driver heatsinks + STM32F405 MCU + status LED
      for (let i = 0; i < 4; i++) {
        addBox(electronicsGroup, 11, 11, 8, p.center_mm[0] - 20 + i * 14, p.center_mm[1] - 22, p.center_mm[2] + 10, matSteel);
      }
      addBox(electronicsGroup, 14, 14, 3, p.center_mm[0], p.center_mm[1] + 12, p.center_mm[2] + 9, matPetg);
      addBox(electronicsGroup, 4, 4, 2, p.center_mm[0] - 24, p.center_mm[1] + 34, p.center_mm[2] + 9, matLedG, false, false);
    }
    if (elec.esp32_wroom) {
      const p = elec.esp32_wroom;
      addBox(electronicsGroup, p.size_mm[0], p.size_mm[1], p.size_mm[2], p.center_mm[0], p.center_mm[1], p.center_mm[2], makeMat(p.material, matPetg));
      addBox(electronicsGroup, 20, 18, 3, p.center_mm[0] + 10, p.center_mm[1], p.center_mm[2] + 7, matSteel);
      addBox(electronicsGroup, 4, 4, 2, p.center_mm[0] - 18, p.center_mm[1] + 6, p.center_mm[2] + 7, matLedB, false, false);
    }

    // Steppers (5x NEMA-17 sorted into static / d / xd / claw)
    if (Array.isArray(fe.steppers_nema17)) {
      for (const st of fe.steppers_nema17) {
        const mat = makeMat(st.material, matStepper);
        if (st.moves_with === "static") {
          addBox(frameGroup, st.size_mm[0], st.size_mm[1], st.size_mm[2], st.center_mm[0], st.center_mm[1], st.center_mm[2], mat);
        } else if (st.moves_with === "d") {
          addBox(gantryGroup, st.size_mm[0], st.size_mm[1], st.size_mm[2], st.center_mm[0], 0, st.center_mm[2], mat);
        } else if (st.moves_with === "xd") {
          addBox(carriageGroup, st.size_mm[0], st.size_mm[1], st.size_mm[2], 0, st.center_mm[1] - 191.5, st.center_mm[2], mat);
        } else if (st.moves_with === "claw") {
          addBox(clawBodyGroup, st.size_mm[0], st.size_mm[1], st.size_mm[2], 0, 0, st.center_mm[2] - yokeHomeZ, mat);
        }
      }
    }

    // --- 15 EZNeo WS2812B RGB LEDs + Dynamic Interior PointLights ---
    const ledMat = new THREE.MeshBasicMaterial({ color: 0x39ff6a });
    const ledGeo = new THREE.BoxGeometry(7, 7, 4);
    const ledPositions = Array.isArray(fe.ezneo_leds_mm) && fe.ezneo_leds_mm.length === 15
      ? fe.ezneo_leds_mm
      : Array.from({ length: 15 }, (_, i) => [45 + i * 24, 24, 474]);
    for (const [lx, ly, lz] of ledPositions) {
      const diode = new THREE.Mesh(ledGeo, ledMat);
      diode.position.set(lx, ly, lz);
      ledGroup.add(diode);
    }

    const ezLight1 = new THREE.PointLight(0x39ff6a, 4.8, 7.0, 1.3);
    ezLight1.position.set(140, 100, 445);
    cadRoot.add(ezLight1);
    const ezLight2 = new THREE.PointLight(0x39ff6a, 4.5, 7.0, 1.3);
    ezLight2.position.set(300, 260, 445);
    cadRoot.add(ezLight2);

    // --- Chute Paddle Pivot (hinged at X=37.5, D=12.0, Z=54.0 matching prize-paddle.stl) ---
    paddlePivot.position.set(37.5, 12.0, 54.0);
    const paddleFallback = addBox(paddlePivot, 92, 6, 48, 46, 0, -24, matOrange);

    // --- Front-Right 12864 ST7920 LCD Bezel & Live CanvasTexture ---
    const lcdInfo = elec.lcd_12864 || { center_mm: [320, -35, 58], tilt_deg: 55, screen_size_mm: [74, 42] };
    lcdGroup.position.set(lcdInfo.center_mm[0], lcdInfo.center_mm[1], lcdInfo.center_mm[2]);
    // Outer bezel face normal from lcd-12864-mount.stl vertices: [0, -0.81915, +0.57358] (Rx(-35 deg) * -Y)
    // Center in lcd-12864-mount.stl is [0, -2.35, 34.74]; mount sits at [0, 3, -38] => [0, 0.65, -3.26] in lcdGroup
    const lcdTiltRad = degToRad(90 - (lcdInfo.tilt_deg ?? 55));
    const lcdFace = new THREE.Group();
    lcdFace.position.set(0.0, 0.65, -3.26);
    lcdFace.rotation.x = -lcdTiltRad;
    lcdGroup.add(lcdFace);

    const lcdBezelFallback = addBox(lcdFace, 98, 12, 68, 0, 6.0, 0, matPetg);
    // Knob protrudes along outward normal (-Y of lcdFace)
    const physKnob = new THREE.Mesh(new THREE.CylinderGeometry(7.0, 7.5, 12, 20), matSteel);
    physKnob.position.set(32, -6.0, -21);
    lcdFace.add(physKnob);
    const physKnobTip = new THREE.Mesh(new THREE.CylinderGeometry(2.0, 2.0, 12.8, 12), matLedG);
    physKnobTip.position.set(32, -6.4, -21);
    lcdFace.add(physKnobTip);

    let lcdTexture = null;
    const lcdScreenMat = new THREE.MeshStandardMaterial({
      color: 0xffffff,
      emissive: 0x8fb834,
      emissiveIntensity: 1.05,
      roughness: 0.22,
      metalness: 0.04,
    });
    const sw = lcdInfo.screen_size_mm ? lcdInfo.screen_size_mm[0] : 74;
    const shScreen = lcdInfo.screen_size_mm ? lcdInfo.screen_size_mm[1] : 42;
    const lcdScreen = new THREE.Mesh(new THREE.PlaneGeometry(sw, shScreen), lcdScreenMat);
    // PlaneGeometry (+X right, +Y up, +Z normal) rotated Rx(+90) -> (+X right, +Z up, -Y outward)
    // Combined with lcdFace Rx(-35) => normal [0, -sin55, +cos55] = [0, -0.819, +0.574] flush proud on bezel!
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

    // --- Spool & Twin Dynamic Hoist Belts ---
    spoolGroup.position.set(0, -12, gantryZ + 28);
    const spoolFallback = new THREE.Mesh(new THREE.CylinderGeometry(spoolRadius, spoolRadius, 28, 24), matPetg);
    spoolFallback.rotation.z = Math.PI / 2;
    spoolFallback.castShadow = true;
    spoolGroup.add(spoolFallback);
    // Bright timing notch so spool rotation is clearly visible
    addBox(spoolGroup, 29, 4, 5, 0, spoolRadius - 1, 0, matSteel, false, false);

    // Twin flat GT2 belts spanning spool down to yoke top tabs (height = CAD Z)
    const beltGeo = new THREE.BoxGeometry(2.0, 6.0, 1.0);
    const beltL = new THREE.Mesh(beltGeo, matBelt);
    const beltR = new THREE.Mesh(beltGeo, matBelt);
    carriageGroup.add(beltL, beltR);

    // --- T8x8 Leadscrew & Fallback Claw Geometry ---
    const yokeFallback = addBox(clawBodyGroup, 48, 48, 52, 0, 0, -26, matAmber);
    const cageFallback = new THREE.Mesh(new THREE.TorusGeometry(32, 4, 10, 24), matAmber);
    cageFallback.position.set(0, 0, -124);
    clawBodyGroup.add(cageFallback);

    screwGroup.position.set(0, 0, -86);
    const screwRod = new THREE.Mesh(new THREE.CylinderGeometry(4, 4, 72, 12), matSteel);
    screwRod.rotation.x = Math.PI / 2;
    screwGroup.add(screwRod);
    // Key indicator bar so leadscrew spin is unmistakably visible
    addBox(screwGroup, 11, 2, 4, 0, 0, -16, matBrass, false, false);

    const nutFallback = new THREE.Mesh(new THREE.CylinderGeometry(14, 14, 16, 6), matBrass);
    nutFallback.rotation.x = Math.PI / 2;
    nutCarrierGroup.add(nutFallback);

    // 3 radial arms at 120 deg for articulated claw-finger + claw-link
    const fingerPivots = [];
    const linkPivots = [];
    const fingerFallbacks = [];
    const linkFallbacks = [];

    const fallbackFingerShape = new THREE.Shape();
    fallbackFingerShape.moveTo(0, 0);
    fallbackFingerShape.quadraticCurveTo(32, -10, 38, -42);
    fallbackFingerShape.quadraticCurveTo(32, -68, 16, -84);
    fallbackFingerShape.lineTo(10, -78);
    fallbackFingerShape.quadraticCurveTo(24, -62, 28, -40);
    fallbackFingerShape.quadraticCurveTo(22, -16, 0, -8);
    fallbackFingerShape.closePath();
    const ffGeo = new THREE.ExtrudeGeometry(fallbackFingerShape, { depth: 7, bevelEnabled: true, bevelThickness: 1, bevelSize: 0.8, bevelSegments: 2 });
    ffGeo.translate(0, 0, -3.5);
    // Map shape +X (outward) -> CAD +Y, shape -Y (down) -> CAD -Z, depth -> CAD X
    ffGeo.rotateY(Math.PI / 2);
    ffGeo.rotateX(Math.PI / 2);

    for (let i = 0; i < 3; i++) {
      const arm = new THREE.Group();
      arm.rotation.z = degToRad(i * 120);
      clawBodyGroup.add(arm);

      const fp = new THREE.Group();
      fp.position.set(0, fingerPivotR, -124);
      arm.add(fp);
      const fm = new THREE.Mesh(ffGeo, matAmber);
      fm.castShadow = true;
      fp.add(fm);
      fingerPivots.push(fp);
      fingerFallbacks.push(fm);

      const lp = new THREE.Group();
      lp.position.set(0, 16, -104);
      arm.add(lp);
      const lm = addBox(lp, 4, 26, 5, 0, 12, -10, matCrimson);
      lm.rotation.x = degToRad(-34);
      linkPivots.push(lp);
      linkFallbacks.push(lm);
    }

    // --- Load ALL 34 Real Binary STLs from /api/v1/sim_manifest ---
    const stlLoader = new STLLoader();

    async function loadAllStls() {
      if (!manifest?.parts) {
        if (onStats) onStats(0, 0, "webgl");
        return;
      }
      const entries = Object.entries(manifest.parts);
      const total = entries.length;
      let loaded = 0;
      if (onStats) onStats(0, total, "webgl");

      const staticFeet = [[10, 20, 0], [410, 20, 0], [10, 400, 0], [410, 400, 0]];
      const staticBrackets = [[30, 40, 20], [390, 40, 20], [30, 380, 20], [390, 380, 20]];

      await Promise.all(entries.map(async ([name, info]) => {
        try {
          const url = info.url || `/api/v1/stl/${encodeURIComponent(name)}`;
          const geom = await stlLoader.loadAsync(url);
          geom.computeVertexNormals();
          const mat = makeMat(info.material, matPetg);
          const rot = info.print_to_cad_rot_deg || [0, 0, 0];
          const off = info.offset_mm || [0, 0, 0];
          const pos = info.cad_pos_mm || [0, 0, 0];

          const makeMesh = (p, r = rot) => {
            const m = new THREE.Mesh(geom, mat);
            m.rotation.set(degToRad(r[0]), degToRad(r[1]), degToRad(r[2]));
            m.position.set(p[0], p[1], p[2]);
            m.castShadow = true;
            m.receiveShadow = true;
            return m;
          };

          if (name === "foot.stl") {
            for (const fp of staticFeet) frameGroup.add(makeMesh(fp));
          } else if (name === "base-bracket.stl") {
            for (const bp of staticBrackets) frameGroup.add(makeMesh(bp));
          } else if (name === "trolley-left.stl" || name === "trolley-right.stl") {
            gantryGroup.add(makeMesh([215 + off[0], off[1], gantryZ + off[2]]));
          } else if (name === "carriage.stl" || name === "carriage-belt-clamp.stl" || name === "hoist-outrigger.stl") {
            carriageGroup.add(makeMesh([off[0], off[1], gantryZ + off[2]]));
          } else if (name === "hoist-spool.stl") {
            spoolFallback.visible = false;
            // Center spool mesh on its local rotation origin (0,0,0) inside spoolGroup
            const bb = geom.boundingBox || (geom.computeBoundingBox(), geom.boundingBox);
            const c = bb.getCenter(new THREE.Vector3());
            geom.translate(-c.x, -c.y, -c.z);
            spoolGroup.add(makeMesh([0, 0, 0]));
          } else if (name === "claw-yoke.stl") {
            yokeFallback.visible = false;
            clawBodyGroup.add(makeMesh(off));
          } else if (name === "claw-cage.stl") {
            cageFallback.visible = false;
            clawBodyGroup.add(makeMesh(off));
          } else if (name === "claw-nut-carrier.stl") {
            nutFallback.visible = false;
            nutCarrierGroup.add(makeMesh([0, 0, 0]));
          } else if (name === "claw-finger.stl") {
            // Ry(-90) maps X thickness [0,19.28] -> [-19.28,0], so +9.6 centers X; Z pivot end +40.67 -> shift -35
            for (let i = 0; i < 3; i++) {
              const m = makeMesh([9.6, 0.0, -35.0], rot);
              fingerFallbacks[i].visible = false;
              fingerPivots[i].add(m);
            }
          } else if (name === "claw-link.stl") {
            // Ry(-90) maps X thickness [0,2.8] -> [-2.8,0], so +1.4 centers X
            for (let i = 0; i < 3; i++) {
              const m = makeMesh([1.4, 12.0, -10.0], rot);
              linkFallbacks[i].visible = false;
              linkPivots[i].add(m);
            }
          } else if (name === "prize-paddle.stl") {
            paddleFallback.visible = false;
            paddlePivot.add(makeMesh([54.5, 0, -44.0], rot));
          } else if (name === "paddle-cam.stl") {
            paddlePivot.add(makeMesh([-0.5, 0, 0], rot));
          } else if (name === "prize-chute.stl") {
            chuteGroup.add(makeMesh(pos));
          } else if (name === "lcd-12864-mount.stl") {
            // Mount the real printed LCD bezel seated flush at Z=20 ([320, -32, 20] vs lcdGroup [320, -35, 58])
            lcdBezelFallback.visible = false;
            lcdGroup.add(makeMesh([0, 3, -38], rot));
          } else if (info.group === "deck") {
            const fb = deckFallbacks.get(name);
            if (fb) fb.visible = false;
            deckGroup.add(makeMesh(pos));
          } else if (info.group === "fascia") {
            fasciaGroup.add(makeMesh(pos));
          } else if (info.group === "electronics") {
            electronicsGroup.add(makeMesh(pos));
          } else {
            frameGroup.add(makeMesh(pos));
          }
        } catch {
          // Per-part fallback stays visible
        } finally {
          loaded++;
          if (onStats) onStats(loaded, total, "webgl");
        }
      }));
    }

    // --- 3D Prizes Pool (varied undead-arcade silhouettes) ---
    const prizeMeshes = new Map();

    function createPrizeMesh(pr, key) {
      const g = new THREE.Group();
      const baseColor = new THREE.Color(pr.color || "#39ff6a");
      const mat = new THREE.MeshStandardMaterial({
        color: baseColor,
        roughness: 0.32,
        metalness: 0.16,
        emissive: baseColor.clone().multiplyScalar(0.16),
      });
      const darkMat = new THREE.MeshStandardMaterial({ color: 0x12171a, roughness: 0.6 });
      const kindMap = { duck: 0, capsule: 1, cube: 2, spool: 3, trophy: 4 };
      const kind = typeof pr.kind === "string" && pr.kind in kindMap
        ? kindMap[pr.kind]
        : (Math.abs(Number(key) || 0) % 5);

      if (kind === 0) {
        // Stylized arcade duck
        const body = new THREE.Mesh(new THREE.SphereGeometry(13, 16, 12), mat);
        body.scale.set(1.0, 1.25, 0.85);
        body.castShadow = true;
        const head = new THREE.Mesh(new THREE.SphereGeometry(8.5, 14, 12), mat);
        head.position.set(0, 4, 11);
        head.castShadow = true;
        const bill = new THREE.Mesh(new THREE.ConeGeometry(4.2, 8.5, 8), matOrange);
        bill.position.set(0, 11.5, 10.5);
        g.add(body, head, bill);
      } else if (kind === 1) {
        // Arcade prize capsule
        const cap = new THREE.Mesh(new THREE.SphereGeometry(13.5, 18, 14), mat);
        cap.castShadow = true;
        const band = new THREE.Mesh(new THREE.TorusGeometry(13.5, 1.8, 8, 22), matSteel);
        band.rotation.x = Math.PI / 2;
        g.add(cap, band);
      } else if (kind === 2) {
        // Undead mystery cube
        const cube = new THREE.Mesh(new THREE.BoxGeometry(23, 23, 23), mat);
        cube.castShadow = true;
        const trim = new THREE.Mesh(new THREE.BoxGeometry(24.2, 4, 24.2), darkMat);
        g.add(cube, trim);
      } else if (kind === 3) {
        // Mini TH3D filament spool
        const f1 = new THREE.Mesh(new THREE.CylinderGeometry(14.5, 14.5, 2.8, 20), darkMat);
        f1.rotation.x = Math.PI / 2;
        f1.position.z = -8.5;
        const f2 = f1.clone();
        f2.position.z = 8.5;
        const core = new THREE.Mesh(new THREE.CylinderGeometry(10.5, 10.5, 15, 20), mat);
        core.rotation.x = Math.PI / 2;
        core.castShadow = true;
        g.add(f1, f2, core);
      } else {
        // Mini arcade trophy
        const base = new THREE.Mesh(new THREE.CylinderGeometry(10.5, 12.5, 6, 16), darkMat);
        base.rotation.x = Math.PI / 2;
        base.position.z = -9;
        const cup = new THREE.Mesh(new THREE.CylinderGeometry(11.5, 5.5, 17, 16), mat);
        cup.rotation.x = Math.PI / 2;
        cup.position.z = 3;
        cup.castShadow = true;
        g.add(base, cup);
      }
      prizesGroup.add(g);
      return g;
    }

    // --- Live Simulation State Sync ---
    let latestState = null;

    function applyState(st) {
      latestState = st;
      if (!st) return;

      const clawX = xBase + (st.x ?? 0);
      const clawD = dBase + (st.d ?? 0);
      const hoistY = st.y ?? 0;
      const gripE = st.e ?? 0;
      const swingX = st.swing_x ?? 0;
      const swingD = st.swing_d ?? 0;

      // Gantry moves along D; carriage moves along X
      gantryGroup.position.y = clawD;
      carriageGroup.position.x = clawX;

      // Hoist spool rotates around CAD X axis
      spoolGroup.rotation.x = st.spool_rad ?? (hoistY / spoolRadius);

      // Claw top pivot anchored at yoke top = 456.0 - y
      const yokeZ = yokeHomeZ - hoistY;
      clawPivotGroup.position.set(clawX, clawD, yokeZ);
      clawPivotGroup.rotation.y = degToRad(swingX);
      clawPivotGroup.rotation.x = degToRad(-swingD);

      // Twin dynamic hoist belts spanning spool down to yoke top (CAD Z)
      const spoolZ = gantryZ + 28;
      const beltLen = Math.max(8, spoolZ - yokeZ);
      beltL.scale.set(1, 1, beltLen);
      beltR.scale.set(1, 1, beltLen);
      beltL.position.set(-10, -12, spoolZ - beltLen / 2);
      beltR.position.set(10, -12, spoolZ - beltLen / 2);

      // Spinning T8 leadscrew & translating nut carrier (-e)
      screwGroup.rotation.z = st.screw_rad ?? ((gripE / 8.0) * Math.PI * 2);
      nutCarrierGroup.position.set(0, 0, -104.0 - gripE);

      // 3 articulating fingers & links spaced at 120 deg
      const closeFrac = Math.min(1, Math.max(0, gripE / eMax));
      const fDeg = fingerOpenDeg + closeFrac * (fingerClosedDeg - fingerOpenDeg);
      const fRad = -degToRad(fDeg); // Rx(-theta) swings downward fingers inward toward center
      for (const fp of fingerPivots) fp.rotation.x = fRad;
      for (const lp of linkPivots) lp.rotation.x = degToRad(closeFrac * 18.0);

      // Animated chute paddle deflection (paddle_deg: 0 -> 38 -> 0)
      paddlePivot.rotation.y = degToRad(st.paddle_deg ?? 0);

      // Dynamic EZNeo RGB LED strip & interior glow lights
      if (st.rgb_color) {
        const c = new THREE.Color(st.rgb_color);
        ledMat.color.copy(c);
        ezLight1.color.copy(c);
        ezLight2.color.copy(c);
        ringMat.color.copy(c);
      }

      // 3D Prizes (matches backend {id, x, d, z, r, color, held, won, falling, kind})
      if (Array.isArray(st.prizes)) {
        const seen = new Set();
        for (const pr of st.prizes) {
          const key = pr.id ?? pr.pid;
          seen.add(key);
          let mesh = prizeMeshes.get(key);
          if (!mesh) {
            mesh = createPrizeMesh(pr, key);
            prizeMeshes.set(key, mesh);
          }
          const r = pr.r ?? pr.radius ?? 16.0;
          const pz = pr.z !== undefined ? pr.z : (deckZ + r);
          mesh.visible = !pr.won || Boolean(pr.falling) || pz > 20;
          mesh.position.set(xBase + (pr.x ?? 0), dBase + (pr.d ?? 0), pz);
          mesh.rotation.z = Number(key || 0) * 1.13;
        }
        for (const [id, mesh] of prizeMeshes.entries()) {
          if (!seen.has(id)) {
            prizesGroup.remove(mesh);
            prizeMeshes.delete(id);
          }
        }
      }
    }

    // --- Camera Presets (1..5, 0) ---
    function setPreset(id) {
      const clawPos = new THREE.Vector3(...cadToThree(
        xBase + (latestState?.x ?? 120),
        dBase + (latestState?.d ?? 120),
        yokeHomeZ - (latestState?.y ?? 0) - 90,
      ));
      const lcdPos = new THREE.Vector3(...cadToThree(
        lcdInfo.center_mm[0],
        lcdInfo.center_mm[1],
        lcdInfo.center_mm[2],
      ));
      const presets = {
        "0": { pos: [5.4, 5.5, 11.4], target: [-0.85, 2.55, 0.15] },
        "1": { pos: [5.4, 5.5, 11.4], target: [-0.85, 2.55, 0.15] },
        "2": { pos: [clawPos.x + 1.9, clawPos.y + 0.55, clawPos.z + 2.5], target: [clawPos.x, clawPos.y, clawPos.z] },
        "3": { pos: [lcdPos.x + 0.12, lcdPos.y + 0.95, lcdPos.z + 1.65], target: [lcdPos.x, lcdPos.y, lcdPos.z] },
        "4": { pos: [0.0, 9.8, 0.75], target: [-0.50, 0.8, 0.0] },
        "5": { pos: [2.2, 1.35, 4.2], target: [0.2, 0.35, 0.35] },
      };
      const p = presets[String(id)] || presets["1"];
      camGoal = { pos: new THREE.Vector3(...p.pos), target: new THREE.Vector3(...p.target) };
    }

    function setLcdTheme(isAmber) {
      lcdScreenMat.emissive.setHex(isAmber ? 0xe8a22e : 0x8fb834);
    }

    if (pendingState) applyState(pendingState);
    if (pendingPreset) setPreset(pendingPreset);
    setLcdTheme(pendingAmber);

    const onResize = () => {
      const w = container.clientWidth;
      const h = Math.max(1, container.clientHeight);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    };
    window.addEventListener("resize", onResize);

    let rafId = 0;
    let running = false;
    function animate() {
      if (!running) return;
      rafId = requestAnimationFrame(animate);
      if (camGoal) {
        camera.position.lerp(camGoal.pos, 0.12);
        controls.target.lerp(camGoal.target, 0.12);
        if (camera.position.distanceTo(camGoal.pos) < 0.02) camGoal = null;
      }
      if (lcdTexture) lcdTexture.needsUpdate = true;
      controls.update();
      renderer.render(scene, camera);
    }

    // Start async STL upgrade immediately
    loadAllStls();

    active = {
      start() {
        if (running) return;
        running = true;
        animate();
      },
      stop() {
        running = false;
        cancelAnimationFrame(rafId);
        window.removeEventListener("resize", onResize);
      },
      updateState: applyState,
      attachLcdCanvas: bindLcdCanvas,
      setCameraPreset: setPreset,
      setLcdTheme,
    };
    if (started) active.start();
  }

  init();

  return {
    start() {
      started = true;
      if (active) active.start();
    },
    stop() {
      destroyed = true;
      started = false;
      if (active) active.stop();
    },
    updateState(st) {
      pendingState = st;
      if (active) active.updateState(st);
    },
    attachLcdCanvas(canvas) {
      pendingLcdCanvas = canvas;
      if (active) active.attachLcdCanvas(canvas);
    },
    setCameraPreset(id) {
      pendingPreset = id;
      if (active) active.setCameraPreset(id);
    },
    setLcdTheme(isAmber) {
      pendingAmber = isAmber;
      if (active) active.setLcdTheme(isAmber);
    },
  };
}
