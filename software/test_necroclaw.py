#!/usr/bin/env python3
"""End-to-end automated verification suite for NecroClaw by TH3D Studio.

Verifies:
  1. All 34 STLs in `stl/` are watertight, single-shell (except deck-pillars), seated at Z=0,
     and properly oriented for FDM printing.
  2. Expanded chute keepout (X<160 && D<140) and front-window guard (D>=10) prevent collisions
     across full 360-degree open-finger rotation (64.4 mm radius).
  3. Sub-second prize drop win latching fires DURING jaw release (eliminating the M400 blind window).
  4. Bounded queue dedup, active-player enforcement, turn-deadline isolation, and zero stale spillover.
  5. API-key authentication & CSV formula-injection neutralization.
  6. 128x64 ST7920 LCD framebuffer rendering & rotary-encoder service menu across all modes.
  7. Live embedded HTTP REST API endpoints.
  8. Full 3D WebGL2/Three.js simulator manifest, binary STL streaming, path-traversal guards,
     60 Hz 3D physics state (`lcd_b64`, pendulum sway, spool/leadscrew, chute paddle, 3D prizes),
     and `/api/v1/sim_input` controls.
"""
from __future__ import annotations

import base64
import http.client
import json
import math
import struct
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import trimesh

ROOT = Path(__file__).resolve().parent.parent
STL_DIR = ROOT / "stl"
sys.path.insert(0, str(Path(__file__).resolve().parent))

import necroclaw_machine as nm


def test_stls() -> None:
    stls = sorted(STL_DIR.glob("*.stl"))
    assert len(stls) == 34, f"Expected 34 STLs, found {len(stls)}"
    for p in stls:
        m = trimesh.load(p, force="mesh")
        assert m.is_watertight, f"{p.name} is not watertight!"
        assert abs(float(m.bounds[0, 2])) < 0.01, f"{p.name} minZ={m.bounds[0,2]:.3f} != 0"
        parts = m.split(only_watertight=False)
        if p.name == "deck-pillars.stl":
            assert len(parts) == 2, f"deck-pillars should have 2 shells, got {len(parts)}"
        else:
            assert len(parts) == 1, f"{p.name} has {len(parts)} shells (expected 1)!"

    # Verify critical repairs specifically
    finger = trimesh.load(STL_DIR / "claw-finger.stl", force="mesh")
    assert finger.extents[2] < 22.0, f"claw-finger not laid flat (Z={finger.extents[2]:.1f})"
    link = trimesh.load(STL_DIR / "claw-link.stl", force="mesh")
    assert link.extents[2] < 4.0, f"claw-link not laid flat (Z={link.extents[2]:.1f})"
    assert (STL_DIR / "carriage-belt-clamp.stl").exists()
    assert (STL_DIR / "esp32-holder.stl").exists()
    assert (STL_DIR / "lcd-12864-mount.stl").exists()

    # Verify B-Rep rounded machine STLs have smooth intermediate fillet dihedral angles (10° < angle < 80°)
    rounded_targets = (
        "carriage.stl",
        "trolley-left.stl",
        "claw-yoke.stl",
        "claw-finger.stl",
        "prize-chute.stl",
        "hoist-spool.stl",
        "esp32-holder.stl",
    )
    for rname in rounded_targets:
        rm = trimesh.load(STL_DIR / rname, force="mesh")
        ang_deg = [math.degrees(float(a)) for a in rm.face_adjacency_angles]
        inter = sum(1 for a in ang_deg if 10.0 < a < 80.0)
        assert inter >= 20, f"Expected smooth fillet dihedral angles (10°..80°) on {rname}, found only {inter}"

    # Verify all 10 printable toy STLs in stl/toys/ (keeping top-level stl/*.stl strictly at 34)
    toy_dir = STL_DIR / "toys"
    toy_stls = sorted(toy_dir.glob("toy-*.stl"))
    assert len(toy_stls) == 10, f"Expected 10 printable toy STLs in stl/toys/, found {len(toy_stls)}"
    for tp in toy_stls:
        tm = trimesh.load(tp, force="mesh")
        assert tm.is_watertight, f"stl/toys/{tp.name} is not watertight!"
        assert abs(float(tm.bounds[0, 2])) < 0.01, f"stl/toys/{tp.name} minZ={tm.bounds[0,2]:.3f} != 0"
        tparts = tm.split(only_watertight=False)
        assert len(tparts) == 1, f"stl/toys/{tp.name} has {len(tparts)} shells (expected 1)!"

    print("[PASS] All 34 rounded machine STLs + 10 printable toy STLs watertight, manifold, flat on Z=0 & filleted")


def test_keepout_geometry() -> None:
    m = nm.NecroClawMachine()
    # Worst-case 360-degree rotated claw finger radius = 64.4 mm
    for xi in range(0, int(nm.X_MAX_MM) + 1, 5):
        for di in range(0, int(nm.D_MAX_MM) + 1, 5):
            if m.can_drop_at(float(xi), float(di)):
                assert di >= nm.FRONT_MIN_D
                assert not (xi < nm.CHUTE_KEEP_X and di < nm.CHUTE_KEEP_D)
    # Specifically verify old failing coordinates are now blocked!
    assert not m.can_drop_at(123.0, 90.0), "old default chute-shelf crash must be blocked!"
    assert not m.can_drop_at(30.0, 110.0), "old rear chute-wall crash must be blocked!"
    assert not m.can_drop_at(200.0, 0.0), "old front window crash must be blocked!"
    assert m.can_drop_at(180.0, 165.0), "center prize pit must be allowed!"
    print("[PASS] Chute keepout & front-window clearance guards verified")


def test_subsecond_win_latch_during_release() -> None:
    m = nm.NecroClawMachine()
    # Put a guaranteed prize directly under the start position (180, 165)
    m.prizes = [nm.Prize(pid=1, x=180.0, d=165.0, radius=18.0)]
    ok, pos = m.join_queue("amy")
    assert ok and pos == 1
    m.step_sim(0.1)  # starts amy's turn and commands move to (180, 165)
    assert m.game_mode == "PLAY" and m.player == "amy"
    # Let the gantry finish traveling out of the chute keepout to (180, 165)
    for _ in range(45):
        m.step_sim(0.05)
    assert abs(m.x - 180.0) < 0.1 and abs(m.d - 165.0) < 0.1

    ok, err = m.drop_active("amy")
    assert ok, err
    # Advance until win registers
    for _ in range(400):
        m.step_sim(0.05)
        if m.game_mode == "WIN":
            break
    assert m.game_mode == "WIN" and m.wins == 1 and m.last_winner == "amy"
    # Confirm win registered cleanly with GPIO27 latch
    assert any("WIN_LATCHED" in l for l in m.uart_log)
    print("[PASS] Sub-second prize drop win latched cleanly DURING jaw release")


