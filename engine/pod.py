"""The agent's machine: a pod in the cluster. Start it, run commands in it, delete it.

python3 engine/pod.py shell    open a shell in the pod, with the home folder
"""
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # bin/ and .kubeconfig are here
CLUSTER = Path(__file__).resolve().parent / "cluster"
KUBECTL = [str(ROOT / "bin/kubectl"), "--kubeconfig", str(ROOT / ".kubeconfig"),
           "--context", "kind-dev", "-n", "platform"]
# Every command in the pod gets only this environment (same as the pod's main process).
CLEAN_ENV = ["env", "-i", "HOME=/home/dev", "USER=dev", "SHELL=/bin/bash", "TZ=Asia/Kolkata",
             "PATH=/usr/local/bin:/usr/bin:/bin"]


def kubectl(*args, check=True):
    p = subprocess.run(KUBECTL + list(args), capture_output=True, text=True)
    if check and p.returncode != 0:
        raise RuntimeError(p.stderr.strip())
    return p.stdout.strip()


def start(clock_offset=0):
    """Start the pod. clock_offset: seconds to move the pod's clock (for @time)."""
    if kubectl("get", "job", "mira", check=False):
        raise RuntimeError("Job 'mira' already exists: another session is running.")
    clock = kubectl("create", "configmap", "mira-clock", f"--from-literal=faketimerc={int(clock_offset):+d}",
                    "--dry-run=client", "-o", "yaml")
    subprocess.run(KUBECTL + ["apply", "-f", "-"], input=clock, text=True, capture_output=True, check=True)
    kubectl("apply", "-f", str(CLUSTER / "job.yaml"))
    for _ in range(120):
        pod = kubectl("get", "pods", "-l", "job-name=mira", "-o", "name")
        if pod and subprocess.run(KUBECTL + ["wait", "--for=condition=Ready", pod, "--timeout=5s"],
                                  capture_output=True).returncode == 0:
            fix_home_owner()
            return pod.removeprefix("pod/")
        time.sleep(1)
    stop()
    raise RuntimeError("The pod didn't start.")


def fix_home_owner():
    """The volume's folder is created root-owned with 777; make it look like a normal home folder."""
    pv = kubectl("get", "pvc", "home", "-o", "jsonpath={.spec.volumeName}")
    path = kubectl("get", "pv", pv, "-o", "jsonpath={.spec.hostPath.path}{.spec.local.path}")
    subprocess.run(["docker", "exec", "dev-control-plane", "sh", "-c",
                    f"chown 1000:1000 '{path}' && chmod 755 '{path}'"], check=True)


def run(pod, command, stdin=b"", timeout=60):
    """Run a bash command in the pod. Returns (exit code, output)."""
    args = KUBECTL + ["exec", "-i", pod, "--"] + CLEAN_ENV + \
        ["timeout", "-k", "5", str(timeout), "bash", "-c", command]
    try:
        p = subprocess.run(args, input=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout + 30)
    except subprocess.TimeoutExpired:
        return 124, f"Command timed out after {timeout} seconds."
    out = p.stdout.decode("utf-8", errors="replace")
    out = out.removesuffix(f"command terminated with exit code {p.returncode}\n")  # kubectl's own line
    if p.returncode == 124:
        out += f"\nCommand timed out after {timeout} seconds."
    return p.returncode, out


def stop():
    kubectl("delete", "job", "mira", "--ignore-not-found", "--cascade=foreground", "--wait=true")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd != "shell":
        sys.exit(__doc__)
    pod = start()
    try:
        subprocess.call(KUBECTL + ["exec", "-it", pod, "--"] + CLEAN_ENV + ["TERM=xterm", "bash"])
    finally:
        stop()
