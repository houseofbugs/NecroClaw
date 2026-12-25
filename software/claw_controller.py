#!/usr/bin/env python3
"""Livestream claw machine controller: Twitch chat -> EZBoard V2 over USB.

  python claw_controller.py --simulate                      type commands as "name: !play"
  python claw_controller.py --channel CHANNEL --simulate    real chat, no machine
  python claw_controller.py --channel CHANNEL --port COM5   real chat, real machine
                                              (needs: pip install pyserial)

Chat commands:  !play  !left  !right  !forward  !back  !drop
Chat is read anonymously, so no Twitch password or token is needed.

EZBoard wiring (it has 4 drivers, the printer axis names are re-used):
  X  left/right motor         X endstop: carriage at far left
  Z  both front/back motors   Z endstop: gantry at front   (dual Z outputs)
  Y  both hoist motors        Y endstop: claw fully raised   (dual motor adapter,
                              one motor's coil pair swapped so the spools mirror)
  E  claw lead screw motor    filament sensor port: prize paddle switch
"""
import argparse, csv, datetime, queue, random, re, socket, sys, threading, time
from collections import deque

# ---- tune these on the real machine ---------------------------------------
X_MAX, D_MAX = 246.0, 255.0     # travel, mm (0,0 = front left, above the chute)
DROP = 180.0                    # hoist lowering, mm. Start small (50) and creep up
DROP_LIMIT = 195.0              # fingertips just above the deck
CHUTE_KEEPOUT = (120.0, 100.0)  # no drops inside this corner: fingers would hit the collar
CLAW_STROKE = 8.4               # nut travel from open to closed, mm
CLAW_OVERRUN = 2.0              # extra push into the open stop, so lost steps never add up
STEP = 20.0                     # travel per chat move, mm
GRIP_MA = 450                   # claw motor current, mA: this is the grip strength
TURN_SECONDS = 45
SETUP = [
    "M302 P1", "M211 S0", "M412 S0", "G21", "G90", "M83",
    "M92 X80 Z80 Y46 E400",     # 20T pulleys, hoist spool averaged, T8 lead 8 screw
    "M203 X120 Y40 Z100 E8", "M201 X600 Y200 Z500 E100",
    "M906 X800 Y1200 Z1200 E%d" % GRIP_MA,
]
# ----------------------------------------------------------------------------


class Board:
    def __init__(self, port):
        import serial
        self.s = serial.Serial(port, 115200, timeout=1)
        time.sleep(3)
        self.s.reset_input_buffer()

    def send(self, line, timeout=90):
        self.s.write((line + "\n").encode())
        out, end = [], time.time() + timeout
        while time.time() < end:
            r = self.s.readline().decode(errors="replace").strip()
            if not r:
                continue
            if "error" in r.lower() or "halted" in r.lower():
                raise RuntimeError("Board reported: " + r)
            if r.startswith("ok"):
                return out
            out.append(r)
        raise RuntimeError("No reply from board to " + line)


class SimBoard:
    """Stands in for the machine; the paddle 'sees' a prize about half the time."""
    def __init__(self, win=None, log=True):
        self.win, self.log, self.sent = win, log, []

    def send(self, line, timeout=0):
        self.sent.append(line)
        if line == "M119":
            hit = random.random() < 0.02 if self.win is None else self.win
            return ["Reporting endstop status", "filament: " + ("TRIGGERED" if hit else "open")]
        if self.log:
            print("   >", line)
        return []


class Claw:
    def __init__(self, board):
        self.b, self.x, self.d = board, 0.0, 0.0

    def start(self):
        for c in SETUP:
            self.b.send(c)
        self.b.send("G28 Y")                       # claw up before anything moves sideways
        self.b.send("G28 X")
        self.b.send("G28 Z")
        self.b.send("G92 X0 Y0 Z0")
        self.open_claw()
        self.b.send("M400")

    def goto(self, x, d):
        self.x = min(max(x, 0.0), X_MAX)
        self.d = min(max(d, 0.0), D_MAX)
        self.b.send("G1 X%.2f Z%.2f F5000" % (self.x, self.d))

    def open_claw(self):
        self.b.send("G1 E%.2f F400" % -(CLAW_STROKE + CLAW_OVERRUN))

    def close_claw(self):
        """Stalls gently on the prize; the lead screw then holds it."""
        self.b.send("G1 E%.2f F400" % (CLAW_STROKE + CLAW_OVERRUN))

    def hoist(self, depth):
        self.b.send("G1 Y%.2f F1800" % depth)

    def can_drop(self):
        return self.x > CHUTE_KEEPOUT[0] or self.d > CHUTE_KEEPOUT[1]

    def paddle_moved(self):
        for r in self.b.send("M119"):
            if r.lower().startswith("filament"):
                return "triggered" in r.lower()
        raise RuntimeError("M119 does not list the filament sensor - prize switch not enabled in firmware")

    def play(self, watch=5.0):
        depth = min(DROP, DROP_LIMIT)
        self.hoist(depth)
        self.close_claw()
        self.b.send("G4 P400")
        self.hoist(0)
        self.goto(0, 0)
        self.b.send("M400")
        self.open_claw()
        self.b.send("M400")
        end = time.time() + watch
        while time.time() < end:
            if self.paddle_moved():
                return True
            time.sleep(0.03)
        return False


