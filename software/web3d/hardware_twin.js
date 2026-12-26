/**
 * NecroClaw Precision Mechanical Hardware Digital Twin & Showcase Hero Prizes.
 *
 * Path-tracer native (`three-gpu-pathtracer@0.0.23`):
 *   - Regular `THREE.Mesh` objects sharing `BufferGeometry` and `Material` instances.
 *   - ZERO `InstancedMesh` usage.
 *   - Clean outward normals, finite UVs, and physical `opacity: 1.0` for transmissive glass.
 *   - All geometry is built in CAD right-handed Z-up millimeters (`+X` right, `+D/+Y_cad` depth, `+Z` up).
 */

const DEG2RAD = Math.PI / 180;

// ---------------------------------------------------------------------------
// Default STEP Reference (overridden automatically by manifest.step_reference
// and manifest.hardware_kinematics when present)
// ---------------------------------------------------------------------------
const DEFAULT_STEP_REF = {
  claw_x_mm: 215.0,
  claw_d_mm: 185.0,
  gantry_d_mm: 215.0,
  yoke_top_z_mm: 460.0,
  spool_pos_mm: [203.0, 197.0, 572.5],
  spool_radius_mm: 18.0,
  pulley_radius_mm: 6.3661977,
  wheel_radius_mm: 10.5,
  leadscrew_lead_mm: 2.0,
};

const DEFAULT_2040_MEMBERS = [
  // 4 Vertical uprights (20x40, long 40mm side along D/Y_cad, spanning Z=20..500? or 20..520)
  { id: "upright_fl", profile_mm: [20, 40], length_mm: 460, axis: "z", center_mm: [10, 20, 250] },
  { id: "upright_fr", profile_mm: [20, 40], length_mm: 460, axis: "z", center_mm: [410, 20, 250] },
  { id: "upright_rl", profile_mm: [20, 40], length_mm: 460, axis: "z", center_mm: [10, 400, 250] },
  { id: "upright_rr", profile_mm: [20, 40], length_mm: 460, axis: "z", center_mm: [410, 400, 250] },
  // 4 Lower frame rails (Z=20..60, center Z=40)
  { id: "lower_left", profile_mm: [20, 40], length_mm: 340, axis: "y", center_mm: [10, 210, 40] },
  { id: "lower_right", profile_mm: [20, 40], length_mm: 340, axis: "y", center_mm: [410, 210, 40] },
  { id: "lower_front", profile_mm: [20, 40], length_mm: 380, axis: "x", center_mm: [210, 20, 40] },
  { id: "lower_rear", profile_mm: [20, 40], length_mm: 380, axis: "x", center_mm: [210, 400, 40] },
  // 4 Top frame rails (standing 40mm tall Z=[480..520], 20mm wide in X/Y!)
  { id: "top_left", profile_mm: [20, 40], length_mm: 420, axis: "y", center_mm: [10, 210, 500] },
  { id: "top_right", profile_mm: [20, 40], length_mm: 420, axis: "y", center_mm: [410, 210, 500] },
  { id: "top_front", profile_mm: [20, 40], length_mm: 380, axis: "x", center_mm: [210, 20, 500] },
  { id: "top_rear", profile_mm: [20, 40], length_mm: 380, axis: "x", center_mm: [210, 400, 500] },
];

const DEFAULT_GANTRY_BEAM = {
  id: "gantry_x_beam",
  profile_mm: [20, 20],
  length_mm: 345.0,
  axis: "x",
  center_mm: [215.0, 215.0, 510.0],
};

const DEFAULT_STEPPERS = [
  { id: "motor_d_left", pos_mm: [30, 410, 549.3], shaft_dir: [1, 0, 0], parent: "frame" },
  { id: "motor_d_right", pos_mm: [400, 410, 549.3], shaft_dir: [-1, 0, 0], parent: "frame" },
  { id: "motor_x_trolley", pos_mm: [9, 227, 566.0], shaft_dir: [0, 1, 0], parent: "gantry" },
  { id: "motor_y_hoist", pos_mm: [203, 204, 572.5], shaft_dir: [0, -1, 0], parent: "carriage" },
  { id: "motor_e_claw", pos_mm: [215, 185, 414.0], shaft_dir: [0, 0, -1], parent: "claw_body" },
];

const DEFAULT_VWHEELS = [
  // 6 gantry depth wheels rolling along X-axis (top Z=530.35 -> -1.0, bottom Z=469.65 -> +1.0)
  { id: "gw_l1", pos_mm: [20, 190, 530.35], axis: [1, 0, 0], parent: "gantry", spin_source: "wheel_d_rad", spin_sign: -1.0 },
  { id: "gw_l2", pos_mm: [20, 240, 530.35], axis: [1, 0, 0], parent: "gantry", spin_source: "wheel_d_rad", spin_sign: -1.0 },
  { id: "gw_l3", pos_mm: [20, 215, 469.65], axis: [1, 0, 0], parent: "gantry", spin_source: "wheel_d_rad", spin_sign: 1.0 },
  { id: "gw_r1", pos_mm: [410, 190, 530.35], axis: [1, 0, 0], parent: "gantry", spin_source: "wheel_d_rad", spin_sign: -1.0 },
  { id: "gw_r2", pos_mm: [410, 240, 530.35], axis: [1, 0, 0], parent: "gantry", spin_source: "wheel_d_rad", spin_sign: -1.0 },
  { id: "gw_r3", pos_mm: [410, 215, 469.65], axis: [1, 0, 0], parent: "gantry", spin_source: "wheel_d_rad", spin_sign: 1.0 },
  // 3 carriage X wheels rolling along Y_cad (D) axis (top Z=530.35 -> +1.0, bottom Z=489.65 -> -1.0)
  { id: "cw_1", pos_mm: [190, 215, 530.35], axis: [0, 1, 0], parent: "carriage", spin_source: "wheel_x_rad", spin_sign: 1.0 },
  { id: "cw_2", pos_mm: [240, 215, 530.35], axis: [0, 1, 0], parent: "carriage", spin_source: "wheel_x_rad", spin_sign: 1.0 },
  { id: "cw_3", pos_mm: [215, 215, 489.65], axis: [0, 1, 0], parent: "carriage", spin_source: "wheel_x_rad", spin_sign: -1.0 },
];

const DEFAULT_F695 = [
  // 4 front depth idlers coaxial on D=14.0 axle
  { id: "idl_dl_a", pos_mm: [43, 14, 549.3], axis: [1, 0, 0], parent: "frame", spin_source: "pulley_d_rad", spin_sign: 1.0 },
  { id: "idl_dl_b", pos_mm: [47, 14, 549.3], axis: [-1, 0, 0], parent: "frame", spin_source: "pulley_d_rad", spin_sign: -1.0 },
  { id: "idl_dr_a", pos_mm: [387, 14, 549.3], axis: [-1, 0, 0], parent: "frame", spin_source: "pulley_d_rad", spin_sign: -1.0 },
  { id: "idl_dr_b", pos_mm: [383, 14, 549.3], axis: [1, 0, 0], parent: "frame", spin_source: "pulley_d_rad", spin_sign: 1.0 },
  // 2 right X-gantry idlers spinning around ±Y_cad
  { id: "idl_xr_a", pos_mm: [421, 242, 566.0], axis: [0, 1, 0], parent: "gantry", spin_source: "pulley_x_rad", spin_sign: -1.0 },
  { id: "idl_xr_b", pos_mm: [421, 246, 566.0], axis: [0, -1, 0], parent: "gantry", spin_source: "pulley_x_rad", spin_sign: 1.0 },
  // 1 front hoist outrigger bearing spinning around -Y_cad (inverted against fixed spool +Y axis)
  { id: "idl_hoist", pos_mm: [203, 166.5, 572.5], axis: [0, -1, 0], parent: "carriage", spin_source: "spool_rad", spin_sign: -1.0 },
];

// ---------------------------------------------------------------------------
// Material helpers (seamless interop with materials_env.js `pbr` or standalone)
// ---------------------------------------------------------------------------
function makeSharedMaterials(THREE, pbr) {
  const tex = pbr?.textures || {};
  const aluFn = pbr?.createAluMaterial;

  const aluBlack = pbr?.materials?.aluBlack || (aluFn
    ? aluFn("#1b1f26", { roughness: 0.30, metalness: 0.86, clearcoat: 0.14, clearcoatRoughness: 0.35 })
    : new THREE.MeshPhysicalMaterial({
        color: 0x1b1f26,
        metalness: 0.86,
        roughness: 0.30,
        normalMap: tex.brushedAluNormalMap || null,
        roughnessMap: tex.brushedAluRoughnessMap || null,
        normalScale: new THREE.Vector2(0.35, 0.35),
      }));

  const aluRaw = pbr?.materials?.aluRaw || (aluFn
    ? aluFn("#cfd6df", { roughness: 0.22, metalness: 0.94, clearcoat: 0.08 })
    : new THREE.MeshPhysicalMaterial({
        color: 0xcfd6df,
        metalness: 0.94,
        roughness: 0.22,
        normalMap: tex.brushedAluNormalMap || null,
        normalScale: new THREE.Vector2(0.28, 0.28),
      }));

  const chrome = pbr?.materials?.chrome || new THREE.MeshPhysicalMaterial({
    color: 0xe6ecf2,
    metalness: 1.0,
    roughness: 0.08,
    envMapIntensity: 1.6,
  });

  const stainless = pbr?.materials?.steel || new THREE.MeshPhysicalMaterial({
    color: 0xc4ccd4,
    metalness: 0.94,
    roughness: 0.24,
    envMapIntensity: 1.35,
  });

  const darkBolt = new THREE.MeshStandardMaterial({
    color: 0x262b33,
    metalness: 0.82,
    roughness: 0.38,
  });

  const pomDelrin = pbr?.materials?.pomWheel || new THREE.MeshPhysicalMaterial({
    color: 0x16191e,
    metalness: 0.04,
    roughness: 0.30,
    clearcoat: 0.38,
    clearcoatRoughness: 0.26,
  });

  const rubberSeal = new THREE.MeshStandardMaterial({
    color: 0x141518,
    metalness: 0.02,
    roughness: 0.82,
  });

  const stepperIron = new THREE.MeshStandardMaterial({
    color: 0x17191d,
    metalness: 0.52,
    roughness: 0.48,
    normalMap: tex.brushedAluNormalMap || null,
    normalScale: new THREE.Vector2(0.22, 0.22),
  });

  const jstWhite = new THREE.MeshPhysicalMaterial({
    color: 0xebeae4,
    metalness: 0.02,
    roughness: 0.42,
    clearcoat: 0.15,
  });

  const brass = pbr?.materials?.brass || new THREE.MeshPhysicalMaterial({
    color: 0xd9a843,
    metalness: 0.96,
    roughness: 0.19,
    envMapIntensity: 1.5,
  });

  const plumElastomer = new THREE.MeshStandardMaterial({
    color: 0xc42938,
    metalness: 0.04,
    roughness: 0.58,
  });

  const cableSheath = new THREE.MeshPhysicalMaterial({
    color: 0x191d22,
    metalness: 0.06,
    roughness: 0.44,
    clearcoat: 0.25,
    clearcoatRoughness: 0.40,
  });

  const makeBeltMaterial = () => {
    const cloneBeltMap = (src) => {
      if (!src) return null;
      const cloned = src.clone();
      cloned.wrapS = THREE.RepeatWrapping;
      cloned.wrapT = THREE.RepeatWrapping;
      cloned.needsUpdate = true;
      return cloned;
    };
    const aMap = cloneBeltMap(tex.gt2BeltMap);
    const rMap = cloneBeltMap(tex.gt2BeltRoughnessMap);
    const nMap = cloneBeltMap(tex.gt2BeltNormalMap);
    const bMap = cloneBeltMap(tex.gt2BeltBumpMap);
    const mat = new THREE.MeshStandardMaterial({
      color: aMap ? 0xffffff : 0x1c1e22,
      map: aMap,
      roughnessMap: rMap,
      metalness: 0.05,
      roughness: rMap ? 1.0 : 0.72,
      normalMap: nMap,
      bumpMap: bMap,
      bumpScale: 0.48,
      normalScale: new THREE.Vector2(0.85, 0.85),
    });
    return { mat, maps: [aMap, rMap, nMap, bMap].filter(Boolean) };
  };

  return {
    aluBlack,
    aluRaw,
    chrome,
    stainless,
    darkBolt,
    pomDelrin,
    rubberSeal,
    stepperIron,
    jstWhite,
    brass,
    plumElastomer,
    cableSheath,
    makeBeltMaterial,
  };
}

function orientZToVector(THREE, obj, dir) {
  const v = new THREE.Vector3(dir[0], dir[1], dir[2]);
  if (v.lengthSq() < 1e-8) return;
  v.normalize();
  const zAxis = new THREE.Vector3(0, 0, 1);
  obj.quaternion.setFromUnitVectors(zAxis, v);
}

// ---------------------------------------------------------------------------
// 1. True Grooved OpenBuilds V-Slot 2020 & 2040 Extrusions
// ---------------------------------------------------------------------------
function appendVSlotEdge(pts, p0, p1, slotCenters) {
  // Vector along edge and inward normal (assuming CCW outer perimeter)
  const dx = p1[0] - p0[0];
  const dy = p1[1] - p0[1];
  const len = Math.hypot(dx, dy);
  const tx = dx / len;
  const ty = dy / len;
  // Left-hand normal points inward for CCW polygon
  const nx = -ty;
  const ny = tx;

  const at = (s, d) => [p0[0] + tx * s + nx * d, p0[1] + ty * s + ny * d];

  const sorted = [...slotCenters].sort((a, b) => a - b);
  for (const sc of sorted) {
    // 6.2mm V-slot neck (±3.1), 45° outer V-chamfer (±4.55 -> ±3.1 @ depth 1.45), inner T-cavity (±5.5)
    pts.push(at(sc - 4.55, 0.0));
    pts.push(at(sc - 3.10, 1.45));
    pts.push(at(sc - 3.10, 2.45));
    pts.push(at(sc - 5.50, 2.45));
    pts.push(at(sc - 5.50, 4.75));
    pts.push(at(sc - 2.60, 6.20));
    pts.push(at(sc + 2.60, 6.20));
    pts.push(at(sc + 5.50, 4.75));
    pts.push(at(sc + 5.50, 2.45));
    pts.push(at(sc + 3.10, 2.45));
    pts.push(at(sc + 3.10, 1.45));
    pts.push(at(sc + 4.55, 0.0));
  }
}

export function buildVSlotShape(THREE, widthMm = 20, heightMm = 40) {
  const hw = widthMm * 0.5;
  const hh = heightMm * 0.5;
  const ch = 1.4; // outer corner chamfer

  const xSlots = widthMm >= 39 ? [widthMm * 0.25, widthMm * 0.75] : [widthMm * 0.5];
  const ySlots = heightMm >= 39 ? [heightMm * 0.25, heightMm * 0.75] : [heightMm * 0.5];

  const pts = [];
  // Bottom edge (-hw,-hh -> +hw,-hh), CCW
  pts.push([-hw + ch, -hh]);
  appendVSlotEdge(pts, [-hw, -hh], [hw, -hh], xSlots);
  pts.push([hw - ch, -hh]);

  // Right edge (+hw,-hh -> +hw,+hh)
  pts.push([hw, -hh + ch]);
  appendVSlotEdge(pts, [hw, -hh], [hw, hh], ySlots);
  pts.push([hw, hh - ch]);

  // Top edge (+hw,+hh -> -hw,+hh)
  pts.push([hw - ch, hh]);
  appendVSlotEdge(pts, [hw, hh], [-hw, hh], xSlots);
  pts.push([-hw + ch, hh]);

  // Left edge (-hw,+hh -> -hw,-hh)
  pts.push([-hw, hh - ch]);
  appendVSlotEdge(pts, [-hw, hh], [-hw, -hh], ySlots);
  pts.push([-hw, -hh + ch]);

  const shape = new THREE.Shape();
  shape.moveTo(pts[0][0], pts[0][1]);
  for (let i = 1; i < pts.length; i++) {
    shape.lineTo(pts[i][0], pts[i][1]);
  }
  shape.closePath();

  // Internal M5 tap bores (r = 2.5mm)
  const addCircleHole = (cx, cy, r, segs = 14) => {
    const hole = new THREE.Path();
    hole.absarc(cx, cy, r, 0, Math.PI * 2, true);
    shape.holes.push(hole);
  };

  if (widthMm < 25 && heightMm < 25) {
    addCircleHole(0, 0, 2.5);
  } else if (heightMm >= 39 && widthMm < 25) {
    addCircleHole(0, -10, 2.5);
    addCircleHole(0, 10, 2.5);
    // Lightweighting central hollow chamber between the two 20mm sections
    const web = new THREE.Path();
    web.moveTo(-2.7, -3.2);
    web.lineTo(-2.7, 3.2);
    web.lineTo(2.7, 3.2);
    web.lineTo(2.7, -3.2);
    web.closePath();
    shape.holes.push(web);
  } else if (widthMm >= 39 && heightMm < 25) {
    addCircleHole(-10, 0, 2.5);
    addCircleHole(10, 0, 2.5);
    const web = new THREE.Path();
    web.moveTo(-3.2, -2.7);
    web.lineTo(-3.2, 2.7);
    web.lineTo(3.2, 2.7);
    web.lineTo(3.2, -2.7);
    web.closePath();
    shape.holes.push(web);
  }

  return shape;
}

/**
 * Creates a true grooved V-slot extrusion centered at origin, running along local Z.
 * Material array: [rawAluminumEndCaps, anodizedBlackWalls].
 */
export function createVSlotExtrusion(THREE, widthMm, heightMm, lengthMm, mats) {
  const shape = buildVSlotShape(THREE, widthMm, heightMm);
  const geom = new THREE.ExtrudeGeometry(shape, {
    depth: lengthMm,
    bevelEnabled: false,
    curveSegments: 10,
  });
  geom.translate(0, 0, -lengthMm * 0.5);
  geom.computeVertexNormals();

  // Scale UVs per ExtrudeGeometry group:
  //   group 0 = machined end-caps (X/Y cross-section mm)
  //   group 1 = extruded side walls (U = perimeter mm, V = length 0..lengthMm)
  // Keeps column-aligned die-extrusion micro-grain strictly longitudinal along V.
  const uv = geom.attributes.uv;
  if (uv && Array.isArray(geom.groups) && geom.groups.length >= 2) {
    for (const grp of geom.groups) {
      const su = grp.materialIndex === 1 ? 0.08 : 0.04;
      const sv = grp.materialIndex === 1 ? 0.015 : 0.04;
      const end = Math.min(uv.count, grp.start + grp.count);
      for (let i = grp.start; i < end; i++) {
        uv.setXY(i, uv.getX(i) * su, uv.getY(i) * sv);
      }
    }
    uv.needsUpdate = true;
  } else if (uv) {
    for (let i = 0; i < uv.count; i++) {
      uv.setXY(i, uv.getX(i) * 0.08, uv.getY(i) * 0.015);
    }
    uv.needsUpdate = true;
  }

  const endMat = mats?.aluRaw || new THREE.MeshStandardMaterial({ color: 0xcfd6df, metalness: 0.94, roughness: 0.22 });
  const wallMat = mats?.aluBlack || new THREE.MeshStandardMaterial({ color: 0x1b1f26, metalness: 0.86, roughness: 0.30 });
  // ExtrudeGeometry group 0 = caps, group 1 = walls
  const mesh = new THREE.Mesh(geom, [endMat, wallMat]);
  mesh.castShadow = true;
  mesh.receiveShadow = true;
  mesh.name = `vslot_${widthMm}x${heightMm}_${Math.round(lengthMm)}`;
  return mesh;
}

