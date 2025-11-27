#!/usr/bin/env python3
"""
Install Cilium into a Talos-in-Docker cluster.

This script:
- Reads the current Kubernetes endpoint from `talosctl cluster show`
- Extracts host/port from `KUBERNETES ENDPOINT`
- Runs `cilium install` with k8sServiceHost/Port set correctly

Usage:
    python scripts/install-cilium.py --cluster-name talos-lde
"""

import argparse
import os
import re
import subprocess
import sys
from typing import Optional, Tuple


def run(cmd: list, *, check: bool = True) -> subprocess.CompletedProcess:
    """Run a subprocess command, echoing it."""
    print("+", " ".join(cmd))
    return subprocess.run(cmd, check=check, text=True, capture_output=False)


def find_talosctl() -> str:
    """Find talosctl executable (PATH or via mise)."""
    for candidate in (["which", "talosctl"], ["mise", "which", "talosctl"]):
        try:
            result = subprocess.run(
                candidate,
                capture_output=True,
                text=True,
                check=True,
            )
            path = result.stdout.strip()
            if path:
                return path
        except subprocess.CalledProcessError:
            continue

    print("Error: talosctl not found. Make sure it's installed and in PATH.", file=sys.stderr)
    sys.exit(1)


def get_kube_endpoint(talosctl_path: str, cluster_name: Optional[str]) -> Tuple[str, int]:
    """Get Kubernetes endpoint host/port from `talosctl cluster show`."""
    cmd = [talosctl_path, "cluster", "show"]
    if cluster_name:
        cmd.extend(["--name", cluster_name])

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError as e:
        print(f"Error running {' '.join(cmd)}: {e.stderr}", file=sys.stderr)
        sys.exit(1)

    endpoint_url: Optional[str] = None
    for line in result.stdout.splitlines():
        if "KUBERNETES ENDPOINT" in line.upper():
            m = re.search(r"https?://\S+", line)
            if m:
                endpoint_url = m.group(0)
            break

    if not endpoint_url:
        print("Error: KUBERNETES ENDPOINT not found in `talosctl cluster show` output.", file=sys.stderr)
        sys.exit(1)

    m = re.match(r"https?://([^:]+):(\d+)", endpoint_url)
    if not m:
        print(f"Error: could not parse endpoint URL: {endpoint_url}", file=sys.stderr)
        sys.exit(1)

    host = m.group(1)
    port = int(m.group(2))
    return host, port


def find_cilium() -> str:
    """Find cilium CLI binary."""
    try:
        result = subprocess.run(["which", "cilium"], capture_output=True, text=True, check=True)
        path = result.stdout.strip()
        if path:
            return path
    except subprocess.CalledProcessError:
        pass

    print("Error: cilium CLI not found. Install it and ensure it's on PATH.", file=sys.stderr)
    sys.exit(1)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Install Cilium into a Talos-in-Docker cluster using the correct API endpoint.",
    )
    parser.add_argument(
        "--cluster-name",
        type=str,
        default=None,
        help="Talos cluster name to use with `talosctl cluster show` (defaults to talosctl's current context).",
    )
    parser.add_argument(
        "--cilium-version",
        type=str,
        default=None,
        help="Cilium version to install (passed to `cilium install --version`).",
    )
    parser.add_argument(
        "--kube-proxy-replacement",
        type=str,
        default="false",
        choices=["true", "false"],
        help="Value for kubeProxyReplacement (default: false).",
    )
    parser.add_argument(
        "--ipam-mode",
        type=str,
        default="kubernetes",
        help="Cilium IPAM mode (default: kubernetes).",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    talosctl_path = find_talosctl()
    cilium_bin = find_cilium()

    host, port = get_kube_endpoint(talosctl_path, args.cluster_name)
    print(f"Detected Kubernetes API endpoint: {host}:{port}")

    cmd = [
        cilium_bin,
        "install",
        "--namespace",
        "kube-system",
        "--set",
        f"ipam.mode={args.ipam_mode}",
        "--set",
        f"kubeProxyReplacement={args.kube_proxy_replacement}",
        "--set",
        f"k8sServiceHost={host}",
        "--set",
        f"k8sServicePort={port}",
        "--set",
        "cgroup.autoMount.enabled=false",
        "--set",
        "cgroup.hostRoot=/sys/fs/cgroup",
    ]

    if args.cilium_version:
        cmd.extend(["--version", args.cilium_version])

    try:
        run(cmd, check=True)
    except subprocess.CalledProcessError as e:
        print(f"Error running Cilium install: {e}", file=sys.stderr)
        sys.exit(e.returncode)


if __name__ == "__main__":
    main()


