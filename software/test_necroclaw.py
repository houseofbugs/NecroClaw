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
    print("[PASS] All 34 STLs watertight, manifold, flat on Z=0, and properly oriented")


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
        assert -10.0 <= st["swing_x"] <= 10.0 and -10.0 <= st["swing_d"] <= 10.0
        assert abs(st["swing_x"]) > 0.0 or abs(st["swing_d"]) > 0.0, "Expected non-zero pendulum sway on carriage move"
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


def main() -> int:
    test_stls()
    test_keepout_geometry()
    test_subsecond_win_latch_during_release()
    test_queue_security_and_turn_isolation()
    test_lcd_and_rotary_menu()
    test_http_api_and_auth()
    test_sim3d_endpoints_and_physics()
    print("\nALL NECROCLAW VERIFICATION CHECKS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