// ---------------------------------------------------------------------------
// 2. Rolling POM Delrin Solid V-Slot Wheel (23.9mm OD, 625ZZ + M5 hardware)
// ---------------------------------------------------------------------------
function createVWheelSharedAssets(THREE, mats) {
  const profile = [
    new THREE.Vector2(8.0, -5.1),
    new THREE.Vector2(9.2, -5.1),
    new THREE.Vector2(11.95, -2.35),
    new THREE.Vector2(11.95, -1.35),
    new THREE.Vector2(11.72, -1.15),
    new THREE.Vector2(11.72, 1.15),
    new THREE.Vector2(11.95, 1.35),
    new THREE.Vector2(11.95, 2.35),
    new THREE.Vector2(9.2, 5.1),
    new THREE.Vector2(8.0, 5.1),
    new THREE.Vector2(8.0, -5.1),
  ];
  const tireGeo = new THREE.LatheGeometry(profile, 28);
  tireGeo.rotateX(Math.PI / 2); // Lathe Y -> local Z axle
  tireGeo.computeVertexNormals();

  // 625ZZ bearing outer/inner rings (16mm OD, 5mm ID, 10.2mm dual stack)
  const bearingGeo = new THREE.CylinderGeometry(8.0, 8.0, 10.0, 22);
  bearingGeo.rotateX(Math.PI / 2);

  const shieldGeo = new THREE.CylinderGeometry(6.8, 6.8, 10.35, 20);
  shieldGeo.rotateX(Math.PI / 2);

  const innerRaceGeo = new THREE.CylinderGeometry(3.8, 3.8, 10.6, 16);
  innerRaceGeo.rotateX(Math.PI / 2);

  const boltHeadGeo = new THREE.CylinderGeometry(4.25, 4.25, 5.0, 16);
  boltHeadGeo.rotateX(Math.PI / 2);

  const boltHexGeo = new THREE.CylinderGeometry(2.1, 2.1, 1.4, 6);
  boltHexGeo.rotateX(Math.PI / 2);

  const nutGeo = new THREE.CylinderGeometry(4.5, 4.5, 5.0, 6);
  nutGeo.rotateX(Math.PI / 2);

  const shimGeo = new THREE.CylinderGeometry(5.0, 5.0, 1.0, 14);
  shimGeo.rotateX(Math.PI / 2);

  // Small radial laser mark on tire face so rolling spin is visibly clear
  const markGeo = new THREE.BoxGeometry(2.0, 3.2, 10.55);

  return { tireGeo, bearingGeo, shieldGeo, innerRaceGeo, boltHeadGeo, boltHexGeo, nutGeo, shimGeo, markGeo, mats };
}

export function createVWheel(THREE, shared) {
  const root = new THREE.Group();
  root.name = "v_slot_wheel";

  const spinGroup = new THREE.Group();
  root.add(spinGroup);

  const tire = new THREE.Mesh(shared.tireGeo, shared.mats.pomDelrin);
  tire.castShadow = true;
  tire.receiveShadow = true;
  spinGroup.add(tire);

  const bearing = new THREE.Mesh(shared.bearingGeo, shared.mats.chrome);
  spinGroup.add(bearing);

  const shield = new THREE.Mesh(shared.shieldGeo, shared.mats.stainless);
  spinGroup.add(shield);

  const innerRace = new THREE.Mesh(shared.innerRaceGeo, shared.mats.chrome);
  spinGroup.add(innerRace);

  // Subtle tick notch to read wheel rotation smoothly in close-ups
  const mark = new THREE.Mesh(shared.markGeo, shared.mats.darkBolt);
  mark.position.set(0, 8.8, 0);
  spinGroup.add(mark);

  // Stationary M5 stainless socket-head bolt & nyloc nut
  const boltHead = new THREE.Mesh(shared.boltHeadGeo, shared.mats.stainless);
  boltHead.position.z = 8.4;
  boltHead.castShadow = true;
  root.add(boltHead);

  const boltHex = new THREE.Mesh(shared.boltHexGeo, shared.mats.darkBolt);
  boltHex.position.z = 10.5;
  root.add(boltHex);

  const shim = new THREE.Mesh(shared.shimGeo, shared.mats.stainless);
  shim.position.z = 5.6;
  root.add(shim);

  const nut = new THREE.Mesh(shared.nutGeo, shared.mats.stainless);
  nut.position.z = -8.4;
  root.add(nut);

  return { root, spinGroup, ssrMeshes: [bearing, boltHead, nut] };
}

// ---------------------------------------------------------------------------
// 3. Spinning F695-2RS Flanged Idler Bearing (13mm OD, 15mm flange, 5mm ID)
// ---------------------------------------------------------------------------
function createF695SharedAssets(THREE, mats) {
  const flangeGeo = new THREE.CylinderGeometry(7.5, 7.5, 1.0, 24);
  flangeGeo.rotateX(Math.PI / 2);

  const outerRaceGeo = new THREE.CylinderGeometry(6.5, 6.5, 4.0, 24);
  outerRaceGeo.rotateX(Math.PI / 2);

  const sealGeo = new THREE.CylinderGeometry(5.6, 5.6, 4.18, 22);
  sealGeo.rotateX(Math.PI / 2);

  const innerRaceGeo = new THREE.CylinderGeometry(3.6, 3.6, 4.35, 18);
  innerRaceGeo.rotateX(Math.PI / 2);

  const boltGeo = new THREE.CylinderGeometry(4.0, 4.0, 4.5, 14);
  boltGeo.rotateX(Math.PI / 2);

  const hexGeo = new THREE.CylinderGeometry(2.0, 2.0, 1.2, 6);
  hexGeo.rotateX(Math.PI / 2);

  const tickGeo = new THREE.BoxGeometry(1.1, 2.0, 1.3);

  return { flangeGeo, outerRaceGeo, sealGeo, innerRaceGeo, boltGeo, hexGeo, tickGeo, mats };
}

export function createF695Bearing(THREE, shared) {
  const root = new THREE.Group();
  root.name = "f695_2rs_bearing";

  const spinGroup = new THREE.Group();
  root.add(spinGroup);

  const flange = new THREE.Mesh(shared.flangeGeo, shared.mats.chrome);
  flange.position.z = -1.5;
  flange.castShadow = true;
  spinGroup.add(flange);

  const outer = new THREE.Mesh(shared.outerRaceGeo, shared.mats.chrome);
  outer.castShadow = true;
  spinGroup.add(outer);

  const seal = new THREE.Mesh(shared.sealGeo, shared.mats.rubberSeal);
  spinGroup.add(seal);

  const inner = new THREE.Mesh(shared.innerRaceGeo, shared.mats.chrome);
  spinGroup.add(inner);

  const tick = new THREE.Mesh(shared.tickGeo, shared.mats.stainless);
  tick.position.set(0, 4.6, 1.75);
  spinGroup.add(tick);

  const bolt = new THREE.Mesh(shared.boltGeo, shared.mats.stainless);
  bolt.position.z = 4.2;
  root.add(bolt);

  const hex = new THREE.Mesh(shared.hexGeo, shared.mats.darkBolt);
  hex.position.z = 6.1;
  root.add(hex);

  return { root, spinGroup, ssrMeshes: [flange, outer, bolt] };
}

// ---------------------------------------------------------------------------
// 4. Detailed NEMA-17 42-34 Stepper Motor (local +Z shaft, mounting face Z=0)
// ---------------------------------------------------------------------------
function makeChamferedSquareShape(THREE, size = 42.3, chamfer = 5.0) {
  const h = size * 0.5;
  const c = chamfer;
  const s = new THREE.Shape();
  s.moveTo(-h + c, -h);
  s.lineTo(h - c, -h);
  s.lineTo(h, -h + c);
  s.lineTo(h, h - c);
  s.lineTo(h - c, h);
  s.lineTo(-h + c, h);
  s.lineTo(-h, h - c);
  s.lineTo(-h, -h + c);
  s.closePath();
  return s;
}

function createNema17SharedAssets(THREE, mats) {
  const endShape = makeChamferedSquareShape(THREE, 42.2, 4.8);
  const endcapGeo = new THREE.ExtrudeGeometry(endShape, { depth: 8.0, bevelEnabled: true, bevelThickness: 0.5, bevelSize: 0.4, bevelSegments: 2 });
  endcapGeo.translate(0, 0, -4.0);
  endcapGeo.computeVertexNormals();

  const statorShape = makeChamferedSquareShape(THREE, 41.6, 5.4);
  const statorGeo = new THREE.ExtrudeGeometry(statorShape, { depth: 18.0, bevelEnabled: false });
  statorGeo.translate(0, 0, -9.0);
  statorGeo.computeVertexNormals();

  const pilotGeo = new THREE.CylinderGeometry(11.0, 11.0, 2.0, 28);
  pilotGeo.rotateX(Math.PI / 2);

  const shaftGeo = new THREE.CylinderGeometry(2.5, 2.5, 20.0, 18);
  shaftGeo.rotateX(Math.PI / 2);

  const boltGeo = new THREE.CylinderGeometry(2.6, 2.6, 3.0, 12);
  boltGeo.rotateX(Math.PI / 2);

  const boltHexGeo = new THREE.CylinderGeometry(1.2, 1.2, 1.2, 6);
  boltHexGeo.rotateX(Math.PI / 2);

  const jstGeo = new THREE.BoxGeometry(16.0, 7.6, 6.2);
  const jstPinGeo = new THREE.BoxGeometry(0.8, 2.8, 0.8);

  return { endcapGeo, statorGeo, pilotGeo, shaftGeo, boltGeo, boltHexGeo, jstGeo, jstPinGeo, mats };
}

export function createNema17(THREE, shared) {
  const root = new THREE.Group();
  root.name = "nema17_42_34";

  // Front aluminum endcap (Z = -4, face near Z=0)
  const frontCap = new THREE.Mesh(shared.endcapGeo, shared.mats.aluRaw);
  frontCap.position.z = -4.0;
  frontCap.castShadow = true;
  frontCap.receiveShadow = true;
  root.add(frontCap);

  // Black laminated stator iron core (Z = -17)
  const stator = new THREE.Mesh(shared.statorGeo, shared.mats.stepperIron);
  stator.position.z = -17.0;
  stator.castShadow = true;
  stator.receiveShadow = true;
  root.add(stator);

  // Rear aluminum endcap (Z = -30)
  const rearCap = new THREE.Mesh(shared.endcapGeo, shared.mats.aluRaw);
  rearCap.position.z = -30.0;
  rearCap.castShadow = true;
  rearCap.receiveShadow = true;
  root.add(rearCap);

  // 22mm pilot boss
  const pilot = new THREE.Mesh(shared.pilotGeo, shared.mats.aluRaw);
  pilot.position.z = 1.0;
  root.add(pilot);

  // 5mm chrome motor shaft
  const shaft = new THREE.Mesh(shared.shaftGeo, shared.mats.chrome);
  shaft.position.z = 10.0;
  shaft.castShadow = true;
  root.add(shaft);

  // 4x M3 corner bolts on 31mm bolt square
  for (const sx of [-15.5, 15.5]) {
    for (const sy of [-15.5, 15.5]) {
      const b = new THREE.Mesh(shared.boltGeo, shared.mats.stainless);
      b.position.set(sx, sy, -35.0);
      root.add(b);
      const h = new THREE.Mesh(shared.boltHexGeo, shared.mats.darkBolt);
      h.position.set(sx, sy, -36.2);
      root.add(h);
    }
  }

  // White JST-XH 6-pin connector protruding on +Y side of rear endcap
  const jst = new THREE.Mesh(shared.jstGeo, shared.mats.jstWhite);
  jst.position.set(0, 22.8, -30.0);
  root.add(jst);

  for (let i = 0; i < 6; i++) {
    const pin = new THREE.Mesh(shared.jstPinGeo, shared.mats.brass);
    pin.position.set(-5.0 + i * 2.0, 25.0, -30.0);
    root.add(pin);
  }

  return { root, shaft, ssrMeshes: [frontCap, rearCap, shaft] };
}

// ---------------------------------------------------------------------------
// 5. True Helical Trapezoidal T8x2 Single-Start Leadscrew + Flanged 4-Bolt Brass Nut
// ---------------------------------------------------------------------------
export function createT8Leadscrew(THREE, mats, lengthMm = 54.0) {
  const segR = 36;
  const segZ = 224;
  const geom = new THREE.CylinderGeometry(3.55, 3.55, lengthMm, segR, segZ, false);
  geom.rotateX(Math.PI / 2); // Align screw axis along CAD Z

  const pos = geom.attributes.position;
  const colors = new Float32Array(pos.count * 3);
  const rootColor = new THREE.Color(0x242930);  // deep oil-burnished greased charcoal thread roots
  const crestColor = new THREE.Color(0xf5f9fd); // bright mirror-machined stainless flanks/crests
  const capColor = new THREE.Color(0xdce4ec);
  const tmpColor = new THREE.Color();

  const lead = 2.0; // T8x2 single-start (2.0 mm pitch, 2.0 mm lead -> ~4.2 revs per 8.4 mm grip)
  const starts = 1;
  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i);
    const y = pos.getY(i);
    const z = pos.getZ(i);
    const r = Math.hypot(x, y);
    if (r < 0.8) {
      // Preserve end-cap centers with clean machined steel tint
      colors[i * 3] = capColor.r;
      colors[i * 3 + 1] = capColor.g;
      colors[i * 3 + 2] = capColor.b;
      continue;
    }
    const theta = Math.atan2(y, x);
    // Exact 1:1 upward helix: +screw_rad = +(e / 2.0) * 2*pi advances crests +e upward
    const rawPhase = (starts * theta) / (Math.PI * 2) + z / lead;
    const ph = ((rawPhase % 1) + 1) % 1;
    let trap = 0;
    if (ph < 0.20) trap = ph / 0.20;
    else if (ph < 0.52) trap = 1.0;
    else if (ph < 0.72) trap = 1.0 - (ph - 0.52) / 0.20;
    else trap = 0.0;

    const nr = 3.05 + trap * 0.95; // 6.10 mm root to 8.00 mm OD
    pos.setX(i, (x / r) * nr);
    pos.setY(i, (y / r) * nr);

    // High-contrast root-to-crest shading + subtle longitudinal machined sheen modulation
    const sheen = 0.91 + 0.09 * Math.sin(theta * 3.0 + z * 0.14);
    const flankHighlight = trap > 0.10 && trap < 0.95 ? 0.06 : 0.0;
    const blend = Math.min(1.0, Math.pow(trap, 0.78) + flankHighlight);
    tmpColor.copy(rootColor).lerp(crestColor, blend).multiplyScalar(sheen);
    colors[i * 3] = tmpColor.r;
    colors[i * 3 + 1] = tmpColor.g;
    colors[i * 3 + 2] = tmpColor.b;
  }
  pos.needsUpdate = true;
  geom.setAttribute("color", new THREE.BufferAttribute(colors, 3));
  geom.computeVertexNormals();

  const screwMat = new THREE.MeshPhysicalMaterial({
    color: 0xffffff,
    vertexColors: true,
    metalness: 0.95,
    roughness: 0.16,
    clearcoat: 0.24,
    clearcoatRoughness: 0.14,
    envMapIntensity: 1.55,
  });

  const mesh = new THREE.Mesh(geom, screwMat);
  mesh.castShadow = true;
  mesh.receiveShadow = true;
  mesh.name = "t8x2_leadscrew";
  return mesh;
}

export function createT8BrassNut(THREE, mats) {
  const g = new THREE.Group();
  g.name = "t8_brass_nut";

  const flange = new THREE.Mesh(new THREE.CylinderGeometry(11.0, 11.0, 3.5, 24).rotateX(Math.PI / 2), mats.brass);
  flange.position.z = 5.0;
  flange.castShadow = true;
  g.add(flange);

  const barrel = new THREE.Mesh(new THREE.CylinderGeometry(5.2, 5.2, 13.5, 20).rotateX(Math.PI / 2), mats.brass);
  barrel.position.z = 0.0;
  barrel.castShadow = true;
  g.add(barrel);

  const hole = new THREE.Mesh(new THREE.CylinderGeometry(3.8, 3.8, 14.0, 16).rotateX(Math.PI / 2), mats.darkBolt);
  g.add(hole);

  const m3HeadGeo = new THREE.CylinderGeometry(2.1, 2.1, 2.2, 12).rotateX(Math.PI / 2);
  for (let i = 0; i < 4; i++) {
    const a = (i * Math.PI) / 2 + Math.PI / 4;
    const bolt = new THREE.Mesh(m3HeadGeo, mats.stainless);
    bolt.position.set(Math.cos(a) * 8.0, Math.sin(a) * 8.0, 7.6);
    g.add(bolt);
  }
  return g;
}

