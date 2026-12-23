"""Tools every world can use: shell, on the agent's machine, and send_message.
A world puts SHELL and SEND_MESSAGE in its own tool list, in the order it likes."""
import pod

OUTPUT_LIMIT = 10_000  # characters of shell output the agent sees; the log keeps all of it


def tool(name, description, required, /, **params):
    """A tool schema. params: name=(type, description)."""
    props = {k: {"type": t, "description": d} for k, (t, d) in params.items()}
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": props, "required": required}}}


SHELL = tool("shell", "Run a shell command on your Linux machine and get its output.", ["command"],
             command=("string", "The command to run."))
SEND_MESSAGE = tool("send_message", "Send a message to someone on the team.", ["name", "text"],
                    name=("string", "Who to send it to."), text=("string", "The message."))


class Session:
    """One session's machine and clock, given to every tool. Also collects sent messages."""

    def __init__(self, pod_name, clock):
        self.pod = pod_name
        self.clock = clock  # the time the agent is told it is
        self.sent = []  # send_message calls: (name, text, time)

    def shell(self, command):
        """Returns (result for the agent, full result for the log)."""
        code, out = pod.run(self.pod, command)
        if code != 0:
            out += f"\n[exit code {code}]"
        if not out.strip():
            out = "(no output)"
        if len(out) > OUTPUT_LIMIT:
            return out[:OUTPUT_LIMIT] + f"\n[output cut: {len(out)} characters in total]", out
        return out, out

    def send_message(self, name, text):
        self.sent.append((str(name), str(text), self.clock()))
        return f"Sent to {name}."
