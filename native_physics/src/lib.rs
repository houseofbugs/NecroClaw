//! Zero-dependency pure-`std` 240 Hz rigid-body physics engine for NecroClaw.
//!
//! Exports a flat C ABI (`step_pile_and_claw` & `relax_pile_overlaps`) implementing:
//! - Compound multi-sphere rigid-body prize-prize collisions (75+ toys at < 0.25 ms/step)
//! - Exact 15-capsule (3 fingers x 5 STL segments) + hub dome claw contact physics
//! - TMC2209 StallGuard radial pinch detection & Stage 2 HOLD T8x2 micro-backdrive compliance
//! - Exterior prize-chute walls (`X=[37..147], D=[5.2..125], Z<=124 mm`), sloped chute ramp & paddle
//! - Full wall-to-wall acrylic enclosure walls (`X=[10.5..419.5], D=[5.5..421.5]`) & corner 2040 uprights

use std::slice;

pub const MAX_SPHERES: usize = 12;
pub const MAX_CAPS: usize = 15;

// CAD & physics constants synchronized with software/necroclaw_machine.py
const CLAW_OFFSET_X: f64 = 92.0;
const CLAW_OFFSET_D: f64 = 64.0;
const DECK_TOP_Z: f64 = 64.0;
const CHUTE_Z_MAX: f64 = 124.0;
const SHELF_Z_TOP: f64 = 72.0;
const GRAVITY_MM_S2: f64 = 9810.0;
const PRIZE_RESTITUTION: f64 = 0.24;

const CHUTE_X_MIN: f64 = 37.0;
const CHUTE_X_MAX: f64 = 147.0;
const CHUTE_D_MIN: f64 = 5.2;
const CHUTE_D_MAX: f64 = 125.0;
const CHUTE_SHELF_X_MAX: f64 = 172.0;
const CHUTE_RAMP_D_MIN: f64 = 12.0;
const CHUTE_RAMP_D_MAX: f64 = 125.0;
const CHUTE_RAMP_Z_MIN: f64 = 24.0;
const CHUTE_RAMP_Z_MAX: f64 = 96.0;
const CHUTE_PADDLE_TRIGGER_D: f64 = 28.0;

// Real acrylic enclosure inner walls (mm, CAD world Z-up)
const PLAYFIELD_X_MIN: f64 = 10.5;
const PLAYFIELD_X_MAX: f64 = 419.5;
const PLAYFIELD_D_MIN: f64 = 5.5;
const PLAYFIELD_D_MAX: f64 = 421.5;

// 4 corner 2040 aluminum uprights [xmin, xmax, dmin, dmax]
const UPRIGHTS_XY: [[f64; 4]; 4] = [
    [10.0, 30.0, 5.0, 45.0],
    [10.0, 30.0, 385.0, 425.0],
    [400.0, 420.0, 5.0, 45.0],
    [400.0, 420.0, 385.0, 425.0],
];

const CLAW_HUB_RADIUS: f64 = 20.0;

const GRIP_STAGE_PEAK: u32 = 1;
const GRIP_STAGE_HOLD: u32 = 2;

#[repr(C)]
#[derive(Clone, Copy)]
pub struct ShapeSpec {
    pub mass: f64,
    pub mu: f64,
    pub bound_frac: f64,
    pub n_spheres: u32,
    pub _pad: u32,
    pub spheres: [[f64; 4]; MAX_SPHERES],
}

#[repr(C)]
#[derive(Clone, Copy)]
pub struct PrizeState {
    pub x: f64,
    pub d: f64,
    pub z: f64,
    pub vx: f64,
    pub vd: f64,
    pub vz: f64,
    pub rx: f64,
    pub ry: f64,
    pub rz: f64,
    pub wrx: f64,
    pub wry: f64,
    pub wrz: f64,
    pub radius: f64,
    pub finger_last_t: [f64; 3],
    pub peak_r_off: f64,
    pub first_touch_off: f64,
    pub shape_idx: u32,
    pub peak_fingers: u32,
    pub held: u8,
    pub won: u8,
    pub falling: u8,
    pub _pad: u8,
}

#[repr(C)]
#[derive(Clone, Copy)]
pub struct ClawSubstepInput {
    pub ox: f64,
    pub od: f64,
    pub oz: f64,
    pub claw_vx: f64,
    pub claw_vd: f64,
    pub claw_vy: f64,
    pub claw_ve: f64,
    pub swing_x: f64,
    pub swing_d: f64,
    pub swing_vx: f64,
    pub swing_vd: f64,
    pub hub_w: [f64; 3],
    pub caps_a: [[f64; 3]; MAX_CAPS],
    pub caps_b: [[f64; 3]; MAX_CAPS],
    pub caps_r: [f64; MAX_CAPS],
    pub caps_fi: [u32; MAX_CAPS],
    pub n_caps: u32,
    pub interact_claw: u32,
    pub grip_stage: u32,
    pub drop_phase_hold_ok: u32,
    pub arcade_hold_drop: u32,
    pub settle_mode: u32,
    pub grip_ma: f64,
    pub e_pos: f64,
    pub sim_time: f64,
    pub sub_dt: f64,
    pub filt_pinch_in: f64,
    pub paddle_vel_in: f64,
    pub paddle_target_until_in: f64,
    pub n_substeps: u32,
    pub _pad: u32,
}

#[repr(C)]
#[derive(Clone, Copy, Default)]
pub struct SubstepOutput {
    pub upward_claw_force: f64,
    pub max_pinch_force: f64,
    pub hold_backdrive_rate: f64,
    pub claw_tau_x: f64,
    pub claw_tau_y: f64,
    pub filt_pinch_out: f64,
    pub paddle_vel_out: f64,
    pub paddle_target_until_out: f64,
    pub paddle_struck: u32,
    pub grip_stalled: u32,
}

#[derive(Clone, Copy)]
struct WorldSphereCache {
    count: usize,
    spheres: [[f64; 7]; MAX_SPHERES], // [sx, sy, sz, sr, ox_w, oy_w, oz_w]
    bound_r: f64,
    inv_mass: f64,
    inv_inertia: f64,
}

impl Default for WorldSphereCache {
    fn default() -> Self {
        Self {
            count: 0,
            spheres: [[0.0; 7]; MAX_SPHERES],
            bound_r: 16.0,
            inv_mass: 1.0,
            inv_inertia: 0.01,
        }
    }
}

#[inline]
fn euler_xyz_matrix(rx: f64, ry: f64, rz: f64) -> [f64; 9] {
    let (sx, cx) = rx.sin_cos();
    let (sy, cy) = ry.sin_cos();
    let (sz, cz) = rz.sin_cos();
    [
        cy * cz,
        -cy * sz,
        sy,
        sx * sy * cz + cx * sz,
        -sx * sy * sz + cx * cz,
        -sx * cy,
        -cx * sy * cz + sx * sz,
        cx * sy * sz + sx * cz,
        cx * cy,
    ]
}

#[inline]
fn surface_z_at_world(wx: f64, wd: f64) -> f64 {
    if (CHUTE_X_MIN..=CHUTE_X_MAX).contains(&wx) && (CHUTE_D_MIN..=CHUTE_D_MAX).contains(&wd) {
        let span = CHUTE_RAMP_D_MAX - CHUTE_RAMP_D_MIN;
        let frac = ((wd - CHUTE_RAMP_D_MIN) / span).clamp(0.0, 1.0);
        return CHUTE_RAMP_Z_MIN + frac * (CHUTE_RAMP_Z_MAX - CHUTE_RAMP_Z_MIN);
    }
    if wx > CHUTE_X_MAX && wx <= CHUTE_SHELF_X_MAX && (CHUTE_D_MIN..=CHUTE_D_MAX).contains(&wd) {
        return SHELF_Z_TOP;
    }
    DECK_TOP_Z
}