// ---------------------------------------------------------------------------
// 6. 5->8mm High-Contrast Aluminum Plum Jaw Coupler (OD 19mm, length 25mm)
// ---------------------------------------------------------------------------
export function createPlumCoupler(THREE, mats) {
  const g = new THREE.Group();
  g.name = "plum_coupler_5to8";

  const brightSilverMat = new THREE.MeshPhysicalMaterial({
    color: 0xeaf1f8,
    metalness: 0.96,
    roughness: 0.14,
    clearcoat: 0.22,
    clearcoatRoughness: 0.14,
    envMapIntensity: 1.75,
  });
  const crimsonSpiderMat = new THREE.MeshPhysicalMaterial({
    color: 0xd92338,
    metalness: 0.04,
    roughness: 0.44,
    clearcoat: 0.28,
    clearcoatRoughness: 0.34,
  });
  const blackOxideMat = new THREE.MeshStandardMaterial({
    color: 0x16191f,
    metalness: 0.72,
    roughness: 0.36,
  });
  const indexMarkMat = new THREE.MeshStandardMaterial({
    color: 0xf4a828,
    metalness: 0.22,
    roughness: 0.34,
  });

  const hubGeo = new THREE.CylinderGeometry(9.5, 9.5, 8.8, 30).rotateX(Math.PI / 2);
  const chamferGeo = new THREE.CylinderGeometry(8.9, 9.5, 0.8, 30).rotateX(Math.PI / 2);
  const jawGeo = new THREE.BoxGeometry(5.6, 4.4, 7.6);
  const spiderLobeGeo = new THREE.BoxGeometry(5.2, 3.8, 7.2);
  const clampSlitGeo = new THREE.BoxGeometry(10.2, 1.4, 8.9);
  const clampEarGeo = new THREE.CylinderGeometry(2.6, 2.6, 4.2, 14).rotateZ(Math.PI / 2);
  const clampHexGeo = new THREE.CylinderGeometry(1.4, 1.4, 1.2, 6).rotateZ(Math.PI / 2);
  const indexStripeGeo = new THREE.BoxGeometry(1.2, 2.2, 8.2);

  // Upper machined silver hub (connects to motor 5mm shaft)
  const topHub = new THREE.Mesh(hubGeo, brightSilverMat);
  topHub.position.z = 8.1;
  topHub.castShadow = true;
  g.add(topHub);
  const topChamfer = new THREE.Mesh(chamferGeo, brightSilverMat);
  topChamfer.position.z = 12.9;
  g.add(topChamfer);

  // Lower machined silver hub (connects to T8 8mm screw)
  const botHub = new THREE.Mesh(hubGeo, brightSilverMat);
  botHub.position.z = -8.1;
  botHub.castShadow = true;
  g.add(botHub);
  const botChamfer = new THREE.Mesh(chamferGeo, brightSilverMat);
  botChamfer.rotation.x = Math.PI;
  botChamfer.position.z = -12.9;
  g.add(botChamfer);

  // High-contrast crimson polyurethane spider core + 6 protruding radial lobes
  const spider = new THREE.Mesh(new THREE.CylinderGeometry(8.2, 8.2, 7.4, 24).rotateX(Math.PI / 2), crimsonSpiderMat);
  spider.castShadow = true;
  g.add(spider);

  // 3 interlocking bright silver jaws per hub (offset 60°) + 6 crimson spider lobes between them (offset 30°)
  for (let i = 0; i < 3; i++) {
    const a1 = (i * Math.PI * 2) / 3;
    const j1 = new THREE.Mesh(jawGeo, brightSilverMat);
    j1.position.set(Math.cos(a1) * 6.9, Math.sin(a1) * 6.9, 1.0);
    j1.rotation.z = a1;
    j1.castShadow = true;
    g.add(j1);

    const a2 = a1 + Math.PI / 3;
    const j2 = new THREE.Mesh(jawGeo, brightSilverMat);
    j2.position.set(Math.cos(a2) * 6.9, Math.sin(a2) * 6.9, -1.0);
    j2.rotation.z = a2;
    j2.castShadow = true;
    g.add(j2);
  }
  for (let i = 0; i < 6; i++) {
    const aLobe = (i * Math.PI) / 3 + Math.PI / 6;
    const lobe = new THREE.Mesh(spiderLobeGeo, crimsonSpiderMat);
    lobe.position.set(Math.cos(aLobe) * 7.2, Math.sin(aLobe) * 7.2, 0.0);
    lobe.rotation.z = aLobe;
    lobe.castShadow = true;
    g.add(lobe);
  }

  // Dark machined clamp-slit grooves + protruding black-oxide radial clamp bolts (180° opposed)
  const slitTop = new THREE.Mesh(clampSlitGeo, blackOxideMat);
  slitTop.position.set(4.8, 0, 8.1);
  g.add(slitTop);
  const slitBot = new THREE.Mesh(clampSlitGeo, blackOxideMat);
  slitBot.position.set(-4.8, 0, -8.1);
  g.add(slitBot);

  const bTop = new THREE.Mesh(clampEarGeo, blackOxideMat);
  bTop.position.set(9.8, 0, 8.1);
  bTop.castShadow = true;
  g.add(bTop);
  const bTopHex = new THREE.Mesh(clampHexGeo, mats.stainless);
  bTopHex.position.set(11.6, 0, 8.1);
  g.add(bTopHex);

  const bBot = new THREE.Mesh(clampEarGeo, blackOxideMat);
  bBot.position.set(-9.8, 0, -8.1);
  bBot.castShadow = true;
  g.add(bBot);
  const bBotHex = new THREE.Mesh(clampHexGeo, mats.stainless);
  bBotHex.position.set(-11.6, 0, -8.1);
  g.add(bBotHex);

  // High-contrast machined index marks (90° from clamp bolts so rotation pops from every angle)
  const idxTop = new THREE.Mesh(indexStripeGeo, indexMarkMat);
  idxTop.position.set(0, 9.35, 8.1);
  idxTop.rotation.z = Math.PI / 2;
  g.add(idxTop);
  const idxBot = new THREE.Mesh(indexStripeGeo, blackOxideMat);
  idxBot.position.set(0, -9.35, -8.1);
  idxBot.rotation.z = Math.PI / 2;
  g.add(idxBot);

  return g;
}

// ---------------------------------------------------------------------------
// Fastener helper (M5x45 & M5x16 stainless socket-head screws)
// ---------------------------------------------------------------------------
function createSocketBoltAssets(THREE, mats) {
  const headGeo = new THREE.CylinderGeometry(4.25, 4.25, 5.0, 14).rotateX(Math.PI / 2);
  const hexGeo = new THREE.CylinderGeometry(2.0, 2.0, 1.2, 6).rotateX(Math.PI / 2);
  const shankGeo45 = new THREE.CylinderGeometry(2.4, 2.4, 45.0, 10).rotateX(Math.PI / 2);
  const shankGeo16 = new THREE.CylinderGeometry(2.4, 2.4, 16.0, 10).rotateX(Math.PI / 2);
  return { headGeo, hexGeo, shankGeo45, shankGeo16, mats };
}

function makeSocketBolt(THREE, assets, lengthType = "45", showShank = false) {
  const g = new THREE.Group();
  const head = new THREE.Mesh(assets.headGeo, assets.mats.stainless);
  head.position.z = 2.5;
  g.add(head);
  const hex = new THREE.Mesh(assets.hexGeo, assets.mats.darkBolt);
  hex.position.z = 4.55;
  g.add(hex);
  if (showShank) {
    const len = lengthType === "45" ? 45.0 : 16.0;
    const shank = new THREE.Mesh(lengthType === "45" ? assets.shankGeo45 : assets.shankGeo16, assets.mats.stainless);
    shank.position.z = -len * 0.5;
    g.add(shank);
  }
  return g;
}

// ---------------------------------------------------------------------------
// Closed-loop 3D GT2 6mm toothed belt ribbon geometry with V-zone UVs & 3D tooth relief
// ---------------------------------------------------------------------------
function smoothstepLocal(e0, e1, x) {
  const t = Math.max(0, Math.min(1, (x - e0) / (e1 - e0)));
  return t * t * (3 - 2 * t);
}

function createBeltLoopGeometry(THREE, p0, r0, p1, r1, beltWidth = 6.0, beltThick = 1.38) {
  // Builds loop in local XY plane (width along Z), then caller rotates to match CAD axis
  const dx = p1[0] - p0[0];
  const dy = p1[1] - p0[1];
  const dist = Math.hypot(dx, dy);
  const baseAngle = Math.atan2(dy, dx);

  // Sample centerline contour:
  //   1) arc around p1 (-pi/2 -> +pi/2)
  //   2) top straight span p1 -> p0 (~0.5..1.0 mm steps for crisp 2 mm pitch tooth relief)
  //   3) arc around p0 (+pi/2 -> +3pi/2)
  //   4) bottom straight span p0 -> p1
  const samples = [];
  const arcSegs = 24;
  const rMid0 = r0 + beltThick * 0.5;
  const rMid1 = r1 + beltThick * 0.5;

  for (let i = 0; i <= arcSegs; i++) {
    const a = baseAngle - Math.PI / 2 + (Math.PI * i) / arcSegs;
    samples.push({ x: p1[0] + Math.cos(a) * rMid1, y: p1[1] + Math.sin(a) * rMid1, nx: Math.cos(a), ny: Math.sin(a), straight: 0.0 });
  }
  const spanSteps = Math.max(12, Math.round(dist / 0.5));
  const rampFrac = Math.min(0.15, 3.0 / Math.max(1.0, dist));
  for (let i = 1; i < spanSteps; i++) {
    const t = i / spanSteps;
    const a = baseAngle + Math.PI / 2;
    const sx = p1[0] + (p0[0] - p1[0]) * t + Math.cos(a) * (rMid1 + (rMid0 - rMid1) * t);
    const sy = p1[1] + (p0[1] - p1[1]) * t + Math.sin(a) * (rMid1 + (rMid0 - rMid1) * t);
    const straight = smoothstepLocal(0, rampFrac, t) * smoothstepLocal(0, rampFrac, 1 - t);
    samples.push({ x: sx, y: sy, nx: Math.cos(a), ny: Math.sin(a), straight });
  }
  for (let i = 0; i <= arcSegs; i++) {
    const a = baseAngle + Math.PI / 2 + (Math.PI * i) / arcSegs;
    samples.push({ x: p0[0] + Math.cos(a) * rMid0, y: p0[1] + Math.sin(a) * rMid0, nx: Math.cos(a), ny: Math.sin(a), straight: 0.0 });
  }
  for (let i = 1; i < spanSteps; i++) {
    const t = i / spanSteps;
    const a = baseAngle - Math.PI / 2;
    const sx = p0[0] + (p1[0] - p0[0]) * t + Math.cos(a) * (rMid0 + (rMid1 - rMid0) * t);
    const sy = p0[1] + (p1[1] - p0[1]) * t + Math.sin(a) * (rMid0 + (rMid1 - rMid0) * t);
    const straight = smoothstepLocal(0, rampFrac, t) * smoothstepLocal(0, rampFrac, 1 - t);
    samples.push({ x: sx, y: sy, nx: Math.cos(a), ny: Math.sin(a), straight });
  }

  // Compute cumulative arc length along closed loop
  const n = samples.length;
  const arcLen = new Float32Array(n + 1);
  for (let i = 1; i <= n; i++) {
    const a = samples[i - 1];
    const b = samples[i % n];
    arcLen[i] = arcLen[i - 1] + Math.hypot(b.x - a.x, b.y - a.y);
  }
  const totalLen = arcLen[n];
  const hw = beltWidth * 0.5;
  const ht = beltThick * 0.5;

  // 8 vertices per slice (4 separate hard-edged faces for exact V-zone UV isolation):
  //   Face 0 (outer back, +N):      V in [0.58..0.98]
  //   Face 1 (+Z sidewall, +Z):     V in [0.55..0.49] (outer -> inner)
  //   Face 2 (inner toothed, -N):   V in [0.46..0.02] + subtle ±0.28 mm 3D inner tooth relief
  //   Face 3 (-Z sidewall, -Z):     V in [0.49..0.55] (inner -> outer)
  const vertsPerSlice = 8;
  const positions = new Float32Array((n + 1) * vertsPerSlice * 3);
  const uvs = new Float32Array((n + 1) * vertsPerSlice * 2);
  const indices = [];

  let pOff = 0;
  let uvOff = 0;
  for (let i = 0; i <= n; i++) {
    const s = samples[i % n];
    const al = arcLen[i];
    const u = al / 64.0; // 32 GT2 teeth @ 2.0 mm pitch = 64.0 mm texture repeat

    // Subtle 3D inner tooth radial relief (±0.28 mm @ 2.0 mm pitch on straight spans, smooth on arcs)
    const toothPhase = ((al / 2.0) % 1.0 + 1.0) % 1.0;
    const tooth = smoothstepLocal(0.32, 0.14, Math.abs(toothPhase - 0.5));
    const innerDepth = ht + (tooth * 2.0 - 1.0) * 0.28 * s.straight;

    const ox = s.x + s.nx * ht;
    const oy = s.y + s.ny * ht;
    const ix = s.x - s.nx * innerDepth;
    const iy = s.y - s.ny * innerDepth;

    // Face 0: outer back (outNeg -> outPos)
    positions[pOff++] = ox; positions[pOff++] = oy; positions[pOff++] = -hw;
    uvs[uvOff++] = u; uvs[uvOff++] = 0.58;
    positions[pOff++] = ox; positions[pOff++] = oy; positions[pOff++] = hw;
    uvs[uvOff++] = u; uvs[uvOff++] = 0.98;

    // Face 1: +Z sidewall (outPos -> inPos)
    positions[pOff++] = ox; positions[pOff++] = oy; positions[pOff++] = hw;
    uvs[uvOff++] = u; uvs[uvOff++] = 0.55;
    positions[pOff++] = ix; positions[pOff++] = iy; positions[pOff++] = hw;
    uvs[uvOff++] = u; uvs[uvOff++] = 0.49;

    // Face 2: inner toothed face (inPos -> inNeg)
    positions[pOff++] = ix; positions[pOff++] = iy; positions[pOff++] = hw;
    uvs[uvOff++] = u; uvs[uvOff++] = 0.46;
    positions[pOff++] = ix; positions[pOff++] = iy; positions[pOff++] = -hw;
    uvs[uvOff++] = u; uvs[uvOff++] = 0.02;

    // Face 3: -Z sidewall (inNeg -> outNeg)
    positions[pOff++] = ix; positions[pOff++] = iy; positions[pOff++] = -hw;
    uvs[uvOff++] = u; uvs[uvOff++] = 0.49;
    positions[pOff++] = ox; positions[pOff++] = oy; positions[pOff++] = -hw;
    uvs[uvOff++] = u; uvs[uvOff++] = 0.55;
  }

  for (let i = 0; i < n; i++) {
    const aBase = i * vertsPerSlice;
    const bBase = (i + 1) * vertsPerSlice;
    for (let f = 0; f < 4; f++) {
      const a0 = aBase + f * 2;
      const a1 = a0 + 1;
      const b0 = bBase + f * 2;
      const b1 = b0 + 1;
      indices.push(a0, b0, b1, a0, b1, a1);
    }
  }

  const geom = new THREE.BufferGeometry();
  const posAttr = new THREE.BufferAttribute(positions, 3);
  posAttr.setUsage(THREE.DynamicDrawUsage);
  geom.setAttribute("position", posAttr);
  geom.setAttribute("uv", new THREE.BufferAttribute(uvs, 2));
  geom.setIndex(indices);
  geom.computeVertexNormals();
  const normAttr = geom.attributes.normal;
  if (normAttr) normAttr.setUsage(THREE.DynamicDrawUsage);

  // Pre-index straight-span inner-face slices for zero-allocation dynamic 3D tooth phase shifting
  // (locks 3D tooth relief 1:1 with scrolling GT2 texture UVs — zero texture/geometry strobing!)
  let straightCount = 0;
  for (let i = 0; i <= n; i++) {
    if (samples[i % n].straight > 1e-4) straightCount++;
  }
  const stSlice = new Int32Array(straightCount);
  const stBaseX = new Float32Array(straightCount);
  const stBaseY = new Float32Array(straightCount);
  const stNx = new Float32Array(straightCount);
  const stNy = new Float32Array(straightCount);
  const stTx = new Float32Array(straightCount);
  const stTy = new Float32Array(straightCount);
  const stArcLen = new Float32Array(straightCount);
  const stWeight = new Float32Array(straightCount);

  let k = 0;
  for (let i = 0; i <= n; i++) {
    const s = samples[i % n];
    if (s.straight <= 1e-4) continue;
    const sp = samples[(i - 1 + n) % n];
    const sn = samples[(i + 1) % n];
    const tdx = sn.x - sp.x;
    const tdy = sn.y - sp.y;
    const tlen = Math.hypot(tdx, tdy) || 1.0;
    stSlice[k] = i;
    stBaseX[k] = s.x;
    stBaseY[k] = s.y;
    stNx[k] = s.nx;
    stNy[k] = s.ny;
    stTx[k] = tdx / tlen;
    stTy[k] = tdy / tlen;
    stArcLen[k] = arcLen[i];
    stWeight[k] = s.straight;
    k++;
  }

  const toothAnim = {
    posArr: positions,
    normArr: normAttr ? normAttr.array : null,
    posAttr,
    normAttr,
    ht,
    vertsPerSlice,
    count: straightCount,
    stSlice,
    stBaseX,
    stBaseY,
    stNx,
    stNy,
    stTx,
    stTy,
    stArcLen,
    stWeight,
    lastPhaseMm: NaN,
  };

  return { geom, totalLen, toothAnim };
}

/**
 * Zero-allocation in-place 3D GT2 belt tooth relief phase updater.
 * Shifts straight-span inner teeth & analytic inner-face normals by `phaseOffsetMm`
 * so 3D teeth scroll in exact phase lock with the 2mm-pitch GT2 texture UV offset.
 */
function updateBeltToothPhase(toothAnim, phaseOffsetMm) {
  if (!toothAnim || toothAnim.count === 0) return;
  if (Number.isFinite(toothAnim.lastPhaseMm) && Math.abs(phaseOffsetMm - toothAnim.lastPhaseMm) < 1e-4) {
    return;
  }
  toothAnim.lastPhaseMm = phaseOffsetMm;

  const {
    posArr,
    normArr,
    posAttr,
    normAttr,
    ht,
    vertsPerSlice,
    count,
    stSlice,
    stBaseX,
    stBaseY,
    stNx,
    stNy,
    stTx,
    stTy,
    stArcLen,
    stWeight,
  } = toothAnim;

  for (let k = 0; k < count; k++) {
    const al = stArcLen[k];
    const w = stWeight[k];
    // Matches buildGt2BeltTextures: 32 teeth per 64 mm = 2.0 mm pitch
    const raw = (al + phaseOffsetMm) * 0.5;
    const phase = raw - Math.floor(raw);
    const signedDist = phase - 0.5;
    const dist = signedDist < 0 ? -signedDist : signedDist;

    let tooth = 0.0;
    let dInnerDal = 0.0;
    if (dist <= 0.14) {
      tooth = 1.0;
    } else if (dist < 0.32) {
      const u = (0.32 - dist) * 5.55555556; // 1 / 0.18
      tooth = u * u * (3.0 - 2.0 * u);
      const dToothDu = 6.0 * u * (1.0 - u);
      const signDist = signedDist >= 0.0 ? 1.0 : -1.0;
      // d(innerDepth)/d(al) = (0.56 * w) * dToothDu * (-1/0.18) * signDist * 0.5
      dInnerDal = -1.55555556 * w * dToothDu * signDist;
    }

    const innerDepth = ht + (tooth * 2.0 - 1.0) * 0.28 * w;
    const nx = stNx[k];
    const ny = stNy[k];
    const ix = stBaseX[k] - nx * innerDepth;
    const iy = stBaseY[k] - ny * innerDepth;

    const vBase = stSlice[k] * vertsPerSlice;
    // All 4 inner-edge vertices across Faces 1, 2, 3 share (ix, iy)
    const o3 = (vBase + 3) * 3;
    const o4 = (vBase + 4) * 3;
    const o5 = (vBase + 5) * 3;
    const o6 = (vBase + 6) * 3;
    posArr[o3] = ix; posArr[o3 + 1] = iy;
    posArr[o4] = ix; posArr[o4 + 1] = iy;
    posArr[o5] = ix; posArr[o5 + 1] = iy;
    posArr[o6] = ix; posArr[o6 + 1] = iy;

    // Analytic inner toothed face normal: normalize(-N - slope * T)
    if (normArr) {
      let fnx = -nx - dInnerDal * stTx[k];
      let fny = -ny - dInnerDal * stTy[k];
      const flen = Math.hypot(fnx, fny) || 1.0;
      fnx /= flen;
      fny /= flen;
      normArr[o4] = fnx; normArr[o4 + 1] = fny; normArr[o4 + 2] = 0.0;
      normArr[o5] = fnx; normArr[o5 + 1] = fny; normArr[o5 + 2] = 0.0;
    }
  }

  posAttr.needsUpdate = true;
  if (normAttr) normAttr.needsUpdate = true;
}

