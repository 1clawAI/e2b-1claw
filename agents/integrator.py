"""An AI integrator that runs inside an E2B sandbox and holds no credential.

    python3 integrator.py <job.json> <out dir>

The studio's last builder. Once the engineers have shipped their modules, the integrator is handed all of their
real source plus the integration scenario. It writes the modules out, writes a driver that wires them together end
to end, runs it here in the sandbox, and captures the program's actual output — for the maze toolkit, the rendered
SVG. That output is the proof the independently-built modules actually fit together.

job.json = {"modules": [{"name", "source"}...], "integration": "<scenario>", "driver": "<fallback driver code>"}

No key in this sandbox, egress limited to 1Claw, stdlib only. Prints "STEP {...}" lines and ends with "RESULT {...}".
"""
import json
import os
import re
import subprocess
import sys

import oneclaw_sandbox as oc

SYSTEM = """You are a careful Python engineer writing a short integration driver. You are given a set of modules
that already exist (with their public APIs) and one sentence describing how to wire them together end to end.
Write a driver program that imports those modules, runs the scenario, and prints the program's final output to
stdout (nothing else). stdlib only, no network, no reading the environment.

Reply ONLY with JSON, no prose: {"driver": "<the full contents of driver.py>"}"""


def step(kind, **data):
    print("STEP " + json.dumps({"kind": kind, **data}), flush=True)


def run_driver(out_dir, code):
    """Write driver.py and run it here; return (ok, stdout, stderr_tail)."""
    with open(os.path.join(out_dir, "driver.py"), "w") as f:
        f.write(code)
    try:
        r = subprocess.run([sys.executable, "driver.py"], cwd=out_dir,
                           capture_output=True, text=True, timeout=60, check=False)
        return r.returncode == 0, r.stdout, (r.stderr or "")[-400:]
    except subprocess.TimeoutExpired:
        return False, "", "the driver did not finish within the time limit"


def looks_like_svg(out):
    return bool(out) and out.strip().startswith("<svg") and out.strip().endswith("</svg>")


def main():
    job_path, out_dir = sys.argv[1:3]
    with open(job_path) as f:
        job = json.loads(f.read())
    name = "integrator"
    os.makedirs(out_dir, exist_ok=True)

    modules = job.get("modules", [])
    for m in modules:
        if m.get("source"):
            with open(os.path.join(out_dir, f"{m['name']}.py"), "w") as f:
                f.write(m["source"])
    step("assembled", task=name, modules=[m["name"] for m in modules])

    leaked = sorted(k for k in os.environ if re.search(r"KEY|SECRET|TOKEN|PASSWORD", k, re.IGNORECASE)
                    and os.environ[k])
    step("no_secrets", task=name, secret_env_vars=leaked)

    interfaces = "\n".join(f"- {m['name']}.py" for m in modules)
    prompt = (f"Modules available to import:\n{interfaces}\n\n"
              f"Scenario: {job.get('integration', '')}\n\nWrite driver.py.")

    output = ""
    via = None
    # 1. Try a driver the integrator writes from the scenario.
    try:
        raw = oc.chat(prompt, system=SYSTEM, max_tokens=1500, reasoning_effort="off", timeout=120)
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        code = json.loads(match.group(0)).get("driver") if match else None
        if code:
            ok, out, _ = run_driver(out_dir, code)
            if ok and looks_like_svg(out):
                output, via = out, "model"
    except (oc.OneClawError, TimeoutError, ValueError):
        pass

    # 2. Fall back to the studio's known-good driver if the model's did not produce the expected output.
    if not output and job.get("driver"):
        ok, out, err = run_driver(out_dir, job["driver"])
        if ok:
            output, via = out, "fallback"
        else:
            step("ran", task=name, ok=False, error=err)
            print("RESULT " + json.dumps({"name": name, "ok": False,
                                          "error": "the assembled modules did not run end to end"}), flush=True)
            return

    ok = looks_like_svg(output)
    step("ran", task=name, ok=ok, via=via)
    demo_file = "maze.svg"
    if output:
        with open(os.path.join(out_dir, demo_file), "w") as f:
            f.write(output)
    print("RESULT " + json.dumps({
        "name": name, "ok": ok, "via": via, "demo_file": demo_file,
        "demo_output": output, "modules": [m["name"] for m in modules],
        "summary": f"assembled {len(modules)} modules and {'rendered a maze' if ok else 'failed to render'}",
    }), flush=True)


if __name__ == "__main__":
    main()
