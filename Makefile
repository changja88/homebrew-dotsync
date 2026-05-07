# dotsync dev helpers
#
# Usage:
#   make help                  목록 출력
#   make test                  pytest 실행 (.venv/bin/python3 사용)
#   make release               인터랙티브 릴리스 (patch/minor/major 선택)
#   make local-codenav-shim     generated Codenav shim을 ~/.zshrc managed block에 반영

.PHONY: help test release local-codenav-shim print-codenav-shim

PYTHON ?= .venv/bin/python3
ZSHRC ?= $(HOME)/.zshrc

help:
	@echo "Targets:"
	@echo "  test                 Run pytest"
	@echo "  release              Interactive release: bumps version, tags, pushes, patches sha256"
	@echo "  print-codenav-shim    Print generated local Codenav zsh shim"
	@echo "  local-codenav-shim    Install generated local Codenav zsh shim into ZSHRC=$(ZSHRC)"

test:
	@$(PYTHON) -m pytest

release:
	@bash scripts/release.sh

print-codenav-shim:
	@$(PYTHON) local_dev/codenav_mcp_management/codenav_zsh_shim.py

local-codenav-shim:
	@$(PYTHON) local_dev/codenav_mcp_management/codenav_zsh_shim.py --install-zshrc --rc-path "$(ZSHRC)"