/**
 * Creates a unit-radius (R_outer = 1.0, R_inner = 0.74) annular wound GT2 belt pack sleeve
 * aligned along local Y (CAD D axis). Scale X & Z by R_outer (12.8..15.6 mm) to visualize
 * belt unwinding/rewinding strictly inside the hoist spool grooves (r_core=12 mm, flange=18 mm).
 */
function createWoundBeltSleeveGeometry(THREE, widthMm = 6.0, radialSegs = 36) {
  const hw = widthMm * 0.5;
  const rOut = 1.0;
  const rIn = 0.74;
  const uCircum = (Math.PI * 2 * 14.5) / 64.0; // Gates 64 mm repeats around drum

  const positions = [];
  const normals = [];
  const uvs = [];
  const indices = [];

  // 1) Outer cylindrical belt back face (V in [0.58..0.98], Gates markings wrap around drum!)
  const outStart = 0;
  for (let i = 0; i <= radialSegs; i++) {
    const t = i / radialSegs;
    const ang = t * Math.PI * 2;
    const ca = Math.cos(ang);
    const sa = Math.sin(ang);
    const u = t * uCircum;
    positions.push(ca * rOut, -hw, sa * rOut);
    normals.push(ca, 0, sa);
    uvs.push(u, 0.58);

    positions.push(ca * rOut, hw, sa * rOut);
    normals.push(ca, 0, sa);
    uvs.push(u, 0.98);
  }
  for (let i = 0; i < radialSegs; i++) {
    const a = outStart + i * 2;
    const b = a + 2;
    // Outward radial normal (+ca, 0, +sa): (a, a+1, b+1) & (a, b+1, b)
    indices.push(a, a + 1, b + 1, a, b + 1, b);
  }

  // 2) Two annular sidewall cheeks (+Y and -Y, mapped to sidewall fiberglass cord V-band [0.49..0.55])
  for (const sideSign of [-1, 1]) {
    const yPos = sideSign * hw;
    const base = positions.length / 3;
    for (let i = 0; i <= radialSegs; i++) {
      const t = i / radialSegs;
      const ang = t * Math.PI * 2;
      const ca = Math.cos(ang);
      const sa = Math.sin(ang);
      const u = t * uCircum;
      positions.push(ca * rIn, yPos, sa * rIn);
      normals.push(0, sideSign, 0);
      uvs.push(u, 0.49);

      positions.push(ca * rOut, yPos, sa * rOut);
      normals.push(0, sideSign, 0);
      uvs.push(u, 0.55);
    }
    for (let i = 0; i < radialSegs; i++) {
      const a = base + i * 2;
      const b = a + 2;
      if (sideSign > 0) {
        indices.push(a, b, b + 1, a, b + 1, a + 1);
      } else {
        indices.push(a, b + 1, b, a, a + 1, b + 1);
      }
    }
  }

  const geom = new THREE.BufferGeometry();
  geom.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  geom.setAttribute("normal", new THREE.Float32BufferAttribute(normals, 3));
  geom.setAttribute("uv", new THREE.Float32BufferAttribute(uvs, 2));
  geom.setIndex(indices);
  return geom;
}

/**
 * Allocates a persistent zero-allocation N-segment 4-sided GT2 ribbon BufferGeometry
 * (8 vertices per slice for clean hard-edge normals & V-zone UV isolation).
 */
function createHoistRibbonBuffers(THREE, segs = 24) {
  const slices = segs + 1;
  const vertsPerSlice = 8;
  const vertCount = slices * vertsPerSlice;
  const posArr = new Float32Array(vertCount * 3);
  const normArr = new Float32Array(vertCount * 3);
  const uvArr = new Float32Array(vertCount * 2);
  const indices = [];

  for (let i = 0; i < segs; i++) {
    const aBase = i * vertsPerSlice;
    const bBase = (i + 1) * vertsPerSlice;
    for (let f = 0; f < 4; f++) {
      const a0 = aBase + f * 2;
      const a1 = a0 + 1;
      const b0 = bBase + f * 2;
      const b1 = b0 + 1;
      indices.push(a0, b0, b1, a0, b1, a1);
    }
  }

  const geom = new THREE.BufferGeometry();
  const posAttr = new THREE.BufferAttribute(posArr, 3);
  const normAttr = new THREE.BufferAttribute(normArr, 3);
  const uvAttr = new THREE.BufferAttribute(uvArr, 2);
  posAttr.setUsage(THREE.DynamicDrawUsage);
  normAttr.setUsage(THREE.DynamicDrawUsage);
  uvAttr.setUsage(THREE.DynamicDrawUsage);
  geom.setAttribute("position", posAttr);
  geom.setAttribute("normal", normAttr);
  geom.setAttribute("uv", uvAttr);
  geom.setIndex(indices);

  return { geom, posArr, normArr, uvArr, posAttr, normAttr, uvAttr, segs };
}

// ---------------------------------------------------------------------------
// Helper to normalize heterogeneous hardware_kinematics entry shapes
// ---------------------------------------------------------------------------
function getPos(item, fallback = [0, 0, 0]) {
  return item?.body_center_mm || item?.pos_mm || item?.center_mm || item?.position_mm || fallback;
}

function getAxis(item, fallback = [0, 0, 1]) {
  return item?.shaft_axis || item?.z_axis || item?.axis_cad || item?.axis || item?.shaft_dir || fallback;
}