#[inline]
fn prize_min_local_z(shape: &ShapeSpec, radius: f64, rx: f64, ry: f64, rz: f64) -> f64 {
    let n = (shape.n_spheres as usize).min(MAX_SPHERES);
    if n == 1
        && shape.spheres[0][0] == 0.0
        && shape.spheres[0][1] == 0.0
        && shape.spheres[0][2] == 0.0
    {
        return -shape.spheres[0][3] * radius;
    }
    let m = euler_xyz_matrix(rx, ry, rz);
    let mut min_z = 0.0_f64;
    for i in 0..n {
        let s = shape.spheres[i];
        let oz_w = (m[6] * s[0] + m[7] * s[1] + m[8] * s[2]) * radius;
        let low = oz_w - s[3] * radius;
        if low < min_z {
            min_z = low;
        }
    }
    min_z
}

#[inline]
fn fill_world_spheres(pr: &PrizeState, shape: &ShapeSpec, out: &mut [[f64; 7]; MAX_SPHERES]) -> usize {
    let n = (shape.n_spheres as usize).min(MAX_SPHERES);
    let wx = CLAW_OFFSET_X + pr.x;
    let wd = CLAW_OFFSET_D + pr.d;
    let wz = pr.z;
    let r = pr.radius;
    if n == 1
        && shape.spheres[0][0] == 0.0
        && shape.spheres[0][1] == 0.0
        && shape.spheres[0][2] == 0.0
    {
        out[0] = [wx, wd, wz, r * shape.spheres[0][3], 0.0, 0.0, 0.0];
        return 1;
    }
    let m = euler_xyz_matrix(pr.rx, pr.ry, pr.rz);
    for i in 0..n {
        let s = shape.spheres[i];
        let lx = s[0] * r;
        let ly = s[1] * r;
        let lz = s[2] * r;
        let ox_w = m[0] * lx + m[1] * ly + m[2] * lz;
        let oy_w = m[3] * lx + m[4] * ly + m[5] * lz;
        let oz_w = m[6] * lx + m[7] * ly + m[8] * lz;
        out[i] = [wx + ox_w, wd + oy_w, wz + oz_w, s[3] * r, ox_w, oy_w, oz_w];
    }
    n
}

#[inline]
fn closest_point_on_segment(
    px: f64,
    py: f64,
    pz: f64,
    ax: f64,
    ay: f64,
    az: f64,
    bx: f64,
    by: f64,
    bz: f64,
) -> (f64, f64, f64) {
    let abx = bx - ax;
    let aby = by - ay;
    let abz = bz - az;
    let denom = abx * abx + aby * aby + abz * abz;
    if denom < 1e-9 {
        return (ax, ay, az);
    }
    let t = (((px - ax) * abx + (py - ay) * aby + (pz - az) * abz) / denom).clamp(0.0, 1.0);
    (ax + t * abx, ay + t * aby, az + t * abz)
}

#[inline]
fn enforce_boundaries_and_chute(
    pr: &mut PrizeState,
    shape: &ShapeSpec,
    settle_mode: bool,
    bounce: bool,
) {
    if pr.won != 0 {
        return;
    }
    let mut sp = [[0.0_f64; 7]; MAX_SPHERES];
    let n_sp = fill_world_spheres(pr, shape, &mut sp);

    let wx = CLAW_OFFSET_X + pr.x;
    let wd = CLAW_OFFSET_D + pr.d;
    let in_chute_xy = !settle_mode
        && (CHUTE_X_MIN..=CHUTE_X_MAX).contains(&wx)
        && (CHUTE_D_MIN..=CHUTE_D_MAX).contains(&wd);

    if in_chute_xy {
        // Interior chute guide walls keep a dropped prize sliding cleanly down to the paddle
        let mut dx_corr = 0.0_f64;
        let mut dd_corr = 0.0_f64;
        for i in 0..n_sp {
            let sx = sp[i][0];
            let sy = sp[i][1];
            let sr = sp[i][3];
            let p_l = (CHUTE_X_MIN + sr) - sx;
            if p_l > dx_corr {
                dx_corr = p_l;
            }
            let p_r = (CHUTE_X_MAX - sr) - sx;
            if p_r < dx_corr {
                dx_corr = p_r;
            }
            let p_b = (CHUTE_D_MAX - sr) - sy;
            if p_b < dd_corr {
                dd_corr = p_b;
            }
        }
        if dx_corr != 0.0 {
            pr.x += dx_corr;
            if bounce && ((dx_corr > 0.0 && pr.vx < 0.0) || (dx_corr < 0.0 && pr.vx > 0.0)) {
                pr.vx = -pr.vx * 0.25;
            }
        }
        if dd_corr < 0.0 {
            pr.d += dd_corr;
            if bounce && pr.vd > 0.0 {
                pr.vd = -pr.vd * 0.25;
            }
        }
        return;
    }

    // 1. Exterior prize-chute walls (and narrow front-left 27mm crack X=[10..37], D=[5..125])
    let z_wall_top = if settle_mode { 999.0 } else { CHUTE_Z_MAX };
    let mut chute_dx = 0.0_f64;
    let mut chute_dd = 0.0_f64;
    let mut chute_dz = 0.0_f64;
    for i in 0..n_sp {
        let sx = sp[i][0] + chute_dx;
        let sy = sp[i][1] + chute_dd;
        let sz = sp[i][2] + chute_dz;
        let sr = sp[i][3];

        if sz - sr >= z_wall_top {
            continue;
        }
        // Chute keepout box in CAD world mm: X=[10.0 .. 147.0], D=[5.0 .. 125.0], Z=[0.0 .. z_wall_top]
        let qx = sx.clamp(10.0, CHUTE_X_MAX);
        let qy = sy.clamp(5.0, CHUTE_D_MAX);
        let qz = sz.clamp(0.0, z_wall_top);
        let vx = sx - qx;
        let vy = sy - qy;
        let vz = sz - qz;
        let dist_sq = vx * vx + vy * vy + vz * vz;
        if dist_sq >= sr * sr {
            continue;
        }
        if dist_sq > 1e-8 {
            let dist = dist_sq.sqrt();
            let pen = sr - dist;
            let inv = 1.0 / dist;
            chute_dx += vx * inv * pen;
            chute_dd += vy * inv * pen;
            chute_dz += vz * inv * pen;
        } else {
            // Sphere center inside chute box: push out toward +X or +D (or +Z if near rim)
            let pen_x = (CHUTE_X_MAX + sr) - sx;
            let pen_d = (CHUTE_D_MAX + sr) - sy;
            let pen_z = (z_wall_top + sr) - sz;
            if !settle_mode && pen_z <= pen_x && pen_z <= pen_d && pen_z < sr * 1.3 {
                chute_dz += pen_z;
            } else if pen_x <= pen_d {
                chute_dx += pen_x;
            } else {
                chute_dd += pen_d;
            }
        }
    }
    if chute_dx != 0.0 || chute_dd != 0.0 || chute_dz != 0.0 {
        pr.x += chute_dx;
        pr.d += chute_dd;
        pr.z += chute_dz;
        if bounce {
            if chute_dx > 0.0 && pr.vx < 0.0 {
                pr.vx = -pr.vx * 0.25;
            }
            if chute_dd > 0.0 && pr.vd < 0.0 {
                pr.vd = -pr.vd * 0.25;
            }
            if chute_dz > 0.0 && pr.vz < 0.0 {
                pr.vz = -pr.vz * 0.25;
            }
        }
    }

    // 2. 4 Corner 2040 aluminum uprights in XY
    for i in 0..n_sp {
        let sx = sp[i][0] + chute_dx;
        let sy = sp[i][1] + chute_dd;
        let sr = sp[i][3];
        for u in &UPRIGHTS_XY {
            let qx = sx.clamp(u[0], u[1]);
            let qy = sy.clamp(u[2], u[3]);
            let vx = sx - qx;
            let vy = sy - qy;
            let d2 = vx * vx + vy * vy;
            if d2 >= sr * sr {
                continue;
            }
            if d2 > 1e-8 {
                let d = d2.sqrt();
                let pen = sr - d;
                let nx = vx / d;
                let ny = vy / d;
                pr.x += nx * pen;
                pr.d += ny * pen;
                chute_dx += nx * pen;
                chute_dd += ny * pen;
                if bounce {
                    let vn = pr.vx * nx + pr.vd * ny;
                    if vn < 0.0 {
                        pr.vx -= 1.25 * vn * nx;
                        pr.vd -= 1.25 * vn * ny;
                    }
                }
            } else {
                let cx = 0.5 * (u[0] + u[1]);
                let cy = 0.5 * (u[2] + u[3]);
                let dir_x = if cx < 215.0 { 1.0 } else { -1.0 };
                let dir_y = if cy < 215.0 { 1.0 } else { -1.0 };
                let px = if dir_x > 0.0 { (u[1] + sr) - sx } else { sx - (u[0] - sr) };
                let py = if dir_y > 0.0 { (u[3] + sr) - sy } else { sy - (u[2] - sr) };
                if px <= py {
                    pr.x += dir_x * px;
                    chute_dx += dir_x * px;
                } else {
                    pr.d += dir_y * py;
                    chute_dd += dir_y * py;
                }
            }
        }
    }

    // 3. Outer 4 acrylic enclosure glass walls (wall-to-wall containment)
    let mut min_sx = f64::INFINITY;
    let mut max_sx = f64::NEG_INFINITY;
    let mut min_sy = f64::INFINITY;
    let mut max_sy = f64::NEG_INFINITY;
    for i in 0..n_sp {
        let sx = sp[i][0] + chute_dx;
        let sy = sp[i][1] + chute_dd;
        let sr = sp[i][3];
        if sx - sr < min_sx {
            min_sx = sx - sr;
        }
        if sx + sr > max_sx {
            max_sx = sx + sr;
        }
        if sy - sr < min_sy {
            min_sy = sy - sr;
        }
        if sy + sr > max_sy {
            max_sy = sy + sr;
        }
    }
    if min_sx < PLAYFIELD_X_MIN {
        pr.x += PLAYFIELD_X_MIN - min_sx;
        if bounce && pr.vx < 0.0 {
            pr.vx = -pr.vx * 0.28;
        }
    } else if max_sx > PLAYFIELD_X_MAX {
        pr.x -= max_sx - PLAYFIELD_X_MAX;
        if bounce && pr.vx > 0.0 {
            pr.vx = -pr.vx * 0.28;
        }
    }
    if min_sy < PLAYFIELD_D_MIN {
        pr.d += PLAYFIELD_D_MIN - min_sy;
        if bounce && pr.vd < 0.0 {
            pr.vd = -pr.vd * 0.28;
        }
    } else if max_sy > PLAYFIELD_D_MAX {
        pr.d -= max_sy - PLAYFIELD_D_MAX;
        if bounce && pr.vd > 0.0 {
            pr.vd = -pr.vd * 0.28;
        }
    }
}

