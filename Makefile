KIND_VERSION    := v0.33.0
KUBECTL_VERSION := v1.37.0
ARCH            := amd64

KIND    := bin/kind
KUBECTL := bin/kubectl --kubeconfig .kubeconfig --context kind-dev -n platform

.PHONY: tools up shell down

# Pinned kind and kubectl in ./bin, checksums verified. Nothing is installed system-wide.
tools: bin/kind bin/kubectl

bin/kind:
	mkdir -p bin
	curl -fsSLo $@ https://github.com/kubernetes-sigs/kind/releases/download/$(KIND_VERSION)/kind-linux-$(ARCH)
	curl -fsSL https://github.com/kubernetes-sigs/kind/releases/download/$(KIND_VERSION)/kind-linux-$(ARCH).sha256sum \
	  | awk '{print $$1"  $@"}' | sha256sum -c
	chmod +x $@

bin/kubectl:
	mkdir -p bin
	curl -fsSLo $@ https://dl.k8s.io/release/$(KUBECTL_VERSION)/bin/linux/$(ARCH)/kubectl
	echo "$$(curl -fsSL https://dl.k8s.io/release/$(KUBECTL_VERSION)/bin/linux/$(ARCH)/kubectl.sha256)  $@" | sha256sum -c
	chmod +x $@

up: tools
	$(KIND) get clusters | grep -qx dev || \
	  $(KIND) create cluster --config cluster/kind-config.yaml --kubeconfig .kubeconfig
	docker build -t mira:1 cluster
	docker build -t bookings:1 service
	$(KIND) load docker-image mira:1 bookings:1 --name dev
	$(KUBECTL) apply -f cluster/base.yaml
	$(KUBECTL) apply -f service/deploy.yaml
	$(KUBECTL) rollout restart deploy/bookings
	$(KUBECTL) rollout status deploy/bookings

shell:
	python3 agent/pod.py shell

down:
	$(KIND) delete cluster --name dev --kubeconfig .kubeconfig
