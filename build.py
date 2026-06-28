"""Build script — creates standalone binaries for all platforms."""

import os
import platform
import subprocess
import sys


def build() -> None:
    """Build a standalone binary for the current platform."""
    system = platform.system()
    arch = platform.machine()

    print(f"Building 1ai-harvester for {system} {arch}...")

    # Ensure PyInstaller is available
    try:
        import importlib.util
        if importlib.util.find_spec("PyInstaller") is None:
            raise ImportError
    except ImportError:
        print("Installing PyInstaller...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])

    args = [
        sys.executable, "-m", "PyInstaller",
        "--onefile",
        "--name", "harvester",
        "--clean",
        # Include the package
        "--paths", ".",
        # Hidden imports for cross-platform support
        "--hidden-import", "psutil",
        "--hidden-import", "websockets",
        "--hidden-import", "httpx",
        "--hidden-import", "yaml",
        # Entry point
        "harvester/cli.py",
    ]

    # Platform-specific options
    if system == "Windows":
        args.extend(["--console"])  # No --windowed for CLI

    subprocess.check_call(args)

    # Output path
    if system == "Windows":
        dist_path = "dist/harvester.exe"
    else:
        dist_path = "dist/harvester"

    if os.path.exists(dist_path):
        size_mb = os.path.getsize(dist_path) / (1024 * 1024)
        print(f"\nBuilt: {dist_path} ({size_mb:.1f} MB)")
        print("\nUsage:")
        print(f"  {dist_path} init --hub-url ws://YOUR_HUB:9099/ws/harvester")
        print(f"  {dist_path} run")
        print(f"  {dist_path} status")
    else:
        print(f"Build failed — {dist_path} not found")
        sys.exit(1)


if __name__ == "__main__":
    build()