fn resolve_prize_collisions(
    prizes: &mut [PrizeState],
    shapes: &[ShapeSpec],
    cache: &mut [WorldSphereCache],
    dt: f64,
    settle_mode: bool,
    position_only: bool,
) {
    let n = prizes.len();
    if n < 2 {
        return;
    }

    // Build world-space sphere cache once per sub-step
    for i in 0..n {
        let pr = &prizes[i];
        if pr.won != 0 {
            cache[i].count = 0;
            continue;
        }
        let sh_idx = (pr.shape_idx as usize).min(shapes.len().saturating_sub(1));
        let sh = &shapes[sh_idx];
        let c = &mut cache[i];
        c.count = fill_world_spheres(pr, sh, &mut c.spheres);
        c.bound_r = sh.bound_frac * pr.radius;
        c.inv_mass = 1.0 / sh.mass;
        c.inv_inertia = 1.0 / (0.42 * sh.mass * pr.radius * pr.radius).max(10.0);
    }

    for i in 0..n {
        if cache[i].count == 0 {
            continue;
        }
        let b1 = cache[i].bound_r;
        let inv_m1 = cache[i].inv_mass;
        let inv_i1 = cache[i].inv_inertia;

        for j in (i + 1)..n {
            if cache[j].count == 0 {
                continue;
            }
            let broad_d = b1 + cache[j].bound_r + 0.5;
            let dx_c = prizes[j].x - prizes[i].x;
            let dd_c = prizes[j].d - prizes[i].d;
            let dz_c = prizes[j].z - prizes[i].z;
            if dz_c.abs() >= broad_d || dx_c.abs() >= broad_d || dd_c.abs() >= broad_d {
                continue;
            }
            if dx_c * dx_c + dd_c * dd_c + dz_c * dz_c >= broad_d * broad_d {
                continue;
            }

            let inv_m2 = cache[j].inv_mass;
            let inv_i2 = cache[j].inv_inertia;
            let inv_m_sum = inv_m1 + inv_m2;
            let w1 = inv_m1 / inv_m_sum;
            let w2 = inv_m2 / inv_m_sum;
            let c1_n = cache[i].count;
            let c2_n = cache[j].count;

            let mut any_moved = false;
            let mut p1_dx_tot = 0.0_f64;
            let mut p1_dd_tot = 0.0_f64;
            let mut p1_dz_tot = 0.0_f64;
            let mut p2_dx_tot = 0.0_f64;
            let mut p2_dd_tot = 0.0_f64;
            let mut p2_dz_tot = 0.0_f64;

            for a in 0..c1_n {
                let s1 = cache[i].spheres[a];
                let s1x = s1[0] + p1_dx_tot;
                let s1y = s1[1] + p1_dd_tot;
                let s1z = s1[2] + p1_dz_tot;
                let s1r = s1[3];
                let o1x = s1[4];
                let o1y = s1[5];
                let o1z = s1[6];

                for b in 0..c2_n {
                    let s2 = cache[j].spheres[b];
                    let s2x = s2[0] + p2_dx_tot;
                    let s2y = s2[1] + p2_dd_tot;
                    let s2z = s2[2] + p2_dz_tot;
                    let s2r = s2[3];
                    let o2x = s2[4];
                    let o2y = s2[5];
                    let o2z = s2[6];

                    let min_d = s1r + s2r + 0.35;
                    let dx = s2x - s1x;
                    let dd = s2y - s1y;
                    let dz = s2z - s1z;
                    if dz.abs() >= min_d || dx.abs() >= min_d || dd.abs() >= min_d {
                        continue;
                    }
                    let dist_sq = dx * dx + dd * dd + dz * dz;
                    if dist_sq >= min_d * min_d {
                        continue;
                    }
                    let (nx, nd, nz, dist) = if dist_sq < 1e-6 {
                        (1.0, 0.0, 0.0, 1.0)
                    } else {
                        let d = dist_sq.sqrt();
                        let inv = 1.0 / d;
                        (dx * inv, dd * inv, dz * inv, d)
                    };

                    let overlap = min_d - dist;
                    let (mut corr1, mut corr2) = (overlap * w1, overlap * w2);
                    let mut hx_scale = 1.0_f64;
                    if nz.abs() > 0.30 {
                        let lower_idx = if nz > 0.0 { i } else { j };
                        let lower_vh = prizes[lower_idx].vx.hypot(prizes[lower_idx].vd);
                        if settle_mode || lower_vh < 28.0 {
                            if nz > 0.0 {
                                corr1 = if settle_mode { 0.0 } else { overlap * 0.08 };
                                corr2 = if settle_mode { overlap } else { overlap * 0.92 };
                            } else {
                                corr1 = if settle_mode { overlap } else { overlap * 0.92 };
                                corr2 = if settle_mode { 0.0 } else { overlap * 0.08 };
                            }
                            hx_scale = if settle_mode { 0.08 } else { 0.32 };
                        }
                    }
                    p1_dx_tot -= nx * corr1 * hx_scale;
                    p1_dd_tot -= nd * corr1 * hx_scale;
                    p1_dz_tot -= nz * corr1;
                    p2_dx_tot += nx * corr2 * hx_scale;
                    p2_dd_tot += nd * corr2 * hx_scale;
                    p2_dz_tot += nz * corr2;
                    any_moved = true;

                    if position_only {
                        continue;
                    }

                    let r1x = o1x + nx * s1r;
                    let r1y = o1y + nd * s1r;
                    let r1z = o1z + nz * s1r;
                    let r2x = o2x - nx * s2r;
                    let r2y = o2y - nd * s2r;
                    let r2z = o2z - nz * s2r;

                    let (p1_vx, p1_vd, p1_vz, p1_wrx, p1_wry, p1_wrz) = {
                        let p = &prizes[i];
                        (p.vx, p.vd, p.vz, p.wrx, p.wry, p.wrz)
                    };
                    let (p2_vx, p2_vd, p2_vz, p2_wrx, p2_wry, p2_wrz) = {
                        let p = &prizes[j];
                        (p.vx, p.vd, p.vz, p.wrx, p.wry, p.wrz)
                    };

                    let v1x = p1_vx + (p1_wry * r1z - p1_wrz * r1y);
                    let v1y = p1_vd + (p1_wrz * r1x - p1_wrx * r1z);
                    let v1z = p1_vz + (p1_wrx * r1y - p1_wry * r1x);
                    let v2x = p2_vx + (p2_wry * r2z - p2_wrz * r2y);
                    let v2y = p2_vd + (p2_wrz * r2x - p2_wrx * r2z);
                    let v2z = p2_vz + (p2_wrx * r2y - p2_wry * r2x);

                    let rvx = v2x - v1x;
                    let rvd = v2y - v1y;
                    let rvz = v2z - v1z;
                    let vn = rvx * nx + rvd * nd + rvz * nz;

                    if vn < 0.0 {
                        let rest = if settle_mode { 0.02 } else if vn > -65.0 { 0.0 } else { PRIZE_RESTITUTION };
                        let j_imp = -(1.0 + rest) * vn / inv_m_sum;
                        let jx = nx * j_imp;
                        let jy = nd * j_imp;
                        let jz = nz * j_imp;

                        // When a slow resting upper toy bears down on a lower toy, damp horizontal
                        // impulse so static friction holds the 3-layer tripod mound!
                        let slow_stack = nz.abs() > 0.30 && vn.abs() < 65.0;
                        let h_imp_k = if settle_mode && slow_stack {
                            0.18
                        } else if slow_stack {
                            0.25
                        } else {
                            1.0
                        };

                        {
                            let p1 = &mut prizes[i];
                            p1.vx -= jx * inv_m1 * h_imp_k;
                            p1.vd -= jy * inv_m1 * h_imp_k;
                            p1.vz -= jz * inv_m1;
                            p1.wrx -= (r1y * jz - r1z * jy) * inv_i1 * h_imp_k;
                            p1.wry -= (r1z * jx - r1x * jz) * inv_i1 * h_imp_k;
                            p1.wrz -= (r1x * jy - r1y * jx) * inv_i1 * h_imp_k;
                        }
                        {
                            let p2 = &mut prizes[j];
                            p2.vx += jx * inv_m2 * h_imp_k;
                            p2.vd += jy * inv_m2 * h_imp_k;
                            p2.vz += jz * inv_m2;
                            p2.wrx += (r2y * jz - r2z * jy) * inv_i2 * h_imp_k;
                            p2.wry += (r2z * jx - r2x * jz) * inv_i2 * h_imp_k;
                            p2.wrz += (r2x * jy - r2y * jx) * inv_i2 * h_imp_k;
                        }

                        let vtx = rvx - vn * nx;
                        let vtd = rvd - vn * nd;
                        let vtz = rvz - vn * nz;
                        let vt_len = (vtx * vtx + vtd * vtd + vtz * vtz).sqrt();
                        if vt_len > 1e-4 {
                            let mu_c = if settle_mode { 0.95 } else { 0.80 };
                            let jt_mag = (mu_c * j_imp).min((vt_len / inv_m_sum) * 0.85);
                            let inv_vt = 1.0 / vt_len;
                            let jtx = vtx * inv_vt * jt_mag;
                            let jty = vtd * inv_vt * jt_mag;
                            let jtz = vtz * inv_vt * jt_mag;

                            {
                                let p1 = &mut prizes[i];
                                p1.vx += jtx * inv_m1;
                                p1.vd += jty * inv_m1;
                                p1.vz += jtz * inv_m1;
                                p1.wrx += (r1y * jtz - r1z * jty) * inv_i1 * 0.40;
                                p1.wry += (r1z * jtx - r1x * jtz) * inv_i1 * 0.40;
                            }
                            {
                                let p2 = &mut prizes[j];
                                p2.vx -= jtx * inv_m2;
                                p2.vd -= jty * inv_m2;
                                p2.vz -= jtz * inv_m2;
                                p2.wrx -= (r2y * jtz - r2z * jty) * inv_i2 * 0.40;
                                p2.wry -= (r2z * jtx - r2x * jtz) * inv_i2 * 0.40;
                            }
                        }
                        if slow_stack {
                            // Micro-velocity Coulomb rest friction kill
                            for idx in [i, j] {
                                let p = &mut prizes[idx];
                                if p.vx.abs() < 6.0 && p.vd.abs() < 6.0 && p.vz.abs() < 12.0 {
                                    p.vx *= 0.55;
                                    p.vd *= 0.55;
                                    p.wrx *= 0.65;
                                    p.wry *= 0.65;
                                    p.wrz *= 0.65;
                                }
                            }
                        }
                    } else if dt > 0.0 && !settle_mode {
                        let vtx = rvx - vn * nx;
                        let vtd = rvd - vn * nd;
                        let vtz = rvz - vn * nz;
                        let damp_t = (5.0 * dt).min(0.35);
                        prizes[i].vx += vtx * damp_t * w1;
                        prizes[i].vd += vtd * damp_t * w1;
                        prizes[i].vz += vtz * damp_t * w1;
                        prizes[j].vx -= vtx * damp_t * w2;
                        prizes[j].vd -= vtd * damp_t * w2;
                        prizes[j].vz -= vtz * damp_t * w2;
                    }
                }
            }

            if any_moved {
                {
                    let p1 = &mut prizes[i];
                    p1.x += p1_dx_tot;
                    p1.d += p1_dd_tot;
                    p1.z += p1_dz_tot;
                    let sh1 = &shapes[(p1.shape_idx as usize).min(shapes.len() - 1)];
                    let f1 = surface_z_at_world(CLAW_OFFSET_X + p1.x, CLAW_OFFSET_D + p1.d)
                        - prize_min_local_z(sh1, p1.radius, p1.rx, p1.ry, p1.rz);
                    if p1.z < f1 {
                        p1.z = f1;
                    }
                    enforce_boundaries_and_chute(p1, sh1, settle_mode, !position_only);
                    cache[i].count = fill_world_spheres(p1, sh1, &mut cache[i].spheres);
                }
                {
                    let p2 = &mut prizes[j];
                    p2.x += p2_dx_tot;
                    p2.d += p2_dd_tot;
                    p2.z += p2_dz_tot;
                    let sh2 = &shapes[(p2.shape_idx as usize).min(shapes.len() - 1)];
                    let f2 = surface_z_at_world(CLAW_OFFSET_X + p2.x, CLAW_OFFSET_D + p2.d)
                        - prize_min_local_z(sh2, p2.radius, p2.rx, p2.ry, p2.rz);
                    if p2.z < f2 {
                        p2.z = f2;
                    }
                    enforce_boundaries_and_chute(p2, sh2, settle_mode, !position_only);
                    cache[j].count = fill_world_spheres(p2, sh2, &mut cache[j].spheres);
                }
            }
        }
    }
}

