"""Prepare and verify the local environment.

The environment counts as ready only when all of these hold: a virtual
environment interpreter that runs, a supported Python version, every required
package importable, a completion marker written after a successful install, and
the compiled frontend in frontend/standalone.

Run ``install.py`` to create or repair the environment and ``install.py --check``
to report whether it is ready to launch.
"""

from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
MARKER = VENV / ".setup-complete"
FRONTEND = ROOT / "frontend" / "standalone" / "index.html"
REQUIREMENTS = ROOT / "requirements.txt"
PACKAGES = ("numpy", "pandas", "matplotlib", "yfinance", "exchange_calendars",
            "nbformat", "nbconvert", "ipykernel", "jupyterlab")
VERSION_PROBE = (
    "import sys; raise SystemExit("
    "0 if sys.version_info[:2] in ((3, 11), (3, 12), (3, 13)) else 1)"
)


def stop(message):
    print(file=sys.stderr)
    print(message, file=sys.stderr)
    print(file=sys.stderr)
    sys.exit(1)


def supported(executable):
    """True when the interpreter starts and reports a supported version."""
    try:
        return (
            subprocess.run(
                [str(executable), "-c", VERSION_PROBE],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            ).returncode
            == 0
        )
    except OSError:
        return False


def interpreters():
    """Candidate interpreters on this machine, in preference order."""
    names = ("python3.13", "python3.12", "python3.11", "python3")
    found = [shutil.which(name) for name in names]
    if sys.platform == "darwin":
        for prefix in ("/opt/homebrew/bin", "/usr/local/bin", "/opt/anaconda3/bin"):
            found += [f"{prefix}/{name}" for name in names]
    elif sys.platform.startswith("linux"):
        found += ["/usr/bin/python3", "/usr/local/bin/python3"]
    ordered = []
    for item in found:
        if item and item not in ordered:
            ordered.append(item)
    return ordered


def relaunch_if_needed():
    """Hand over to a supported interpreter instead of failing outright."""
    if sys.version_info[:2] in ((3, 11), (3, 12), (3, 13)):
        return
    running = os.path.abspath(sys.executable)
    for candidate in interpreters():
        if os.path.abspath(candidate) == running or not supported(candidate):
            continue
        print(f"This installer was started with Python {sys.version.split()[0]}.")
        print(f"Restarting it with {candidate}.")
        os.execv(candidate, [candidate, str(Path(__file__).resolve()), *sys.argv[1:]])
    stop(
        "This installer needs Python 3.11, 3.12 or 3.13, and none was found.\n"
        f"It was started with Python {sys.version.split()[0]}.\n"
        "Install a supported version from https://www.python.org/downloads/ "
        "and run the installer again."
    )


def requirements_digest():
    try:
        return hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest()
    except OSError:
        return ""


def missing_packages():
    """Names of required packages that cannot be imported in the environment."""
    probe = "".join(f"import {name}\n" for name in PACKAGES)
    try:
        healthy = (
            subprocess.run(
                [str(PYTHON), "-c", probe],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            ).returncode
            == 0
        )
    except OSError:
        return list(PACKAGES)
    if healthy:
        return []
    missing = []
    for name in PACKAGES:
        code = subprocess.run(
            [str(PYTHON), "-c", f"import {name}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).returncode
        if code != 0:
            missing.append(name)
    return missing


def problems():
    """Everything that still stops the application from starting."""
    if not supported(PYTHON):
        return ["the Python environment is missing or cannot run on this machine"]
    issues = []
    if not MARKER.exists():
        issues.append("setup did not finish, so no completion marker exists")
    else:
        try:
            state = json.loads(MARKER.read_text())
        except (OSError, ValueError):
            state = {}
        if not isinstance(state, dict) or state.get("requirements") != requirements_digest():
            issues.append("requirements.txt changed after the last setup")
    missing = missing_packages()
    if missing:
        issues.append("missing packages: " + ", ".join(missing))
    if not FRONTEND.exists():
        issues.append("the compiled frontend is missing from frontend/standalone")
    return issues


def build_frontend():
    """Only used when the submission is missing its compiled assets."""
    npm = shutil.which("npm")
    node = shutil.which("node")
    if not npm or not node:
        stop(
            "The compiled frontend in frontend/standalone is missing and Node.js is not available.\n"
            "Restore frontend/standalone from the submission ZIP, or install Node.js 22.12 or\n"
            "newer from https://nodejs.org/ and run this installer again."
        )
    try:
        major, minor = (
            int(part)
            for part in subprocess.check_output(
                [node, "-p", "process.versions.node"], text=True
            ).strip().split(".")[:2]
        )
    except (OSError, ValueError, subprocess.CalledProcessError):
        stop("The Node.js version could not be read. Install Node.js 22.12 or newer.")
    if (major, minor) < (22, 12):
        stop(
            f"Node.js {major}.{minor} is too old. Install 22.12 or newer from https://nodejs.org/"
        )
    print("Building the frontend from source.")
    for command in (["ci", "--no-audit", "--no-fund"], ["run", "build:local"]):
        code = subprocess.run([npm, *command], cwd=ROOT / "frontend").returncode
        if code != 0:
            stop(
                "The frontend build failed. Read the messages above, then run this installer again."
            )


def install():
    if VENV.exists() and not supported(PYTHON):
        print("Removing a Python environment that cannot run on this machine.")
        shutil.rmtree(VENV, ignore_errors=True)

    if not supported(PYTHON):
        print(f"Creating a virtual environment with Python {sys.version.split()[0]}.")
        try:
            venv.create(VENV, with_pip=True)
        except Exception as exc:
            # A partial new environment would prevent the next launcher candidate from retrying.
            shutil.rmtree(VENV, ignore_errors=True)
            stop(
                "The virtual environment could not be created with this Python.\n"
                f"{exc}\n"
                "Try another supported interpreter, for example: python3.12 install.py"
            )

    if not supported(PYTHON):
        stop(
            "The virtual environment was created but its interpreter does not start.\n"
            "Delete the .venv folder and run the installer again with a supported Python."
        )

    # From here the environment is being changed, so any earlier marker is void.
    # An interrupted run therefore leaves no marker and the next launch repairs it.
    MARKER.unlink(missing_ok=True)

    print("Installing the required Python packages.")
    code = subprocess.run(
        [
            str(PYTHON),
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--upgrade",
            "-r",
            "requirements.txt",
        ],
        cwd=ROOT,
    ).returncode
    if code != 0:
        stop(
            "The Python packages could not be installed, so no completion marker was written.\n"
            "Check the internet connection and run the installer again; it resumes from here."
        )

    missing = missing_packages()
    if missing:
        stop(
            "These packages still cannot be imported: " + ", ".join(missing) + "\n"
            "No completion marker was written. Run the installer again to repair the environment."
        )

    if not FRONTEND.exists():
        build_frontend()

    MARKER.write_text(
        json.dumps(
            {
                "python": sys.version.split()[0],
                "requirements": requirements_digest(),
                "packages": list(PACKAGES),
            },
            indent=2,
        )
        + "\n"
    )
    print("Setup complete. Double-click start.command, or start.bat on Windows.")


def main(arguments):
    if "--check" in arguments:
        issues = problems()
        if issues:
            print("The local environment is not ready:")
            for issue in issues:
                print(f"  - {issue}")
            sys.exit(1)
        print("The environment is ready.")
        return
    relaunch_if_needed()
    install()


if __name__ == "__main__":
    main(sys.argv[1:])
