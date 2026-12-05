#!/usr/bin/env bash
# memo-bridge installer.
#   curl -fsSL https://raw.githubusercontent.com/franscottadev/p-memo-addon/v0.2.3/install.sh | bash
#
# What it does: (1) makes sure memo is installed (installing it with memo's own official installer,
# only after asking), (2) installs memo-bridge in an isolated environment, (3) launches the setup wizard.
# It never touches an existing memo or its vault.
set -euo pipefail

APP_NAME="memo-bridge"
REPO_URL="https://github.com/franscottadev/p-memo-addon.git"
DEFAULT_VERSION="0.2.3"
MEMO_VERSION_PINNED="4.16.0"
MEMO_INSTALL_URL="https://raw.githubusercontent.com/jagoff/memo/v${MEMO_VERSION_PINNED}/install.sh"

WIZARD_DONE=0
STEP=0
TOTAL=4
USE_FANCY=false
BOLD=""; DIM=""; RED=""; GREEN=""; YELLOW=""; BLUE=""; CYAN=""; RESET=""

setup_ui() {
  if [[ -t 1 && -z "${NO_COLOR:-}" && "${TERM:-dumb}" != "dumb" ]]; then
    USE_FANCY=true
    BOLD=$'\033[1m'; DIM=$'\033[2m'; RED=$'\033[31m'; GREEN=$'\033[32m'
    YELLOW=$'\033[33m'; BLUE=$'\033[34m'; CYAN=$'\033[36m'; RESET=$'\033[0m'
  fi
}

banner() {
  printf '\n%s%s  memo-bridge%s\n' "$BOLD" "$CYAN" "$RESET"
  printf '%s  una sola memoria para ChatGPT, Claude y Claude Code%s\n' "$DIM" "$RESET"
  printf '%s  ────────────────────────────────────────%s\n' "$DIM" "$RESET"
}

phase() { STEP=$((STEP + 1)); printf '\n%s%s▶ [%d/%d] %s%s\n' "$BOLD" "$BLUE" "$STEP" "$TOTAL" "$1" "$RESET"; }
say()   { printf '  %s·%s %s\n' "$DIM" "$RESET" "$*"; }
ok()    { printf '  %s✓%s %s\n' "$GREEN" "$RESET" "$*"; }
warn()  { printf '  %s!%s %s\n' "$YELLOW" "$RESET" "$*" >&2; }
die()   { printf '  %s✗ error:%s %s\n' "$RED" "$RESET" "$*" >&2; exit 1; }

# Ask a yes/no question. Reads from /dev/tty so it works under `curl | bash`.
# With MEMO_BRIDGE_YES=1 (or no terminal at all) the default is used.
ask_yes_no() {
  local prompt="$1" default="${2:-Y}" reply=""
  if [[ "${MEMO_BRIDGE_YES:-0}" == "1" ]]; then
    [[ "$default" == "Y" ]] && return 0 || return 1
  fi
  if [[ -r /dev/tty ]] && { : </dev/tty; } 2>/dev/null; then
    read -r -p "  ${YELLOW}?${RESET} ${prompt} " reply </dev/tty || reply=""
  else
    [[ "$default" == "Y" ]] && return 0 || return 1
  fi
  reply="${reply:-$default}"
  [[ "$reply" =~ ^[YySs]$ ]]
}

have() { command -v "$1" >/dev/null 2>&1; }

find_memo() {
  if have memo; then command -v memo; return 0; fi
  if [[ -x "$HOME/.local/bin/memo" ]]; then printf '%s\n' "$HOME/.local/bin/memo"; return 0; fi
  return 1
}

install_spec() {
  if [[ -n "${MEMO_BRIDGE_SPEC:-}" ]]; then
    printf '%s\n' "$MEMO_BRIDGE_SPEC"
  else
    printf 'git+%s@v%s\n' "$REPO_URL" "${MEMO_BRIDGE_VERSION:-$DEFAULT_VERSION}"
  fi
}

phase_env() {
  phase "Revisando el entorno"
  [[ "$(uname -s)" == "Darwin" ]] || die "memo-bridge solo soporta macOS (memo también)."
  ok "macOS $(sw_vers -productVersion 2>/dev/null || echo '?') · $(uname -m)"
  if have uv; then say "instalador: uv"
  elif have pipx; then say "instalador: pipx"
  else say "no encontré uv ni pipx; instalaré pipx"; fi
}

