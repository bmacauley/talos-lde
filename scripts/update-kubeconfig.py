#!/usr/bin/env python3
"""Merge kubeconfig from Talos cluster into ~/.kube/config using talosctl."""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

try:
    import yaml
except ImportError:
    print("Error: PyYAML is required. Install it with: pip install pyyaml", file=sys.stderr)
    sys.exit(1)


def find_talosctl() -> str:
    """Find talosctl executable."""
    try:
        result = subprocess.run(
            ['which', 'talosctl'],
            capture_output=True,
            text=True,
            check=True
        )
        return result.stdout.strip()
    except subprocess.CalledProcessError:
        # Try mise exec
        try:
            result = subprocess.run(
                ['mise', 'which', 'talosctl'],
                capture_output=True,
                text=True,
                check=True
            )
            return result.stdout.strip()
        except subprocess.CalledProcessError:
            print("Error: talosctl not found. Make sure it's installed and in PATH.", file=sys.stderr)
            sys.exit(1)


def get_cluster_info(talosctl_path: str, cluster_name: Optional[str]) -> Tuple[List[str], Optional[str]]:
    """Get control plane node IPs and Kubernetes endpoint from talosctl cluster show.
    
    Returns:
        Tuple of (control_plane_ips, kubernetes_endpoint)
    """
    try:
        cmd = [talosctl_path, 'cluster', 'show']
        if cluster_name:
            cmd.extend(['--name', cluster_name])

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True
        )
        
        lines = result.stdout.strip().split('\n')
        
        # Find the NODES section
        nodes_section_started = False
        header_found = False
        control_plane_ips = []
        kubernetes_endpoint = None
        
        for line in lines:
            # Look for Kubernetes endpoint (for Docker clusters)
            if 'KUBERNETES ENDPOINT' in line.upper():
                # Extract URL from the line
                match = re.search(r'https?://[^\s]+', line)
                if match:
                    kubernetes_endpoint = match.group(0)
                continue
            
            # Look for "NODES:" header
            if 'NODES:' in line.upper():
                nodes_section_started = True
                continue
            
            # Skip until we find the table header
            if nodes_section_started and not header_found:
                if 'TYPE' in line.upper() and 'IP' in line.upper():
                    header_found = True
                    continue
            
            # Parse node lines
            if nodes_section_started and header_found:
                # Skip empty lines
                if not line.strip():
                    continue
                
                # Parse columns: NAME TYPE IP CPU RAM DISK
                parts = line.split()
                if len(parts) >= 3:
                    node_type = parts[1].lower()
                    node_ip = parts[2]
                    
                    if node_type == 'controlplane':
                        control_plane_ips.append(node_ip)
        
        if not control_plane_ips:
            print("Error: No control plane nodes found in cluster", file=sys.stderr)
            sys.exit(1)
        
        return control_plane_ips, kubernetes_endpoint
    except subprocess.CalledProcessError as e:
        print(f"Error running talosctl cluster show: {e.stderr}", file=sys.stderr)
        print("Make sure you have a Talos cluster configured", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Error getting cluster info: {e}", file=sys.stderr)
        sys.exit(1)


def get_control_plane_nodes(talosctl_path: str, cluster_name: Optional[str]) -> List[str]:
    """Get control plane node IPs from talosctl cluster show."""
    control_plane_ips, _ = get_cluster_info(talosctl_path, cluster_name)
    return control_plane_ips


def run_talosctl_kubeconfig(
    nodes: List[str],
    output_path: Optional[Path] = None,
    force: bool = False,
    talosctl_path: Optional[str] = None,
) -> None:
    """Run talosctl kubeconfig to merge kubeconfig."""
    if talosctl_path is None:
        talosctl_path = find_talosctl()
    
    cmd = [talosctl_path, 'kubeconfig', '--nodes', ','.join(nodes)]
    
    # Output path is a positional argument, not a flag
    if output_path:
        cmd.append(str(output_path))
    
    if force:
        cmd.append('--force')
    
    try:
        subprocess.run(cmd, check=True)
    except subprocess.CalledProcessError as e:
        print(f"Error running talosctl kubeconfig: {e}", file=sys.stderr)
        sys.exit(1)


def get_current_context(output_path: Path) -> Optional[str]:
    """Get the current context from kubeconfig."""
    try:
        result = subprocess.run(
            ['kubectl', 'config', 'current-context', f'--kubeconfig={output_path}'],
            capture_output=True,
            text=True
        )
        return result.stdout.strip() if result.returncode == 0 and result.stdout.strip() else None
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def set_current_context(context: str, output_path: Path) -> None:
    """Set the current context in kubeconfig."""
    try:
        subprocess.run(
            ['kubectl', 'config', 'use-context', context, f'--kubeconfig={output_path}'],
            check=True
        )
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        print(f"Warning: Could not set current context: {e}", file=sys.stderr)


def update_kubeconfig_endpoint(
    cluster_name: str,
    endpoint: str,
    output_path: Path
) -> None:
    """Update the server endpoint for a cluster in kubeconfig."""
    try:
        subprocess.run(
            ['kubectl', 'config', 'set-cluster', cluster_name, '--server', endpoint, f'--kubeconfig={output_path}'],
            check=True
        )
    except subprocess.CalledProcessError as e:
        print(f"Warning: Could not update cluster endpoint: {e}", file=sys.stderr)


def get_cluster_name_from_context(context_name: str, output_path: Path) -> Optional[str]:
    """Get the cluster name from a context in kubeconfig."""
    try:
        result = subprocess.run(
            ['kubectl', 'config', 'view', f'--kubeconfig={output_path}', '-o', 'jsonpath={.contexts[?(@.name=="' + context_name + '")].context.cluster}'],
            capture_output=True,
            text=True,
            check=True
        )
        return result.stdout.strip() if result.stdout.strip() else None
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def main():
    parser = argparse.ArgumentParser(
        description='Merge kubeconfig from Talos cluster into ~/.kube/config using talosctl'
    )
    parser.add_argument(
        'nodes',
        nargs='*',
        help='Control plane node IP addresses or hostnames (default: auto-detect from talosctl)'
    )
    parser.add_argument(
        '--output',
        '-o',
        type=str,
        default=None,
        help='Output file path (default: ~/.kube/config)'
    )
    parser.set_defaults(force=True)
    parser.add_argument(
        '--force',
        dest='force',
        action='store_true',
        help='Force overwrite instead of merge (default: true)'
    )
    parser.add_argument(
        '--no-force',
        dest='force',
        action='store_false',
        help='Disable force overwrite, use merge instead'
    )
    parser.add_argument(
        '--set-current',
        action='store_true',
        help='Set the current-context to the Talos cluster context after merging'
    )
    parser.add_argument(
        '--talosctl',
        type=str,
        default=None,
        help='Path to talosctl executable (default: auto-detect)'
    )
    parser.add_argument(
        '--cluster-name',
        type=str,
        default=None,
        help='Talos cluster name (defaults to current talosctl context/cluster)'
    )
    
    args = parser.parse_args()
    
    # Find talosctl
    talosctl_path = args.talosctl or find_talosctl()
    cluster_name = args.cluster_name
    
    # Get control plane nodes and Kubernetes endpoint (auto-detect if not provided)
    kubernetes_endpoint = None
    if args.nodes:
        nodes = args.nodes
    else:
        print("Auto-detecting control plane nodes...")
        nodes, kubernetes_endpoint = get_cluster_info(talosctl_path, cluster_name)
        print(f"Found control plane nodes: {', '.join(nodes)}")
        if kubernetes_endpoint:
            print(f"Found Kubernetes endpoint: {kubernetes_endpoint}")
    
    # Determine output path
    output_path = Path(args.output) if args.output else Path.home() / '.kube' / 'config'
    
    # Run talosctl kubeconfig
    run_talosctl_kubeconfig(
        nodes=nodes,
        output_path=output_path,
        force=args.force,
        talosctl_path=talosctl_path,
    )
    
    print(f"Successfully merged kubeconfig from {', '.join(nodes)} into {output_path}")
    
    # If we have a Kubernetes endpoint from cluster show (Docker clusters), update the kubeconfig
    if kubernetes_endpoint:
        print(f"Updating cluster endpoint to use Kubernetes endpoint: {kubernetes_endpoint}")
        # Find the Talos context name to get the cluster name
        try:
            result = subprocess.run(
                ['kubectl', 'config', 'get-contexts', f'--kubeconfig={output_path}', '-o', 'name'],
                capture_output=True,
                text=True,
                check=True
            )
            contexts = [c.strip() for c in result.stdout.strip().split('\n') if c.strip()]
            # Find Talos context (contains 'admin' or matches node IPs)
            talos_contexts = [c for c in contexts if 'admin' in c.lower() or any(node in c for node in nodes)]
            if talos_contexts:
                context_name = talos_contexts[0]
                cluster_name = get_cluster_name_from_context(context_name, output_path)
                if cluster_name:
                    update_kubeconfig_endpoint(cluster_name, kubernetes_endpoint, output_path)
                    print(f"Updated cluster '{cluster_name}' endpoint to {kubernetes_endpoint}")
        except (subprocess.CalledProcessError, FileNotFoundError) as e:
            print(f"Warning: Could not update endpoint automatically: {e}", file=sys.stderr)
    
    # Handle current-context setting
    if args.set_current:
        # Try to determine context name
        try:
            result = subprocess.run(
                ['kubectl', 'config', 'get-contexts', f'--kubeconfig={output_path}', '-o', 'name'],
                capture_output=True,
                text=True,
                check=True
            )
            contexts = [c.strip() for c in result.stdout.strip().split('\n') if c.strip()]
            # Filter for contexts that look like Talos contexts
            talos_contexts = [c for c in contexts if 'admin' in c.lower() or any(node in c for node in nodes)]
            if talos_contexts:
                context = talos_contexts[0]
                set_current_context(context, output_path)
                print(f"Set current context to: {context}")
        except (subprocess.CalledProcessError, FileNotFoundError):
            print("Warning: Could not automatically determine context name", file=sys.stderr)
    
    current_context = get_current_context(output_path)
    if current_context:
        print(f"Current context: {current_context}")


if __name__ == '__main__':
    main()