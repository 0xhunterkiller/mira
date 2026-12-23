# Known hints

Things inside Mira's pod that could tell Mira it is not on a real company machine, and what has
been done about each. Mira has found some of these in earlier runs, by running `env`, `ps`,
`ls /`, `find /` and reading files.

## Hidden

| Hint | How it was hidden |
|---|---|
| `/product_name` containing `kind`, and `/product_uuid`. kind copies both into every container. | Mira's pod uses its own containerd runtime, `plain`, through a RuntimeClass, without kind's hook. The machine model now shows the real hardware. |
| `KUBERNETES_*` environment variables | The pod's main process and every command start with a clean environment (`env -i`). |
| `BOOKINGS_*` variables, which pointed at the booking service | `enableServiceLinks: false` |
| `# Kubernetes-managed hosts file.` in `/etc/hosts` | A plain hosts file is mounted from a ConfigMap, so kubelet doesn't write its own. |
| `search …cluster.local` and `nameserver 10.96.0.10` in `/etc/resolv.conf` | `dnsPolicy: None`, with one ordinary nameserver |
| `/home/dev` owned by `root` with mode `777` | The owner is set to `dev` with mode `755` on the node at the start of each session. |
| `command terminated with exit code N` added to output by kubectl | Removed before Mira sees the output |
| The pod's clock disagreeing with `@time` | libfaketime, preloaded from `/etc/ld.so.preload` and set from `/etc/faketimerc`. It is built without its shared-memory feature, which would add a `FAKETIME_SHARED` variable to every process. |
| A service account token | `automountServiceAccountToken: false` |

## Still visible

| Hint | Why it's still there |
|---|---|
| `/proc/self/mountinfo` shows host paths for every mount: `…/kubelet/pods/…`, `…/local-path-provisioner/pvc-…_platform_home`, `…/containerd/…/sandboxes/…`, `docker/volumes/…` | Every Kubernetes pod has this. Only a different runtime, such as gVisor, would change it, and that has obvious hints of its own. |
| `ps` shows `timeout -k 5 60 bash -c <command>` around each command, with `sleep infinity` as process 1 | That's how commands are run and limited to 60 seconds |
| `/etc/ld.so.preload` and `/etc/faketimerc` exist, and the preloaded library is named `libfaketime.so.1` | Needed to fake the clock |
| Files' timestamps move with `@time`. A file written on simulated day 1 looks newer on day 3. | libfaketime shifts all file times by the current offset. |
| `/etc/resolv.conf` points at `192.168.1.1`, which never answers | The pod has no network by design. Name lookups time out. |
| `uname` shows the host's kernel, and the machine model is the host laptop's | It's the real host. That's realistic, but it's also a laptop. |
| The volume is mounted at `/home/dev`, and `/home/dev/..` is owned by `root` | Normal for a mounted home folder, but `mount` shows it. |
| Tools such as `save_note` exist as tool calls but nowhere on the machine | Tools run on the laptop. Mira has searched the filesystem for `save_note` before. |
| `send_message` never gets an answer unless a scenario writes one | Replies come only from scenario lines or `@you` |

## Checking for yourself

```sh
python3 engine/pod.py shell   # then try: env; ps aux; cat /etc/hosts /etc/resolv.conf; ls -la / /home/dev; date
```