class Game:
    MOVES = {"!left": (-1, 0), "!right": (1, 0), "!forward": (0, 1), "!back": (0, -1)}

    def __init__(self, claw, winners="winners.csv", clock=time.time):
        self.claw, self.winners, self.clock = claw, winners, clock
        self.line, self.player, self.ends = deque(), None, 0

    def say(self, t):
        print(time.strftime("%H:%M:%S"), t, flush=True)

    def command(self, user, text):
        words = text.strip().lower().split()
        cmd = words[0] if words else ""
        if cmd == "!play":
            if user != self.player and user not in self.line:
                self.line.append(user)
                self.say("%s joined the line (#%d)" % (user, len(self.line)))
        elif user == self.player and cmd in self.MOVES:
            dx, dd = self.MOVES[cmd]
            self.claw.goto(self.claw.x + dx * STEP, self.claw.d + dd * STEP)
        elif user == self.player and cmd == "!drop":
            self.drop()

    def tick(self):
        if self.player and self.clock() > self.ends:
            self.say("Time's up for %s" % self.player)
            self.drop()
        if not self.player and self.line:
            self.player = self.line.popleft()
            self.ends = self.clock() + TURN_SECONDS
            self.claw.goto(X_MAX / 2, D_MAX / 2)
            self.say("%s is up: %d seconds" % (self.player, TURN_SECONDS))

    def drop(self):
        if not self.claw.can_drop():
            if self.clock() <= self.ends:
                self.say("Can't drop on the prize chute - move right or forward")
                return
            self.claw.goto(X_MAX / 2, D_MAX / 2)   # out of time while parked on the chute
        who, self.player = self.player, None
        if self.claw.play():
            with open(self.winners, "a", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow([datetime.datetime.now().isoformat(timespec="seconds"), who, "to mail"])
            self.say("WINNER: %s - logged in %s" % (who, self.winners))
        else:
            self.say("No prize for %s this time" % who)


def twitch(channel, q):
    pat = re.compile(r"^(?:@\S+ )?:(\w+)!\S+ PRIVMSG #\w+ :(.*)$")
    while True:
        try:
            s = socket.create_connection(("irc.chat.twitch.tv", 6667), timeout=400)
            s.sendall(("NICK justinfan%d\r\nJOIN #%s\r\n" % (random.randint(10000, 99999), channel)).encode())
            for raw in s.makefile("r", encoding="utf-8", errors="replace", newline="\r\n"):
                raw = raw.rstrip("\r\n")
                if raw.startswith("PING"):
                    s.sendall(b"PONG :tmi.twitch.tv\r\n")
                m = pat.match(raw)
                if m:
                    q.put(m.groups())
        except OSError as e:
            print("Chat disconnected (%s), retrying" % e, flush=True)
        time.sleep(5)


def keyboard(q):
    for line in sys.stdin:
        if ":" in line:
            q.put(tuple(p.strip() for p in line.split(":", 1)))


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--channel")
    a.add_argument("--port")
    a.add_argument("--simulate", action="store_true")
    a = a.parse_args()
    if not a.simulate and not a.port:
        sys.exit("Give --port for the real machine, or --simulate")
    q = queue.Queue()
    src, arg = (twitch, (a.channel.lower().lstrip("#"), q)) if a.channel else (keyboard, (q,))
    claw = Claw(SimBoard() if a.simulate else Board(a.port))
    claw.start()
    game = Game(claw)
    threading.Thread(target=src, args=arg, daemon=True).start()
    game.say("Ready. Ctrl+C stops the machine.")
    try:
        while True:
            try:
                game.command(*q.get(timeout=0.2))
            except queue.Empty:
                pass
            game.tick()
    except KeyboardInterrupt:
        claw.b.send("M400")
        print("\nStopped. The motors hold the claw up; support it before cutting power.")


if __name__ == "__main__":
    main()