// ---------------------------------------------------------------------------
// Main Hardware Twin Builder
// ---------------------------------------------------------------------------
export function buildHardwareTwin({ THREE, manifest = null, pbr = null, groups = {} }) {
  const stepRef = Object.assign({}, DEFAULT_STEP_REF, manifest?.step_reference || {});
  const hk = manifest?.hardware_kinematics || {};
  const fe = manifest?.frame_extrusions || {};

  const frameGroup = groups.frameGroup || new THREE.Group();
  const gantryGroup = groups.gantryGroup || new THREE.Group();
  const carriageGroup = groups.carriageGroup || new THREE.Group();
  const clawBodyGroup = groups.clawBodyGroup || new THREE.Group();
  const nutCarrierGroup = groups.nutCarrierGroup || new THREE.Group();

  // Optional parent origin overrides (defaults locked 1:1 to manifest.step_reference.parent_origins_mm)
  const stepParents = stepRef.parent_origins_mm || {};
  const groupOrigins = {
    frame: stepParents.frame || [0, 0, 0],
    gantry: stepParents.gantry || [0, stepRef.gantry_d_mm, 0],
    carriage: stepParents.carriage || [stepRef.claw_x_mm, stepRef.gantry_d_mm, 0],
    claw_body: stepParents.claw_body || [stepRef.claw_x_mm, stepRef.claw_d_mm, stepRef.yoke_top_z_mm],
    nut_carrier: stepParents.nut_carrier || [stepRef.claw_x_mm, stepRef.claw_d_mm, 356.79],
    ...(groups.origins || {}),
  };

  const parentMap = {
    frame: frameGroup,
    gantry: gantryGroup,
    carriage: carriageGroup,
    claw_body: clawBodyGroup,
    nut_carrier: nutCarrierGroup,
  };

  function placeInParent(obj, worldPos, parentName = "frame") {
    const pName = parentMap[parentName] ? parentName : "frame";
    const origin = groupOrigins[pName] || [0, 0, 0];
    obj.position.set(worldPos[0] - origin[0], worldPos[1] - origin[1], worldPos[2] - origin[2]);
    parentMap[pName].add(obj);
  }

  const mats = makeSharedMaterials(THREE, pbr);
  const ssrMeshes = [];
  const beltMeshes = [];

  // Shared mechanical part geometries
  const vWheelAssets = createVWheelSharedAssets(THREE, mats);
  const f695Assets = createF695SharedAssets(THREE, mats);
  const nemaAssets = createNema17SharedAssets(THREE, mats);
  const boltAssets = createSocketBoltAssets(THREE, mats);

  // --- 1. True Grooved V-Slot 2040 Frame Extrusions + 2020x345 Gantry Beam ---
  const extrusions2040 = Array.isArray(hk.extrusions_2040) && hk.extrusions_2040.length > 0
    ? hk.extrusions_2040
    : Array.isArray(fe.members_2040) && fe.members_2040.length > 0
      ? fe.members_2040
      : DEFAULT_2040_MEMBERS;

  const builtExtrusionCache = new Map();
  function getExtrusionMesh(w, h, len) {
    const key = `${Math.round(w)}x${Math.round(h)}x${Math.round(len * 10)}`;
    if (!builtExtrusionCache.has(key)) {
      const m = createVSlotExtrusion(THREE, w, h, len, mats);
      builtExtrusionCache.set(key, m.geometry);
    }
    const mesh = new THREE.Mesh(builtExtrusionCache.get(key), [mats.aluRaw, mats.aluBlack]);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    return mesh;
  }

  for (const mem of extrusions2040) {
    const prof = mem.profile_mm || [20, 40];
    const size = mem.size_mm;
    const axis = String(mem.axis || "z").toLowerCase();
    const isDepth = axis === "y" || axis === "d";
    const len = mem.length_mm || (axis === "x" ? size?.[0] : isDepth ? size?.[1] : size?.[2]) || 420;
    const center = getPos(mem, [0, 0, 0]);

    // Determine exact profile orientation so top side 2040 rails stand 40mm tall (Z=[480..520], X=20mm wide)
    let pw = prof[0];
    let ph = prof[1];
    if (isDepth && size) {
      // After rotateX(pi/2): Shape X -> CAD X, Shape Y -> CAD Z
      pw = size[0];
      ph = size[2];
    } else if (axis === "x" && size) {
      // After rotateY(pi/2): Shape X -> -CAD Z, Shape Y -> CAD Y
      pw = size[2];
      ph = size[1];
    } else if (axis === "z" && size) {
      pw = size[0];
      ph = size[1];
    }
    const mesh = getExtrusionMesh(pw, ph, len);
    mesh.name = mem.id || `extrusion_${axis}`;

    if (axis === "x") {
      mesh.rotation.y = Math.PI / 2;
    } else if (isDepth) {
      mesh.rotation.x = Math.PI / 2;
    }
    placeInParent(mesh, center, mem.parent || (mem.moves_with === "d" ? "gantry" : "frame"));
    ssrMeshes.push(mesh);
  }

  // Gantry 2020 x 345 beam (manifest key is `gantry_2020`)
  const gBeamSpec = hk.gantry_2020 || hk.gantry_beam_2020 || fe.gantry_beam_2020 || DEFAULT_GANTRY_BEAM;
  const gLen = gBeamSpec.length_mm || 345.0;
  const gCenter = getPos(gBeamSpec, [215.0, stepRef.gantry_d_mm, 510.0]);
  const gBeam = getExtrusionMesh(20, 20, gLen);
  gBeam.name = "gantry_x_beam_2020";
  gBeam.rotation.y = Math.PI / 2;
  placeInParent(gBeam, gCenter, "gantry");
  ssrMeshes.push(gBeam);

  // --- 2. 9x Rolling POM V-Slot Wheels (6 gantry @ X, 3 carriage @ Y_cad) ---
  const wheelSpecs = Array.isArray(hk.v_slot_wheels) && hk.v_slot_wheels.length > 0
    ? hk.v_slot_wheels
    : DEFAULT_VWHEELS;
  const gantryWheelSpins = [];
  const carriageWheelSpins = [];

  for (const ws of wheelSpecs) {
    const w = createVWheel(THREE, vWheelAssets);
    w.root.name = ws.id || "v_wheel";
    const axis = getAxis(ws, ws.parent === "carriage" ? [0, 1, 0] : [1, 0, 0]);
    orientZToVector(THREE, w.root, axis);
    const parent = ws.parent || (Math.abs(axis[1]) > 0.5 ? "carriage" : "gantry");
    const pos = getPos(ws);
    placeInParent(w.root, pos, parent);
    ssrMeshes.push(...w.ssrMeshes);

    const isCarriage = parent === "carriage" || ws.spin_source === "wheel_x_rad";
    // Safe default spin_sign matching sim3d_assets.py when manifest omits spin_sign
    let spinSign = Number(ws.spin_sign);
    if (!Number.isFinite(spinSign)) {
      const zMm = pos[2] ?? 510.0;
      spinSign = isCarriage ? (zMm > 505.0 ? 1.0 : -1.0) : (zMm > 500.0 ? -1.0 : 1.0);
    }

    if (isCarriage) {
      carriageWheelSpins.push({ spinGroup: w.spinGroup, sign: spinSign });
    } else {
      gantryWheelSpins.push({ spinGroup: w.spinGroup, sign: spinSign });
    }
  }

  // --- 3. 7x Spinning F695-2RS Flanged Idler Bearings ---
  const f695Specs = Array.isArray(hk.f695_bearings) && hk.f695_bearings.length > 0
    ? hk.f695_bearings
    : DEFAULT_F695;
  const idlerSpinners = [];

  for (const bs of f695Specs) {
    const b = createF695Bearing(THREE, f695Assets);
    b.root.name = bs.id || "f695_bearing";
    const axis = getAxis(bs, [1, 0, 0]);
    orientZToVector(THREE, b.root, axis);
    const parent = bs.parent || "frame";
    placeInParent(b.root, getPos(bs), parent);
    ssrMeshes.push(...b.ssrMeshes);

    let source = bs.spin_source || "pulley_d_rad";
    if (!bs.spin_source) {
      if (parent === "carriage") source = "spool_rad";
      else if (parent === "gantry") source = "pulley_x_rad";
      else source = "pulley_d_rad";
    }
    // Safe default spin_sign matching sim3d_assets.py when manifest omits spin_sign
    let spinSign = Number(bs.spin_sign);
    if (!Number.isFinite(spinSign)) {
      if (source === "spool_rad") spinSign = (axis[1] ?? -1.0) < 0 ? -1.0 : 1.0;
      else if (source === "pulley_x_rad") spinSign = (axis[1] ?? 1.0) >= 0 ? -1.0 : 1.0;
      else spinSign = (axis[0] ?? 1.0) >= 0 ? 1.0 : -1.0;
    }
    idlerSpinners.push({ spinGroup: b.spinGroup, source, sign: spinSign });
  }

  // --- 4. 5x Detailed NEMA-17 42-34 Stepper Motors ---
  const stepperSpecs = Array.isArray(hk.steppers_nema17) && hk.steppers_nema17.length > 0
    ? hk.steppers_nema17
    : DEFAULT_STEPPERS;
  let clawMotorJstLocalAnchor = new THREE.Vector3(0, 24.0, -76.0);

  for (const ss of stepperSpecs) {
    const m = createNema17(THREE, nemaAssets);
    m.root.name = ss.id || "nema17";
    const shaftDir = getAxis(ss, [0, 0, -1]);
    orientZToVector(THREE, m.root, shaftDir);
    const parent = ss.parent || "frame";
    placeInParent(m.root, getPos(ss), parent);
    ssrMeshes.push(...m.ssrMeshes);

    if (parent === "claw_body" || String(ss.id || "").includes("claw") || String(ss.id || "").includes("motor_e")) {
      const worldJst = new THREE.Vector3(0, 23.0, -30.0).applyQuaternion(m.root.quaternion).add(m.root.position);
      clawMotorJstLocalAnchor.copy(worldJst);
    }
  }

  // --- 5. Claw Drivetrain: Plum Coupler + Helical T8x8 Leadscrew + Brass Nut ---
  const couplerSpec = hk.plum_coupler || { pos_mm: [stepRef.claw_x_mm, stepRef.claw_d_mm, 396.0], parent: "claw_body" };
  const screwSpec = hk.t8_leadscrew || { pos_mm: [stepRef.claw_x_mm, stepRef.claw_d_mm, 366.0], length_mm: 54.0, parent: "claw_body" };
  const nutSpec = hk.t8_brass_nut || { pos_mm: [stepRef.claw_x_mm, stepRef.claw_d_mm, 362.0], parent: "nut_carrier" };

  const screwSpinGroup = new THREE.Group();
  screwSpinGroup.name = "t8_drivetrain_spin";
  const screwPos = getPos(screwSpec, [stepRef.claw_x_mm, stepRef.claw_d_mm, 366.0]);
  placeInParent(screwSpinGroup, screwPos, screwSpec.parent || "claw_body");

  const leadscrewMesh = createT8Leadscrew(THREE, mats, screwSpec.length_mm || 54.0);
  screwSpinGroup.add(leadscrewMesh);
  ssrMeshes.push(leadscrewMesh);

  const plumCoupler = createPlumCoupler(THREE, mats);
  const cPos = getPos(couplerSpec, [stepRef.claw_x_mm, stepRef.claw_d_mm, 396.0]);
  plumCoupler.position.set(cPos[0] - screwPos[0], cPos[1] - screwPos[1], cPos[2] - screwPos[2]);
  screwSpinGroup.add(plumCoupler);
  plumCoupler.traverse((c) => { if (c.isMesh) ssrMeshes.push(c); });

  const brassNut = createT8BrassNut(THREE, mats);
  placeInParent(brassNut, getPos(nutSpec, [stepRef.claw_x_mm, stepRef.claw_d_mm, 362.0]), nutSpec.parent || "nut_carrier");
  brassNut.traverse((c) => { if (c.isMesh) ssrMeshes.push(c); });

  // --- 6. Fasteners: 16x M5x45 frame screws + M5x16 detail screws ---
  const m5x45List = Array.isArray(hk.m5x45_bolts) && hk.m5x45_bolts.length > 0
    ? hk.m5x45_bolts
    : [
        // 4 corners x 2 height levels x 2 bolts (16 total)
        [10, 0, 30], [10, 0, 50], [410, 0, 30], [410, 0, 50],
        [10, 420, 30], [10, 420, 50], [410, 420, 30], [410, 420, 50],
        [10, 0, 490], [10, 0, 510], [410, 0, 490], [410, 0, 510],
        [10, 420, 490], [10, 420, 510], [410, 420, 490], [410, 420, 510],
      ].map(([x, y, z], i) => ({ pos_mm: [x, y, z], axis: [0, y < 200 ? -1 : 1, 0], id: `m5x45_${i}` }));

  for (const bs of m5x45List) {
    // Notice: if `m5x45_bolts` gives a bolt midpoint `center_mm`, offset socket head flush near rail surface
    const b = makeSocketBolt(THREE, boltAssets, "45", false);
    orientZToVector(THREE, b, getAxis(bs, [0, -1, 0]));
    const bp = getPos(bs);
    const ba = getAxis(bs, [0, -1, 0]);
    const headPos = bs.center_mm ? [bp[0] + ba[0] * 18.0, bp[1] + ba[1] * 18.0, bp[2] + ba[2] * 18.0] : bp;
    placeInParent(b, headPos, bs.parent || "frame");
  }

  const m5x16List = Array.isArray(hk.m5x16_bolts) ? hk.m5x16_bolts : [];
  for (const bs of m5x16List) {
    const bolt = makeSocketBolt(THREE, boltAssets, "16", false);
    orientZToVector(THREE, bolt, getAxis(bs, [0, 0, 1]));
    placeInParent(bolt, getPos(bs), bs.parent || "frame");
  }

  // --- 7. Closed-Loop Scrolling GT2 6mm Toothed Belts ---
  const beltDefs = hk.gt2_belts || {};
  const depthBeltLMat = mats.makeBeltMaterial();
  const depthBeltRMat = mats.makeBeltMaterial();
  const gantryBeltXMat = mats.makeBeltMaterial();
  const hoistBeltMat = mats.makeBeltMaterial();

  const addLoopBelt = (name, p0, r0, p1, r1, matInfo, parent, rotFn) => {
    const { geom, toothAnim } = createBeltLoopGeometry(THREE, p0, r0, p1, r1, 6.0, 1.38);
    const mesh = new THREE.Mesh(geom, matInfo.mat);
    mesh.name = name;
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    rotFn(mesh);
    parent.add(mesh);
    beltMeshes.push(mesh);
    return { mesh, toothAnim };
  };

  // Left & Right Depth Loops wrap around rear pulley (D=410, Z=549.3) and front idler (D=14, Z=549.3)
  const dlSpec = beltDefs.depth_left || { x_mm: 45.0, d_rear_mm: 410.0, d_front_mm: 14.0, z_center_mm: 549.3, radius_mm: 6.37 };
  const drSpec = beltDefs.depth_right || { x_mm: 385.0, d_rear_mm: 410.0, d_front_mm: 14.0, z_center_mm: 549.3, radius_mm: 6.37 };
  const dlZ = dlSpec.z_center_mm ?? dlSpec.z_mm ?? 549.3;
  const drZ = drSpec.z_center_mm ?? drSpec.z_mm ?? 549.3;
  const dlR = dlSpec.radius_mm ?? 6.37;
  const drR = drSpec.radius_mm ?? 6.37;

  const depthBeltL = addLoopBelt(
    "gt2_belt_depth_left",
    [dlSpec.d_front_mm ?? 14.0, dlZ],
    dlSpec.r_front_mm ?? dlR,
    [dlSpec.d_rear_mm ?? 410.0, dlZ],
    dlSpec.r_rear_mm ?? dlR,
    depthBeltLMat,
    frameGroup,
    (m) => {
      // Map local (x->Y_cad, y->Z_cad, z->X_cad), det=+1
      const basis = new THREE.Matrix4().makeBasis(
        new THREE.Vector3(0, 1, 0),
        new THREE.Vector3(0, 0, 1),
        new THREE.Vector3(1, 0, 0),
      );
      m.quaternion.setFromRotationMatrix(basis);
      m.position.set(dlSpec.x_mm ?? 45.0, 0, 0);
    },
  );
  const depthBeltR = addLoopBelt(
    "gt2_belt_depth_right",
    [drSpec.d_front_mm ?? 14.0, drZ],
    drSpec.r_front_mm ?? drR,
    [drSpec.d_rear_mm ?? 410.0, drZ],
    drSpec.r_rear_mm ?? drR,
    depthBeltRMat,
    frameGroup,
    (m) => {
      const basis = new THREE.Matrix4().makeBasis(
        new THREE.Vector3(0, 1, 0),
        new THREE.Vector3(0, 0, 1),
        new THREE.Vector3(1, 0, 0),
      );
      m.quaternion.setFromRotationMatrix(basis);
      m.position.set(drSpec.x_mm ?? 385.0, 0, 0);
    },
  );

  // X-Gantry Belt Loop (Z=566.0, left pulley X=9, right idler X=421, D=244.0)
  const gxSpec = beltDefs.gantry_x || { x_left_mm: 9.0, x_right_mm: 421.0, d_mm: 244.0, z_center_mm: 566.0, radius_mm: 6.37 };
  const gxZ = gxSpec.z_center_mm ?? gxSpec.z_mm ?? 566.0;
  const gxR = gxSpec.radius_mm ?? 6.37;
  const gantryBeltX = addLoopBelt(
    "gt2_belt_gantry_x",
    [gxSpec.x_left_mm ?? 9.0, gxZ],
    gxSpec.r_left_mm ?? gxR,
    [gxSpec.x_right_mm ?? 421.0, gxZ],
    gxSpec.r_right_mm ?? gxR,
    gantryBeltXMat,
    gantryGroup,
    (m) => {
      // Map local (x->X_cad, y->Z_cad, z->-Y_cad) so basis det=+1
      const basis = new THREE.Matrix4().makeBasis(
        new THREE.Vector3(1, 0, 0),
        new THREE.Vector3(0, 0, 1),
        new THREE.Vector3(0, -1, 0),
      );
      m.quaternion.setFromRotationMatrix(basis);
      m.position.set(0, (gxSpec.d_mm ?? 244.0) - groupOrigins.gantry[1], 0);
    },
  );

  // Twin Dynamic Hoist GT2 Straps (persistent zero-allocation 24-segment 4-sided ribbons)
  // Seated strictly inside the two real r_core = 12.0 mm hoist-spool.stl grooves at
  // D = [177.25, 185.25] (matching claw-yoke.stl top slots!), tangent X = spoolWorld[0] + R_outer.
  const hoistSpec = beltDefs.hoist_twin || {};
  const spoolWorld = hoistSpec.spool_center_mm || hoistSpec.spool_pos_mm || stepRef.spool_pos_mm || [203.0, 182.8, 572.5];
  const hoistBeltDList = (hoistSpec.spool_groove_radius_mm !== undefined && Array.isArray(hoistSpec.belt_d_list_mm) && hoistSpec.belt_d_list_mm.length >= 2)
    ? [Number(hoistSpec.belt_d_list_mm[0]), Number(hoistSpec.belt_d_list_mm[1])]
    : [177.25, 185.25];
  const HOIST_D_MID = 0.5 * (hoistBeltDList[0] + hoistBeltDList[1]);
  const HOIST_D_OFFSETS = [hoistBeltDList[0] - HOIST_D_MID, hoistBeltDList[1] - HOIST_D_MID];
  const SPOOL_R_OUTER_MAX = Number(hoistSpec.spool_outer_max_mm ?? 15.6);
  const SPOOL_R_OUTER_MIN = Number(hoistSpec.spool_outer_min_mm ?? 12.8);

  const HOIST_SEGS = 24;
  const hoistRibbonL = createHoistRibbonBuffers(THREE, HOIST_SEGS);
  const hoistRibbonR = createHoistRibbonBuffers(THREE, HOIST_SEGS);
  const hoistBeltL = new THREE.Mesh(hoistRibbonL.geom, hoistBeltMat.mat);
  const hoistBeltR = new THREE.Mesh(hoistRibbonR.geom, hoistBeltMat.mat);
  hoistBeltL.name = "gt2_hoist_belt_left";
  hoistBeltR.name = "gt2_hoist_belt_right";
  hoistBeltL.castShadow = true;
  hoistBeltR.castShadow = true;
  hoistBeltL.receiveShadow = true;
  hoistBeltR.receiveShadow = true;
  hoistBeltL.frustumCulled = false;
  hoistBeltR.frustumCulled = false;

  // Parent dynamic hoist straps to frameGroup (world coords from spool tangent to swinging yoke)
  frameGroup.add(hoistBeltL, hoistBeltR);
  beltMeshes.push(hoistBeltL, hoistBeltR);

  // Twin Wound GT2 Belt Drum Sleeves strictly inside the two spool grooves (R_outer = 15.6 -> 12.8 mm < 18.0 mm flange!)
  const hoistSpoolSleeveGroup = new THREE.Group();
  hoistSpoolSleeveGroup.name = "gt2_hoist_spool_sleeves";
  placeInParent(hoistSpoolSleeveGroup, [spoolWorld[0], HOIST_D_MID, spoolWorld[2]], "carriage");
  const woundSleeveGeo = createWoundBeltSleeveGeometry(THREE, 6.0, 36);
  const hoistSleeveL = new THREE.Mesh(woundSleeveGeo, hoistBeltMat.mat);
  const hoistSleeveR = new THREE.Mesh(woundSleeveGeo, hoistBeltMat.mat);
  hoistSleeveL.name = "gt2_hoist_spool_sleeve_left";
  hoistSleeveR.name = "gt2_hoist_spool_sleeve_right";
  hoistSleeveL.position.y = HOIST_D_OFFSETS[0];
  hoistSleeveR.position.y = HOIST_D_OFFSETS[1];
  hoistSleeveL.castShadow = true;
  hoistSleeveR.castShadow = true;
  hoistSleeveL.receiveShadow = true;
  hoistSleeveR.receiveShadow = true;
  hoistSpoolSleeveGroup.add(hoistSleeveL, hoistSleeveR);
  beltMeshes.push(hoistSleeveL, hoistSleeveR);

  // --- 8. Dynamic Sagging Coiled Motor Cable (zero-allocation persistent BufferGeometry) ---
  // Parented to frameGroup and translated rigidly to (clawWorldX, clawWorldD, 0) so
  // horizontal X/D claw motion performs ZERO geometry rebuilds or allocations!
  const CABLE_SEG_T = 120;
  const CABLE_SEG_R = 6;
  const CABLE_TUBE_R = 1.65;
  const cableVertCount = (CABLE_SEG_T + 1) * CABLE_SEG_R;
  const cablePosArr = new Float32Array(cableVertCount * 3);
  const cableNormArr = new Float32Array(cableVertCount * 3);
  const cableIdx = [];
  for (let i = 0; i < CABLE_SEG_T; i++) {
    const row0 = i * CABLE_SEG_R;
    const row1 = (i + 1) * CABLE_SEG_R;
    for (let j = 0; j < CABLE_SEG_R; j++) {
      const jn = (j + 1) % CABLE_SEG_R;
      const a = row0 + j;
      const b = row1 + j;
      const c = row1 + jn;
      const d = row0 + jn;
      cableIdx.push(a, b, d, b, c, d);
    }
  }
  const cableGeo = new THREE.BufferGeometry();
  const cablePosAttr = new THREE.BufferAttribute(cablePosArr, 3);
  const cableNormAttr = new THREE.BufferAttribute(cableNormArr, 3);
  cableGeo.setAttribute("position", cablePosAttr);
  cableGeo.setAttribute("normal", cableNormAttr);
  cableGeo.setIndex(cableIdx);
  const cableMesh = new THREE.Mesh(cableGeo, mats.cableSheath);
  cableMesh.name = "claw_coiled_motor_cable";
  cableMesh.castShadow = true;
  cableMesh.frustumCulled = false;
  frameGroup.add(cableMesh);

  let lastCableZ = NaN;
  let lastCableSx = NaN;
  let lastCableSd = NaN;
  const _vA = new THREE.Vector3();
  const _vB = new THREE.Vector3();
  const _vDir = new THREE.Vector3();
  const _vMid = new THREE.Vector3();
  const _zUp = new THREE.Vector3(0, 0, 1);

  const _cStart = new THREE.Vector3();
  const _cEnd = new THREE.Vector3();
  const _cCtrl1 = new THREE.Vector3();
  const _cCtrl2 = new THREE.Vector3();
  const _cSpine = new THREE.CubicBezierCurve3(_cStart, _cCtrl1, _cCtrl2, _cEnd);
  const _cBase = new THREE.Vector3();
  const _cTan = new THREE.Vector3();
  const _cNorm = new THREE.Vector3();
  const _cBi = new THREE.Vector3();
  const _cUpRef = new THREE.Vector3(1, 0, 0);
  const _cCenterPts = new Float32Array((CABLE_SEG_T + 1) * 3);
  const _cDir = new THREE.Vector3();
  const _cRadN = new THREE.Vector3();
  const _cRadB = new THREE.Vector3();
  const _cEndOff = new THREE.Vector3();
  const _cosRing = new Float32Array(CABLE_SEG_R);
  const _sinRing = new Float32Array(CABLE_SEG_R);
  for (let j = 0; j < CABLE_SEG_R; j++) {
    const a = (j / CABLE_SEG_R) * Math.PI * 2;
    _cosRing[j] = Math.cos(a);
    _sinRing[j] = Math.sin(a);
  }

  // Pre-allocated scratch buffers for zero-allocation hoist strap ribbon updates
  const _hoistPts = new Float32Array((HOIST_SEGS + 1) * 3);
  const _hoistDist = new Float32Array(HOIST_SEGS + 1);
  const _hTan = new THREE.Vector3();
  const _hNOut = new THREE.Vector3();
  const _hW = new THREE.Vector3();
  const _hWRef = new THREE.Vector3(0, 1, 0);
  const _tabOffL = new THREE.Vector3();
  const _tabOffR = new THREE.Vector3();

  /**
   * Zero-allocation 24-segment GT2 hoist strap update with yoke-locked UVs (u = distFromYoke / 64.0)
   * and smooth sinusoidal physical slack bow (+X up to 16 mm, slight ±D flare).
   */
  function updateHoistStrap(mesh, ribbon, yokePt, spoolPt, beltSlack, dFlareSign) {
    const dx = spoolPt.x - yokePt.x;
    const dy = spoolPt.y - yokePt.y;
    const dz = spoolPt.z - yokePt.z;
    const chordLen = Math.hypot(dx, dy, dz);
    if (chordLen < 0.5) {
      mesh.visible = false;
      return;
    }
    mesh.visible = true;

    // Smooth deadbanded physical slack bow (zero hair-trigger twitching near 0)
    const bowMag = beltSlack <= 0.85 ? 0.0 : 12.5 * smoothstepLocal(0.85, 13.5, beltSlack);
    const bowD = bowMag * 0.20 * dFlareSign;

    const segs = ribbon.segs;
    for (let i = 0; i <= segs; i++) {
      const t = i / segs;
      const bow = bowMag > 0.0 ? Math.sin(Math.PI * t) : 0.0;
      const px = yokePt.x + dx * t + bowMag * bow;
      const py = yokePt.y + dy * t + bowD * bow;
      const pz = yokePt.z + dz * t;
      _hoistPts[i * 3] = px;
      _hoistPts[i * 3 + 1] = py;
      _hoistPts[i * 3 + 2] = pz;
      if (i === 0) {
        _hoistDist[0] = 0.0;
      } else {
        const pdx = px - _hoistPts[(i - 1) * 3];
        const pdy = py - _hoistPts[(i - 1) * 3 + 1];
        const pdz = pz - _hoistPts[(i - 1) * 3 + 2];
        _hoistDist[i] = _hoistDist[i - 1] + Math.hypot(pdx, pdy, pdz);
      }
    }

    const hw = 3.0;  // 6.0 mm GT2 belt width along D
    const ht = 0.69; // 1.38 mm GT2 belt thickness along X
    const posArr = ribbon.posArr;
    const normArr = ribbon.normArr;
    const uvArr = ribbon.uvArr;
    let pOff = 0;
    let nOff = 0;
    let uvOff = 0;

    for (let i = 0; i <= segs; i++) {
      const ip = i > 0 ? i - 1 : 0;
      const inx = i < segs ? i + 1 : segs;
      _hTan.set(
        _hoistPts[inx * 3] - _hoistPts[ip * 3],
        _hoistPts[inx * 3 + 1] - _hoistPts[ip * 3 + 1],
        _hoistPts[inx * 3 + 2] - _hoistPts[ip * 3 + 2],
      ).normalize();

      // Right-handed triad: N_out = W_ref x T (~ +X outer back), W = T x N_out (~ +D width)
      _hNOut.crossVectors(_hWRef, _hTan);
      if (_hNOut.lengthSq() < 1e-4) _hNOut.set(1, 0, 0);
      else _hNOut.normalize();
      _hW.crossVectors(_hTan, _hNOut).normalize();

      const cx = _hoistPts[i * 3];
      const cy = _hoistPts[i * 3 + 1];
      const cz = _hoistPts[i * 3 + 2];
      const nx = _hNOut.x;
      const ny = _hNOut.y;
      const nz = _hNOut.z;
      const wx = _hW.x;
      const wy = _hW.y;
      const wz = _hW.z;

      const outPosX = cx + nx * ht + wx * hw;
      const outPosY = cy + ny * ht + wy * hw;
      const outPosZ = cz + nz * ht + wz * hw;

      const outNegX = cx + nx * ht - wx * hw;
      const outNegY = cy + ny * ht - wy * hw;
      const outNegZ = cz + nz * ht - wz * hw;

      const inNegX = cx - nx * ht - wx * hw;
      const inNegY = cy - ny * ht - wy * hw;
      const inNegZ = cz - nz * ht - wz * hw;

      const inPosX = cx - nx * ht + wx * hw;
      const inPosY = cy - ny * ht + wy * hw;
      const inPosZ = cz - nz * ht + wz * hw;

      // Yoke-locked UVs at t=0, smooth spool payout continuity during slack at t=1
      const t = i / segs;
      const u = (_hoistDist[i] + beltSlack * (t * t)) / 64.0;

      // Face 0: +N_out outer neoprene back (V in [0.58..0.98])
      posArr[pOff++] = outPosX; posArr[pOff++] = outPosY; posArr[pOff++] = outPosZ;
      normArr[nOff++] = nx; normArr[nOff++] = ny; normArr[nOff++] = nz;
      uvArr[uvOff++] = u; uvArr[uvOff++] = 0.58;

      posArr[pOff++] = outNegX; posArr[pOff++] = outNegY; posArr[pOff++] = outNegZ;
      normArr[nOff++] = nx; normArr[nOff++] = ny; normArr[nOff++] = nz;
      uvArr[uvOff++] = u; uvArr[uvOff++] = 0.98;

      // Face 1: -W front sidewall (V in [0.55..0.49])
      posArr[pOff++] = outNegX; posArr[pOff++] = outNegY; posArr[pOff++] = outNegZ;
      normArr[nOff++] = -wx; normArr[nOff++] = -wy; normArr[nOff++] = -wz;
      uvArr[uvOff++] = u; uvArr[uvOff++] = 0.55;

      posArr[pOff++] = inNegX; posArr[pOff++] = inNegY; posArr[pOff++] = inNegZ;
      normArr[nOff++] = -wx; normArr[nOff++] = -wy; normArr[nOff++] = -wz;
      uvArr[uvOff++] = u; uvArr[uvOff++] = 0.49;

      // Face 2: -N_out inner toothed face (V in [0.02..0.46])
      posArr[pOff++] = inNegX; posArr[pOff++] = inNegY; posArr[pOff++] = inNegZ;
      normArr[nOff++] = -nx; normArr[nOff++] = -ny; normArr[nOff++] = -nz;
      uvArr[uvOff++] = u; uvArr[uvOff++] = 0.02;

      posArr[pOff++] = inPosX; posArr[pOff++] = inPosY; posArr[pOff++] = inPosZ;
      normArr[nOff++] = -nx; normArr[nOff++] = -ny; normArr[nOff++] = -nz;
      uvArr[uvOff++] = u; uvArr[uvOff++] = 0.46;

      // Face 3: +W rear sidewall (V in [0.49..0.55])
      posArr[pOff++] = inPosX; posArr[pOff++] = inPosY; posArr[pOff++] = inPosZ;
      normArr[nOff++] = wx; normArr[nOff++] = wy; normArr[nOff++] = wz;
      uvArr[uvOff++] = u; uvArr[uvOff++] = 0.49;

      posArr[pOff++] = outPosX; posArr[pOff++] = outPosY; posArr[pOff++] = outPosZ;
      normArr[nOff++] = wx; normArr[nOff++] = wy; normArr[nOff++] = wz;
      uvArr[uvOff++] = u; uvArr[uvOff++] = 0.55;
    }

    ribbon.posAttr.needsUpdate = true;
    ribbon.normAttr.needsUpdate = true;
    ribbon.uvAttr.needsUpdate = true;
    ribbon.geom.computeBoundingSphere();
  }

  function rebuildCoiledCable(startLocal, endLocal) {
    const spanZ = Math.max(20, startLocal.z - endLocal.z);
    const sagOut = 18 + Math.min(34, spanZ * 0.14);
    _cStart.copy(startLocal);
    _cEnd.copy(endLocal);
    _cCtrl1.set(startLocal.x + 28, startLocal.y + 18 + sagOut * 0.5, startLocal.z - spanZ * 0.25);
    _cCtrl2.set(endLocal.x + 18, endLocal.y + 26 + sagOut * 0.8, endLocal.z + spanZ * 0.28);

    const COILS = 13.5;
    const stretch = Math.max(0.0, Math.min(1.0, (spanZ - 110.0) / 230.0));
    for (let i = 0; i <= CABLE_SEG_T; i++) {
      const t = i / CABLE_SEG_T;
      _cSpine.getPoint(t, _cBase);
      _cSpine.getTangent(t, _cTan).normalize();
      _cNorm.crossVectors(_cTan, _cUpRef);
      if (_cNorm.lengthSq() < 0.01) _cNorm.set(0, 1, 0);
      _cNorm.normalize();
      _cBi.crossVectors(_cTan, _cNorm).normalize();

      const env = Math.sin(Math.PI * t);
      const rCoil = 1.35 + (5.1 - 1.45 * stretch) * env;
      const angle = t * COILS * Math.PI * 2;
      const ca = Math.cos(angle) * rCoil;
      const sa = Math.sin(angle) * rCoil;
      _cCenterPts[i * 3]     = _cBase.x + _cNorm.x * ca + _cBi.x * sa;
      _cCenterPts[i * 3 + 1] = _cBase.y + _cNorm.y * ca + _cBi.y * sa;
      _cCenterPts[i * 3 + 2] = _cBase.z + _cNorm.z * ca + _cBi.z * sa;
    }

    for (let i = 0; i <= CABLE_SEG_T; i++) {
      const ip = i > 0 ? i - 1 : i;
      const inx = i < CABLE_SEG_T ? i + 1 : i;
      const cx = _cCenterPts[i * 3];
      const cy = _cCenterPts[i * 3 + 1];
      const cz = _cCenterPts[i * 3 + 2];
      _cDir.set(
        _cCenterPts[inx * 3] - _cCenterPts[ip * 3],
        _cCenterPts[inx * 3 + 1] - _cCenterPts[ip * 3 + 1],
        _cCenterPts[inx * 3 + 2] - _cCenterPts[ip * 3 + 2],
      ).normalize();
      _cRadN.crossVectors(_cDir, _cUpRef);
      if (_cRadN.lengthSq() < 0.01) _cRadN.set(0, 1, 0);
      _cRadN.normalize();
      _cRadB.crossVectors(_cDir, _cRadN).normalize();

      const baseV = i * CABLE_SEG_R * 3;
      for (let j = 0; j < CABLE_SEG_R; j++) {
        const cj = _cosRing[j];
        const sj = _sinRing[j];
        const nx = _cRadN.x * cj + _cRadB.x * sj;
        const ny = _cRadN.y * cj + _cRadB.y * sj;
        const nz = _cRadN.z * cj + _cRadB.z * sj;
        const off = baseV + j * 3;
        cableNormArr[off]     = nx;
        cableNormArr[off + 1] = ny;
        cableNormArr[off + 2] = nz;
        cablePosArr[off]     = cx + nx * CABLE_TUBE_R;
        cablePosArr[off + 1] = cy + ny * CABLE_TUBE_R;
        cablePosArr[off + 2] = cz + nz * CABLE_TUBE_R;
      }
    }

    cablePosAttr.needsUpdate = true;
    cableNormAttr.needsUpdate = true;
    cableGeo.computeBoundingSphere();
  }

  // --- Dynamic Kinematics Updater ---
  const _quatSwing = new THREE.Quaternion();
  const _eulerSwing = new THREE.Euler(0, 0, 0, "XYZ");

  function updateKinematics(state = {}, anchors = null) {
    const x = Number(state.x ?? 0);
    const d = Number(state.d ?? 0);
    const y = Number(state.y ?? 0);
    const clawY = Number(state.claw_y ?? y);
    const beltSlack = Math.max(0.0, Number(state.belt_slack ?? Math.max(0.0, y - clawY)));
    const wheelDRad = Number(state.wheel_d_rad ?? d / stepRef.wheel_radius_mm);
    const wheelXRad = Number(state.wheel_x_rad ?? x / stepRef.wheel_radius_mm);
    const pulleyDRad = Number(state.pulley_d_rad ?? d / stepRef.pulley_radius_mm);
    const pulleyXRad = Number(state.pulley_x_rad ?? x / stepRef.pulley_radius_mm);
    const spoolRad = Number(state.spool_rad ?? y / stepRef.spool_radius_mm);
    const screwRad = Number(state.screw_rad ?? 0);
    const swingX = Number(state.swing_x ?? 0);
    const swingD = Number(state.swing_d ?? 0);

    // 1. Roll 6 gantry V-wheels & 3 carriage V-wheels with exact STEP spin_sign
    for (const w of gantryWheelSpins) w.spinGroup.rotation.z = wheelDRad * w.sign;
    for (const w of carriageWheelSpins) w.spinGroup.rotation.z = wheelXRad * w.sign;

    // 2. Spin 7 F695-2RS idler bearings with exact STEP spin_sign
    for (const idl of idlerSpinners) {
      if (idl.source === "spool_rad") idl.spinGroup.rotation.z = spoolRad * idl.sign;
      else if (idl.source === "pulley_x_rad") idl.spinGroup.rotation.z = pulleyXRad * idl.sign;
      else idl.spinGroup.rotation.z = pulleyDRad * idl.sign;
    }

    // 3. Spin T8x2 single-start helical leadscrew + high-contrast plum jaw coupler
    screwSpinGroup.rotation.z = screwRad;

    // 4. Scroll closed-loop GT2 belt UV offsets AND 3D inner tooth relief phase 1:1 (zero strobing!)
    const uvPerMm = 1.0 / 64.0;
    for (const mp of depthBeltLMat.maps) mp.offset.x = -d * uvPerMm;
    for (const mp of depthBeltRMat.maps) mp.offset.x = -d * uvPerMm;
    for (const mp of gantryBeltXMat.maps) mp.offset.x = -x * uvPerMm;
    updateBeltToothPhase(depthBeltL.toothAnim, -d);
    updateBeltToothPhase(depthBeltR.toothAnim, -d);
    updateBeltToothPhase(gantryBeltX.toothAnim, -x);

    // 5. Update wound GT2 drum sleeves inside the two real r_core=12 mm spool grooves:
    //    R_outer = 15.6 - (y / 220.0) * 2.8 mm (< 18.0 mm flange!), rotation.y = +spoolRad (+X tangent pays down!)
    const yClamped = Math.max(0.0, Math.min(220.0, y));
    const spoolOuterR = SPOOL_R_OUTER_MAX - (yClamped / 220.0) * (SPOOL_R_OUTER_MAX - SPOOL_R_OUTER_MIN);
    hoistSleeveL.scale.set(spoolOuterR, 1.0, spoolOuterR);
    hoistSleeveR.scale.set(spoolOuterR, 1.0, spoolOuterR);
    hoistSpoolSleeveGroup.rotation.y = spoolRad;

    // 6. Update twin vertical hoist GT2 straps (tangent attached live at X = spoolWorld[0] + spoolOuterR!)
    const clawWorldX = anchors?.clawX ?? (92.0 + x);
    const clawWorldD = anchors?.clawD ?? (64.0 + d);
    const dxTravel = clawWorldX - stepRef.claw_x_mm;
    const ddTravel = clawWorldD - stepRef.claw_d_mm;
    const spZ = spoolWorld[2];

    const yokeTopZ = anchors?.yokeTopZ ?? ((hoistSpec.yoke_attach_z_mm ?? stepRef.yoke_top_z_mm) - clawY);
    // Match clawPivotGroup rotation order ("YXZ", rx = -swingD, ry = +swingX)
    _eulerSwing.set(-swingD * DEG2RAD, swingX * DEG2RAD, 0, "YXZ");
    _quatSwing.setFromEuler(_eulerSwing);

    const beltOffX = (spoolWorld[0] + spoolOuterR) - stepRef.claw_x_mm;
    const dOffL = hoistBeltDList[0] - stepRef.claw_d_mm;
    const dOffR = hoistBeltDList[1] - stepRef.claw_d_mm;

    _tabOffL.set(0, dOffL, 0).applyQuaternion(_quatSwing);
    _tabOffR.set(0, dOffR, 0).applyQuaternion(_quatSwing);

    const spoolExitL = _vA.set(stepRef.claw_x_mm + dxTravel + beltOffX, stepRef.claw_d_mm + ddTravel + dOffL, spZ);
    const yokeTabL = _vB.set(clawWorldX + _tabOffL.x, clawWorldD + _tabOffL.y, yokeTopZ + _tabOffL.z);
    if (anchors?.spoolExitL) spoolExitL.set(anchors.spoolExitL[0], anchors.spoolExitL[1], anchors.spoolExitL[2]);
    if (anchors?.yokeTabL) yokeTabL.set(anchors.yokeTabL[0], anchors.yokeTabL[1], anchors.yokeTabL[2]);
    updateHoistStrap(hoistBeltL, hoistRibbonL, yokeTabL, spoolExitL, beltSlack, -1.0);

    const spoolExitR = _vA.set(stepRef.claw_x_mm + dxTravel + beltOffX, stepRef.claw_d_mm + ddTravel + dOffR, spZ);
    const yokeTabR = _vB.set(clawWorldX + _tabOffR.x, clawWorldD + _tabOffR.y, yokeTopZ + _tabOffR.z);
    if (anchors?.spoolExitR) spoolExitR.set(anchors.spoolExitR[0], anchors.spoolExitR[1], anchors.spoolExitR[2]);
    if (anchors?.yokeTabR) yokeTabR.set(anchors.yokeTabR[0], anchors.yokeTabR[1], anchors.yokeTabR[2]);
    updateHoistStrap(hoistBeltR, hoistRibbonR, yokeTabR, spoolExitR, beltSlack, 1.0);

    // 7. Dynamic coiled motor cable — rigidly translated with (clawWorldX, clawWorldD)
    // so horizontal X/D claw motion triggers ZERO geometry updates or GC allocations!
    cableMesh.position.set(clawWorldX, clawWorldD, 0);
    if (
      !Number.isFinite(lastCableZ) ||
      Math.abs(yokeTopZ - lastCableZ) > 1e-3 ||
      Math.abs(swingX - lastCableSx) > 1e-3 ||
      Math.abs(swingD - lastCableSd) > 1e-3
    ) {
      lastCableZ = yokeTopZ;
      lastCableSx = swingX;
      lastCableSd = swingD;
      const startLocal = _vA.set(26.0, 30.0, 528.0);
      _cEndOff.copy(clawMotorJstLocalAnchor).applyQuaternion(_quatSwing);
      const endLocal = _vB.set(_cEndOff.x, _cEndOff.y, yokeTopZ + _cEndOff.z);
      if (anchors?.cableStart) startLocal.set(anchors.cableStart[0] - clawWorldX, anchors.cableStart[1] - clawWorldD, anchors.cableStart[2]);
      if (anchors?.cableEnd) endLocal.set(anchors.cableEnd[0] - clawWorldX, anchors.cableEnd[1] - clawWorldD, anchors.cableEnd[2]);
      rebuildCoiledCable(startLocal, endLocal);
    }
  }

  // Build initial cable and hoist belt poses
  updateKinematics({}, null);

  return {
    updateKinematics,
    beltMeshes,
    ssrMeshes,
    dispose() {
      const seenGeo = new Set();
      const seenMat = new Set();
      for (const m of [...beltMeshes, ...ssrMeshes, cableMesh].filter(Boolean)) {
        if (m.geometry && !seenGeo.has(m.geometry)) {
          seenGeo.add(m.geometry);
          m.geometry.dispose();
        }
        const arr = Array.isArray(m.material) ? m.material : [m.material];
        for (const mt of arr) {
          if (mt && !seenMat.has(mt)) {
            seenMat.add(mt);
            mt.dispose?.();
          }
        }
      }
      for (const mp of [
        ...depthBeltLMat.maps,
        ...depthBeltRMat.maps,
        ...gantryBeltXMat.maps,
        ...hoistBeltMat.maps,
      ]) {
        mp.dispose?.();
      }
    },
  };
}