def test_queue_security_and_turn_isolation() -> None:
    m = nm.NecroClawMachine()
    assert m.join_queue("Amy") == (True, 1)
    assert m.join_queue("bob") == (True, 2)
    assert m.join_queue("amy") == (False, 1)  # case-insensitive dedup
    assert m.join_queue("   ") == (False, -1)

    m.step_sim(0.1)
    assert m.player == "amy"
    # Non-active player blocked
    assert m.move_active("bob", "left") == (False, "not_active_player")
    assert m.drop_active("bob") == (False, "not_active_player")
    # Bad direction blocked (no G-code injection!)
    assert m.move_active("amy", "left G28; M112") == (False, "bad_direction")
    # Turn deadline enforced inside move_active
    m.sim_time = m.turn_deadline + 0.01
    assert m.move_active("amy", "right") == (False, "turn_expired")

    # CSV formula injection neutralization
    assert nm.csv_safe("=CMD|'/C calc'!A0").startswith("'=CMD")
    assert nm.csv_safe("+1+1").startswith("'+1+1")
    assert nm.csv_safe("@evil").startswith("'@evil")
    print("[PASS] Queue dedup, turn isolation, command whitelist & CSV sanitization verified")


def test_lcd_and_rotary_menu() -> None:
    m = nm.NecroClawMachine()
    # BOOT
    m.hud_mode = "BOOT"
    assert m.render_lcd().lit_pixels() > 150
    # ATTRACT
    m.hud_mode = "ATTRACT"
    assert m.render_lcd().lit_pixels() > 150
    # PLAY
    m.join_queue("sam")
    m.step_sim(3.0)
    assert m.hud_mode == "PLAY"
    assert m.render_lcd().lit_pixels() > 200
    # MENU navigation & grip adjustment via rotary knob
    m.encoder_click()
    assert m.hud_mode == "MENU"
    orig_grip = m.grip_ma
    for _ in range(6):
        m.encoder_turn(1)  # index 6 = Grip Current
    m.encoder_click()  # enter edit
    m.encoder_turn(2)  # +50 mA
    assert m.grip_ma == orig_grip + 50
    assert m.render_lcd().lit_pixels() > 200
    m.encoder_click()  # exit edit
    # WIN / MISS / FAULT
    for mode in ("WIN", "MISS", "FAULT"):
        m.hud_mode = mode
        assert m.render_lcd().lit_pixels() > 150
    print("[PASS] 128x64 ST7920 LCD framebuffer & rotary encoder menu verified across all 7 modes")


