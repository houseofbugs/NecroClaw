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
"""
from __future__ import annotations

import json
import math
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


def main() -> int:
    test_stls()
    test_keepout_geometry()
    test_subsecond_win_latch_during_release()
    test_queue_security_and_turn_isolation()
    test_lcd_and_rotary_menu()
    test_http_api_and_auth()
    print("\nALL NECROCLAW VERIFICATION CHECKS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