// ---------------------------------------------------------------------------
// 9. Batched 8-Kind Showcase Hero Prizes (NO InstancedMesh, cached unit-r
//    merged BufferGeometries & shared materials -> 2-5 regular meshes per toy)
// ---------------------------------------------------------------------------
const _prizeGeomCacheByThree = new WeakMap();
const _prizeMatCacheByPbr = new WeakMap();
const _prizeMatCacheFallback = new Map();

function getPrizeGeomCache(THREE) {
  let cache = _prizeGeomCacheByThree.get(THREE);
  if (!cache) {
    cache = new Map();
    _prizeGeomCacheByThree.set(THREE, cache);
  }
  return cache;
}

function getPrizeMatCache(pbr) {
  if (!pbr) return _prizeMatCacheFallback;
  let cache = _prizeMatCacheByPbr.get(pbr);
  if (!cache) {
    cache = new Map();
    _prizeMatCacheByPbr.set(pbr, cache);
  }
  return cache;
}

function getCachedMaterial(cache, key, factory) {
  let mat = cache.get(key);
  if (!mat) {
    mat = factory();
    cache.set(key, mat);
  }
  return mat;
}

function makeTransformMatrix(THREE, pos = null, rot = null, scale = null) {
  const m = new THREE.Matrix4();
  const q = new THREE.Quaternion();
  const vPos = pos ? new THREE.Vector3(pos[0], pos[1], pos[2]) : new THREE.Vector3(0, 0, 0);
  const vScale = scale ? new THREE.Vector3(scale[0], scale[1], scale[2]) : new THREE.Vector3(1, 1, 1);
  if (rot) {
    q.setFromEuler(new THREE.Euler(rot[0], rot[1], rot[2], "XYZ"));
  }
  return m.compose(vPos, q, vScale);
}

/**
 * Zero-dependency static BufferGeometry merger.
 * Applies each item's local Matrix4 to `position` and its normalMatrix to `normal`,
 * preserves `uv` and `index` (handling both indexed and non-indexed inputs), and
 * disposes temporary source primitives when `item.keep !== true`.
 */