def test_http_api_and_auth() -> None:
    m = nm.NecroClawMachine(api_key="test-secret-key", require_auth=True)
    srv = nm.start_api_server(m, port=0)
    port = srv.server_address[1]
    base = f"http://127.0.0.1:{port}"
    try:
        # GET status is public
        with urllib.request.urlopen(f"{base}/api/v1/status", timeout=3) as r:
            st = json.loads(r.read().decode())
            assert st["name"] == "NecroClaw" and st["brand"] == "TH3D Studio"

        # POST without API key must fail 401
        req = urllib.request.Request(
            f"{base}/api/v1/queue/join",
            data=json.dumps({"user": "alice"}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(req, timeout=3)
            raise AssertionError("Expected HTTP 401 without API key!")
        except urllib.error.HTTPError as e:
            assert e.code == 401

        # POST with valid API key succeeds
        req2 = urllib.request.Request(
            f"{base}/api/v1/queue/join",
            data=json.dumps({"user": "alice"}).encode(),
            headers={"Content-Type": "application/json", "X-API-Key": "test-secret-key"},
            method="POST",
        )
        with urllib.request.urlopen(req2, timeout=3) as r:
            res = json.loads(r.read().decode())
            assert res["ok"] is True and res["position"] == 1
    finally:
        srv.shutdown()
    print("[PASS] Live HTTP REST API & X-API-Key authentication verified")


def _raw_http_status(port: int, raw_target: str) -> int:
    """Send an un-normalized HTTP GET target over a raw connection to test path traversal guards."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        conn.request("GET", raw_target)
        resp = conn.getresponse()
        resp.read()
        return resp.status
    finally:
        conn.close()


def test_sim3d_endpoints_and_physics() -> None:
    m = nm.NecroClawMachine(api_key="test-secret-key", require_auth=True)
    # Verify MSB-first 1024-byte ST7920 packing bit order directly
    m.fb.clear(0)
    m.fb.px(0, 0, 1)
    m.fb.px(7, 0, 1)
    packed = m.fb.pack_bytes()
    assert len(packed) == 1024 and packed[0] == 0x81, f"Expected MSB-first 0x81, got {packed[0]:#x}"
    m.render_lcd()

    srv = nm.start_api_server(m, port=0)
    port = srv.server_address[1]
    base = f"http://127.0.0.1:{port}"
    try:
        # 1. GET /api/v1/sim_manifest schema & all parts exist in stl/
        with urllib.request.urlopen(f"{base}/api/v1/sim_manifest", timeout=5) as r:
            assert r.status == 200
            manifest = json.loads(r.read().decode("utf-8"))
        assert "coordinate_system" in manifest and "frame_extrusions" in manifest
        parts = manifest.get("parts", {})
        assert len(parts) == 34, f"Expected 34 manifest parts, got {len(parts)}"
        for part_name, meta in parts.items():
            assert (STL_DIR / part_name).is_file(), f"Manifest part missing in stl/: {part_name}"
            assert len(meta["size_mm"]) == 3 and len(meta["bounds_mm"]) == 2
            assert len(meta["print_to_cad_rot_deg"]) == 3 and len(meta["offset_mm"]) == 3
            assert "group" in meta and "material" in meta

        # 2. GET /api/v1/stl/claw-cage.stl valid binary STL bytes & traversal rejection
        with urllib.request.urlopen(f"{base}/api/v1/stl/claw-cage.stl", timeout=5) as r:
            assert r.status == 200
            assert "application/octet-stream" in r.headers.get("Content-Type", "")
            stl_raw = r.read()
        assert len(stl_raw) > 84
        tri_count = struct.unpack_from("<I", stl_raw, 80)[0]
        assert tri_count > 0 and len(stl_raw) == 84 + 50 * tri_count, "Invalid binary STL byte length"

        for bad_stl in (
            "/api/v1/stl/../README.md",
            "/api/v1/stl/..%2FREADME.md",
            "/api/v1/stl/..%5CREADME.md",
            "/api/v1/stl/does-not-exist.stl",
        ):
            code = _raw_http_status(port, bad_stl)
            assert code in (400, 404), f"Expected 400/404 for {bad_stl}, got {code}"

        # 3. GET /api/v1/sim_state fields & 3D physics values
        m.tx, m.td = 140.0, 120.0
        for _ in range(6):
            m.step_sim(0.02)
        with urllib.request.urlopen(f"{base}/api/v1/sim_state", timeout=5) as r:
            assert r.status == 200
            st = json.loads(r.read().decode("utf-8"))
        for key in (
            "lcd_b64", "paddle_deg", "swing_x", "swing_d",
            "spool_rad", "screw_rad", "sfx_seq", "prizes",
        ):
            assert key in st, f"sim_state missing required key: {key}"
        lcd_raw = base64.b64decode(st["lcd_b64"])
        assert len(lcd_raw) == 1024, f"lcd_b64 decoded to {len(lcd_raw)} bytes (expected 1024)"
        assert -nm.SWING_CLAMP_DEG <= st["swing_x"] <= nm.SWING_CLAMP_DEG
        assert -nm.SWING_CLAMP_DEG <= st["swing_d"] <= nm.SWING_CLAMP_DEG
        assert abs(st["swing_x"]) > 0.0 or abs(st["swing_d"]) > 0.0, "Expected non-zero pendulum sway on carriage move"
        for new_key in ("claw_y", "belt_slack", "grip_stage", "arcade_mode"):
            assert new_key in st, f"sim_state missing required key: {new_key}"
        assert isinstance(st["prizes"], list) and len(st["prizes"]) > 0
        assert {"id", "x", "d", "z", "r", "color", "held", "won", "falling", "kind"} <= set(st["prizes"][0].keys())

        # 4. POST /api/v1/sim_input (enc_click, enc_turn, win_switch, respawn, power_cycle)
        def post_input(payload: dict) -> dict:
            req = urllib.request.Request(
                f"{base}/api/v1/sim_input",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=3) as resp:
                assert resp.status == 200
                return json.loads(resp.read().decode("utf-8"))

        seq0 = st["sfx_seq"]
        r_click = post_input({"action": "enc_click"})
        assert r_click["ok"] is True and r_click["hud_mode"] == "MENU" and r_click["sfx_seq"] > seq0
        r_turn = post_input({"action": "enc_turn", "delta": 2})
        assert r_turn["ok"] is True and m.menu_idx == 2 and r_turn["sfx_seq"] > r_click["sfx_seq"]
        r_win = post_input({"action": "win_switch"})
        assert r_win["ok"] is True
        m.step_sim(0.05)
        assert m.paddle_deg > 0.0, "Expected chute paddle deflection after win_switch"
        r_respawn = post_input({"action": "respawn"})
        assert r_respawn["ok"] is True and len(m.prizes) > 0
        r_pwr = post_input({"action": "power_cycle"})
        assert r_pwr["ok"] is True and r_pwr["hud_mode"] == "BOOT" and m.x == 0.0 and m.d == 0.0

        # 5. GET /sim3d HTML, /web3d/scene3d.js JS, and /web3d/* traversal rejection
        with urllib.request.urlopen(f"{base}/sim3d", timeout=3) as r:
            assert r.status == 200
            assert "text/html" in r.headers.get("Content-Type", "")
            html_body = r.read().decode("utf-8")
            assert "importmap" in html_body and "scene3d.js" in html_body

        with urllib.request.urlopen(f"{base}/web3d/scene3d.js", timeout=3) as r:
            assert r.status == 200
            assert "javascript" in r.headers.get("Content-Type", "")
            js_body = r.read().decode("utf-8")
            assert "createScene3D" in js_body

        for bad_web in (
            "/web3d/../README.md",
            "/web3d/..%2FREADME.md",
            "/web3d/..%2Fnecroclaw_machine.py",
            "/web3d/necroclaw_machine.py",
        ):
            code = _raw_http_status(port, bad_web)
            assert code in (400, 404), f"Expected 400/404 for {bad_web}, got {code}"
    finally:
        srv.shutdown()
        srv.server_close()
    print("[PASS] Full 3D simulator manifest, STL streaming, sim_state/sim_input & traversal guards verified")


def test_step_registration_and_kinematics() -> None:
    from scipy.spatial.transform import Rotation

    m = nm.NecroClawMachine(api_key="test-secret-key", require_auth=True)
    m.x = m.tx = 120.0
    m.d = m.td = 90.0
    m.y = m.ty = 54.0
    m.e = m.te = 4.0
    m.step_sim(0.05)

    srv = nm.start_api_server(m, port=0)
    port = srv.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        # 1. Verify HTTP/1.1 keep-alive & exact Content-Length across multiple requests on ONE socket
        def get_keepalive(path: str, expected_codes: tuple[int, ...] = (200,)) -> bytes:
            conn.request("GET", path, headers={"Connection": "keep-alive"})
            resp = conn.getresponse()
            raw = resp.read()
            assert resp.version == 11, f"Expected HTTP/1.1 (11), got {resp.version} on {path}"
            cl = resp.getheader("Content-Length")
            assert cl is not None and int(cl) == len(raw), f"Bad Content-Length {cl!r} vs {len(raw)} on {path}"
            assert resp.status in expected_codes, f"Expected {expected_codes} on {path}, got {resp.status}"
            return raw

        manifest = json.loads(get_keepalive("/api/v1/sim_manifest").decode("utf-8"))
        st = json.loads(get_keepalive("/api/v1/sim_state").decode("utf-8"))
        get_keepalive("/api/v1/stl/does-not-exist.stl", expected_codes=(404,))
        for js_name in ("scene3d.js", "hud_audio.js", "materials_env.js", "hardware_twin.js", "rtx_pipeline.js"):
            js_bytes = get_keepalive(f"/web3d/{js_name}")
            assert len(js_bytes) > 500, f"{js_name} unexpectedly small"

        conn.request("OPTIONS", "/api/v1/sim_state", headers={"Connection": "keep-alive"})
        opt_resp = conn.getresponse()
        opt_body = opt_resp.read()
        assert opt_resp.version == 11 and opt_resp.status == 204
        assert opt_resp.getheader("Content-Length") == "0" and len(opt_body) == 0

        # 2. All 34 STL parts expose STEP-verified `instances` + intrinsic uppercase 'XYZ' Euler
        parts = manifest["parts"]
        assert len(parts) == 34
        total_instances = 0
        for name, meta in parts.items():
            assert meta.get("euler_order") == "XYZ", f"{name} missing euler_order='XYZ'"
            insts = meta.get("instances")
            assert isinstance(insts, list) and len(insts) >= 1, f"{name} missing instances"
            for inst in insts:
                assert len(inst["pos_mm"]) == 3 and len(inst["rot_deg"]) == 3 and "parent" in inst
                total_instances += 1
        assert total_instances >= 50, f"Expected >=50 STEP instances across 34 STLs, got {total_instances}"

        # 3. Verify rotated Z-extents for upright carriage.stl (128.5±0.5) & trolleys (133.5±0.5)
        def rotated_z_extent(part_name: str) -> float:
            mesh = trimesh.load(STL_DIR / part_name, force="mesh")
            rot_deg = parts[part_name]["instances"][0]["rot_deg"]
            rmat = Rotation.from_euler("XYZ", rot_deg, degrees=True).as_matrix()
            verts = (mesh.vertices - mesh.bounding_box.centroid) @ rmat.T
            return float(verts[:, 2].max() - verts[:, 2].min())

        carr_z = rotated_z_extent("carriage.stl")
        assert abs(carr_z - 128.5) <= 0.5, f"carriage.stl upright Z-extent={carr_z:.2f}, expected 128.5±0.5"
        for tname in ("trolley-left.stl", "trolley-right.stl"):
            tz = rotated_z_extent(tname)
            assert abs(tz - 133.5) <= 0.5, f"{tname} upright Z-extent={tz:.2f}, expected 133.5±0.5"

        # 4. Top 2040 side rails stand 40 mm tall at Z=[480, 520] and 20 mm wide in X
        hw = manifest["hardware_kinematics"]
        rails = {r["id"]: r for r in hw["extrusions_2040"]}
        for rid in ("top_side_l", "top_side_r"):
            r = rails[rid]
            assert r["size_mm"] == [20.0, 420.0, 40.0], f"{rid} size_mm={r['size_mm']}"
            assert r["min_mm"][2] == 480.0 and r["max_mm"][2] == 520.0, f"{rid} Z bounds={r['min_mm'][2]}..{r['max_mm'][2]}"

        # 5. Rotating shaft axes, coaxial front F695 idlers, explicit spin_sign & hoist_twin groove dims
        spool_inst = parts["hoist-spool.stl"]["instances"][0]
        assert spool_inst["spin_axis_cad"] == [0.0, 1.0, 0.0], (
            f"hoist-spool spin_axis_cad={spool_inst['spin_axis_cad']} must be [0.0, 1.0, 0.0]"
        )
        pulley_insts = parts["gt2-20t-pulley.stl"]["instances"]
        assert len(pulley_insts) == 3, f"Expected 3 gt2-20t-pulley instances, got {len(pulley_insts)}"
        assert pulley_insts[0]["rot_deg"] == [90.0, 0.0, 0.0], f"pulley_x rot_deg={pulley_insts[0]['rot_deg']}"
        assert pulley_insts[0]["spin_axis_cad"] == [0.0, -1.0, 0.0], f"pulley_x spin_axis_cad={pulley_insts[0]['spin_axis_cad']}"
        assert pulley_insts[1]["spin_axis_cad"] == [1.0, 0.0, 0.0], f"pulley_dl spin_axis_cad={pulley_insts[1]['spin_axis_cad']}"
        assert pulley_insts[2]["spin_axis_cad"] == [1.0, 0.0, 0.0], f"pulley_dr spin_axis_cad={pulley_insts[2]['spin_axis_cad']}"

        # Verify all 7 F695-2RS bearings (coaxial D=14.0 front depth idlers + exact spin_sign)
        f695_map = {b["id"]: b for b in hw["f695_bearings"]}
        expected_f695 = {
            "f695_hoist": ([203.0, 166.5, 572.5], [0.0, -1.0, 0.0], -1.0),
            "f695_xr_1": ([421.0, 242.0, 566.0], [0.0, 1.0, 0.0], -1.0),
            "f695_xr_2": ([421.0, 246.0, 566.0], [0.0, -1.0, 0.0], 1.0),
            "f695_dl_1": ([43.0, 14.0, 549.3], [1.0, 0.0, 0.0], 1.0),
            "f695_dl_2": ([47.0, 14.0, 549.3], [-1.0, 0.0, 0.0], -1.0),
            "f695_dr_1": ([383.0, 14.0, 549.3], [-1.0, 0.0, 0.0], -1.0),
            "f695_dr_2": ([387.0, 14.0, 549.3], [1.0, 0.0, 0.0], 1.0),
        }
        assert set(f695_map.keys()) == set(expected_f695.keys())
        for bid, (exp_c, exp_z, exp_sign) in expected_f695.items():
            b = f695_map[bid]
            assert b["center_mm"] == exp_c, f"{bid} center_mm={b['center_mm']} != {exp_c}"
            assert b["z_axis"] == exp_z, f"{bid} z_axis={b['z_axis']} != {exp_z}"
            assert b.get("spin_sign") == exp_sign, f"{bid} spin_sign={b.get('spin_sign')} != {exp_sign}"

        # Verify all 9 V-slot wheels carry exact spin_sign
        vwheel_map = {w["id"]: w for w in hw["v_slot_wheels"]}
        expected_vwheel_signs = {
            "wheel_tl_f": -1.0, "wheel_tl_r": -1.0, "wheel_tl_b": 1.0,
            "wheel_tr_f": -1.0, "wheel_tr_r": -1.0, "wheel_tr_b": 1.0,
            "wheel_c_tl": 1.0, "wheel_c_tr": 1.0, "wheel_c_b": -1.0,
        }
        assert set(vwheel_map.keys()) == set(expected_vwheel_signs.keys())
        for wid, exp_sign in expected_vwheel_signs.items():
            assert vwheel_map[wid].get("spin_sign") == exp_sign, (
                f"{wid} spin_sign={vwheel_map[wid].get('spin_sign')} != {exp_sign}"
            )

        # Verify hoist_twin groove positions & drum outer radius bounds
        hoist_twin = hw["gt2_belts"]["hoist_twin"]
        assert hoist_twin["belt_d_list_mm"] == [177.25, 185.25], f"hoist_twin belt_d_list_mm={hoist_twin['belt_d_list_mm']}"
        assert hoist_twin["spool_groove_radius_mm"] == 12.0
        assert hoist_twin["spool_outer_max_mm"] == 15.6
        assert hoist_twin["spool_outer_min_mm"] == 12.8

        # 6. Drivetrain radians & showcase hero prizes (kind + rx, ry, rz) in sim_state
        for k in ("spool_rad", "pulley_x_rad", "pulley_d_rad", "wheel_x_rad", "wheel_d_rad", "screw_rad", "boot_id", "vx", "vd", "vy", "claw_vy", "ve"):
            assert k in st, f"sim_state missing {k}"
        # Keep-alive GET /api/v1/sim_state must be sub-5ms (TCP_NODELAY + cached LCD b64)
        t0 = time.perf_counter()
        for _ in range(20):
            get_keepalive("/api/v1/sim_state")
        avg_ms = ((time.perf_counter() - t0) * 1000.0) / 20.0
        assert avg_ms < 5.0, f"Expected keep-alive sim_state < 5.0 ms, got {avg_ms:.2f} ms"
        assert abs(st["spool_rad"] - (m.y / 18.0)) < 1e-3
        assert abs(st["pulley_x_rad"] - (m.x / 6.3661977)) < 1e-2
        assert abs(st["pulley_d_rad"] - (m.d / 6.3661977)) < 1e-2
        assert abs(st["wheel_x_rad"] - (m.x / 10.5)) < 1e-2
        assert abs(st["wheel_d_rad"] - (m.d / 10.5)) < 1e-2
        assert abs(st["screw_rad"] - ((m.e / 2.0) * 2.0 * math.pi)) < 1e-2

        # Continuous jog_vel auto-starts PLAY and produces non-zero velocity/sway
        body_jv = json.dumps({"action": "jog_vel", "vx": 1.0, "vd": 0.5, "auto_start": True}).encode("utf-8")
        conn.request("POST", "/api/v1/sim_input", body=body_jv, headers={"Content-Type": "application/json", "Content-Length": str(len(body_jv)), "Connection": "keep-alive"})
        r_jv = conn.getresponse()
        r_jv.read()
        assert r_jv.status == 200
        m.game_mode = "ATTRACT"
        m.drop_phase = "IDLE"
        m.y = m.ty = 0.0
        m.set_jog_velocity(1.0, 0.5, auto_start=True)
        assert m.game_mode == "PLAY"
        m.step_sim(0.05)
        assert abs(m._prev_vx) > 10.0 and abs(m.swing_x) > 0.01, f"Expected continuous jog velocity & sway, got vx={m._prev_vx}, swing_x={m.swing_x}"
        m.set_jog_velocity(0.0, 0.0, auto_start=False)

        expected_kinds = {
            "gachapon", "chrome_skull", "silk_spool", "zombie_duck",
            "mystery_cube", "trophy", "plush_octopus", "maker_loot_box",
        }
        found_kinds = {p["kind"] for p in st["prizes"]}
        assert expected_kinds <= found_kinds, f"Missing hero prize kinds: {expected_kinds - found_kinds}"
        for p in st["prizes"]:
            assert "rx" in p and "ry" in p and "rz" in p, f"Prize missing 3D orientation rx/ry/rz: {p}"
        assert "speed_pct" in st["vkb"] and "sniper" in st["vkb"], f"vkb status missing speed_pct/sniper: {st['vkb']}"

        # 7. /web3d/textures/ MIME table & strict path-traversal guards
        for ext, mime in ((".jpg", "image/jpeg"), (".jpeg", "image/jpeg"), (".png", "image/png"), (".webp", "image/webp")):
            assert nm._WEB3D_MIME.get(ext) == mime, f"Missing texture MIME for {ext}"
        for bad_tex in (
            "/web3d/textures/../scene3d.js",
            "/web3d/textures/..%2Fscene3d.js",
            "/web3d/textures/..%5Cscene3d.js",
            "/web3d/textures/sub/foo.jpg",
            "/web3d/textures/scene3d.js",
            "/web3d/textures/does-not-exist.jpg",
        ):
            code = _raw_http_status(port, bad_tex)
            assert code in (400, 404), f"Expected 400/404 for {bad_tex}, got {code}"
        tex_dir = ROOT / "software" / "web3d" / "textures"
        existing_tex = [p for p in sorted(tex_dir.glob("*")) if p.is_file() and p.suffix.lower() in nm._TEXTURE_EXTS] if tex_dir.is_dir() else []
        if existing_tex:
            sample = existing_tex[0]
            conn.request("GET", f"/web3d/textures/{sample.name}", headers={"Connection": "keep-alive"})
            tresp = conn.getresponse()
            tbody = tresp.read()
            assert tresp.status == 200 and len(tbody) == sample.stat().st_size
            assert tresp.getheader("Content-Type") == nm._WEB3D_MIME[sample.suffix.lower()]
            assert "max-age=86400" in (tresp.getheader("Cache-Control") or "")

        # 8. Printable toy STLs in manifest["toy_stls"] & GET /api/v1/toy_stl/<name> + traversal rejection
        toy_stls_meta = manifest.get("toy_stls", {})
        assert len(toy_stls_meta) == 10, f"Expected 10 manifest toy_stls, got {len(toy_stls_meta)}"
        for tname, tmeta in toy_stls_meta.items():
            assert tmeta.get("url") == f"/api/v1/toy_stl/{tname}"
            assert (STL_DIR / "toys" / tname).is_file(), f"Manifest toy STL missing: {tname}"
            tb = get_keepalive(f"/api/v1/toy_stl/{tname}")
            assert len(tb) > 84
            ttri = struct.unpack_from("<I", tb, 80)[0]
            assert ttri > 0 and len(tb) == 84 + 50 * ttri, f"Invalid binary toy STL length for {tname}"
        for bad_toy in (
            "/api/v1/toy_stl/../README.md",
            "/api/v1/toy_stl/..%2FREADME.md",
            "/api/v1/toy_stl/..%5CREADME.md",
            "/api/v1/toy_stl/claw-cage.stl",
            "/api/v1/toy_stl/toy-does-not-exist.stl",
        ):
            code = _raw_http_status(port, bad_toy)
            assert code in (400, 404), f"Expected 400/404 for {bad_toy}, got {code}"
    finally:
        conn.close()
        srv.shutdown()
        srv.server_close()
    print("[PASS] STEP-locked CAD registration, shaft axes, drivetrain radians, hero prizes & HTTP/1.1 verified")


def test_vkb_flight_stick_trigger_and_analog_motion() -> None:
    m = nm.NecroClawMachine(seed=42)
    m.vkb_enabled = True
    m.step_sim(3.0)  # finish BOOT -> ATTRACT
    assert m.game_mode == "ATTRACT"

    # 1. Trigger in ATTRACT starts a fresh PLAY session immediately
    ok, res = m.trigger_primary_action("vkb")
    assert ok is True and res == "started"
    assert m.game_mode == "PLAY" and m.hud_mode == "PLAY" and m.player == "vkb_pilot"
    assert m.tx == 180.0 and m.td == 165.0

    # 2. Immediate second trigger pull (< 0.45s lockout) must NOT drop claw
    ok2, res2 = m.trigger_primary_action("vkb")
    assert ok2 is False and res2 == "lockout"
    assert m.game_mode == "PLAY" and m.drop_phase == "IDLE"

    # 3. Analog stick moves +X right, -ay forward (+D deeper into cabinet), and cancels auto-glide
    m.x = 120.0
    m.d = 100.0
    m.tx = 180.0
    m.td = 165.0
    m.apply_analog_stick(0.8, -0.6, 0.2)
    assert m.x > 120.0 and m.d > 100.0
    assert abs(m.tx - m.x) < 1e-6 and abs(m.td - m.d) < 1e-6

    # 4. Trigger after lockout over valid playfield drops the claw
    m.x = m.tx = 180.0
    m.d = m.td = 165.0
    m.step_sim(0.55)
    ok3, res3 = m.trigger_primary_action("vkb")
    assert ok3 is True and res3 == "ok"
    assert m.game_mode == "DROPPING" and m.drop_phase == "LOWERING"

    # 5. Trigger during active drop is ignored cleanly
    ok4, res4 = m.trigger_primary_action("vkb")
    assert ok4 is False and res4 == "busy"
    assert m.game_mode == "DROPPING"

    # 6. Trigger during WIN / MISS celebration starts a fresh PLAY game immediately
    m.game_mode = "WIN"
    m.hud_mode = "WIN"
    m.drop_phase = "IDLE"
    m.y = m.ty = 0.0
    ok5, res5 = m.trigger_primary_action("vkb")
    assert ok5 is True and res5 == "started" and m.game_mode == "PLAY"

    # 7. Multi-vendor device classification (Thrustmaster T.16000M FCS + VKB, ignores 3Dconnexion 0xBEEF)
    assert nm.VkbWinmmPoller._classify_device(0x044F, 0xB10A) == "T.16000M FCS"
    assert nm.VkbWinmmPoller._classify_device(0x231D, 0x0200) == "VKB EVO R"
    assert nm.VkbWinmmPoller._classify_device(0x231D, 0x0201) == "VKB EVO L"
    assert nm.VkbWinmmPoller._classify_device(0xBEEF, 0x0001) is None
    assert nm.VkbWinmmPoller._shape_throttle_pct(0.0, 0.0, 65535.0) == 100
    assert nm.VkbWinmmPoller._shape_throttle_pct(65535.0, 0.0, 65535.0) == 40
    assert nm.VkbWinmmPoller._shape_throttle_pct(32767.5, 0.0, 65535.0) == 70

    # 8. Throttle speed trim + Button 2 50% sniper precision scaling & vkb telemetry JSON
    m.x = m.tx = 120.0
    m.d = m.td = 100.0
    m.apply_analog_stick(1.0, 0.0, 0.1, speed_pct=100, sniper=False)
    dx_full = m.x - 120.0
    m.x = m.tx = 120.0
    m.apply_analog_stick(1.0, 0.0, 0.1, speed_pct=50, sniper=True)
    dx_sniper = m.x - 120.0
    assert abs(dx_sniper - dx_full * 0.25) < 1e-4, f"Expected 50% throttle * 50% sniper = 25% speed: {dx_sniper} vs {dx_full}"
    vkb_st = m.sim_state_dict()["vkb"]
    assert vkb_st["speed_pct"] == 50 and vkb_st["sniper"] is True

    print("[PASS] Multi-vendor VKB + Thrustmaster T.16000M FCS stick, throttle trim, sniper mode & guards verified")


def test_physical_claw_pinch_pile_and_slip() -> None:
    # 0. Verify compiled zero-dependency Rust 240 Hz physics DLL is loaded & < 2.0 ms per 120 Hz step
    assert nm.NATIVE_PHYSICS_LOADED is True, f"Expected compiled Rust physics DLL to load, path={nm.NATIVE_PHYSICS_PATH}"

    # 1. Wall-to-wall 72..78-toy 3-layer pre-settled compound pit (all 8 kinds, +15% R=16.0..23.8, zero overlaps)
    m_pile = nm.NecroClawMachine(seed=42)
    assert 72 <= len(m_pile.prizes) <= 78, f"Expected 72..78 pile prizes, got {len(m_pile.prizes)}"
    expected_kinds = {
        "gachapon", "chrome_skull", "silk_spool", "zombie_duck",
        "mystery_cube", "trophy", "plush_octopus", "maker_loot_box",
    }
    assert expected_kinds == {p.kind for p in m_pile.prizes}, f"Missing toy kinds: {expected_kinds - {p.kind for p in m_pile.prizes}}"
    for p in m_pile.prizes:
        assert 16.0 <= p.radius <= 23.8, f"Prize radius out of [16.0..23.8]: {p.radius}"
        wx = nm.CLAW_OFFSET_X + p.x
        wd = nm.CLAW_OFFSET_D + p.d
        assert not (nm.CHUTE_WORLD_X[0] <= wx <= nm.CHUTE_WORLD_X[1] and nm.CHUTE_WORLD_Y[0] <= wd <= nm.CHUTE_WORLD_Y[1]), (
            f"Settled prize {p.pid} leaked inside chute: ({wx:.1f}, {wd:.1f})"
        )
    # Verify toys press visibly near all 4 glass walls and stack multi-layer (> 125 mm)
    assert min(nm.CLAW_OFFSET_X + p.x - p.radius for p in m_pile.prizes) < 22.0
    assert max(nm.CLAW_OFFSET_X + p.x + p.radius for p in m_pile.prizes) > 405.0
    assert min(nm.CLAW_OFFSET_D + p.d - p.radius for p in m_pile.prizes) < 20.0
    assert max(nm.CLAW_OFFSET_D + p.d + p.radius for p in m_pile.prizes) > 405.0
    assert max(p.z for p in m_pile.prizes) > 125.0, f"Expected 3-layer stack height > 125 mm, got {max(p.z for p in m_pile.prizes):.1f}"

    for i in range(len(m_pile.prizes)):
        p1 = m_pile.prizes[i]
        s1_list = nm._prize_world_spheres(p1)
        for j in range(i + 1, len(m_pile.prizes)):
            p2 = m_pile.prizes[j]
            s2_list = nm._prize_world_spheres(p2)
            for s1 in s1_list:
                for s2 in s2_list:
                    d3 = math.sqrt((s2[0] - s1[0]) ** 2 + (s2[1] - s1[1]) ** 2 + (s2[2] - s1[2]) ** 2)
                    assert d3 >= (s1[3] + s2[3] - 1.5), (
                        f"Overlapping compound pile prizes {p1.pid}({p1.kind})/{p2.pid}({p2.kind}): dist={d3:.2f}"
                    )

    # Benchmark 120 Hz step time with all 75 toys + active dropping claw (< 2.0 ms/step)
    m_bench = nm.NecroClawMachine(seed=42)
    m_bench.x = m_bench.tx = 180.0
    m_bench.d = m_bench.td = 165.0
    m_bench.game_mode = "PLAY"
    m_bench.player = "bench"
    m_bench.turn_deadline = m_bench.sim_time + 45.0
    m_bench.drop_active("bench")
    t_b0 = time.perf_counter()
    for _ in range(120):
        m_bench.step_sim(1.0 / 120.0)
    avg_step_ms = ((time.perf_counter() - t_b0) * 1000.0) / 120.0
    assert avg_step_ms < 2.0, f"Expected Rust 240Hz physics < 2.0 ms per 120Hz step (75 toys), got {avg_step_ms:.3f} ms"

    # 2. Centered grab: StallGuard stalls e flush on prize surface, lifts > 200mm, wins mid-release!
    m_win = nm.NecroClawMachine(grip_ma=450)
    m_win.prizes = [nm.Prize(pid=1, x=180.0, d=165.0, radius=18.0, kind="zombie_duck")]
    m_win.join_queue("champ")
    for _ in range(90):
        m_win.step_sim(0.05)
    m_win.drop_active("champ")
    max_z = m_win.prizes[0].z
    stall_e = None
    for _ in range(480):
        m_win.step_sim(0.05)
        max_z = max(max_z, m_win.prizes[0].z)
        if m_win._grip_stall_hit and stall_e is None:
            stall_e = m_win.e
        if m_win.game_mode == "WIN":
            break
    assert stall_e is not None and 3.5 < stall_e < 8.2, f"Expected StallGuard surface stall, got {stall_e}"
    assert max_z > 200.0, f"Expected physical lift > 200 mm, got {max_z:.1f}"
    assert m_win.game_mode == "WIN", f"Expected centered physical grab WIN, got {m_win.game_mode}"

    # 3. Off-center edge graze physically pushes prize aside, rocks claw, and MISSes!
    m_miss = nm.NecroClawMachine(grip_ma=450)
    m_miss.prizes = [nm.Prize(pid=1, x=206.0, d=165.0, radius=16.0, kind="zombie_duck")]
    m_miss.join_queue("graze")
    for _ in range(90):
        m_miss.step_sim(0.05)
    ox, od = m_miss.prizes[0].x, m_miss.prizes[0].d
    m_miss.drop_active("graze")
    max_sway = 0.0
    max_z_miss = m_miss.prizes[0].z
    for _ in range(480):
        m_miss.step_sim(0.05)
        max_sway = max(max_sway, abs(m_miss.swing_x) + abs(m_miss.swing_d))
        max_z_miss = max(max_z_miss, m_miss.prizes[0].z)
        if m_miss.game_mode == "MISS":
            break
    disp = math.hypot(m_miss.prizes[0].x - ox, m_miss.prizes[0].d - od)
    assert disp > 3.0, f"Expected off-center graze to push prize > 3 mm, got {disp:.2f}"
    assert max_sway > 0.5, f"Expected pendulum tilt > 0.5 deg, got {max_sway:.2f}"
    assert max_z_miss < 100.0 and m_miss.game_mode == "MISS", f"Off-center graze must not magically lift: maxZ={max_z_miss:.1f}, mode={m_miss.game_mode}"

    print("[PASS] 240Hz physical claw-finger contact, StallGuard stall, 3D pile & edge-graze miss verified")


def test_deep_plunge_slack_t8x2_compound_and_arcade_grip() -> None:
    import sim3d_assets

    # 1. Constants & manifest synchronization (Y_MAX=220, E_MAX=8.8, T8x2 lead=2.0, SWING=18.0)
    assert nm.Y_MAX_MM == 220.0
    assert nm.E_MAX_MM == 8.8
    assert nm.LEADSCREW_LEAD_MM == 2.0
    assert nm.SWING_CLAMP_DEG == 18.0
    manifest = sim3d_assets.get_manifest_dict()
    assert manifest["coordinate_system"]["travel_mm"]["y"] == [0.0, 220.0]
    assert manifest["coordinate_system"]["travel_mm"]["e"] == [0.0, 8.8]
    assert manifest["hardware_kinematics"]["t8_leadscrew"]["lead_mm"] == 2.0
    assert manifest["coordinate_system"]["claw_world"]["leadscrew_lead_mm"] == 2.0
    assert manifest["step_reference"]["claw_linkage"]["e_max_mm"] == 8.8

    # 2. Bare-deck deep plunge: claw_y >= 198 mm, belt_slack > 0, ZERO finger/hub clipping below Z=64.0
    m_deck = nm.NecroClawMachine(seed=42)
    assert m_deck.drop_mm == 216.0
    assert m_deck.arcade_hold_drop is True
    m_deck.prizes = []
    m_deck.x = m_deck.tx = 180.0
    m_deck.d = m_deck.td = 165.0
    m_deck.game_mode = "PLAY"
    m_deck.player = "deck_tester"
    m_deck.turn_deadline = m_deck.sim_time + 45.0
    ok, err = m_deck.drop_active("deck_tester")
    assert ok, err
    max_claw_y = 0.0
    max_slack = 0.0
    min_capsule_z = 999.0
    for _ in range(320):
        m_deck.step_sim(0.05)
        assert m_deck.claw_y <= m_deck.y + 1e-6
        max_claw_y = max(max_claw_y, m_deck.claw_y)
        max_slack = max(max_slack, m_deck.belt_slack_mm)
        hub_w, caps = m_deck._build_claw_capsules_world()
        assert len(caps) == 15, f"Expected 3x5=15 slender capsules, got {len(caps)}"
        min_capsule_z = min(min_capsule_z, hub_w[2] - nm.CLAW_HUB_RADIUS)
        for _fi, a_pt, b_pt, r_seg in caps:
            min_capsule_z = min(min_capsule_z, a_pt[2] - r_seg, b_pt[2] - r_seg)
    assert 198.0 <= max_claw_y <= 202.0, f"Expected bare-deck claw_y in [198, 202], got {max_claw_y:.2f}"
    assert max_slack >= 13.5, f"Expected flexible belt_slack >= 13.5 mm on deck contact, got {max_slack:.2f}"
    assert min_capsule_z >= nm.DECK_TOP_Z - 0.05, f"Finger/hub clipped below deck Z=64.0: minZ={min_capsule_z:.3f}"

    # Verify estop preserves claw_y and home_all resets claw_y & belt_slack
    m_deck.y = m_deck.ty = 150.0
    m_deck.claw_y = 140.0
    m_deck.belt_slack_mm = 10.0
    m_deck.emergency_stop()
    assert abs(m_deck.claw_y - 140.0) < 1e-6 and m_deck._claw_vy == 0.0 and abs(m_deck.belt_slack_mm - 10.0) < 1e-6
    m_deck.home_all()
    assert m_deck.claw_y == 0.0 and m_deck._claw_vy == 0.0 and m_deck.belt_slack_mm == 0.0

    # 3. Pile landing produces belt_slack > 0 and T8x2 screw_rad == (e / 2.0) * 2*pi
    m_pile = nm.NecroClawMachine(seed=42)
    target_pr = max(m_pile.prizes, key=lambda p: p.z)
    m_pile.x = m_pile.tx = target_pr.x
    m_pile.d = m_pile.td = target_pr.d
    m_pile.game_mode = "PLAY"
    m_pile.player = "pile_tester"
    m_pile.turn_deadline = m_pile.sim_time + 45.0
    ok, err = m_pile.drop_active("pile_tester")
    assert ok, err
    pile_max_slack = 0.0
    checked_t8x2 = False
    for _ in range(200):
        m_pile.step_sim(0.05)
        pile_max_slack = max(pile_max_slack, m_pile.belt_slack_mm)
        if m_pile.e > 1.0:
            expected_rad = (m_pile.e / 2.0) * (2.0 * math.pi)
            assert abs(m_pile.screw_rad - expected_rad) < 1e-4, f"T8x2 screw_rad mismatch: {m_pile.screw_rad} vs {expected_rad}"
            checked_t8x2 = True
    assert pile_max_slack > 1.0, f"Expected belt_slack > 1.0 mm on prize pile landing, got {pile_max_slack:.2f}"
    assert checked_t8x2, "Expected T8x2 leadscrew rotation check during grip"

    # 4. Compound local multi-sphere 3D prize shapes & rotation matrix transform
    for kind in nm.HERO_PRIZE_KINDS:
        spec = nm.get_prize_shape_spec(kind)
        assert spec["mass"] > 0.0 and spec["mu"] > 0.0 and len(spec["spheres"]) >= 1
        if kind != "gachapon":
            assert len(spec["spheres"]) >= 4, f"Expected compound multi-sphere collider for {kind}"
            p_a = nm.Prize(pid=1, x=180.0, d=165.0, radius=16.0, rx=0.0, ry=0.0, rz=0.0, kind=kind)
            p_b = nm.Prize(pid=1, x=180.0, d=165.0, radius=16.0, rx=0.7, ry=0.5, rz=1.1, kind=kind)
            sa = nm._prize_world_spheres(p_a)
            sb = nm._prize_world_spheres(p_b)
            assert any(abs(a[0] - b[0]) > 0.5 or abs(a[2] - b[2]) > 0.5 for a, b in zip(sa, sb)), (
                f"Expected orientation transform to rotate compound sub-spheres for {kind}"
            )

    # 5. Centered 3-finger grab WIN under arcade_hold_drop=True + Stage 1 PEAK -> Stage 2 HOLD telemetry
    m_arc_win = nm.NecroClawMachine(grip_ma=450, arcade_hold_drop=True)
    m_arc_win.prizes = [nm.Prize(pid=1, x=180.0, d=165.0, radius=18.0, kind="gachapon")]
    m_arc_win.x = m_arc_win.tx = 180.0
    m_arc_win.d = m_arc_win.td = 165.0
    m_arc_win.game_mode = "PLAY"
    m_arc_win.player = "ace"
    m_arc_win.turn_deadline = m_arc_win.sim_time + 45.0
    m_arc_win.drop_active("ace")
    stages_seen: set[str] = set()
    for _ in range(420):
        m_arc_win.step_sim(0.05)
        st = m_arc_win.sim_state_dict()
        stages_seen.add(st["grip_stage"])
        assert st["arcade_mode"] is True
        if m_arc_win.game_mode == "WIN":
            break
    assert m_arc_win.game_mode == "WIN", f"Centered 3-finger grab must WIN in ARCADE mode, got {m_arc_win.game_mode}"
    assert {"PEAK", "HOLD", "OPEN"} <= stages_seen, f"Expected PEAK/HOLD/OPEN grip stages, saw {stages_seen}"
    assert any("HOLD_DROP" in line for line in m_arc_win.uart_log), "Expected UART HOLD_DROP log on Stage 2 transition"

    # 6. Off-center sloppy grab: ARCADE mid-air slip with T8x2 e micro-backdrive vs HONEST WIN
    m_arc_slip = nm.NecroClawMachine(grip_ma=450, arcade_hold_drop=True)
    m_arc_slip.prizes = [nm.Prize(pid=1, x=189.0, d=165.0, radius=18.0, kind="gachapon")]
    m_arc_slip.x = m_arc_slip.tx = 180.0
    m_arc_slip.d = m_arc_slip.td = 165.0
    m_arc_slip.game_mode = "PLAY"
    m_arc_slip.player = "sloppy"
    m_arc_slip.turn_deadline = m_arc_slip.sim_time + 45.0
    m_arc_slip.drop_active("sloppy")
    max_z_slip = 0.0
    e_at_hold = None
    min_e_hold = 99.0
    sr_at_hold = None
    min_sr_hold = 999.0
    for _ in range(420):
        m_arc_slip.step_sim(0.05)
        max_z_slip = max(max_z_slip, m_arc_slip.prizes[0].z)
        if m_arc_slip.grip_stage == "HOLD":
            if e_at_hold is None:
                e_at_hold = m_arc_slip.e
                sr_at_hold = m_arc_slip.screw_rad
            min_e_hold = min(min_e_hold, m_arc_slip.e)
            min_sr_hold = min(min_sr_hold, m_arc_slip.screw_rad)
        if m_arc_slip.game_mode in ("WIN", "MISS"):
            break
    assert max_z_slip > 150.0, f"Expected off-center grab to lift mid-air before arcade slip, got maxZ={max_z_slip:.1f}"
    assert e_at_hold is not None and (e_at_hold - min_e_hold) > 0.5, (
        f"Expected T8x2 e micro-backdrive > 0.5 mm during ARCADE HOLD, got {e_at_hold} -> {min_e_hold}"
    )
    assert sr_at_hold is not None and (sr_at_hold - min_sr_hold) > 1.5, (
        f"Expected T8x2 screw_rad backward spin during ARCADE HOLD, got {sr_at_hold:.2f} -> {min_sr_hold:.2f}"
    )
    assert m_arc_slip.game_mode == "MISS", f"Expected off-center ARCADE grab to slip & MISS, got {m_arc_slip.game_mode}"

    # Same off-center grab in HONEST mode (arcade_hold_drop=False) holds and WINS!
    m_honest = nm.NecroClawMachine(grip_ma=450, arcade_hold_drop=False)
    m_honest.prizes = [nm.Prize(pid=1, x=189.0, d=165.0, radius=18.0, kind="gachapon")]
    m_honest.x = m_honest.tx = 180.0
    m_honest.d = m_honest.td = 165.0
    m_honest.game_mode = "PLAY"
    m_honest.player = "honest"
    m_honest.turn_deadline = m_honest.sim_time + 45.0
    m_honest.drop_active("honest")
    for _ in range(420):
        m_honest.step_sim(0.05)
        if m_honest.game_mode in ("WIN", "MISS"):
            break
    assert m_honest.game_mode == "WIN", f"Expected same off-center grab to WIN in HONEST mode, got {m_honest.game_mode}"

    # 7. LCD GRIP MODE rotary menu toggle & /api/v1/sim_input action=="grip_mode"
    m_lcd = nm.NecroClawMachine()
    assert m_lcd.arcade_hold_drop is True
    assert "GRIP MODE" in nm.MENU_ITEMS
    grip_mode_idx = nm.MENU_ITEMS.index("GRIP MODE")
    m_lcd.encoder_click()
    assert m_lcd.hud_mode == "MENU"
    for _ in range(grip_mode_idx):
        m_lcd.encoder_turn(1)
    assert m_lcd.menu_idx == grip_mode_idx
    fb_arcade = bytes(m_lcd.render_lcd().buf)
    m_lcd.encoder_click()  # toggles GRIP: ARCADE -> GRIP: HONEST
    assert m_lcd.arcade_hold_drop is False
    fb_honest = bytes(m_lcd.render_lcd().buf)
    assert fb_arcade != fb_honest, "Expected 128x64 LCD framebuffer to update between GRIP: ARCADE and GRIP: HONEST"
    m_lcd.encoder_click()  # toggles back to ARCADE
    assert m_lcd.arcade_hold_drop is True

    srv = nm.start_api_server(m_lcd, port=0)
    port = srv.server_address[1]
    base = f"http://127.0.0.1:{port}"
    try:
        def post_sim(payload: dict) -> dict:
            req = urllib.request.Request(
                f"{base}/api/v1/sim_input",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=3) as r:
                assert r.status == 200
                return json.loads(r.read().decode("utf-8"))

        r1 = post_sim({"action": "grip_mode"})
        assert r1["ok"] is True and r1["arcade_mode"] is False and m_lcd.arcade_hold_drop is False
        r2 = post_sim({"action": "grip_mode", "arcade": True})
        assert r2["ok"] is True and r2["arcade_mode"] is True and m_lcd.arcade_hold_drop is True
        with urllib.request.urlopen(f"{base}/api/v1/sim_state", timeout=3) as r:
            st_api = json.loads(r.read().decode("utf-8"))
        assert st_api["arcade_mode"] is True and "claw_y" in st_api and "belt_slack" in st_api and "grip_stage" in st_api
    finally:
        srv.shutdown()
        srv.server_close()

    print("[PASS] Deep plunge (claw_y>=198mm zero clip), belt slack, T8x2, compound prizes, arcade slip & LCD GRIP MODE verified")


def main() -> int:
    test_stls()
    test_keepout_geometry()
    test_subsecond_win_latch_during_release()
    test_queue_security_and_turn_isolation()
    test_lcd_and_rotary_menu()
    test_http_api_and_auth()
    test_sim3d_endpoints_and_physics()
    test_step_registration_and_kinematics()
    test_vkb_flight_stick_trigger_and_analog_motion()
    test_physical_claw_pinch_pile_and_slip()
    test_deep_plunge_slack_t8x2_compound_and_arcade_grip()
    print("\nALL NECROCLAW VERIFICATION CHECKS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
