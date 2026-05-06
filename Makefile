# dotsync dev helpers
#
# Usage:
#   make help                  목록 출력
#   make test                  pytest 실행 (.venv/bin/python3 사용)
#   make local-codenav-shim     generated Codenav shim을 ~/.zshrc managed block에 반영

.PHONY: help test local-codenav-shim print-codenav-shim

PYTHON ?= .venv/bin/python3
ZSHRC ?= $(HOME)/.zshrc

help:
	@echo "Targets:"
	@echo "  test                 Run pytest"
	@echo "  print-codenav-shim    Print generated local Codenav zsh shim"
	@echo "  local-codenav-shim    Install generated local Codenav zsh shim into ZSHRC=$(ZSHRC)"

test:
	@$(PYTHON) -m pytest

print-codenav-shim:
	@$(PYTHON) local_dev/codenav_mcp_management/codenav_zsh_shim.py

local-codenav-shim:
	@$(PYTHON) local_dev/codenav_mcp_management/codenav_zsh_shim.py --install-zshrc --rc-path "$(ZSHRC)"
