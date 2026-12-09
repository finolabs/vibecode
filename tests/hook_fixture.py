"""Read the plugin's exec and shell declarations in manifest tests."""


def target(hook):
    """The Python script argument on Claude Code, or the legacy host command."""
    return hook["args"][0] if "args" in hook else hook["command"]


def argv(hook, root):
    if "args" in hook:
        return [arg.replace("${CLAUDE_PLUGIN_ROOT}", str(root)) for arg in [hook["command"], *hook["args"]]]
    return ["sh", "-c", hook["command"]]