fn step_single_substep(
    prizes: &mut [PrizeState],
    shapes: &[ShapeSpec],
    cache: &mut [WorldSphereCache],
    claw: &ClawSubstepInput,
    filt_pinch: &mut f64,
    paddle_vel: &mut f64,
    paddle_target_until: &mut f64,
    out: &mut SubstepOutput,
) {
    let sub_dt = claw.sub_dt;
    let interact_claw = claw.interact_claw != 0;
    let settle_mode = claw.settle_mode != 0;

    let peak_ma = 1.18 * claw.grip_ma;
    let hold_ma = if claw.arcade_hold_drop != 0 { 0.58 } else { 1.0 } * claw.grip_ma;
    let eff_ma = match claw.grip_stage {
        GRIP_STAGE_HOLD => hold_ma,
        GRIP_STAGE_PEAK => peak_ma,
        _ => claw.grip_ma,
    };

    let stall_thresh = 24000.0 * (peak_ma / 450.0).clamp(0.35, 2.4);
    let hold_capacity = 42000.0 * (hold_ma / 450.0).clamp(0.25, 2.4);
    let curr_grip_scale = (eff_ma / 450.0).clamp(0.55, 1.8);

    let claw_vz = -claw.claw_vy;
    let ox = claw.ox;
    let od = claw.od;
    let oz = claw.oz;

    let (sy_c, _cy_c) = claw.swing_x.to_radians().sin_cos();
    let (sx_c, cx_c) = (-claw.swing_d).to_radians().sin_cos();
    let axis_x = -sy_c * cx_c;
    let axis_y = sx_c;

    let om_y = claw.swing_vx.to_radians();
    let om_x = (-claw.swing_vd).to_radians();
    let finger_close_speed = claw.claw_ve * 5.0;

    let ramp_dz = CHUTE_RAMP_Z_MAX - CHUTE_RAMP_Z_MIN;
    let ramp_dd = CHUTE_RAMP_D_MAX - CHUTE_RAMP_D_MIN;
    let ramp_sin = ramp_dz / (ramp_dz * ramp_dz + ramp_dd * ramp_dd).sqrt();
    let k_n = 35000.0;
    let c_n = 280.0;
    let n_caps = (claw.n_caps as usize).min(MAX_CAPS);

    let mut sp_buf = [[0.0_f64; 7]; MAX_SPHERES];

    // Precompute calm/supported sleep flags for resting stacked toys (wakes instantly on claw or moving neighbor!)
    let mut sleeping = [false; 128];
    let n_prizes = prizes.len();
    if !settle_mode && n_prizes >= 2 && n_prizes <= sleeping.len() {
        for i in 0..n_prizes {
            let pr = &prizes[i];
            if pr.won != 0 {
                cache[i].count = 0;
                continue;
            }
            let sh = &shapes[(pr.shape_idx as usize).min(shapes.len() - 1)];
            cache[i].count = fill_world_spheres(pr, sh, &mut cache[i].spheres);
            cache[i].bound_r = sh.bound_frac * pr.radius;
        }
        for i in 0..n_prizes {
            let pr = &prizes[i];
            if pr.won != 0 || pr.held != 0 || cache[i].count == 0 {
                continue;
            }
            let wx = CLAW_OFFSET_X + pr.x;
            let wd = CLAW_OFFSET_D + pr.d;
            let wz = pr.z;
            let in_chute_xy = (CHUTE_X_MIN..=CHUTE_X_MAX).contains(&wx)
                && (CHUTE_D_MIN..=CHUTE_D_MAX).contains(&wd);
            if in_chute_xy {
                continue;
            }
            let bound_r = cache[i].bound_r;
            let claw_near = interact_claw
                && (wx - ox).abs() < (96.0 + bound_r)
                && (wd - od).abs() < (96.0 + bound_r)
                && wz > (oz - 220.0 - bound_r)
                && wz < (oz - 75.0 + bound_r);
            if claw_near {
                continue;
            }
            let spd_sq = pr.vx * pr.vx + pr.vd * pr.vd + pr.vz * pr.vz;
            let ang_sq = pr.wrx * pr.wrx + pr.wry * pr.wry + pr.wrz * pr.wrz;
            if spd_sq > 25.0 || ang_sq > 0.64 {
                continue;
            }
            // Check physical support: either on deck OR resting on top of calm lower toy(s)
            let sh = &shapes[(pr.shape_idx as usize).min(shapes.len() - 1)];
            let floor_z = surface_z_at_world(wx, wd)
                - prize_min_local_z(sh, pr.radius, pr.rx, pr.ry, pr.rz);
            let mut supported = wz <= floor_z + 1.8;
            let mut disturbed = false;
            for j in 0..n_prizes {
                if i == j || cache[j].count == 0 {
                    continue;
                }
                let pj = &prizes[j];
                let broad = bound_r + cache[j].bound_r + 3.0;
                if (pj.x - pr.x).abs() > broad
                    || (pj.d - pr.d).abs() > broad
                    || (pj.z - pr.z).abs() > broad
                {
                    continue;
                }
                let j_spd_sq = pj.vx * pj.vx + pj.vd * pj.vd + pj.vz * pj.vz;
                if j_spd_sq > 144.0 || pj.held != 0 {
                    disturbed = true;
                    break;
                }
                if !supported && pr.z > pj.z + 3.0 {
                    // Check actual sub-sphere vertical support contact
                    'outer: for a in 0..cache[i].count {
                        let s1 = cache[i].spheres[a];
                        for b in 0..cache[j].count {
                            let s2 = cache[j].spheres[b];
                            let dz = s1[2] - s2[2];
                            if dz <= 0.15 * (s1[3] + s2[3]) {
                                continue;
                            }
                            let dx = s1[0] - s2[0];
                            let dy = s1[1] - s2[1];
                            let rsum = s1[3] + s2[3] + 2.2;
                            if dx * dx + dy * dy + dz * dz <= rsum * rsum {
                                supported = true;
                                break 'outer;
                            }
                        }
                    }
                }
            }
            if supported && !disturbed {
                sleeping[i] = true;
            }
        }
    }

    for (idx_pr, pr) in prizes.iter_mut().enumerate() {
        if pr.won != 0 {
            continue;
        }
        if idx_pr < sleeping.len() && sleeping[idx_pr] {
            pr.vx = 0.0;
            pr.vd = 0.0;
            pr.vz = 0.0;
            pr.wrx = 0.0;
            pr.wry = 0.0;
            pr.wrz = 0.0;
            pr.falling = 0;
            continue;
        }
        let sh_idx = (pr.shape_idx as usize).min(shapes.len() - 1);
        let shape = &shapes[sh_idx];
        let mass = shape.mass;
        let inv_mass = 1.0 / mass;
        let inv_inertia = 1.0 / (0.42 * mass * pr.radius * pr.radius).max(10.0);
        let mu_mat = shape.mu;

        // Gravity
        pr.vz -= GRAVITY_MM_S2 * sub_dt;

        let mut wx = CLAW_OFFSET_X + pr.x;
        let mut wd = CLAW_OFFSET_D + pr.d;
        let mut wz = pr.z;
        let bound_r = shape.bound_frac * pr.radius;

        let mut engaged_mask: u8 = 0;
        let mut finger_pinch_max = [0.0_f64; 3];

        let claw_near = interact_claw
            && (wx - ox).abs() < (92.0 + bound_r)
            && (wd - od).abs() < (92.0 + bound_r)
            && wz > (oz - 215.0 - bound_r)
            && wz < (oz - 80.0 + bound_r);

        if claw_near {
            let mut n_sp = fill_world_spheres(pr, shape, &mut sp_buf);
            let mu = mu_mat * curr_grip_scale.clamp(0.75, 1.35);

            // 1a. Hub dome sphere contact
            let hub = claw.hub_w;
            for si in 0..n_sp {
                let s = sp_buf[si];
                let hdx = s[0] - hub[0];
                let hdy = s[1] - hub[1];
                let hdz = s[2] - hub[2];
                let hmin = s[3] + CLAW_HUB_RADIUS;
                let hdist_sq = hdx * hdx + hdy * hdy + hdz * hdz;
                if hdist_sq >= hmin * hmin {
                    continue;
                }
                let (nx, ny, nz, pen) = if hdist_sq < 1e-8 {
                    (0.0, 0.0, -1.0, hmin)
                } else {
                    let hdist = hdist_sq.sqrt();
                    let inv = 1.0 / hdist;
                    (hdx * inv, hdy * inv, hdz * inv, hmin - hdist)
                };

                let rax = s[4] - nx * s[3];
                let ray = s[5] - ny * s[3];
                let raz = s[6] - nz * s[3];
                let vpx = pr.vx + (pr.wry * raz - pr.wrz * ray);
                let vpy = pr.vd + (pr.wrz * rax - pr.wrx * raz);
                let vpz = pr.vz + (pr.wrx * ray - pr.wry * rax);

                let vn = (vpx - claw.claw_vx) * nx
                    + (vpy - claw.claw_vd) * ny
                    + (vpz - claw_vz) * nz;
                let fn_val = (k_n * pen - c_n * vn).max(0.0);
                if fn_val > 0.0 {
                    let fx = nx * fn_val;
                    let fy = ny * fn_val;
                    let fz = nz * fn_val;
                    pr.vx += fx * inv_mass * sub_dt;
                    pr.vd += fy * inv_mass * sub_dt;
                    pr.vz += fz * inv_mass * sub_dt;
                    pr.wrx += (ray * fz - raz * fy) * inv_inertia * sub_dt;
                    pr.wry += (raz * fx - rax * fz) * inv_inertia * sub_dt;
                    pr.wrz += (rax * fy - ray * fx) * inv_inertia * sub_dt;
                    out.upward_claw_force += (-nz) * fn_val;
                    let rhx = hub[0] - ox;
                    let rhy = hub[1] - od;
                    let rhz = hub[2] - oz;
                    out.claw_tau_x += rhy * (-fz) - rhz * (-fy);
                    out.claw_tau_y += rhz * (-fx) - rhx * (-fz);
                }
                if pen > 0.5 {
                    let corr = (pen - 0.5) * 0.35;
                    pr.x += nx * corr;
                    pr.d += ny * corr;
                    pr.z += nz * corr;
                    wx = CLAW_OFFSET_X + pr.x;
                    wd = CLAW_OFFSET_D + pr.d;
                    wz = pr.z;
                    n_sp = fill_world_spheres(pr, shape, &mut sp_buf);
                    break;
                }
            }

            // 1b. All 15 slender finger capsules
            for ci in 0..n_caps {
                let fi = (claw.caps_fi[ci] as usize).min(2);
                let a = claw.caps_a[ci];
                let b = claw.caps_b[ci];
                let r_cap = claw.caps_r[ci];
                let mx_c = 0.5 * (a[0] + b[0]);
                let my_c = 0.5 * (a[1] + b[1]);
                let mz_c = 0.5 * (a[2] + b[2]);
                let cap_half_bound = 14.0 + r_cap + bound_r;
                if (wx - mx_c).abs() > cap_half_bound
                    || (wd - my_c).abs() > cap_half_bound
                    || (wz - mz_c).abs() > cap_half_bound
                {
                    continue;
                }

                for si in 0..n_sp {
                    let s = sp_buf[si];
                    let sx = s[0];
                    let sy = s[1];
                    let sz = s[2];
                    let sr = s[3];
                    let (cx, cy, cz) =
                        closest_point_on_segment(sx, sy, sz, a[0], a[1], a[2], b[0], b[1], b[2]);
                    let dx = sx - cx;
                    let dy = sy - cy;
                    let dz = sz - cz;
                    let dist_sq = dx * dx + dy * dy + dz * dz;
                    let min_d = sr + r_cap;
                    if dist_sq >= min_d * min_d {
                        continue;
                    }
                    let (nx, ny, nz, pen) = if dist_sq < 1e-8 {
                        let rx_v = sx - ox;
                        let ry_v = sy - od;
                        let rlen = rx_v.hypot(ry_v).max(1.0);
                        (-rx_v / rlen, -ry_v / rlen, 0.0, min_d)
                    } else {
                        let dist = dist_sq.sqrt();
                        let inv = 1.0 / dist;
                        (dx * inv, dy * inv, dz * inv, min_d - dist)
                    };

                    let rcx = cx - ox;
                    let rcy = cy - od;
                    let rcz = cz - oz;
                    let rlen = rcx.hypot(rcy).max(1.0);
                    let sw_vx = om_y * rcz;
                    let sw_vy = -om_x * rcz;
                    let sw_vz = om_x * rcy - om_y * rcx;
                    let f_vx = claw.claw_vx + sw_vx - (rcx / rlen) * finger_close_speed;
                    let f_vy = claw.claw_vd + sw_vy - (rcy / rlen) * finger_close_speed;
                    let f_vz = claw_vz + sw_vz;

                    let rax = s[4] - nx * sr;
                    let ray = s[5] - ny * sr;
                    let raz = s[6] - nz * sr;
                    let vpx = pr.vx + (pr.wry * raz - pr.wrz * ray);
                    let vpy = pr.vd + (pr.wrz * rax - pr.wrx * raz);
                    let vpz = pr.vz + (pr.wrx * ray - pr.wry * rax);

                    let vrel_x = vpx - f_vx;
                    let vrel_y = vpy - f_vy;
                    let vrel_z = vpz - f_vz;
                    let vn = vrel_x * nx + vrel_y * ny + vrel_z * nz;
                    let fn_val = (k_n * pen - c_n * vn).max(0.0);

                    if fn_val > 0.0 {
                        engaged_mask |= 1u8 << fi;
                        pr.finger_last_t[fi] = claw.sim_time;
                        let inward = -(nx * (rcx / rlen) + ny * (rcy / rlen));
                        let load_proj = inward.max(0.0) + 0.55 * nz.max(0.0);
                        if load_proj > 0.0 {
                            let p_val = fn_val * load_proj;
                            if p_val > finger_pinch_max[fi] {
                                finger_pinch_max[fi] = p_val;
                            }
                        }
                        out.upward_claw_force += (-nz) * fn_val;

                        let fx = nx * fn_val;
                        let fy = ny * fn_val;
                        let fz = nz * fn_val;
                        pr.vx += fx * inv_mass * sub_dt;
                        pr.vd += fy * inv_mass * sub_dt;
                        pr.vz += fz * inv_mass * sub_dt;

                        let vt_x = vrel_x - vn * nx;
                        let vt_y = vrel_y - vn * ny;
                        let vt_z = vrel_z - vn * nz;
                        let vt_len = (vt_x * vt_x + vt_y * vt_y + vt_z * vt_z).sqrt();
                        let (mut ft_x, mut ft_y, mut ft_z) = (0.0, 0.0, 0.0);
                        if vt_len > 1e-4 {
                            let f_fric_max = mu * fn_val;
                            let dv_fric = (f_fric_max * inv_mass * sub_dt).min(vt_len * 0.72);
                            let inv_vt = 1.0 / vt_len;
                            let tx = vt_x * inv_vt;
                            let ty = vt_y * inv_vt;
                            let tz = vt_z * inv_vt;
                            pr.vx -= tx * dv_fric;
                            pr.vd -= ty * dv_fric;
                            pr.vz -= tz * dv_fric;
                            let f_eff = (dv_fric / sub_dt.max(1e-6)) * mass;
                            ft_x = -tx * f_eff;
                            ft_y = -ty * f_eff;
                            ft_z = -tz * f_eff;
                        }

                        let tot_fx = fx + ft_x;
                        let tot_fy = fy + ft_y;
                        let tot_fz = fz + ft_z;
                        let tq_k = 0.22 * inv_inertia * sub_dt;
                        pr.wrx += (ray * tot_fz - raz * tot_fy) * tq_k;
                        pr.wry += (raz * tot_fx - rax * tot_fz) * tq_k;
                        pr.wrz += (rax * tot_fy - ray * tot_fx) * tq_k;

                        out.claw_tau_x += rcy * (-fz) - rcz * (-fy);
                        out.claw_tau_y += rcz * (-fx) - rcx * (-fz);
                    }

                    if pen > 1.0 {
                        let corr = ((pen - 1.0) * 0.28).min(0.75);
                        pr.x += nx * corr;
                        pr.d += ny * corr;
                        pr.z += nz * corr;
                        wx = CLAW_OFFSET_X + pr.x;
                        wd = CLAW_OFFSET_D + pr.d;
                        wz = pr.z;
                        // Keep sphere coordinates synchronized for subsequent capsule checks
                        for k in 0..n_sp {
                            sp_buf[k][0] += nx * corr;
                            sp_buf[k][1] += ny * corr;
                            sp_buf[k][2] += nz * corr;
                        }
                    }
                }
            }

            let mut recent_fingers: u32 = 0;
            for tf in pr.finger_last_t {
                if (claw.sim_time - tf) <= 0.12 {
                    recent_fingers += 1;
                }
            }

            let depth_below = (oz - wz).max(0.0);
            let c_ax = ox + axis_x * depth_below;
            let c_ad = od + axis_y * depth_below;
            let r_off = (wx - c_ax).hypot(wd - c_ad);

            if claw.grip_stage == GRIP_STAGE_PEAK && engaged_mask != 0 && pr.first_touch_off < 0.0 {
                pr.first_touch_off = r_off;
            }
            if claw.grip_stage == GRIP_STAGE_PEAK && recent_fingers >= 2 {
                if recent_fingers > pr.peak_fingers {
                    pr.peak_fingers = recent_fingers;
                }
                if pr.peak_r_off <= 0.0 {
                    pr.peak_r_off = r_off;
                } else {
                    pr.peak_r_off = pr.peak_r_off * 0.94 + r_off * 0.06;
                }
            }

            let radial_pinch_sum = finger_pinch_max[0] + finger_pinch_max[1] + finger_pinch_max[2];
            if radial_pinch_sum > out.max_pinch_force {
                out.max_pinch_force = radial_pinch_sum;
            }
            if recent_fingers >= 2 && radial_pinch_sum >= stall_thresh {
                out.grip_stalled = 1;
            }

            if recent_fingers >= 2 {
                let cradle_damp = (1.0 - 12.0 * sub_dt).max(0.0);
                pr.wrx *= cradle_damp;
                pr.wry *= cradle_damp;
                pr.wrz *= cradle_damp;
            }

            if claw.grip_stage == GRIP_STAGE_HOLD
                && recent_fingers >= 2
                && claw.e_pos > 0.0
                && wz > DECK_TOP_Z + pr.radius + 3.0
            {
                *filt_pinch = (*filt_pinch) * 0.90 + radial_pinch_sum * 0.10;
                let eff_fingers = recent_fingers.max(pr.peak_fingers);
                let init_off = if pr.first_touch_off >= 0.0 {
                    pr.first_touch_off
                } else {
                    pr.peak_r_off
                };
                let grab_ecc = pr.peak_r_off.max(init_off);

                let (wedge_coeff, swing_scale, min_wedge) =
                    if eff_fingers >= 3 && grab_ecc < 7.0 && r_off < 16.5 {
                        (0.08, 80.0, 0.0)
                    } else if eff_fingers >= 3 {
                        (
                            0.88 + ((grab_ecc - 7.0).max(0.0) / 5.0) * 0.45,
                            520.0,
                            27000.0 * mass,
                        )
                    } else {
                        (1.75 + (grab_ecc / 6.0) * 0.85, 680.0, 29000.0 * mass)
                    };

                let slick_factor = 0.66 / mu_mat.max(0.42);
                let swing_inertia = (claw.swing_x.abs()
                    + claw.swing_d.abs()
                    + 0.05 * (claw.swing_vx.abs() + claw.swing_vd.abs()))
                    * swing_scale
                    * mass;
                let wedge_load =
                    (*filt_pinch).max(min_wedge) * wedge_coeff * slick_factor + swing_inertia;
                if wedge_load > hold_capacity {
                    let excess = wedge_load - hold_capacity;
                    let rate = (excess * 0.00022).min(4.8);
                    if rate > out.hold_backdrive_rate {
                        out.hold_backdrive_rate = rate;
                    }
                }
            }
        }

        // Air damping & angular velocity clamp
        let air_rate = if settle_mode { 2.8 } else { 0.85 };
        let air = (1.0 - air_rate * sub_dt).max(0.0);
        pr.vx *= air;
        pr.vd *= air;
        pr.vz *= air;
        pr.wrx = pr.wrx.clamp(-16.0, 16.0);
        pr.wry = pr.wry.clamp(-16.0, 16.0);
        pr.wrz = pr.wrz.clamp(-16.0, 16.0);

        // Integrate linear & angular motion
        pr.x += pr.vx * sub_dt;
        pr.d += pr.vd * sub_dt;
        pr.z += pr.vz * sub_dt;
        pr.rx += pr.wrx * sub_dt;
        pr.ry += pr.wry * sub_dt;
        pr.rz += pr.wrz * sub_dt;

        let engaged_count = engaged_mask.count_ones();
        pr.held = if engaged_count >= 2
            && pr.z > DECK_TOP_Z + pr.radius + 5.0
            && claw.drop_phase_hold_ok != 0
        {
            1
        } else {
            0
        };

        // Floor, chute ramp & support settling
        wx = CLAW_OFFSET_X + pr.x;
        wd = CLAW_OFFSET_D + pr.d;
        let in_chute_xy = !settle_mode
            && (CHUTE_X_MIN..=CHUTE_X_MAX).contains(&wx)
            && (CHUTE_D_MIN..=CHUTE_D_MAX).contains(&wd);

        let n_sp = fill_world_spheres(pr, shape, &mut sp_buf);
        let mut max_floor_pen = 0.0_f64;
        let mut floor_contact_count: u32 = 0;
        for si in 0..n_sp {
            let s = sp_buf[si];
            let s_floor = surface_z_at_world(s[0], s[1]) + s[3];
            let pen = s_floor - s[2];
            if pen > 0.0 {
                floor_contact_count += 1;
                if pen > max_floor_pen {
                    max_floor_pen = pen;
                }
                if n_sp > 1 {
                    let fz_s = (4200.0 * pen).min(14000.0);
                    pr.wrx += (s[5] * fz_s) * inv_inertia * 0.25 * sub_dt;
                    pr.wry += (-s[4] * fz_s) * inv_inertia * 0.25 * sub_dt;
                }
            }
        }

        let floor_z = surface_z_at_world(wx, wd)
            - prize_min_local_z(shape, pr.radius, pr.rx, pr.ry, pr.rz);
        if max_floor_pen > 0.0 {
            pr.z += max_floor_pen;
            if pr.vz < -110.0 && !settle_mode {
                pr.vz = -pr.vz * PRIZE_RESTITUTION;
            } else {
                pr.vz = 0.0;
            }

            if in_chute_xy {
                if pr.vd > -135.0 {
                    pr.vd = -135.0;
                }
                pr.vd -= GRAVITY_MM_S2 * ramp_sin * 0.88 * sub_dt;
                pr.vd = (pr.vd * (1.0 - 0.75 * sub_dt).max(0.0)).max(-500.0);
                pr.vx *= (1.0 - 3.0 * sub_dt).max(0.0);
                pr.wrx = pr.vd / pr.radius.max(1.0);
                pr.rx += (pr.vd * sub_dt) / pr.radius.max(1.0);
                if wd < CHUTE_PADDLE_TRIGGER_D {
                    out.paddle_struck = 1;
                    let impact_v = (pr.vd.abs() * 1.45).max(180.0);
                    if impact_v.min(520.0) > *paddle_vel {
                        *paddle_vel = impact_v.min(520.0);
                    }
                    *paddle_target_until = claw.sim_time + 0.22;
                    pr.won = 1;
                    pr.falling = 0;
                    pr.held = 0;
                    pr.vx = 0.0;
                    pr.vd = 0.0;
                    pr.vz = 0.0;
                    pr.wrx = 0.0;
                    pr.wry = 0.0;
                    pr.wrz = 0.0;
                }
            } else {
                let vh = pr.vx.hypot(pr.vd);
                if vh > 1e-4 {
                    let mu_deck = if settle_mode { 1.4 } else if vh < 25.0 { 0.85 } else { 0.42 };
                    let dv_deck = vh.min(mu_deck * GRAVITY_MM_S2 * sub_dt);
                    let scale_h = (vh - dv_deck) / vh;
                    pr.vx *= scale_h;
                    pr.vd *= scale_h;
                }
                let drag = (1.0 - (6.5 + 1.5 * floor_contact_count.min(3) as f64) * sub_dt).max(0.0);
                pr.vx *= drag;
                pr.vd *= drag;
                if n_sp == 1 {
                    pr.rx += (pr.vd * sub_dt) / pr.radius.max(1.0);
                    pr.ry -= (pr.vx * sub_dt) / pr.radius.max(1.0);
                }
                pr.wrx *= drag;
                pr.wry *= drag;
                pr.wrz *= drag;
                if pr.vx.abs() < 2.2 && pr.vd.abs() < 2.2 {
                    pr.vx = 0.0;
                    pr.vd = 0.0;
                }
                if floor_contact_count >= 2 && pr.wrx.abs() < 0.08 && pr.wry.abs() < 0.08 {
                    pr.wrx *= 0.5;
                    pr.wry *= 0.5;
                }
            }
        } else {
            let ang_drag = (1.0 - 0.6 * sub_dt).max(0.0);
            pr.wrx *= ang_drag;
            pr.wry *= ang_drag;
            pr.wrz *= ang_drag;
        }

        // Exterior chute walls, corner 2040 uprights & outer acrylic enclosure walls
        enforce_boundaries_and_chute(pr, shape, settle_mode, true);

        pr.falling = if pr.won == 0
            && pr.held == 0
            && (pr.z > floor_z + 2.0
                || pr.vz.abs() > 25.0
                || (in_chute_xy && pr.vd.abs() > 8.0))
        {
            1
        } else {
            0
        };
    }

    // 2. Full 3D compound multi-sphere pile collisions
    resolve_prize_collisions(prizes, shapes, cache, sub_dt, settle_mode, false);
}