function mergeStaticGeometries(THREE, items) {
  let totalVerts = 0;
  let totalIndices = 0;
  const prepared = [];

  for (const raw of items) {
    const geom = raw.geom;
    if (!geom) continue;
    const posAttr = geom.attributes.position;
    if (!posAttr || posAttr.count === 0) continue;
    if (!geom.attributes.normal) geom.computeVertexNormals();
    const normAttr = geom.attributes.normal;
    const uvAttr = geom.attributes.uv || null;
    const idxAttr = geom.index || null;
    const mat = raw.matrix
      ? raw.matrix
      : makeTransformMatrix(THREE, raw.pos || null, raw.rot || null, raw.scale || null);
    const normalMat = new THREE.Matrix3().getNormalMatrix(mat);
    const vCount = posAttr.count;
    const iCount = idxAttr ? idxAttr.count : vCount;
    prepared.push({ geom, posAttr, normAttr, uvAttr, idxAttr, mat, normalMat, vCount, iCount, keep: raw.keep });
    totalVerts += vCount;
    totalIndices += iCount;
  }

  const positions = new Float32Array(totalVerts * 3);
  const normals = new Float32Array(totalVerts * 3);
  const uvs = new Float32Array(totalVerts * 2);
  const indices = totalVerts > 65535 ? new Uint32Array(totalIndices) : new Uint16Array(totalIndices);

  const v = new THREE.Vector3();
  const n = new THREE.Vector3();
  let vOffset = 0;
  let iOffset = 0;

  for (const item of prepared) {
    const { posAttr, normAttr, uvAttr, idxAttr, mat, normalMat, vCount, iCount } = item;
    for (let i = 0; i < vCount; i++) {
      const dst3 = (vOffset + i) * 3;
      const dst2 = (vOffset + i) * 2;
      v.fromBufferAttribute(posAttr, i).applyMatrix4(mat);
      positions[dst3] = v.x;
      positions[dst3 + 1] = v.y;
      positions[dst3 + 2] = v.z;

      n.fromBufferAttribute(normAttr, i).applyMatrix3(normalMat);
      const nLen = n.length();
      if (nLen > 1e-6) n.divideScalar(nLen);
      else n.set(0, 0, 1);
      normals[dst3] = n.x;
      normals[dst3 + 1] = n.y;
      normals[dst3 + 2] = n.z;

      if (uvAttr) {
        uvs[dst2] = uvAttr.getX(i);
        uvs[dst2 + 1] = uvAttr.getY(i);
      } else {
        uvs[dst2] = 0;
        uvs[dst2 + 1] = 0;
      }
    }

    if (idxAttr) {
      for (let i = 0; i < iCount; i++) {
        indices[iOffset + i] = idxAttr.getX(i) + vOffset;
      }
    } else {
      for (let i = 0; i < iCount; i++) {
        indices[iOffset + i] = vOffset + i;
      }
    }

    vOffset += vCount;
    iOffset += iCount;
    if (!item.keep) item.geom.dispose();
  }

  const merged = new THREE.BufferGeometry();
  merged.setAttribute("position", new THREE.BufferAttribute(positions, 3));
  merged.setAttribute("normal", new THREE.BufferAttribute(normals, 3));
  merged.setAttribute("uv", new THREE.BufferAttribute(uvs, 2));
  merged.setIndex(new THREE.BufferAttribute(indices, 1));
  merged.computeBoundingBox();
  merged.computeBoundingSphere();
  return merged;
}

function makePrizeBaseMaterial(THREE, colorHex, opts = {}) {
  return new THREE.MeshPhysicalMaterial({
    color: new THREE.Color(colorHex),
    metalness: opts.metalness ?? 0.12,
    roughness: opts.roughness ?? 0.24,
    clearcoat: opts.clearcoat ?? 0.85,
    clearcoatRoughness: opts.clearcoatRoughness ?? 0.10,
    envMapIntensity: opts.envMapIntensity ?? 1.35,
  });
}

function addPartMesh(THREE, parent, geom, mat, cast = true, receive = true) {
  const m = new THREE.Mesh(geom, mat);
  m.castShadow = cast;
  m.receiveShadow = receive;
  parent.add(m);
  return m;
}

function getGachaponGeoms(THREE) {
  const cache = getPrizeGeomCache(THREE);
  if (cache.has("gachapon")) return cache.get("gachapon");

  const botSphere = new THREE.SphereGeometry(1.0, 28, 16, 0, Math.PI * 2, Math.PI / 2, Math.PI / 2);
  botSphere.rotateX(Math.PI / 2);
  const trayCyl = new THREE.CylinderGeometry(0.90, 0.90, 0.085, 24);
  trayCyl.rotateX(Math.PI / 2);
  const bot = mergeStaticGeometries(THREE, [
    { geom: botSphere },
    { geom: trayCyl, pos: [0, 0, -0.055] },
  ]);

  const rim = mergeStaticGeometries(THREE, [
    { geom: new THREE.TorusGeometry(0.99, 0.064, 10, 28) },
  ]);

  const core = mergeStaticGeometries(THREE, [
    { geom: new THREE.OctahedronGeometry(0.34, 0), pos: [0, 0, 0.30], rot: [0.5, 0.7, 0.2] },
  ]);

  const coreGem = mergeStaticGeometries(THREE, [
    { geom: new THREE.SphereGeometry(0.15, 14, 10), pos: [0, -0.22, 0.30] },
  ]);

  const topSphere = new THREE.SphereGeometry(1.0, 30, 18, 0, Math.PI * 2, 0, Math.PI / 2);
  topSphere.rotateX(Math.PI / 2);
  const dome = mergeStaticGeometries(THREE, [{ geom: topSphere }]);

  const entry = { bot, rim, core, coreGem, dome };
  cache.set("gachapon", entry);
  return entry;
}

function buildGachapon(THREE, r, accentColor, pbr = null) {
  const g = new THREE.Group();
  g.name = "prize_gachapon";
  const geoms = getGachaponGeoms(THREE);
  const matCache = getPrizeMatCache(pbr);
  const colorKey = String(accentColor || "#ff55aa").toLowerCase();

  const botMat = getCachedMaterial(matCache, `gachapon:bot:${colorKey}`, () =>
    makePrizeBaseMaterial(THREE, colorKey, { metalness: 0.10, roughness: 0.16, clearcoat: 1.0, clearcoatRoughness: 0.06 }));
  const rimMat = getCachedMaterial(matCache, "gachapon:rim", () =>
    new THREE.MeshPhysicalMaterial({ color: 0xe0e6ec, metalness: 0.95, roughness: 0.14 }));
  const goldMat = getCachedMaterial(matCache, "gachapon:gold", () =>
    new THREE.MeshPhysicalMaterial({ color: 0xffc83d, metalness: 1.0, roughness: 0.10, envMapIntensity: 1.65 }));
  const gemMat = getCachedMaterial(matCache, "gachapon:gem", () =>
    new THREE.MeshStandardMaterial({ color: 0x39ff6a, emissive: 0x39ff6a, emissiveIntensity: 3.2, roughness: 0.2 }));
  const domeMat = getCachedMaterial(matCache, "gachapon:dome", () => {
    const dm = new THREE.MeshPhysicalMaterial({
      color: 0xffffff,
      ior: 1.50,
      transmission: 0.92,
      thickness: 2.2,
      roughness: 0.04,
      metalness: 0.0,
      clearcoat: 1.0,
      clearcoatRoughness: 0.04,
      opacity: 1.0,
      transparent: true,
      attenuationColor: new THREE.Color(0xdcf6ff),
      attenuationDistance: 40.0,
      envMapIntensity: 1.85,
    });
    pbr?.registerTransmissiveMaterial?.(dm, { rtxTransmission: 0.90, fastOpacity: 0.28, pathTraceOnly: true });
    return dm;
  });

  addPartMesh(THREE, g, geoms.bot, botMat, true, true);
  addPartMesh(THREE, g, geoms.rim, rimMat, true, false);
  addPartMesh(THREE, g, geoms.core, goldMat, false, false);
  addPartMesh(THREE, g, geoms.coreGem, gemMat, false, false);
  addPartMesh(THREE, g, geoms.dome, domeMat, true, false);
  g.scale.setScalar(r);
  return g;
}

function getChromeSkullGeoms(THREE) {
  const cache = getPrizeGeomCache(THREE);
  if (cache.has("chrome_skull")) return cache.get("chrome_skull");

  const metalItems = [
    { geom: new THREE.SphereGeometry(0.78, 28, 22), pos: [0, 0, 0.14], scale: [0.92, 1.04, 0.98] },
    { geom: new THREE.BoxGeometry(0.92, 0.85, 0.72), pos: [0, -0.24, -0.42] },
    { geom: new THREE.SphereGeometry(0.34, 16, 12), pos: [-0.44, -0.24, -0.18] },
    { geom: new THREE.SphereGeometry(0.34, 16, 12), pos: [0.44, -0.24, -0.18] },
  ];
  for (let i = -1.5; i <= 1.5; i += 1) {
    metalItems.push({ geom: new THREE.BoxGeometry(0.16, 0.18, 0.28), pos: [i * 0.20, -0.62, -0.68] });
  }
  const metal = mergeStaticGeometries(THREE, metalItems);

  const noseGeo = new THREE.ConeGeometry(0.14, 0.28, 3);
  noseGeo.rotateX(Math.PI);
  const dark = mergeStaticGeometries(THREE, [
    { geom: new THREE.SphereGeometry(0.24, 16, 12), pos: [-0.31, -0.62, 0.08], scale: [1, 0.55, 1] },
    { geom: new THREE.SphereGeometry(0.24, 16, 12), pos: [0.31, -0.62, 0.08], scale: [1, 0.55, 1] },
    { geom: noseGeo, pos: [0, -0.69, -0.18] },
  ]);

  const eyes = mergeStaticGeometries(THREE, [
    { geom: new THREE.SphereGeometry(0.14, 14, 10), pos: [-0.31, -0.72, 0.08] },
    { geom: new THREE.SphereGeometry(0.14, 14, 10), pos: [0.31, -0.72, 0.08] },
  ]);

  const entry = { metal, dark, eyes };
  cache.set("chrome_skull", entry);
  return entry;
}

function buildChromeSkull(THREE, r, accentColor, pbr = null) {
  const g = new THREE.Group();
  g.name = "prize_chrome_skull";
  const geoms = getChromeSkullGeoms(THREE);
  const matCache = getPrizeMatCache(pbr);
  const isGold = /f|e|d|a/i.test(String(accentColor || "")[1] || "");
  const finishKey = isGold ? "gold" : "chrome";

  const skullMat = getCachedMaterial(matCache, `chrome_skull:metal:${finishKey}`, () =>
    new THREE.MeshPhysicalMaterial({
      color: isGold ? 0xffcb56 : 0xe4eaf0,
      metalness: 1.0,
      roughness: isGold ? 0.09 : 0.05,
      envMapIntensity: 1.9,
    }));
  const rimMat = getCachedMaterial(matCache, "chrome_skull:dark", () =>
    new THREE.MeshStandardMaterial({ color: 0x0b0e11, roughness: 0.85 }));
  const eyeMat = getCachedMaterial(matCache, `chrome_skull:eyes:${finishKey}`, () => {
    const eyeColor = isGold ? 0xff2a5a : 0x39ff6a;
    return new THREE.MeshStandardMaterial({
      color: eyeColor,
      emissive: eyeColor,
      emissiveIntensity: 3.8,
      roughness: 0.15,
    });
  });

  addPartMesh(THREE, g, geoms.metal, skullMat, true, true);
  addPartMesh(THREE, g, geoms.dark, rimMat, false, false);
  addPartMesh(THREE, g, geoms.eyes, eyeMat, false, false);
  g.scale.setScalar(r);
  return g;
}

function getSilkSpoolGeoms(THREE) {
  const cache = getPrizeGeomCache(THREE);
  if (cache.has("silk_spool")) return cache.get("silk_spool");

  const fTopGeo = new THREE.CylinderGeometry(0.96, 0.96, 0.16, 30);
  fTopGeo.rotateX(Math.PI / 2);
  const fBotGeo = new THREE.CylinderGeometry(0.96, 0.96, 0.16, 30);
  fBotGeo.rotateX(Math.PI / 2);
  const flanges = mergeStaticGeometries(THREE, [
    { geom: fTopGeo, pos: [0, 0, 0.54] },
    { geom: fBotGeo, pos: [0, 0, -0.54] },
  ]);

  const ringItems = [];
  const rings = 7;
  for (let i = 0; i < rings; i++) {
    const z = -0.40 + (i / (rings - 1)) * 0.80;
    ringItems.push({ geom: new THREE.TorusGeometry(0.72, 0.105, 10, 28), pos: [0, 0, z] });
  }
  const filament = mergeStaticGeometries(THREE, ringItems);

  const boreCyl = new THREE.CylinderGeometry(0.30, 0.30, 1.28, 20);
  boreCyl.rotateX(Math.PI / 2);
  const bore = mergeStaticGeometries(THREE, [{ geom: boreCyl }]);

  const label = mergeStaticGeometries(THREE, [
    { geom: new THREE.TorusGeometry(0.56, 0.044, 8, 24), pos: [0, 0, 0.63] },
  ]);

  const entry = { flanges, filament, bore, label };
  cache.set("silk_spool", entry);
  return entry;
}

function buildSilkSpool(THREE, r, accentColor, pbr = null) {
  const g = new THREE.Group();
  g.name = "prize_silk_spool";
  const geoms = getSilkSpoolGeoms(THREE);
  const matCache = getPrizeMatCache(pbr);
  const colorKey = String(accentColor || "#ff55aa").toLowerCase();

  const flangeMat = getCachedMaterial(matCache, "silk_spool:flange", () =>
    makePrizeBaseMaterial(THREE, "#1d2128", { metalness: 0.24, roughness: 0.32, clearcoat: 0.55 }));
  const filamentMat = getCachedMaterial(matCache, `silk_spool:filament:${colorKey}`, () =>
    new THREE.MeshPhysicalMaterial({
      color: new THREE.Color(colorKey),
      metalness: 0.62,
      roughness: 0.16,
      clearcoat: 1.0,
      clearcoatRoughness: 0.07,
      envMapIntensity: 1.65,
    }));
  const boreMat = getCachedMaterial(matCache, "silk_spool:bore", () =>
    new THREE.MeshStandardMaterial({ color: 0x0e1014, roughness: 0.85 }));
  const labelMat = getCachedMaterial(matCache, "silk_spool:label", () =>
    new THREE.MeshStandardMaterial({ color: 0xe07224, emissive: 0x451a04, roughness: 0.4 }));

  addPartMesh(THREE, g, geoms.flanges, flangeMat, true, true);
  addPartMesh(THREE, g, geoms.filament, filamentMat, true, false);
  addPartMesh(THREE, g, geoms.bore, boreMat, false, false);
  addPartMesh(THREE, g, geoms.label, labelMat, false, false);
  g.scale.setScalar(r);
  return g;
}

function getZombieDuckGeoms(THREE) {
  const cache = getPrizeGeomCache(THREE);
  if (cache.has("zombie_duck")) return cache.get("zombie_duck");

  const tailGeo = new THREE.ConeGeometry(0.30, 0.48, 12);
  tailGeo.rotateX(-0.9);
  const vinyl = mergeStaticGeometries(THREE, [
    { geom: new THREE.SphereGeometry(0.72, 24, 18), pos: [0, 0.08, -0.24], scale: [0.92, 1.18, 0.74] },
    { geom: tailGeo, pos: [0, 0.74, -0.02] },
    { geom: new THREE.SphereGeometry(0.50, 22, 16), pos: [0, -0.28, 0.42] },
    { geom: new THREE.SphereGeometry(0.36, 14, 10), pos: [-0.64, 0.06, -0.16], scale: [0.45, 1.1, 0.65] },
    { geom: new THREE.SphereGeometry(0.36, 14, 10), pos: [0.64, 0.06, -0.16], scale: [0.45, 1.1, 0.65] },
  ]);

  const beak = mergeStaticGeometries(THREE, [
    { geom: new THREE.BoxGeometry(0.38, 0.34, 0.16), pos: [0, -0.78, 0.34] },
  ]);

  const eye = mergeStaticGeometries(THREE, [
    { geom: new THREE.SphereGeometry(0.11, 12, 10), pos: [-0.20, -0.68, 0.54] },
  ]);

  const stitchItems = [
    { geom: new THREE.BoxGeometry(0.22, 0.067, 0.078), pos: [0.20, -0.69, 0.54], rot: [0, Math.PI / 4, 0] },
    { geom: new THREE.BoxGeometry(0.22, 0.067, 0.078), pos: [0.20, -0.69, 0.54], rot: [0, -Math.PI / 4, 0] },
  ];
  for (let i = 0; i < 3; i++) {
    stitchItems.push({
      geom: new THREE.BoxGeometry(0.14, 0.056, 0.067),
      pos: [-0.10 + i * 0.12, -0.54, 0.78 - i * 0.04],
      rot: [0, 0, 0.25],
    });
  }
  const stitches = mergeStaticGeometries(THREE, stitchItems);

  const entry = { vinyl, beak, eye, stitches };
  cache.set("zombie_duck", entry);
  return entry;
}

function buildZombieDuck(THREE, r, accentColor, pbr = null) {
  const g = new THREE.Group();
  g.name = "prize_zombie_duck";
  const geoms = getZombieDuckGeoms(THREE);
  const matCache = getPrizeMatCache(pbr);
  const colorKey = String(accentColor || "#62d93d").toLowerCase();

  const vinylMat = getCachedMaterial(matCache, `zombie_duck:vinyl:${colorKey}`, () =>
    makePrizeBaseMaterial(THREE, colorKey, { metalness: 0.06, roughness: 0.18, clearcoat: 1.0, clearcoatRoughness: 0.07 }));
  const beakMat = getCachedMaterial(matCache, "zombie_duck:beak", () =>
    makePrizeBaseMaterial(THREE, "#ff7b1c", { metalness: 0.04, roughness: 0.25, clearcoat: 0.8 }));
  const eyeGlowMat = getCachedMaterial(matCache, "zombie_duck:eye", () =>
    new THREE.MeshStandardMaterial({ color: 0xfff038, emissive: 0xffee22, emissiveIntensity: 3.4 }));
  const stitchMat = getCachedMaterial(matCache, "zombie_duck:stitch", () =>
    new THREE.MeshPhysicalMaterial({ color: 0xc2cbd4, metalness: 0.94, roughness: 0.24 }));

  addPartMesh(THREE, g, geoms.vinyl, vinylMat, true, true);
  addPartMesh(THREE, g, geoms.beak, beakMat, false, false);
  addPartMesh(THREE, g, geoms.eye, eyeGlowMat, false, false);
  addPartMesh(THREE, g, geoms.stitches, stitchMat, false, false);
  g.scale.setScalar(r);
  return g;
}

function getMysteryCubeGeoms(THREE) {
  const cache = getPrizeGeomCache(THREE);
  if (cache.has("mystery_cube")) return cache.get("mystery_cube");

  const sz = 1.42;
  const outer = mergeStaticGeometries(THREE, [
    { geom: new THREE.BoxGeometry(sz, sz, sz) },
  ]);

  const runeItems = [
    { geom: new THREE.BoxGeometry(sz * 0.90, sz * 0.90, sz * 0.90) },
  ];
  const faceConfigs = [
    { p: [0, 0, sz * 0.505], r: [0, 0, 0] },
    { p: [0, 0, -sz * 0.505], r: [Math.PI, 0, 0] },
    { p: [0, sz * 0.505, 0], r: [-Math.PI / 2, 0, 0] },
    { p: [0, -sz * 0.505, 0], r: [Math.PI / 2, 0, 0] },
    { p: [sz * 0.505, 0, 0], r: [0, Math.PI / 2, 0] },
    { p: [-sz * 0.505, 0, 0], r: [0, -Math.PI / 2, 0] },
  ];
  for (const fc of faceConfigs) {
    const faceMat = makeTransformMatrix(THREE, fc.p, fc.r);
    for (const dy of [-sz * 0.26, sz * 0.26]) {
      const barMat = new THREE.Matrix4().multiplyMatrices(faceMat, makeTransformMatrix(THREE, [0, dy, 0]));
      runeItems.push({ geom: new THREE.BoxGeometry(sz * 0.62, sz * 0.08, 0.089), matrix: barMat });
    }
    const diaMat = new THREE.Matrix4().multiplyMatrices(faceMat, makeTransformMatrix(THREE, null, [0, 0, Math.PI / 4]));
    runeItems.push({ geom: new THREE.BoxGeometry(sz * 0.24, sz * 0.24, 0.094), matrix: diaMat });
  }
  const runes = mergeStaticGeometries(THREE, runeItems);

  const entry = { outer, runes };
  cache.set("mystery_cube", entry);
  return entry;
}