phase_memo() {
  phase "memo (requisito)"
  local memo_bin
  if memo_bin="$(find_memo)"; then
    ok "memo encontrado: $("$memo_bin" --version 2>/dev/null || echo "$memo_bin")"
    say "Me acoplo a tu memo y a tu vault tal cual. No se reinstala, no se actualiza y no se borra nada."
    return 0
  fi
  warn "memo no está instalado."
  [[ "$(uname -m)" == "arm64" ]] || die "memo requiere Apple Silicon (arm64)."
  cat <<EOF

  memo-bridge necesita memo. Voy a usar su instalador oficial, sin cambios:
      curl -fsSL ${MEMO_INSTALL_URL} | bash
  Eso hace, entre otras cosas (ver el script antes si quieres):
    • instala memo ${MEMO_VERSION_PINNED} con pipx/uv
    • descarga modelos locales: ~1 GB ahora, ~6 GB más en segundo plano
    • configura Claude Code/Codex (hooks, statusline) y un proxy que edita settings.json
    • crea un vault nuevo en ~/Documents/memo (o en MEMO_DATA_DIR si lo defines)

EOF
  if ask_yes_no "¿Instalo memo ahora? [S/n]" Y; then
    curl -fsSL "$MEMO_INSTALL_URL" | bash || die "el instalador de memo falló (ver arriba)."
    memo_bin="$(find_memo)" || die "memo se instaló pero no está en el PATH. Abre una terminal nueva y reintenta."
    ok "memo instalado: $("$memo_bin" --version 2>/dev/null)"
  else
    die "memo es un requisito. Instálalo con: curl -fsSL ${MEMO_INSTALL_URL} | bash   y vuelve a correr este instalador."
  fi
}

ensure_pipx() {
  have pipx && return 0
  if have brew; then
    say "instalando pipx con Homebrew"
    brew install pipx >/dev/null || die "no pude instalar pipx con brew"
  else
    say "instalando pipx con pip --user"
    python3 -m pip install --user pipx >/dev/null || die "no pude instalar pipx"
    export PATH="$HOME/.local/bin:$PATH"
  fi
}

phase_bridge() {
  phase "Instalando memo-bridge"
  local spec; spec="$(install_spec)"
  say "fuente: $spec"
  if have uv; then
    uv tool install --force "$spec" >/dev/null 2>&1 || uv tool install --force "$spec" || die "uv no pudo instalar memo-bridge"
  else
    ensure_pipx
    pipx install --force "$spec" >/dev/null 2>&1 || pipx install --force "$spec" || die "pipx no pudo instalar memo-bridge"
  fi
  export PATH="$HOME/.local/bin:$PATH"
  have memo-bridge || die "memo-bridge se instaló pero no está en el PATH (agrega ~/.local/bin a tu PATH)."
  ok "memo-bridge listo: $(command -v memo-bridge)"
}

phase_wizard() {
  phase "Asistente de configuración"
  if [[ "${MEMO_BRIDGE_SKIP_WIZARD:-0}" == "1" ]]; then
    say "saltado (MEMO_BRIDGE_SKIP_WIZARD=1). Ejecútalo cuando quieras: memo-bridge setup"
    return 0
  fi
  if [[ -r /dev/tty ]] && { : </dev/tty; } 2>/dev/null; then
    WIZARD_DONE=1
    memo-bridge setup </dev/tty || warn "el asistente terminó con avisos. Revisa: memo-bridge doctor"
  else
    warn "El asistente necesita una terminal interactiva y aquí no hay una."
    say "Esto pasa al correr el instalador desde un prompt de otra herramienta (por ejemplo Claude Code con \`!\`)."
    say "Abre Terminal (o iTerm) y ejecuta:  ${BOLD}memo-bridge setup${RESET}"
  fi
}

main() {
  setup_ui
  banner
  phase_env
  phase_memo
  phase_bridge
  phase_wizard
  if [[ "$WIZARD_DONE" == "1" ]]; then
    printf '\n%s  Listo.%s Comandos: memo-bridge status · doctor · inbox · projects list · uninstall\n\n' "$GREEN" "$RESET"
  else
    printf '\n%s  memo-bridge instalado, falta configurarlo:%s abre Terminal y ejecuta  memo-bridge setup\n\n' "$YELLOW" "$RESET"
  fi
}

main "$@"