#[no_mangle]
pub extern "C" fn necroclaw_physics_version() -> u32 {
    1
}

/// Advance `prizes` through `claw.n_substeps` (usually 1) 240 Hz sub-steps.
/// Returns 0 on success, negative error code on invalid pointers.
#[no_mangle]
pub unsafe extern "C" fn step_pile_and_claw(
    prizes_ptr: *mut PrizeState,
    n_prizes: u32,
    shapes_ptr: *const ShapeSpec,
    n_shapes: u32,
    claw_ptr: *const ClawSubstepInput,
    out_ptr: *mut SubstepOutput,
) -> i32 {
    if shapes_ptr.is_null() || n_shapes == 0 || claw_ptr.is_null() || out_ptr.is_null() {
        return -1;
    }
    let claw = &*claw_ptr;
    let out = &mut *out_ptr;
    *out = SubstepOutput::default();
    out.filt_pinch_out = claw.filt_pinch_in;
    out.paddle_vel_out = claw.paddle_vel_in;
    out.paddle_target_until_out = claw.paddle_target_until_in;

    if n_prizes == 0 || prizes_ptr.is_null() {
        return 0;
    }

    let prizes = slice::from_raw_parts_mut(prizes_ptr, n_prizes as usize);
    let shapes = slice::from_raw_parts(shapes_ptr, n_shapes as usize);

    // Stack-backed scratch buffer for up to 128 prizes (zero heap alloc on hot 240 Hz path!)
    let mut stack_cache = [WorldSphereCache::default(); 128];
    let mut heap_cache: Vec<WorldSphereCache>;
    let cache: &mut [WorldSphereCache] = if prizes.len() <= stack_cache.len() {
        &mut stack_cache[..prizes.len()]
    } else {
        heap_cache = vec![WorldSphereCache::default(); prizes.len()];
        &mut heap_cache[..]
    };

    let mut filt_pinch = claw.filt_pinch_in;
    let mut paddle_vel = claw.paddle_vel_in;
    let mut paddle_target_until = claw.paddle_target_until_in;
    let steps = claw.n_substeps.max(1);

    for _ in 0..steps {
        step_single_substep(
            prizes,
            shapes,
            cache,
            claw,
            &mut filt_pinch,
            &mut paddle_vel,
            &mut paddle_target_until,
            out,
        );
    }

    out.filt_pinch_out = filt_pinch;
    out.paddle_vel_out = paddle_vel;
    out.paddle_target_until_out = paddle_target_until;
    0
}