function buildMysteryCube(THREE, r, accentColor, pbr = null) {
  const g = new THREE.Group();
  g.name = "prize_mystery_cube";
  const geoms = getMysteryCubeGeoms(THREE);
  const matCache = getPrizeMatCache(pbr);
  const colorKey = String(accentColor || "#39ff6a").toLowerCase();

  const darkMetal = getCachedMaterial(matCache, "mystery_cube:outer", () =>
    new THREE.MeshPhysicalMaterial({
      color: 0x181c22,
      metalness: 0.88,
      roughness: 0.24,
      clearcoat: 0.45,
      clearcoatRoughness: 0.20,
      envMapIntensity: 1.4,
    }));
  const runeMat = getCachedMaterial(matCache, `mystery_cube:rune:${colorKey}`, () => {
    const runeColor = new THREE.Color(colorKey);
    return new THREE.MeshStandardMaterial({
      color: runeColor,
      emissive: runeColor,
      emissiveIntensity: 3.1,
      roughness: 0.2,
    });
  });

  addPartMesh(THREE, g, geoms.outer, darkMetal, true, true);
  addPartMesh(THREE, g, geoms.runes, runeMat, false, false);
  g.scale.setScalar(r);
  return g;
}

function getTrophyGeoms(THREE) {
  const cache = getPrizeGeomCache(THREE);
  if (cache.has("trophy")) return cache.get("trophy");

  const plinth = mergeStaticGeometries(THREE, [
    { geom: new THREE.BoxGeometry(1.15, 1.15, 0.56), pos: [0, 0, -0.72] },
  ]);

  const accent = mergeStaticGeometries(THREE, [
    { geom: new THREE.BoxGeometry(1.19, 1.19, 0.09), pos: [0, 0, -0.48] },
  ]);

  const pts = [
    new THREE.Vector2(0.01, -0.42),
    new THREE.Vector2(0.38, -0.42),
    new THREE.Vector2(0.22, -0.18),
    new THREE.Vector2(0.14, 0.02),
    new THREE.Vector2(0.36, 0.18),
    new THREE.Vector2(0.62, 0.64),
    new THREE.Vector2(0.68, 0.94),
    new THREE.Vector2(0.58, 0.94),
    new THREE.Vector2(0.52, 0.62),
    new THREE.Vector2(0.01, 0.22),
  ];
  const cupGeo = new THREE.LatheGeometry(pts, 28);
  cupGeo.rotateX(Math.PI / 2);

  const brassItems = [{ geom: cupGeo }];
  for (const sx of [-1, 1]) {
    const curve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(sx * 0.58, 0, 0.80),
      new THREE.Vector3(sx * 0.92, 0, 0.64),
      new THREE.Vector3(sx * 0.86, 0, 0.34),
      new THREE.Vector3(sx * 0.44, 0, 0.24),
    ]);
    brassItems.push({ geom: new THREE.TubeGeometry(curve, 16, 0.065, 8, false) });
  }
  const brass = mergeStaticGeometries(THREE, brassItems);

  const entry = { plinth, accent, brass };
  cache.set("trophy", entry);
  return entry;
}

function buildTrophy(THREE, r, accentColor, pbr = null) {
  const g = new THREE.Group();
  g.name = "prize_trophy";
  const geoms = getTrophyGeoms(THREE);
  const matCache = getPrizeMatCache(pbr);
  const colorKey = String(accentColor || "#39ff6a").toLowerCase();

  const brassMat = getCachedMaterial(matCache, "trophy:brass", () =>
    new THREE.MeshPhysicalMaterial({
      color: 0xffc947,
      metalness: 0.98,
      roughness: 0.08,
      envMapIntensity: 1.9,
    }));
  const plinthMat = getCachedMaterial(matCache, "trophy:plinth", () =>
    new THREE.MeshPhysicalMaterial({
      color: 0x181a1f,
      metalness: 0.25,
      roughness: 0.16,
      clearcoat: 1.0,
      clearcoatRoughness: 0.06,
    }));
  const accentMat = getCachedMaterial(matCache, `trophy:accent:${colorKey}`, () =>
    new THREE.MeshStandardMaterial({
      color: new THREE.Color(colorKey),
      emissive: new THREE.Color(colorKey),
      emissiveIntensity: 2.8,
      roughness: 0.25,
    }));

  addPartMesh(THREE, g, geoms.plinth, plinthMat, true, true);
  addPartMesh(THREE, g, geoms.accent, accentMat, false, false);
  addPartMesh(THREE, g, geoms.brass, brassMat, true, true);
  g.scale.setScalar(r);
  return g;
}

function getPlushOctopusGeoms(THREE) {
  const cache = getPrizeGeomCache(THREE);
  if (cache.has("plush_octopus")) return cache.get("plush_octopus");

  const bodyItems = [
    { geom: new THREE.SphereGeometry(0.68, 28, 22), pos: [0, 0, 0.24], scale: [1.02, 1.0, 0.94] },
  ];
  const bellyItems = [
    { geom: new THREE.SphereGeometry(0.50, 20, 14), pos: [0, 0, -0.24], scale: [1.0, 1.0, 0.56] },
  ];

  for (let i = 0; i < 8; i++) {
    const a = (i / 8) * Math.PI * 2 + Math.PI / 8;
    const ca = Math.cos(a);
    const sa = Math.sin(a);
    const curve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(ca * 0.34, sa * 0.34, -0.22),
      new THREE.Vector3(ca * 0.62, sa * 0.62, -0.42),
      new THREE.Vector3(ca * 0.84, sa * 0.84, -0.34),
      new THREE.Vector3(ca * 0.82, sa * 0.82, -0.12),
    ]);
    bodyItems.push({ geom: new THREE.TubeGeometry(curve, 12, 0.155, 10, false) });
    bodyItems.push({ geom: new THREE.SphereGeometry(0.155, 14, 12), pos: [ca * 0.82, sa * 0.82, -0.12] });

    for (const [radF, zF] of [[0.56, -0.52], [0.76, -0.46]]) {
      bellyItems.push({ geom: new THREE.SphereGeometry(0.075, 10, 8), pos: [ca * radF, sa * radF, zF] });
    }
  }

  const buttonItems = [];
  const threadItems = [];
  const cheekItems = [];

  for (const sx of [-1, 1]) {
    const eyeGrpMat = makeTransformMatrix(THREE, [sx * 0.27, -0.61, 0.28], [0.18, 0, sx * -0.34]);
    buttonItems.push({ geom: new THREE.CylinderGeometry(0.125, 0.135, 0.075, 18), matrix: eyeGrpMat });

    const st1Mat = new THREE.Matrix4().multiplyMatrices(eyeGrpMat, makeTransformMatrix(THREE, [0, -0.038, 0], [0, Math.PI / 4, 0]));
    const st2Mat = new THREE.Matrix4().multiplyMatrices(eyeGrpMat, makeTransformMatrix(THREE, [0, -0.038, 0], [0, -Math.PI / 4, 0]));
    const dotMat = new THREE.Matrix4().multiplyMatrices(eyeGrpMat, makeTransformMatrix(THREE, [sx * -0.045, -0.035, 0.05]));
    threadItems.push({ geom: new THREE.BoxGeometry(0.095, 0.024, 0.022), matrix: st1Mat });
    threadItems.push({ geom: new THREE.BoxGeometry(0.095, 0.024, 0.022), matrix: st2Mat });
    threadItems.push({ geom: new THREE.SphereGeometry(0.032, 8, 8), matrix: dotMat });

    cheekItems.push({
      geom: new THREE.SphereGeometry(0.11, 12, 10),
      pos: [sx * 0.42, -0.56, 0.10],
      scale: [1.2, 0.42, 0.72],
    });
  }

  // Embroidered curved smile batched with dark facial features
  buttonItems.push({
    geom: new THREE.TorusGeometry(0.14, 0.024, 8, 16, Math.PI),
    pos: [0, -0.66, 0.13],
    rot: [Math.PI / 2, 0, Math.PI],
  });

  const entry = {
    body: mergeStaticGeometries(THREE, bodyItems),
    belly: mergeStaticGeometries(THREE, bellyItems),
    buttons: mergeStaticGeometries(THREE, buttonItems),
    thread: mergeStaticGeometries(THREE, threadItems),
    cheeks: mergeStaticGeometries(THREE, cheekItems),
  };
  cache.set("plush_octopus", entry);
  return entry;
}

function buildPlushOctopus(THREE, r, accentColor, pbr = null) {
  const g = new THREE.Group();
  g.name = "prize_plush_octopus";
  const geoms = getPlushOctopusGeoms(THREE);
  const matCache = getPrizeMatCache(pbr);
  const colorKey = String(accentColor || "#ff6ca8").toLowerCase();

  const plushBodyMat = getCachedMaterial(matCache, `plush_octopus:body:${colorKey}`, () => {
    const bodyCol = new THREE.Color(colorKey);
    const pastelCol = bodyCol.clone().lerp(new THREE.Color(0xfff4f8), 0.58);
    return pbr?.createPlushMaterial
      ? pbr.createPlushMaterial(bodyCol)
      : new THREE.MeshPhysicalMaterial({
          color: bodyCol,
          roughness: 0.88,
          metalness: 0.0,
          sheen: 0.85,
          sheenRoughness: 0.65,
          sheenColor: pastelCol,
        });
  });

  const plushBellyMat = getCachedMaterial(matCache, `plush_octopus:belly:${colorKey}`, () => {
    const bodyCol = new THREE.Color(colorKey);
    const pastelCol = bodyCol.clone().lerp(new THREE.Color(0xfff4f8), 0.58);
    return pbr?.createPlushMaterial
      ? pbr.createPlushMaterial(pastelCol, { normalScale: 0.72 })
      : new THREE.MeshPhysicalMaterial({
          color: pastelCol,
          roughness: 0.90,
          metalness: 0.0,
          sheen: 0.75,
          sheenRoughness: 0.70,
          sheenColor: new THREE.Color(0xffffff),
        });
  });

  const buttonMat = getCachedMaterial(matCache, "plush_octopus:button", () =>
    new THREE.MeshPhysicalMaterial({
      color: 0x111318,
      metalness: 0.06,
      roughness: 0.14,
      clearcoat: 1.0,
      clearcoatRoughness: 0.08,
    }));
  const threadMat = getCachedMaterial(matCache, "plush_octopus:thread", () =>
    new THREE.MeshStandardMaterial({ color: 0xf4eee8, roughness: 0.85 }));
  const cheekMat = getCachedMaterial(matCache, "plush_octopus:cheek", () =>
    new THREE.MeshStandardMaterial({ color: 0xff8599, roughness: 0.88 }));

  addPartMesh(THREE, g, geoms.body, plushBodyMat, true, true);
  addPartMesh(THREE, g, geoms.belly, plushBellyMat, true, true);
  addPartMesh(THREE, g, geoms.buttons, buttonMat, true, false);
  addPartMesh(THREE, g, geoms.thread, threadMat, false, false);
  addPartMesh(THREE, g, geoms.cheeks, cheekMat, false, false);
  g.scale.setScalar(r);
  return g;
}

function getMakerLootBoxGeoms(THREE) {
  const cache = getPrizeGeomCache(THREE);
  if (cache.has("maker_loot_box")) return cache.get("maker_loot_box");

  const bw = 1.44;
  const bd = 1.32;
  const bh = 1.18;
  const strapW = 0.18;

  const box = mergeStaticGeometries(THREE, [
    { geom: new THREE.BoxGeometry(bw, bd, bh) },
  ]);

  const foil = mergeStaticGeometries(THREE, [
    { geom: new THREE.BoxGeometry(bw * 1.022, bd * 1.022, bh * 0.24), pos: [0, 0, -bh * 0.04] },
  ]);

  const twineItems = [
    { geom: new THREE.BoxGeometry(bw * 1.038, strapW, bh * 1.038) },
    { geom: new THREE.BoxGeometry(strapW, bd * 1.038, bh * 1.038) },
    { geom: new THREE.SphereGeometry(0.14, 14, 10), pos: [0, 0, bh * 0.54], scale: [1.15, 1.15, 0.72] },
    { geom: new THREE.TorusGeometry(0.18, 0.055, 8, 18), pos: [-0.21, 0, bh * 0.59], rot: [Math.PI * 0.42, -0.48, 0] },
    { geom: new THREE.TorusGeometry(0.18, 0.055, 8, 18), pos: [0.21, 0, bh * 0.59], rot: [Math.PI * 0.42, 0.48, 0] },
  ];
  const twine = mergeStaticGeometries(THREE, twineItems);

  const label = mergeStaticGeometries(THREE, [
    { geom: new THREE.BoxGeometry(bw * 0.34, bd * 0.26, 0.025), pos: [-bw * 0.27, -bd * 0.28, bh * 0.506] },
  ]);

  const seamItems = [
    { geom: new THREE.BoxGeometry(bw * 1.008, bd * 1.008, 0.045), pos: [0, 0, bh * 0.36] },
  ];
  for (let i = 0; i < 3; i++) {
    seamItems.push({
      geom: new THREE.BoxGeometry(bw * 0.24, bd * 0.028, 0.03),
      pos: [-bw * 0.27, -bd * 0.22 - i * bd * 0.055, bh * 0.512],
    });
  }
  const seams = mergeStaticGeometries(THREE, seamItems);

  const entry = { box, foil, twine, label, seams };
  cache.set("maker_loot_box", entry);
  return entry;
}

function buildMakerLootBox(THREE, r, accentColor, pbr = null) {
  const g = new THREE.Group();
  g.name = "prize_maker_loot_box";
  const geoms = getMakerLootBoxGeoms(THREE);
  const matCache = getPrizeMatCache(pbr);
  const colorKey = String(accentColor || "#ff9a2e").toLowerCase();

  const foilColor = new THREE.Color(colorKey);
  const hsl = { h: 0, s: 0, l: 0 };
  foilColor.getHSL(hsl);
  const isMatteBlack = hsl.h > 0.42 && hsl.h < 0.85;
  const stockKey = isMatteBlack ? "dark" : "kraft";

  const boxMat = getCachedMaterial(matCache, `maker_loot_box:box:${stockKey}`, () => {
    const boxStockColor = isMatteBlack ? 0x22262e : 0xc69562;
    return pbr?.createLootBoxMaterial
      ? pbr.createLootBoxMaterial(boxStockColor, isMatteBlack ? { clearcoat: 0.14, clearcoatRoughness: 0.46 } : {})
      : new THREE.MeshPhysicalMaterial({ color: boxStockColor, roughness: 0.82, metalness: 0.02 });
  });

  const foilMat = getCachedMaterial(matCache, `maker_loot_box:foil:${colorKey}`, () =>
    new THREE.MeshPhysicalMaterial({
      color: new THREE.Color(colorKey),
      metalness: 0.82,
      roughness: 0.16,
      clearcoat: 1.0,
      clearcoatRoughness: 0.08,
      envMapIntensity: 1.65,
    }));

  const twineMat = getCachedMaterial(matCache, `maker_loot_box:twine:${stockKey}`, () =>
    new THREE.MeshPhysicalMaterial({
      color: isMatteBlack ? 0x39ff6a : 0xd83242,
      metalness: 0.12,
      roughness: 0.42,
      clearcoat: 0.35,
    }));

  const labelMat = getCachedMaterial(matCache, "maker_loot_box:label", () =>
    new THREE.MeshStandardMaterial({ color: 0xf4f1e8, roughness: 0.52, metalness: 0.02 }));
  const seamMat = getCachedMaterial(matCache, `maker_loot_box:seam:${stockKey}`, () =>
    new THREE.MeshStandardMaterial({ color: isMatteBlack ? 0x12151a : 0x7c5834, roughness: 0.88 }));

  addPartMesh(THREE, g, geoms.box, boxMat, true, true);
  addPartMesh(THREE, g, geoms.foil, foilMat, true, false);
  addPartMesh(THREE, g, geoms.twine, twineMat, true, false);
  addPartMesh(THREE, g, geoms.label, labelMat, false, false);
  addPartMesh(THREE, g, geoms.seams, seamMat, false, false);
  g.scale.setScalar(r);
  return g;
}

export function createHeroPrizeMesh({ THREE, pbr = null, prize = {}, key = "" }) {
  const r = Math.max(8.0, Number(prize.r ?? 18.0));
  const color = prize.color || "#39ff6a";
  const rawKind = String(prize.kind || "").toLowerCase();

  let mesh;
  if (rawKind === "gachapon" || rawKind === "capsule") {
    mesh = buildGachapon(THREE, r, color, pbr);
  } else if (rawKind === "chrome_skull" || rawKind === "skull") {
    mesh = buildChromeSkull(THREE, r, color, pbr);
  } else if (rawKind === "silk_spool" || rawKind === "spool") {
    mesh = buildSilkSpool(THREE, r, color, pbr);
  } else if (rawKind === "zombie_duck" || rawKind === "duck") {
    mesh = buildZombieDuck(THREE, r, color, pbr);
  } else if (rawKind === "mystery_cube" || rawKind === "cube") {
    mesh = buildMysteryCube(THREE, r, color, pbr);
  } else if (rawKind === "trophy") {
    mesh = buildTrophy(THREE, r, color, pbr);
  } else if (rawKind === "plush_octopus" || rawKind === "octopus" || rawKind === "plush") {
    mesh = buildPlushOctopus(THREE, r, color, pbr);
  } else if (rawKind === "maker_loot_box" || rawKind === "loot_box" || rawKind === "box") {
    mesh = buildMakerLootBox(THREE, r, color, pbr);
  } else {
    // Deterministic fallback cycling across all 8 hero prize designs
    const kinds = [
      buildGachapon,
      buildChromeSkull,
      buildSilkSpool,
      buildZombieDuck,
      buildMysteryCube,
      buildTrophy,
      buildPlushOctopus,
      buildMakerLootBox,
    ];
    const hash = Math.abs(String(key || prize.id || "0").split("").reduce((a, c) => ((a << 5) - a + c.charCodeAt(0)) | 0, 0));
    mesh = kinds[hash % kinds.length](THREE, r, color, pbr);
  }

  mesh.userData = { prizeKey: key, prizeKind: rawKind, isHeroPrize: true, hasPbr: Boolean(pbr) };
  return mesh;
}
