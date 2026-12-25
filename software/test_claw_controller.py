"""Run with: python test_claw_controller.py   (no machine or network needed)"""
import os, re, tempfile
import claw_controller as c

c.time.sleep = lambda s: None
log = os.path.join(tempfile.mkdtemp(), "winners.csv")
b = c.SimBoard(win=True, log=False)
claw = c.Claw(b)
claw.start()
assert b.sent.index("G28 Y") < b.sent.index("G28 X"), "claw must rise before moving sideways"
now = [0]
g = c.Game(claw, log, clock=lambda: now[0])


def check_cycle(cmds):
    y = [float(m[1]) for m in (re.search(r"Y(-?[\d.]+)", l) for l in cmds) if m]
    assert y and max(y) <= c.DROP_LIMIT and y[-1] == 0, "must finish fully raised"
    up = max(i for i, l in enumerate(cmds) if l.startswith("G1 Y"))
    assert not any(l.startswith("G1 X") for l in cmds[next(i for i, l in enumerate(cmds) if l.startswith("G1 Y")):up]), "never travel while lowered"
    e = sum(float(m[1]) for m in (re.search(r" E(-?[\d.]+)", l) for l in cmds if l.startswith("G1")) if m)
    assert abs(e) < 0.01, "claw must end where it started"


for u in ("amy", "bob", "amy"):
    g.command(u, "!play")
assert len(g.line) == 2                                   # no double entry
g.tick()
assert g.player == "amy"
g.command("bob", "!left")
assert claw.x == c.X_MAX / 2                              # only the player can move it
for _ in range(20):
    g.command("amy", "!left"); g.command("amy", "!back")
assert (claw.x, claw.d) == (0, 0)                         # stays inside travel
n = len(b.sent)
g.command("amy", "!drop")
assert g.player == "amy" and len(b.sent) == n             # refuses to drop on the chute
g.command("amy", "!right G28; M112")
assert claw.x == c.STEP and not any("M112" in l for l in b.sent)   # chat cannot inject G-code
for _ in range(30):
    g.command("amy", "!right")
assert claw.x == c.X_MAX
n = len(b.sent)
g.command("amy", "!drop")
check_cycle(b.sent[n:])
assert g.player is None and "amy" in open(log).read()     # winner logged
b.win = False
g.tick()
assert g.player == "bob"
for _ in range(20):
    g.command("bob", "!left"); g.command("bob", "!back")
now[0] += 999
n = len(b.sent)
g.tick()                                                  # timeout while parked on the chute
check_cycle(b.sent[n:])
assert g.player is None and "bob" not in open(log).read()
g.command("x", "")
print("all checks passed")