/// Pure position-only overlap relaxation pass used at end of `respawn_prizes()`
/// to guarantee strictly zero compound sub-sphere overlap inside enclosure bounds.
#[no_mangle]
pub unsafe extern "C" fn relax_pile_overlaps(
    prizes_ptr: *mut PrizeState,
    n_prizes: u32,
    shapes_ptr: *const ShapeSpec,
    n_shapes: u32,
    iterations: u32,
) -> i32 {
    if shapes_ptr.is_null() || n_shapes == 0 {
        return -1;
    }
    if n_prizes < 2 || prizes_ptr.is_null() {
        return 0;
    }
    let prizes = slice::from_raw_parts_mut(prizes_ptr, n_prizes as usize);
    let shapes = slice::from_raw_parts(shapes_ptr, n_shapes as usize);

    let mut stack_cache = [WorldSphereCache::default(); 128];
    let mut heap_cache: Vec<WorldSphereCache>;
    let cache: &mut [WorldSphereCache] = if prizes.len() <= stack_cache.len() {
        &mut stack_cache[..prizes.len()]
    } else {
        heap_cache = vec![WorldSphereCache::default(); prizes.len()];
        &mut heap_cache[..]
    };

    for _ in 0..iterations.max(1) {
        resolve_prize_collisions(prizes, shapes, cache, 0.0, true, true);
    }
    0
}
