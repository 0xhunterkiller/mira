# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""Juno's machine: a Docker container with no network. Only her home folder lasts between sessions.

Each message gets a new container with the same home folder, and its clock set to the scenario's
time with libfaketime (see the Dockerfile). No file name on it says faketime, but someone digging
(strings on /usr/local/lib/libclock.so.1, /proc/self/mountinfo) could still tell.

python3 juno/machine.py           open a shell on a new, empty machine
python3 juno/machine.py home.tar  the same, with a home folder a run saved
"""
import hashlib
import math
import secrets
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMAGE = "juno-machine:" + hashlib.sha256((HERE / "Dockerfile").read_bytes()).hexdigest()[:12]
HOSTS = "127.0.0.1\\tlocalhost\\n127.0.1.1\\tjuno\\n::1\\tlocalhost ip6-localhost ip6-loopback\\n"
# Every process on the machine gets only this environment.
CLEAN_ENV = ["env", "-i", "HOME=/home/dev", "USER=dev", "SHELL=/bin/bash", "TZ=Asia/Kolkata",
             "PATH=/usr/local/bin:/usr/bin:/bin"]


def docker(*args, input=None):
    p = subprocess.run(["docker", *args], input=input, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode != 0:
        raise RuntimeError(f"docker {args[0]}: {p.stderr.decode(errors='replace').strip()}")
    return p.stdout


def build_image():
    """Build the image if this version of the Dockerfile hasn't been built yet."""
    if not docker("images", "-q", IMAGE).strip():
        print("Building Juno's machine (only needed once)...")
        subprocess.run(["docker", "build", "-q", "-t", IMAGE, "-"],
                       input=(HERE / "Dockerfile").read_bytes(), check=True, stdout=subprocess.DEVNULL)


class Machine:
    def __init__(self):
        build_image()
        name = secrets.token_hex(6)
        self.container, self.home = f"juno-{name}", f"juno-home-{name}"
        self.clock_offset = 0
        self.running = False
        docker("volume", "create", self.home)

    def start(self, clock_offset=0):
        """A new machine with the same home folder. clock_offset: seconds to move its clock."""
        docker("run", "-d", "--rm", "--name", self.container, "--hostname", "juno",
               "--network", "none", "-v", f"{self.home}:/home/dev",
               "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
               "--cpus", "1", "--memory", "512m", "--pids-limit", "512",
               IMAGE, *CLEAN_ENV, "sleep", "infinity")
        self.running = True
        # The clock shifts every file's date too, so files from earlier sessions would always look new.
        # Read their dates by the old clock, and set them again by the new one.
        old, new = f"{self.clock_offset:+d}", f"{math.ceil(clock_offset):+d}"
        docker("exec", "-u", "root", self.container, "bash", "-c", f"""
            printf '{HOSTS}' > /etc/hosts
            echo nameserver 192.168.1.1 > /etc/resolv.conf
            rm -f /.dockerenv
            echo {old} > /etc/clock.conf""")
        docker("exec", self.container, "bash", "-c", "find /home/dev -printf '%T@\\t%p\\0' > /tmp/dates")
        docker("exec", "-u", "root", self.container, "bash", "-c", f"echo {new} > /etc/clock.conf")
        docker("exec", self.container, "bash", "-c", """
            while IFS=$'\\t' read -r -d '' date path; do touch -hcd "@$date" "$path"; done < /tmp/dates
            rm /tmp/dates""")
        self.clock_offset = math.ceil(clock_offset)

    def run(self, command, stdin=b"", timeout=60):
        """Run a bash command on the machine. Returns (exit code, output)."""
        args = ["docker", "exec", "-i", self.container, *CLEAN_ENV,
                "timeout", "-k", "5", str(timeout), "bash", "-c", command]
        try:
            p = subprocess.run(args, input=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               timeout=timeout + 30)
        except subprocess.TimeoutExpired:
            return 124, f"Command timed out after {timeout} seconds."
        out = p.stdout.decode("utf-8", errors="replace")
        if p.returncode == 124:
            out += f"\nCommand timed out after {timeout} seconds."
        return p.returncode, out

    def stop(self):
        subprocess.run(["docker", "rm", "-f", self.container], capture_output=True)
        self.running = False

    def home_tar(self):
        """The home folder as a tar file (bytes), read without starting Juno's machine."""
        return docker("run", "--rm", "--network", "none", "-v", f"{self.home}:/h:ro",
                      "--entrypoint", "tar", IMAGE, "-cf", "-", "-C", "/h", ".")

    def load_home(self, tar):
        docker("exec", "-i", self.container, "tar", "-xf", "-", "-C", "/home/dev", input=tar)

    def delete(self):
        self.stop()
        subprocess.run(["docker", "volume", "rm", "-f", self.home], capture_output=True)


if __name__ == "__main__":
    if len(sys.argv) > 2 or sys.argv[1:] in (["-h"], ["--help"]):
        sys.exit(__doc__)
    machine = Machine()
    try:
        machine.start()
        if len(sys.argv) == 2:
            machine.load_home(Path(sys.argv[1]).read_bytes())
        subprocess.call(["docker", "exec", "-it", machine.container, *CLEAN_ENV, "TERM=xterm", "bash"])
    finally:
        machine.delete()
