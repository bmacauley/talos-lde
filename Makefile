#------------------------------------------------
# Makefile for talos-lde
#------------------------------------------------

TALOSCONFIG ?= $(HOME)/.talos/config

install-tools:	## Install tools using mise
	mise install

install-cilium-cli:	## Install Cilium CLI
	uv run python scripts/install-cilium.py --version v0.18.8 --install-dir ~/.local/bin

talos-up: talos-down	## Bring up a Talos cluster
	talosctl cluster create \
	  --name talos-lde \
	  --provisioner docker \
	  --config-patch @talos/cilium-patch.yaml \
	  --controlplanes 1 \
	  --workers 1 \
		--wait=false \
		--skip-k8s-node-readiness-check \
		--skip-kubeconfig
	uv run python scripts/update-kubeconfig.py --cluster-name talos-lde --set-current
# uv run python scripts/install-cilium.py \
# 	--cluster-name talos-lde \
# 	--cilium-version v1.18.2 \
# 	--kube-proxy-replacement=false \
# 	--ipam-mode=kubernetes


talos-down:
	talosctl cluster destroy --name talos-lde --provisioner docker
	rm -f $(TALOSCONFIG)