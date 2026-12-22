from collections.abc import Mapping

SWITCH = "ARTY_KEY_PROXY"
SWITCHED_ON = "on"
RUN_AS = "/usr/bin/setpriv"


def is_key_proxy_on(environment: Mapping[str, str]) -> bool:
    return environment.get(SWITCH, "").strip().lower() == SWITCHED_ON


def behind_key_proxy(name: str, spec):
    settings = spec.get("key_proxy") if isinstance(spec, dict) else None
    if settings is None:
        return spec
    account, extra = (settings.get("account"), settings.get("env")) if isinstance(settings, dict) else (None, None)
    if not isinstance(account, str) or not account or not isinstance(extra, dict):
        raise ValueError(f"tool server {name}: key_proxy needs an account and an env")
    if not isinstance(spec.get("command"), str) or not isinstance(spec.get("args", []), list):
        return spec
    return {**spec, "command": RUN_AS,
            "args": [f"--reuid={account}", f"--regid={account}", "--clear-groups", "--", spec["command"], *spec.get("args", [])],
            "env": {**spec.get("env", {}), **extra}}
