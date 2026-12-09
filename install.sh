#!/usr/bin/env bash
# vps2vpn installer - turns a fresh Linux VPS into a private VPN server with a web panel.
#
#   bash install.sh            install, or upgrade an existing install (keeps users and settings)
#   bash install.sh info       show the panel link again
#   bash install.sh uninstall  remove everything vps2vpn added
#
# Without a checkout next to it, the panel code is the latest tagged release, checked against the
# release's SHA256 file before anything is unpacked. Developers can opt in to an unverified branch:
#   V2V_REF=main bash install.sh
# If the release cannot be downloaded with its checksum, nothing is installed unless V2V_ALLOW_UNVERIFIED=1.
# Every upgrade first snapshots the database and the previous code (last 3 kept) and prints how to roll back.
#
# Supported: Debian 11+, Ubuntu 20.04+, RHEL/Rocky/Alma/CentOS Stream 8+, Fedora, openSUSE, Arch; x86_64 and arm64;
# KVM/Xen/bare metal and containers that boot systemd (LXC, OpenVZ: some sandboxing is dropped where refused).
set -euo pipefail
# Run from another root script with umask 077, every directory and file made here came out root-only: the cores
# run as the vps2vpn user and could not even enter /usr/local/lib/vps2vpn, so the lines stayed down after an
# upgrade. Files that must stay private are made with their own mode (install -m, umask 077 subshells).
umask 022

XRAY_VERSION="v26.3.27"   # v26.10.21+ rejects REALITY logins from mihomo 1.19 / sing-box 1.14 (tested 2026-11-18)
HYSTERIA_VERSION="app/v2.14.0"
SINGBOX_VERSION="v1.14.4"   # TUIC v5 server; release hashes pinned below (sing-box publishes no checksum file)
SINGBOX_SHA256_amd64="699a1b510aa4396b2176d32d1181920399ebf1e267835da6f3b598d0f7c24968"
SINGBOX_SHA256_arm64="436441f76ee2f7fe21b5b2d426d3cb261a480455a704865789ad533e4273ec26"
# Xray and Hysteria are pinned too: their checksum files come from the same release as the binary, so on their own
# they only catch a damaged download, not a replaced one. Bumping XRAY_VERSION / HYSTERIA_VERSION means updating
# these four values (sha256 of Xray-linux-64.zip / Xray-linux-arm64-v8a.zip, hysteria-linux-amd64 / -arm64).
XRAY_SHA256_amd64="23cd9af937744d97776ee35ecad4972cf4b2109d1e0fe6be9930467608f7c8ae"
XRAY_SHA256_arm64="4d30283ae614e3057f730f67cd088a42be6fdf91f8639d82cb69e48cde80413c"
HYSTERIA_SHA256_amd64="fc25edff9948708cb00a4ff01f3bccde677660aca050133bb1ad46c6860362d2"
HYSTERIA_SHA256_arm64="e7c52241299fe85aba11e9d36e85d8d88ddbb5799ac0e33d272219d20e313bab"
REPO="${V2V_REPO:-xydadada/vps2vpn}"          # where the panel code is downloaded from when not run from a checkout
PINNED_TAG="v0.2.61"   # release used when GitHub's API cannot be reached; bump it with every release
REF="${V2V_REF:-${V2V_BRANCH:-}}"   # development only: install this branch/tag/commit instead, UNVERIFIED
LIB=/usr/local/lib/vps2vpn
ETC=/etc/vps2vpn
VAR=/var/lib/vps2vpn
SNAPS="$VAR/upgrade-snapshots"     # database, code and replaced cores saved before each upgrade (root only, last 3 kept)
UNITS=/etc/systemd/system
SNAPSHOT=""                         # the one made by this run
PY=python3                          # the Python 3.8+ the panel runs on (pick_python)

c_ok=$'\e[32m'; c_bad=$'\e[31m'; c_dim=$'\e[2m'; c_b=$'\e[1m'; c_0=$'\e[0m'
say()  { echo "${c_b}==>${c_0} $*"; }
die()  { echo "${c_bad}error:${c_0} $*" >&2; exit 1; }

_TMPDIRS=()
_cleanup() {
  if [ "${#_TMPDIRS[@]}" -gt 0 ]; then rm -rf -- "${_TMPDIRS[@]}"; fi
  if declare -F to_connection >/dev/null 2>&1; then to_connection; fi
}
trap _cleanup EXIT                 # die() exits from inside functions: never leave downloads in /tmp

selinux_on() { command -v selinuxenabled >/dev/null 2>&1 && selinuxenabled; }

# Best effort: give files the SELinux type systemd may execute / swapon may use. Never fails the install.
selinux_label() {  # type path...
  local t="$1"; shift
  selinux_on || return 0
  if command -v semanage >/dev/null 2>&1; then
    local f
    for f in "$@"; do
      semanage fcontext -a -t "$t" "$f" 2>/dev/null || semanage fcontext -m -t "$t" "$f" 2>/dev/null || true
    done
  fi
  if command -v restorecon >/dev/null 2>&1; then restorecon -F "$@" 2>/dev/null || true; fi
  # without a persistent rule restorecon may have put the default type back: set it directly
  if command -v chcon >/dev/null 2>&1; then chcon -t "$t" "$@" 2>/dev/null || true; fi
}

need_root() {
  [ "$(id -u)" = 0 ] || die "please run as root, e.g.:  sudo bash install.sh
  需要 root 权限：先运行  sudo -i  切换成 root，再把安装命令重新粘贴一次。"
  [ "$(uname -s)" = Linux ] || die "Linux only"
  command -v systemctl >/dev/null || die "this system has no systemd (Alpine, OpenVZ/LXC templates without systemd are not supported).
  这个系统没有 systemd，装不了。请在云服务商控制台把系统重装成 Debian 12 或 Ubuntu 22.04 / 24.04 再装。"
  os_supported
}

need_running_systemd() {  # install only: uninstall tolerates a systemd that is not running
  # systemctl alone is not enough: a container started without an init (docker run, WSL without systemd) has the
  # command but no running systemd, and every unit step later fails with "System has not been booted with systemd"
  [ -d "$SYSTEMD_RUN_DIR" ] || die "systemd is installed but is not running here (a container or WSL started without it).
  这个系统里 systemd 没有在运行（容器或 WSL 没用 systemd 启动），装不了。请用正常启动的 VPS（Debian 12 或 Ubuntu 22.04 / 24.04）。"
}

os_supported() {  # stop early, in plain words, on a release whose packages are gone or far too old
  [ -r "$OS_RELEASE" ] || return 0
  local id ver major
  # shellcheck source=/dev/null
  id=$(. "$OS_RELEASE" && echo "${ID:-}")
  # shellcheck source=/dev/null
  ver=$(. "$OS_RELEASE" && echo "${VERSION_ID:-}")
  major=${ver%%.*}
  case "$major" in ''|*[!0-9]*) return 0 ;; esac      # rolling releases (Arch) and unknown formats: just try
  local old=""
  case "$id" in
    centos|rhel|rocky|almalinux|ol) [ "$major" -ge 8 ] || old=1 ;;
    debian) [ "$major" -ge 11 ] || old=1 ;;
    ubuntu) [ "$major" -ge 20 ] || old=1 ;;
  esac
  [ -z "$old" ] || die "$id $ver is too old for vps2vpn (supported: Debian 11+, Ubuntu 20.04+, RHEL/Rocky/Alma 8+).
  Reinstall the server with Debian 12 or Ubuntu 22.04 / 24.04 in your provider's console, then run the installer again.
  这个系统（$id $ver）太旧，vps2vpn 装不了：请在云服务商控制台把系统重装成 Debian 12 或 Ubuntu 22.04 / 24.04，再运行一次安装命令。"
}

detect_arch() {
  case "$(uname -m)" in
    x86_64|amd64)  XRAY_ASSET=Xray-linux-64.zip;          HY_ASSET=hysteria-linux-amd64; SB_ARCH=amd64 ;;
    aarch64|arm64) XRAY_ASSET=Xray-linux-arm64-v8a.zip;   HY_ASSET=hysteria-linux-arm64; SB_ARCH=arm64 ;;
    *) die "unsupported CPU: $(uname -m) (x86_64 and arm64 are supported)" ;;
  esac
}

APT_OPTS=(-o DPkg::Lock::Timeout=300 -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold)

python_ok() { "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; }

pick_python() {  # -> PY = absolute path of a Python 3.8+ (the distro's python3 first)
  local c p
  for c in python3 python3.13 python3.12 python3.11 python3.10 python3.9 python3.8; do
    p=$(command -v "$c" 2>/dev/null) || continue
    if python_ok "$p"; then PY="$p"; return 0; fi
  done
  return 1
}

debian_archive_sources() {  # -> 0 if an end-of-life Debian was given its archive.debian.org sources
  # Debian 11 left LTS in 2026: its security updates now live only on archive.debian.org, so
  # installing any package with a security update fails with 404 from the usual mirrors.
  local id code f="$APT_SOURCES/vps2vpn-debian-archive.list"
  [ -r "$OS_RELEASE" ] || return 1
  # shellcheck source=/dev/null
  id=$(. "$OS_RELEASE" && echo "${ID:-}")
  # shellcheck source=/dev/null
  code=$(. "$OS_RELEASE" && echo "${VERSION_CODENAME:-}")
  [ "$id" = debian ] && [ "$code" = bullseye ] && [ ! -e "$f" ] || return 1
  say "Debian 11 is past its end of life and its updates moved to archive.debian.org; adding it as a package source ($f) / Debian 11 已停止维护，改用存档软件源"
  printf 'deb [check-valid-until=no] http://archive.debian.org/%s main\n' \
    "debian $code" "debian $code-updates" "debian-security $code-security" > "$f" || return 1
  apt-get "${APT_OPTS[@]}" update -qq || true
}

install_packages() {
  local pkgs=(python3 openssl tar unzip nftables ca-certificates)
  command -v curl >/dev/null 2>&1 || pkgs+=(curl)     # RHEL ships curl-minimal, which conflicts with "curl"
  # tools a minimal image may lack (the panel runs modprobe/sysctl for BBR, ss for port owners)
  local tool deb rpm suse arch col
  if command -v apt-get >/dev/null; then col=2
  elif command -v dnf >/dev/null || command -v yum >/dev/null; then col=3
  elif command -v zypper >/dev/null; then col=4
  else col=5; fi
  while read -r tool deb rpm suse arch; do
    command -v "$tool" >/dev/null 2>&1 && continue
    case "$col" in 2) pkgs+=("$deb") ;; 3) pkgs+=("$rpm") ;; 4) pkgs+=("$suse") ;; *) pkgs+=("$arch") ;; esac
  done <<'EOF'
find findutils findutils findutils findutils
useradd passwd shadow-utils shadow shadow
modprobe kmod kmod kmod kmod
sysctl procps procps-ng procps procps-ng
ss iproute2 iproute iproute2 iproute2
EOF
  say "installing system packages / 正在安装系统软件包"
  local failed="could not install the system packages (${pkgs[*]}); the package manager's message is above"
  if command -v apt-get >/dev/null; then
    # a fresh VPS often runs unattended-upgrades on first boot: wait for its dpkg lock instead of failing,
    # keep locally changed config files without asking, and never stop at needrestart's service dialog
    export DEBIAN_FRONTEND=noninteractive NEEDRESTART_SUSPEND=1 NEEDRESTART_MODE=l
    # an install cut off half way (ssh dropped, window closed) leaves dpkg "interrupted": every later
    # apt-get then refuses with "you must manually run dpkg --configure -a". Finish it first (a no-op otherwise).
    dpkg --force-confdef --force-confold --configure -a </dev/null >/dev/null 2>&1 || true
    apt-get "${APT_OPTS[@]}" update -qq || true
    apt-get "${APT_OPTS[@]}" install -y -qq "${pkgs[@]}" >/dev/null \
      || { debian_archive_sources && apt-get "${APT_OPTS[@]}" install -y -qq "${pkgs[@]}" >/dev/null; } \
      || die "$failed"
  elif command -v dnf >/dev/null; then dnf install -y -q "${pkgs[@]}" >/dev/null || die "$failed"
  elif command -v yum >/dev/null; then yum install -y -q "${pkgs[@]}" >/dev/null || die "$failed"
  elif command -v zypper >/dev/null; then zypper -nq install "${pkgs[@]}" >/dev/null || die "$failed"
  elif command -v pacman >/dev/null; then
    local pac=(python "${pkgs[@]:1}")       # Arch calls python3 "python"
    # -Syu, not -Sy: new packages built against a refreshed database next to old libraries is the "partial
    # upgrade" Arch does not support (python can then fail to start on a not-yet-upgraded library)
    # a new kernel package deletes the running kernel's modules: load the ones vps2vpn uses before that happens
    modprobe -a nf_tables nft_redir nft_fib_inet nft_reject_inet tcp_bbr sch_fq sch_htb ifb >/dev/null 2>&1 || true
    pacman -Syu --noconfirm --needed "${pac[@]}" >/dev/null || die "$failed"
    [ -d "/usr/lib/modules/$(uname -r)" ] || warn "the system upgrade installed a new kernel: reboot the server soon so
  kernel features (port hopping, speed limits) keep working. / 系统升级装了新内核，请尽快重启服务器。"
  else die "unknown package manager; install: ${pkgs[*]}"; fi
  if ! pick_python; then
    # RHEL/Rocky/Alma 8 and openSUSE Leap 15 ship Python 3.6 as python3: add a newer one next to it
    say "$(python3 --version 2>&1 || echo 'no python3') is too old; installing a newer Python next to it / Python 版本太旧，正在另装一个新版"
    local p
    for p in python3.12 python3.11 python39 python311 python312; do
      if command -v dnf >/dev/null; then dnf install -y -q "$p" >/dev/null 2>&1 || continue
      elif command -v yum >/dev/null; then yum install -y -q "$p" >/dev/null 2>&1 || continue
      elif command -v zypper >/dev/null; then zypper -nq install "$p" >/dev/null 2>&1 || continue
      else break; fi
      pick_python && break
    done
    pick_python || die "python 3.8 or newer is required (found: $(python3 --version 2>&1 || echo none))"
  fi
  say "using $("$PY" --version 2>&1) ($PY) / 使用这个 Python"
}

ROUTE4=/proc/net/route
SYSTEMD_RUN_DIR=/run/systemd/system   # exists only while systemd is the running init (sd_booted)
LOCK=/run/vps2vpn-install.lock
OS_RELEASE=/etc/os-release
APT_SOURCES=/etc/apt/sources.list.d
no_ipv4() {  # -> 0 if this machine has no IPv4 default route (an IPv6-only VPS)
  [ -r "$ROUTE4" ] || return 1
  ! awk 'NR > 1 && $2 == "00000000" {f = 1} END {exit !f}' "$ROUTE4"
}

download() {  # url dest -> curl's exit code
  # curl --retry covers timeouts and HTTP 408/429/5xx only. GitHub's download CDN also resets a connection
  # now and then (curl exit 56, seen failing a CI install): try twice more after a pause. An HTTP error
  # (exit 22, e.g. a release asset that does not exist) is an answer, and an IPv6-only server will not
  # reach GitHub on a second try either: those return at once.
  local attempt rc=0
  for attempt in 1 2 3; do
    rm -f "$2"
    curl -fL --retry 3 --connect-timeout 15 -sS -o "$2" "$1" && return 0
    rc=$?
    { [ "$rc" = 22 ] || [ "$attempt" = 3 ] || no_ipv4; } && break
    sleep $((attempt * 5))
  done
  return "$rc"
}

fetch() {  # url dest
  download "$1" "$2" && return 0
  if no_ipv4; then
    die "download failed: $1
  This server has no IPv4, and GitHub cannot be reached over IPv6 alone. Give it IPv4 for outgoing
  connections first (NAT64/DNS64 from your provider or a public NAT64 resolver, or Cloudflare WARP),
  then run the installer again. / 这台服务器只有 IPv6，访问不了 GitHub：先配好 NAT64/DNS64 或 WARP 再装。"
  fi
  die "download failed: $1
  下载失败：服务器暂时连不上 GitHub。过几分钟再运行一次安装命令；一直不行就检查服务器能否上网（curl -I https://github.com）。"
}

try_fetch() {  # url dest -> non-zero instead of dying (a file that may not exist, e.g. a release asset)
  download "$1" "$2" 2>/dev/null
}

warn() { echo "${c_bad}warning:${c_0} $*" >&2; }

pkg_version() {  # path/to/vps2vpn/__init__.py -> its VERSION, or nothing
  [ -f "$1" ] || return 0
  sed -n "s/^VERSION = ['\"]\([^'\"]*\)['\"].*/\1/p" "$1" | head -1
}

version_lt() {  # a b -> 0 if version a is older than b
  "$PY" -c 'import re, sys
v = lambda s: tuple(int(x) for x in re.findall(r"[0-9]+", s))
sys.exit(0 if v(sys.argv[1]) < v(sys.argv[2]) else 1)' "$1" "$2"
}

latest_release_tag() {  # -> tag of the newest published release, or nothing if GitHub's API cannot be reached
  curl -fsS --connect-timeout 10 --max-time 20 -H 'Accept: application/vnd.github+json' \
    "https://api.github.com/repos/$REPO/releases/latest" 2>/dev/null | "$PY" -c 'import json, re, sys
t = json.load(sys.stdin).get("tag_name") or ""
print(t if re.match(r"^v[0-9][0-9A-Za-z._-]*$", t) else "")' 2>/dev/null || true
}

fetch_panel_code() {  # tmp -> panel code unpacked under tmp (tmp/vps2vpn)
  local tmp="$1" tag name want got
  if [ -n "$REF" ]; then
    [[ "$REF" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]*$ ]] || die "V2V_REF is not a branch, tag or commit: $REF"
    warn "UNVERIFIED development install: panel code from '$REF' of github.com/$REPO, no checksum"
    fetch "https://github.com/$REPO/archive/$REF.tar.gz" "$tmp/src.tgz"
  else
    tag=$(latest_release_tag)
    if [ -z "$tag" ]; then
      tag="$PINNED_TAG"
      say "GitHub's API is unreachable; using the pinned release $tag / 连不上 GitHub 接口，改用内置版本 $tag"
    fi
    name="vps2vpn-$tag.tar.gz"
    say "downloading vps2vpn $tag from github.com/$REPO/releases / 正在下载 vps2vpn $tag"
    if try_fetch "https://github.com/$REPO/releases/download/$tag/$name" "$tmp/src.tgz"; then
      # a release that has the tarball must have its checksum too, and it must match
      fetch "https://github.com/$REPO/releases/download/$tag/$name.sha256" "$tmp/src.tgz.sha256"
      want=$(awk -v f="$name" '{n=$2; sub(/^\*/, "", n); if (NF == 1 || n == f) {print $1; exit}}' "$tmp/src.tgz.sha256")
      got=$(sha256sum "$tmp/src.tgz" | awk '{print $1}')
      [ -n "$want" ] && [ "$want" = "$got" ] \
        || die "vps2vpn $tag checksum mismatch (expected ${want:-nothing}, got $got): refusing to install it"
      say "checksum OK: $got / 文件校验通过"
    elif [ "${V2V_ALLOW_UNVERIFIED:-}" != 1 ]; then
      # A failed download (a network glitch, a GitHub hiccup) must not quietly install code nobody checked, as
      # root. Unverified fallbacks only when asked for.
      die "release $tag could not be downloaded with its checksum; nothing was installed. Run the command again in
  a few minutes. To install an unverified copy anyway:  V2V_ALLOW_UNVERIFIED=1 bash install.sh
  无法下载带校验的 vps2vpn $tag，没有安装任何东西。请过几分钟再运行一次安装命令。
  坚持安装未经校验的版本：V2V_ALLOW_UNVERIFIED=1 bash install.sh"
    elif try_fetch "https://github.com/$REPO/archive/refs/tags/$tag.tar.gz" "$tmp/src.tgz"; then
      # releases made before the release workflow existed carry no tarball: use GitHub's archive of the same tag
      warn "release $tag has no $name; installing GitHub's archive of tag $tag, UNVERIFIED (no checksum)"
    else
      warn "release $tag cannot be downloaded; installing the main branch, UNVERIFIED (no checksum)"
      fetch "https://github.com/$REPO/archive/refs/heads/main.tar.gz" "$tmp/src.tgz"
      tag=""
    fi
  fi
  tar --no-same-owner --no-same-permissions -xzf "$tmp/src.tgz" -C "$tmp" --strip-components=1
  if [ -z "$REF" ] && [ -n "$tag" ] && [ "${V2V_ALLOW_DOWNGRADE:-}" != 1 ]; then
    local have new
    have=$(pkg_version "$LIB/app/vps2vpn/__init__.py"); new=$(pkg_version "$tmp/vps2vpn/__init__.py")
    if [ -n "$have" ] && [ -n "$new" ] && version_lt "$new" "$have"; then
      die "the installed version $have is newer than release $tag ($new); not downgrading.
  To update to the development branch instead:  V2V_REF=main bash install.sh
  To downgrade anyway:                          V2V_ALLOW_DOWNGRADE=1 bash install.sh"
    fi
  fi
}

snapshot_before_upgrade() {  # -> SNAPSHOT=dir holding a consistent copy of the database, the current code and
                             # the cores (programs and units) this run is about to replace
  local db="$VAR/vps2vpn.db"
  [ -d "$LIB/app/vps2vpn" ] || [ -f "$db" ] || return 0      # fresh install: nothing to keep
  local old stamp dir
  old=$(pkg_version "$LIB/app/vps2vpn/__init__.py")
  stamp=$(date -u +%Y%m%d-%H%M%S)
  dir="$SNAPS/$stamp-v${old:-unknown}"
  say "saving the current database, code and cores to $dir / 正在备份当前的数据库、程序和内核"
  (umask 077 && mkdir -p "$dir") || die "could not create $dir (disk full?); nothing was changed"
  chmod 0700 "$SNAPS" "$dir"
  if [ -f "$db" ]; then
    # SQLite's online backup: consistent even while the panel is writing (a plain copy of a WAL database is not)
    if ! (umask 077 && "$PY" -c 'import sqlite3, sys
src = sqlite3.connect(sys.argv[1], timeout=30)
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
ok = dst.execute("PRAGMA quick_check").fetchone()[0]
dst.close()
src.close()
sys.exit(0 if ok == "ok" else "snapshot check failed: " + ok)' "$db" "$dir/vps2vpn.db"); then
      rm -rf -- "$dir"
      die "could not snapshot the database (disk full?); nothing was changed"
    fi
  fi
  if [ -d "$LIB/app/vps2vpn" ]; then
    (umask 077 && tar -czf "$dir/app.tar.gz" --exclude=__pycache__ -C "$LIB/app" vps2vpn) \
      || { rm -rf -- "$dir"; die "could not snapshot the panel code (disk full?); nothing was changed"; }
  fi
  snapshot_cores "$dir/cores" || { rm -rf -- "$dir"; die "could not snapshot the cores (disk full?); nothing was changed"; }
  (umask 077 && cat > "$dir/restore.sh") <<EOF
#!/bin/bash
# Roll vps2vpn back to the snapshot taken $stamp UTC (version ${old:-unknown}): database, panel code and the
# cores that upgrade replaced (their programs and systemd units).
set -euo pipefail
[ "\$(id -u)" = 0 ] || { echo "please run as root: sudo bash \$0" >&2; exit 1; }
S=\$(cd "\$(dirname "\$0")" && pwd)
T=""
cleanup() {
  [ -z "\$T" ] || rm -rf -- "\$T"
  rm -rf -- "$LIB/app/vps2vpn.new" "$VAR/vps2vpn.db.restore"
}
trap cleanup EXIT
# validate and stage the whole snapshot before stopping the running panel or changing live files (#220)
if [ -f "\$S/vps2vpn.db" ]; then
  if [ ! -s "\$S/vps2vpn.db" ] || ! "$PY" -c 'import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
ok = c.execute("PRAGMA quick_check").fetchone()[0]
c.close()
sys.exit(0 if ok == "ok" else 1)' "\$S/vps2vpn.db" >/dev/null 2>&1; then
    echo "snapshot database is damaged; restore cancelled without changing files / 备份数据库已损坏，恢复已取消，文件未改动" >&2
    exit 1
  fi
fi
if [ -f "\$S/app.tar.gz" ]; then
  T=\$(mktemp -d)
  if ! tar --no-same-owner --no-same-permissions -xzf "\$S/app.tar.gz" -C "\$T" \
      || [ ! -f "\$T/vps2vpn/__init__.py" ]; then
    echo "snapshot archive is damaged; restore cancelled without changing files / 备份程序包已损坏，恢复已取消，文件未改动" >&2
    exit 1
  fi
  find "\$T/vps2vpn" -name '._*' -prune -exec rm -rf {} + 2>/dev/null || true
  if ! "$PY" -m compileall -q "\$T/vps2vpn" >/dev/null; then
    echo "snapshot code does not compile; restore cancelled without changing files / 备份程序无法编译，恢复已取消，文件未改动" >&2
    exit 1
  fi
  chown -R root:root "\$T/vps2vpn"
  find "\$T/vps2vpn" \\( -type d -exec chmod 0755 {} + \\) -o \\( -type f -exec chmod 0644 {} + \\)
fi
CORES=""     # the cores this snapshot puts back (program or unit), restarted at the end if they are switched on
if [ -d "\$S/cores" ]; then
  for f in xray hysteria sing-box; do
    if [ -e "\$S/cores/\$f" ] && [ ! -s "\$S/cores/\$f" ]; then
      echo "snapshot core \$f is damaged; restore cancelled without changing files / 备份的内核 \$f 已损坏，恢复已取消，文件未改动" >&2
      exit 1
    fi
  done
fi
if ! systemctl stop vps2vpn; then
  echo "cannot stop the panel; restore cancelled without changing files / 面板未能停止，恢复已取消，文件未改动" >&2
  exit 1
fi
STATE=\$(systemctl show --property=ActiveState --value vps2vpn) || {
  echo "cannot verify the panel stopped; restore cancelled / 无法确认面板已停止，恢复已取消" >&2
  exit 1
}
case "\$STATE" in
  inactive|failed) ;;
  *) echo "panel is not stopped; restore cancelled / 面板仍未停止，恢复已取消" >&2; exit 1 ;;
esac
if [ -n "\$T" ]; then
  mkdir -p "$LIB/app"
  rm -rf "$LIB/app/vps2vpn.new"
  cp -rp "\$T/vps2vpn" "$LIB/app/vps2vpn.new"
fi
if [ -f "\$S/vps2vpn.db" ]; then
  mkdir -p "$VAR"
  install -m 0600 "\$S/vps2vpn.db" "$VAR/vps2vpn.db.restore"
fi
if [ -d "$LIB/app/vps2vpn.new" ]; then
  rm -rf "$LIB/app/vps2vpn.old"
  if [ -d "$LIB/app/vps2vpn" ]; then mv "$LIB/app/vps2vpn" "$LIB/app/vps2vpn.old"; fi
  if ! mv "$LIB/app/vps2vpn.new" "$LIB/app/vps2vpn"; then
    if [ -d "$LIB/app/vps2vpn.old" ] && [ ! -d "$LIB/app/vps2vpn" ]; then mv "$LIB/app/vps2vpn.old" "$LIB/app/vps2vpn" || true; fi
    echo "could not restore the panel code; the previous version stays / 没能恢复程序，保留了原来的版本" >&2
    exit 1
  fi
  rm -rf "$LIB/app/vps2vpn.old"
fi
if [ -f "$VAR/vps2vpn.db.restore" ]; then
  rm -f "$VAR/vps2vpn.db-wal" "$VAR/vps2vpn.db-shm"     # never replay the newer journal onto the old database
  mv -f "$VAR/vps2vpn.db.restore" "$VAR/vps2vpn.db"
fi
if [ -d "\$S/cores" ]; then
  for f in xray hysteria sing-box; do
    [ -f "\$S/cores/\$f" ] || continue
    install -m 0755 "\$S/cores/\$f" "$LIB/\$f.new" && mv -f "$LIB/\$f.new" "$LIB/\$f"
    if command -v selinuxenabled >/dev/null 2>&1 && selinuxenabled; then
      restorecon -F "$LIB/\$f" 2>/dev/null || true
      chcon -t bin_t "$LIB/\$f" 2>/dev/null || true
    fi
    if [ -f "\$S/cores/.\$f-version" ]; then install -m 0644 "\$S/cores/.\$f-version" "$LIB/.\$f-version"; fi
    case "\$f" in sing-box) CORES="\$CORES tuic" ;; *) CORES="\$CORES \$f" ;; esac
  done
  for f in geoip.dat geosite.dat; do
    if [ -f "\$S/cores/\$f" ]; then install -m 0644 "\$S/cores/\$f" "$LIB/\$f"; fi
  done
  for c in xray hysteria tuic; do
    [ -f "\$S/cores/vps2vpn-\$c.service" ] || continue
    install -m 0644 "\$S/cores/vps2vpn-\$c.service" "$UNITS/vps2vpn-\$c.service"
    case " \$CORES " in *" \$c "*) ;; *) CORES="\$CORES \$c" ;; esac
  done
  systemctl daemon-reload || true
fi
PYTHONPATH="$LIB/app" "$PY" -m vps2vpn apply --force >/dev/null 2>&1 || true
for c in \$CORES; do      # the old program or unit only runs once the core restarts
  if systemctl is-enabled --quiet "vps2vpn-\$c" 2>/dev/null; then systemctl restart "vps2vpn-\$c" || true; fi
done
systemctl start vps2vpn
echo "vps2vpn is back to the snapshot of $stamp UTC (version ${old:-unknown})."
EOF
  # keep the newest 3 (names start with the UTC time, so the glob is in age order)
  local all=() d i
  for d in "$SNAPS"/[0-9]*-v*/; do if [ -d "$d" ]; then all+=("${d%/}"); fi; done
  for ((i = 0; i + 3 < ${#all[@]}; i++)); do rm -rf -- "${all[$i]}"; done
  SNAPSHOT="$dir"
  say "to roll back this upgrade later / 以后想退回这次升级:  sudo bash $SNAPSHOT/restore.sh"
}

snapshot_cores() {  # dir -> copies of the core programs this run will replace (their pinned version differs) and
                    # of the three core units, so restore.sh can put an upgrade that broke a core fully back
                    # (root-only copies: restore.sh sets the real modes when it puts them back)
  local out="$1" f want have
  (umask 077 && mkdir -p "$out") || return 1
  for f in xray hysteria sing-box; do
    case "$f" in xray) want="$XRAY_VERSION" ;; hysteria) want="$HYSTERIA_VERSION" ;; *) want="$SINGBOX_VERSION" ;; esac
    have=""
    [ -f "$LIB/.$f-version" ] && have=$(cat "$LIB/.$f-version")
    [ -x "$LIB/$f" ] && [ "$have" != "$want" ] || continue      # kept as is by this run: nothing to save
    install -m 0600 "$LIB/$f" "$out/$f" || return 1
    if [ -f "$LIB/.$f-version" ]; then install -m 0600 "$LIB/.$f-version" "$out/.$f-version" || return 1; fi
    if [ "$f" = xray ]; then
      for want in geoip.dat geosite.dat; do
        if [ -f "$LIB/$want" ]; then install -m 0600 "$LIB/$want" "$out/$want" || return 1; fi
      done
    fi
  done
  for f in xray hysteria tuic; do
    if [ -f "$UNITS/vps2vpn-$f.service" ]; then install -m 0600 "$UNITS/vps2vpn-$f.service" "$out/vps2vpn-$f.service" || return 1; fi
  done
  if [ -z "$(ls -A "$out")" ]; then rmdir "$out"; fi
  return 0
}

PREV_VERSION=""; NEW_VERSION=""   # the panel version this run replaces (empty: none or unknown) and installs
RESTART_CORES=""   # cores whose program or systemd unit this run replaced: an upgrade restarts only these (and
                   # those whose generated config changed), so people on the other cores stay connected

install_cores() {
  local tmp; tmp=$(mktemp -d)
  _TMPDIRS+=("$tmp")
  mkdir -p "$LIB"
  chmod 0755 "$LIB"        # an earlier run under umask 077 left it root-only; the cores run as vps2vpn
  local have_x="" have_h="" have_s=""
  [ -f "$LIB/.xray-version" ] && have_x=$(cat "$LIB/.xray-version")
  [ -f "$LIB/.hysteria-version" ] && have_h=$(cat "$LIB/.hysteria-version")
  [ -f "$LIB/.sing-box-version" ] && have_s=$(cat "$LIB/.sing-box-version")

  if [ "$have_x" != "$XRAY_VERSION" ] || [ ! -x "$LIB/xray" ]; then
    say "downloading Xray $XRAY_VERSION / 正在下载 Xray 内核"
    local base="https://github.com/XTLS/Xray-core/releases/download/$XRAY_VERSION"
    fetch "$base/$XRAY_ASSET" "$tmp/xray.zip"
    fetch "$base/$XRAY_ASSET.dgst" "$tmp/xray.dgst"
    local want got listed
    case "$SB_ARCH" in amd64) want="$XRAY_SHA256_amd64" ;; arm64) want="$XRAY_SHA256_arm64" ;; *) want="" ;; esac
    listed=$(grep -i '^SHA2-256=' "$tmp/xray.dgst" | head -1 | awk '{print $2}')
    got=$(sha256sum "$tmp/xray.zip" | awk '{print $1}')
    # the pin decides; the release's own checksum file must agree with it as well
    [ -n "$want" ] && [ "$want" = "$got" ] && [ "$listed" = "$got" ] \
      || die "Xray checksum mismatch (pinned ${want:-nothing}, release lists ${listed:-nothing}, got $got)"
    unzip -qo "$tmp/xray.zip" xray geoip.dat geosite.dat -d "$tmp/x"
    install -m 0755 "$tmp/x/xray" "$LIB/xray.new" && mv -f "$LIB/xray.new" "$LIB/xray"
    install -m 0644 "$tmp/x/geoip.dat" "$LIB/geoip.dat"
    install -m 0644 "$tmp/x/geosite.dat" "$LIB/geosite.dat"
    echo "$XRAY_VERSION" > "$LIB/.xray-version"
    RESTART_CORES="$RESTART_CORES xray"
  fi

  if [ "$have_h" != "$HYSTERIA_VERSION" ] || [ ! -x "$LIB/hysteria" ]; then
    say "downloading Hysteria $HYSTERIA_VERSION / 正在下载 Hysteria 内核"
    local base="https://github.com/apernet/hysteria/releases/download/$HYSTERIA_VERSION"
    fetch "$base/$HY_ASSET" "$tmp/hysteria"
    fetch "$base/hashes.txt" "$tmp/hashes.txt"
    local want got listed
    case "$SB_ARCH" in amd64) want="$HYSTERIA_SHA256_amd64" ;; arm64) want="$HYSTERIA_SHA256_arm64" ;; *) want="" ;; esac
    listed=$(awk -v f="$HY_ASSET" '{n=$2; sub(/^.*\//, "", n); if (n == f) {print $1; exit}}' "$tmp/hashes.txt")
    got=$(sha256sum "$tmp/hysteria" | awk '{print $1}')
    [ -n "$want" ] && [ "$want" = "$got" ] && [ "$listed" = "$got" ] \
      || die "Hysteria checksum mismatch (pinned ${want:-nothing}, release lists ${listed:-nothing}, got $got)"
    install -m 0755 "$tmp/hysteria" "$LIB/hysteria.new" && mv -f "$LIB/hysteria.new" "$LIB/hysteria"
    echo "$HYSTERIA_VERSION" > "$LIB/.hysteria-version"
    RESTART_CORES="$RESTART_CORES hysteria"
  fi

  if [ "$have_s" != "$SINGBOX_VERSION" ] || [ ! -x "$LIB/sing-box" ]; then
    say "downloading sing-box $SINGBOX_VERSION (TUIC) / 正在下载 sing-box 内核"
    local v=${SINGBOX_VERSION#v} want got
    fetch "https://github.com/SagerNet/sing-box/releases/download/$SINGBOX_VERSION/sing-box-$v-linux-$SB_ARCH.tar.gz" "$tmp/sb.tgz"
    case "$SB_ARCH" in amd64) want="$SINGBOX_SHA256_amd64" ;; arm64) want="$SINGBOX_SHA256_arm64" ;; *) want="" ;; esac
    got=$(sha256sum "$tmp/sb.tgz" | awk '{print $1}')
    [ -n "$want" ] && [ "$want" = "$got" ] || die "sing-box checksum mismatch (expected $want, got $got)"
    mkdir -p "$tmp/sb" && tar --no-same-owner --no-same-permissions -xzf "$tmp/sb.tgz" -C "$tmp/sb" --strip-components=1
    install -m 0755 "$tmp/sb/sing-box" "$LIB/sing-box.new" && mv -f "$LIB/sing-box.new" "$LIB/sing-box"
    echo "$SINGBOX_VERSION" > "$LIB/.sing-box-version"
    RESTART_CORES="$RESTART_CORES tuic"
  fi
  rm -rf "$tmp"
  selinux_label bin_t "$LIB/xray" "$LIB/hysteria" "$LIB/sing-box"
}

STAGED=""   # the new panel code, unpacked and checked (stage_app), before anything on the server is changed

stage_app() {
  # Only a real script file has code "next to it". Piped in (curl ... | bash) BASH_SOURCE is just "bash" and
  # dirname would be the current directory, so a stray ./vps2vpn there would replace the verified download.
  local here=/nonexistent
  if [ -f "${BASH_SOURCE[0]:-}" ]; then
    here=$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd || echo /nonexistent)
  fi
  local tmp; tmp=$(mktemp -d)
  _TMPDIRS+=("$tmp")
  local given=""
  if [ -n "${V2V_SRC:-}" ] && [ -f "$V2V_SRC" ]; then
    say "using panel code from $V2V_SRC / 使用上传的面板程序"
    tar --no-same-owner --no-same-permissions -xzf "$V2V_SRC" -C "$tmp"
    given=1
  elif [ -f "$here/vps2vpn/__init__.py" ]; then
    say "using panel code next to this script / 使用本地的面板程序"
    cp -r "$here/vps2vpn" "$tmp/"
    given=1
  else
    fetch_panel_code "$tmp"
  fi
  [ -f "$tmp/vps2vpn/__init__.py" ] || die "panel code not found in the download"
  # a Mac's tar adds AppleDouble "._name" files (Finder metadata): "._web.py" is not Python and fails the compile
  find "$tmp/vps2vpn" -name '._*' -prune -exec rm -rf {} + 2>/dev/null || true
  "$PY" -m compileall -q "$tmp/vps2vpn" >/dev/null || die "panel code does not compile with $("$PY" --version 2>&1)"
  if [ -n "$given" ] && [ "${V2V_ALLOW_DOWNGRADE:-}" != 1 ]; then
    # uploaded by a deployer, or a checkout: an old copy of the deploy tool would quietly put an old version back
    local have new
    have=$(pkg_version "$LIB/app/vps2vpn/__init__.py"); new=$(pkg_version "$tmp/vps2vpn/__init__.py")
    if [ -n "$have" ] && [ -n "$new" ] && version_lt "$new" "$have"; then
      die "this server already runs vps2vpn $have, newer than the $new being installed; nothing was changed.
  Download the latest deploy tool and run it again, or on the server run the one-line install (it fetches the latest release).
  To go back to $new anyway:  V2V_ALLOW_DOWNGRADE=1 bash install.sh
  服务器上已经是更新的 $have，这次要装的是旧的 $new，所以没有改动任何东西。请下载最新的部署工具再运行一次。"
    fi
  fi
  STAGED="$tmp"
}

install_app() {
  local tmp="$STAGED"
  [ -n "$tmp" ] && [ -f "$tmp/vps2vpn/__init__.py" ] || die "internal error: panel code was not staged"
  PREV_VERSION=$(pkg_version "$LIB/app/vps2vpn/__init__.py")
  NEW_VERSION=$(pkg_version "$tmp/vps2vpn/__init__.py")
  mkdir -p "$LIB/app"
  chmod 0755 "$LIB" "$LIB/app"
  rm -rf "$LIB/app/vps2vpn.new"
  cp -r "$tmp/vps2vpn" "$LIB/app/vps2vpn.new"
  # code run as root must not be writable by whoever owned the checkout / tarball
  chown -R root:root "$LIB/app/vps2vpn.new"
  find "$LIB/app/vps2vpn.new" \( -type d -exec chmod 0755 {} + \) -o \( -type f -exec chmod 0644 {} + \)
  rm -rf "$LIB/app/vps2vpn.old"
  [ -d "$LIB/app/vps2vpn" ] && mv "$LIB/app/vps2vpn" "$LIB/app/vps2vpn.old"
  if ! mv "$LIB/app/vps2vpn.new" "$LIB/app/vps2vpn"; then    # e.g. disk full: never leave only the .old copy
    if [ -d "$LIB/app/vps2vpn.old" ] && [ ! -d "$LIB/app/vps2vpn" ]; then mv "$LIB/app/vps2vpn.old" "$LIB/app/vps2vpn" || true; fi
    die "could not put the new panel code in place, the previous version stays / 新版本没能放到位，保留了原来的版本"
  fi
  rm -rf "$tmp"
  STAGED=""
  cat > /usr/local/bin/vps2vpn <<EOF
#!/bin/sh
PYTHONPATH=$LIB/app exec $PY -m vps2vpn "\$@"
EOF
  chmod 0755 /usr/local/bin/vps2vpn
  selinux_label bin_t /usr/local/bin/vps2vpn
}

systemd_new_hardening() {  # -> unit lines only systemd 245+ knows (EL8 has 239 and would log them as unknown)
  local v
  v=$(systemctl --version 2>/dev/null | awk 'NR == 1 {print $2 + 0}') || v=0
  if [ "${v:-0}" -ge 245 ]; then printf 'ProtectClock=yes\nProtectKernelLogs=yes'; fi
}

# Sandboxing lines that need a mount namespace of the service's own. Unprivileged LXC without nesting (Proxmox),
# OpenVZ and some other containers refuse those: every unit then fails with status 226/NAMESPACE ("Failed to set
# up mount namespacing") and the panel never starts. Everything else in the units (dropped capabilities, seccomp
# filters, the unprivileged user) works there and stays.
SANDBOX_KEYS='PrivateTmp|PrivateDevices|ProtectSystem|ProtectHome|ProtectKernelTunables|ProtectKernelModules|ProtectControlGroups|ProtectClock|ProtectKernelLogs'

sandbox_refused() {  # new_hardening -> 0 only when systemd refuses a service with the units' sandbox (226/NAMESPACE)
  command -v systemd-run >/dev/null 2>&1 || return 1
  local run=(systemd-run --quiet --wait --collect) props=() line rc=0
  if command -v timeout >/dev/null 2>&1; then run=(timeout 60 "${run[@]}"); fi
  for line in PrivateTmp=yes ProtectSystem=strict ProtectHome=yes PrivateDevices=yes ProtectKernelTunables=yes \
      ProtectKernelModules=yes ProtectControlGroups=yes ${1:-}; do
    props+=(-p "$line")
  done
  "${run[@]}" "${props[@]}" /bin/true >/dev/null 2>&1 || rc=$?
  # only the namespace step failing counts: a timeout, an old systemd-run or a busy manager keeps the sandbox
  [ "$rc" = 226 ] || return 1
  "${run[@]}" /bin/true >/dev/null 2>&1
}

unsandbox_units() {  # unit files... -> without the lines that need a mount namespace
  local f
  for f in "$@"; do
    sed -i -E "/^($SANDBOX_KEYS)=/d" "$f"
  done
}

mem_total_mb() {  # -> usable RAM in MiB (min of /proc/meminfo and container cgroup limit), safe under set -e
  local meminfo="${PROC_MEMINFO:-/proc/meminfo}" total="" cg raw limit
  if [ -r "$meminfo" ]; then
    total=$(awk '/^MemTotal:/ {printf "%d", int($2 / 1024); exit}' "$meminfo" 2>/dev/null || true)
  fi
  case "$total" in
    ''|*[!0-9]*|0) total=1024 ;;
  esac
  for cg in "${CGROUP_MEM_V2:-/sys/fs/cgroup/memory.max}" "${CGROUP_MEM_V1:-/sys/fs/cgroup/memory/memory.limit_in_bytes}"; do
    [ -r "$cg" ] || continue
    raw=$(tr -d ' \t\r\n' < "$cg" 2>/dev/null || true)
    case "$raw" in
      ''|*[!0-9]*) continue ;;
    esac
    # cgroup v1 reports ~2^63 when unlimited; ignore anything >= 1 PiB (2^50 bytes, 16 digits)
    if [ "${#raw}" -le 16 ]; then
      limit=$(awk -v b="$raw" 'BEGIN { if (b > 0 && b < 1125899906842624) printf "%d", int(b / 1048576) }' 2>/dev/null || true)
      case "$limit" in
        ''|*[!0-9]*|0) ;;
        *) [ "$limit" -lt "$total" ] && total="$limit" ;;
      esac
    fi
  done
  [ "$total" -lt 64 ] && total=64
  printf '%s\n' "$total"
}

# Lab, 2026-12-09 (#429; pinned cores, configs from cores.py, 20 accounts on loopback, gctrace): the largest live
# Go heap came from 20 uploads into a slow destination, which fill Hysteria's QUIC windows (cores._quic_windows):
# Hysteria 63 / 191 / 385 MB at 512 MB / 1 GB / 2 GB, so its limits sit 2x / 1.34x / 1.33x above that; GC never
# ran away (same CPU and speed as without a limit) and peak RSS fell 347 -> 254 MB at 1 GB, where a 280 MB cgroup
# OOM-killed Hysteria without the limit and not with it. A limit below the live heap (128 at 1 GB) did 15x the
# GCs and 3x the CPU for the same speed: do not go lower. sing-box (TUIC) peaked at 60-75 MB live (it does not
# take those windows), Xray at 5 MB (its buffers are kernel socket buffers), so their limits rarely act.
core_mem_limit_mb() {  # core (xray|hysteria|tuic) mem_mb -> Go soft heap limit (GOMEMLIMIT) in MiB
  local core="$1" mem="${2:-1024}" lim
  if [ "$mem" -le 600 ]; then
    case "$core" in tuic) lim=96 ;; *) lim=128 ;; esac
  elif [ "$mem" -le 1200 ]; then
    case "$core" in tuic) lim=192 ;; *) lim=256 ;; esac
  elif [ "$mem" -le 2400 ]; then
    case "$core" in tuic) lim=384 ;; *) lim=512 ;; esac
  else
    case "$core" in
      tuic) lim=$((mem * 20 / 100)); [ "$lim" -gt 1536 ] && lim=1536 ;;
      *)    lim=$((mem * 30 / 100)); [ "$lim" -gt 2048 ] && lim=2048 ;;
    esac
  fi
  printf '%s\n' "$lim"
}

core_oom_adjust() {  # -> OOMScoreAdjust=-200 when this kernel/container lets root lower oom_score_adj, else empty
  local target="${PROC_OOM_ADJ:-/proc/self/oom_score_adj}"
  if ( printf '%s\n' -200 > "$target" ) 2>/dev/null; then
    printf 'OOMScoreAdjust=-200\n'
  fi
}

install_units() {
  local NEW_HARDENING; NEW_HARDENING=$(systemd_new_hardening)
  local MEM_MB XRAY_MEM HY2_MEM TUIC_MEM CORE_OOM
  MEM_MB=$(mem_total_mb)
  XRAY_MEM=$(core_mem_limit_mb xray "$MEM_MB")
  HY2_MEM=$(core_mem_limit_mb hysteria "$MEM_MB")
  TUIC_MEM=$(core_mem_limit_mb tuic "$MEM_MB")
  CORE_OOM=$(core_oom_adjust)
  local core old_units; old_units=$(mktemp -d)
  _TMPDIRS+=("$old_units")
  for core in xray hysteria tuic; do         # the unit files as they were, to tell which ones this run changes
    cp -p "/etc/systemd/system/vps2vpn-$core.service" "$old_units/$core" 2>/dev/null || : > "$old_units/$core"
  done
  id vps2vpn >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin vps2vpn 2>/dev/null \
    || useradd -r -M -s /sbin/nologin vps2vpn
  mkdir -p "$ETC" "$VAR"
  chown root:vps2vpn "$ETC"; chmod 0750 "$ETC"; chmod 0700 "$VAR"

  cat > /etc/systemd/system/vps2vpn.service <<EOF
[Unit]
Description=vps2vpn panel
After=network-online.target
Wants=network-online.target
# never give up restarting after a burst of crashes (the default stops after 5 in 10 s for good)
StartLimitIntervalSec=0

[Service]
Environment=PYTHONPATH=$LIB/app PYTHONUNBUFFERED=1
# glibc gives each thread its own heap arena: dozens of request threads would hold many idle MB on a small VPS
Environment=MALLOC_ARENA_MAX=2
EnvironmentFile=-$ETC/memlimit.env
# if the VPS still hits OOM, sacrifice the panel before the VPN cores: systemd restarts it in 3 s without dropping users
OOMScoreAdjust=200
ExecStart=$PY -m vps2vpn serve
Restart=always
RestartSec=3
TimeoutStopSec=15
LimitNOFILE=65536
PrivateTmp=yes
ProtectHome=yes
$NEW_HARDENING
RestrictRealtime=yes
LockPersonality=yes
SystemCallArchitectures=native

[Install]
WantedBy=multi-user.target
EOF

  cat > /etc/systemd/system/vps2vpn-xray.service <<EOF
[Unit]
Description=vps2vpn Xray (VLESS + REALITY)
After=network-online.target
Wants=network-online.target
# never give up restarting after a burst of crashes (the default stops after 5 in 10 s for good)
StartLimitIntervalSec=0

[Service]
User=vps2vpn
Group=vps2vpn
Environment=XRAY_LOCATION_ASSET=$LIB
Environment=GOMEMLIMIT=${XRAY_MEM}MiB
EnvironmentFile=-$ETC/memlimit.env
EnvironmentFile=-$ETC/memlimit-xray.env
$CORE_OOM
ExecStart=$LIB/xray run -c $ETC/xray.json
AmbientCapabilities=CAP_NET_BIND_SERVICE CAP_NET_ADMIN
CapabilityBoundingSet=CAP_NET_BIND_SERVICE CAP_NET_ADMIN
NoNewPrivileges=yes
LimitNOFILE=1048576
Restart=always
RestartSec=2
TimeoutStopSec=15
UMask=0077
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
$NEW_HARDENING
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictNamespaces=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes
SystemCallArchitectures=native
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX AF_NETLINK

[Install]
WantedBy=multi-user.target
EOF

  cat > /etc/systemd/system/vps2vpn-hysteria.service <<EOF
[Unit]
Description=vps2vpn Hysteria 2
After=network-online.target
Wants=network-online.target
# never give up restarting after a burst of crashes (the default stops after 5 in 10 s for good)
StartLimitIntervalSec=0

[Service]
User=vps2vpn
Group=vps2vpn
Environment=HYSTERIA_DISABLE_UPDATE_CHECK=1
Environment=GOMEMLIMIT=${HY2_MEM}MiB
EnvironmentFile=-$ETC/memlimit.env
EnvironmentFile=-$ETC/memlimit-hysteria.env
$CORE_OOM
ExecStart=$LIB/hysteria server -c $ETC/hysteria.json --disable-update-check
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=yes
LimitNOFILE=1048576
Restart=always
RestartSec=2
TimeoutStopSec=15
UMask=0077
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
$NEW_HARDENING
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictNamespaces=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes
SystemCallArchitectures=native
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX AF_NETLINK

[Install]
WantedBy=multi-user.target
EOF
  cat > /etc/systemd/system/vps2vpn-tuic.service <<EOF
[Unit]
Description=vps2vpn sing-box (TUIC v5)
After=network-online.target
Wants=network-online.target
# never give up restarting after a burst of crashes (the default stops after 5 in 10 s for good)
StartLimitIntervalSec=0

[Service]
User=vps2vpn
Group=vps2vpn
Environment=GOMEMLIMIT=${TUIC_MEM}MiB
EnvironmentFile=-$ETC/memlimit.env
EnvironmentFile=-$ETC/memlimit-tuic.env
$CORE_OOM
ExecStart=$LIB/sing-box run -c $ETC/tuic.json -D /var/lib/vps2vpn-tuic
StateDirectory=vps2vpn-tuic
AmbientCapabilities=CAP_NET_BIND_SERVICE CAP_NET_ADMIN
CapabilityBoundingSet=CAP_NET_BIND_SERVICE CAP_NET_ADMIN
NoNewPrivileges=yes
LimitNOFILE=1048576
Restart=always
RestartSec=2
TimeoutStopSec=15
UMask=0077
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
$NEW_HARDENING
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictNamespaces=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes
SystemCallArchitectures=native
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX AF_NETLINK

[Install]
WantedBy=multi-user.target
EOF
  # shellcheck disable=SC2086  # NEW_HARDENING: one Key=value per line
  if sandbox_refused "$(echo $NEW_HARDENING)"; then
    warn "this server (virtualization: $(systemd-detect-virt 2>/dev/null || true)) cannot give services a private
  file system view, so vps2vpn's services run without that part of their sandbox (they still run unprivileged).
  这台服务器不支持服务的独立文件系统隔离，vps2vpn 的服务去掉这部分隔离后运行（仍以普通用户身份运行）。"
    unsandbox_units /etc/systemd/system/vps2vpn.service /etc/systemd/system/vps2vpn-xray.service \
      /etc/systemd/system/vps2vpn-hysteria.service /etc/systemd/system/vps2vpn-tuic.service
  fi
  note_changed_units "$old_units" /etc/systemd/system
  systemctl daemon-reload
}

unit_for_process() {  # unit file -> its lines that only a restart applies (comments and StartLimit* go:
  # systemd applies those on daemon-reload, so adding one is no reason to cut everyone off)
  sed -e '/^#/d' -e '/^StartLimit/d' "$1"
}

core_inputs() {  # -> a fingerprint of what the running cores read only when they start, besides their program,
  # unit and config: the TLS certificates and keys, and the kernel tuning (socket buffer limits apply to new sockets)
  local f
  for f in "$ETC"/cert/*.crt "$ETC"/cert/*.key /etc/sysctl.d/99-vps2vpn.conf /etc/modules-load.d/vps2vpn.conf; do
    if [ -f "$f" ]; then printf '%s\n' "$f"; cat "$f"; fi
  done 2>/dev/null | sha256sum | awk '{print $1}'
}

note_changed_units() {  # dir of the old unit files (named xray, hysteria, tuic), unit dir -> RESTART_CORES += changed ones
  local core
  for core in xray hysteria tuic; do
    # no cmp: minimal images may lack diffutils. A missing file on either side counts as changed.
    if [ ! -s "$1/$core" ] || [ ! -f "$2/vps2vpn-$core.service" ] \
        || [ "$(unit_for_process "$1/$core")" != "$(unit_for_process "$2/vps2vpn-$core.service")" ]; then
      RESTART_CORES="$RESTART_CORES $core"
    fi
  done
}

show_result() {
  local json url ports setup_done cloud how
  json="$1"
  url=$(printf '%s' "$json" | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["url"])')
  ports=$(printf '%s' "$json" | "$PY" -c 'import json,sys; print("  ".join("%s/%s" % (p, t) for t, p in json.load(sys.stdin)["ports"]))')
  setup_done=$(printf '%s' "$json" | "$PY" -c 'import json,sys; print(1 if json.load(sys.stdin).get("setup_done") else 0)')
  cloud=$(printf '%s' "$json" | "$PY" -c 'import json,sys; print(json.load(sys.stdin).get("cloud") or "")')
  how=$(printf '%s' "$json" | "$PY" -c 'import json,sys; print(json.load(sys.stdin).get("cloud_firewall") or "")')
  echo
  if [ "${V2V_AUTO:-}" = 1 ]; then
    to_connection
    # One-click deployer: hand it the result in one machine-readable line (it holds the new admin
    # password, so the deployer hides this line and keeps it only on the owner's computer).
    printf 'V2V_RESULT:%s
' "$(printf '%s' "$json" | base64 | tr -d '
')" || true
    echo "${c_ok}${c_b}vps2vpn is ready. / 已装好，账号已自动建好。${c_0}" || true
    return
  fi
  if [ "$setup_done" = 1 ]; then
    echo "${c_ok}${c_b}vps2vpn is up to date. Users and settings are kept.${c_0}"
    echo "  已更新到最新版，用户和设置都保留。面板地址："
    echo
    echo "  ${c_b}$url${c_0}"
    echo
    return
  fi
  echo "${c_ok}${c_b}vps2vpn is installed.${c_0}"
  echo
  echo "  Open this link in your browser to finish (one click):"
  echo "  打开下面的链接，在网页里点一下就建好了："
  echo
  echo "  ${c_b}$url${c_0}"
  echo
  if [ -n "$cloud" ]; then
    echo "  ${c_b}This server is on $cloud. Its firewall is in the $cloud web console and usually blocks these ports.${c_0}"
    echo "  ${c_b}这台服务器在 $cloud 上。它的防火墙在网页控制台里，默认会挡住下面的端口，请先放行：${c_0}"
    echo "  $how"
    echo "  ${c_dim}Ports / 端口: $ports${c_0}"
  else
    echo "  ${c_dim}If the page does not load, open these ports in your cloud provider's firewall / security group:${c_0}"
    echo "  ${c_dim}打不开的话，去云服务商控制台的防火墙/安全组放行这些端口：${c_0}"
    echo "  $ports"
  fi
  printf '%s' "$json" | "$PY" -c 'import json,sys
for w in json.load(sys.stdin).get("warnings", []): print("  ! " + w)'
  echo
}

make_swapfile() {  # fallocate|dd -> 0 if /swapfile is active swap
  rm -f /swapfile
  (umask 077 && : > /swapfile) || return 1
  chattr +C /swapfile 2>/dev/null || true          # Btrfs: swap files must be NOCOW (no-op elsewhere)
  if [ "$1" = fallocate ]; then
    fallocate -l 1G /swapfile 2>/dev/null || return 1
  else
    dd if=/dev/zero of=/swapfile bs=1M count=1024 status=none 2>/dev/null || return 1
  fi
  chmod 600 /swapfile || return 1
  selinux_label swapfile_t /swapfile
  mkswap /swapfile >/dev/null 2>&1 && swapon /swapfile 2>/dev/null
}

journald_max_mb() {  # [disk MiB] -> SystemMaxUse in MiB: 5% of the disk the journal is on, at least 50, at most 500
  local disk="${1:-}" lim
  if [ -z "$disk" ]; then
    disk=$(df -Pm "${JOURNAL_DIR:-/var/log}" 2>/dev/null | awk 'NR==2 {print $2}' 2>/dev/null || true)
  fi
  case "$disk" in ''|*[!0-9]*) disk=10240 ;; esac
  lim=$((disk * 5 / 100))
  [ "$lim" -gt 500 ] && lim=500
  [ "$lim" -lt 50 ] && lim=50
  printf '%s\n' "$lim"
}

journald_owner_limit() {  # -> 0 when the server's owner (or the distribution) set SystemMaxUse= anywhere but our drop-in
  local d="${SYSTEMD_ETC:-/etc/systemd}" f
  for f in "$d/journald.conf" "$d"/journald.conf.d/*.conf "${SYSTEMD_RUN:-/run/systemd}"/journald.conf.d/*.conf \
      "${SYSTEMD_LIB:-/usr/lib/systemd}"/journald.conf.d/*.conf /usr/local/lib/systemd/journald.conf.d/*.conf; do
    [ -f "$f" ] || continue
    [ "$f" = "$d/journald.conf.d/vps2vpn.conf" ] && continue
    if grep -qsE '^[[:space:]]*SystemMaxUse[[:space:]]*=' "$f"; then return 0; fi
  done
  return 1
}

bound_journal() {  # #430: journald's own default is 10% of the disk up to 4 GB; a small VPS keeps less (owner's value wins)
  local d="${SYSTEMD_ETC:-/etc/systemd}" want old=""
  [ -d "$d" ] || return 0
  if journald_owner_limit; then
    # set since by the owner: a drop-in would override their journald.conf, so ours goes
    [ -f "$d/journald.conf.d/vps2vpn.conf" ] && unbound_journal
    return 0
  fi
  want="# written by vps2vpn (removed by its uninstall); a SystemMaxUse= of your own in journald.conf replaces it
[Journal]
SystemMaxUse=$(journald_max_mb)M"
  [ -f "$d/journald.conf.d/vps2vpn.conf" ] && old=$(cat "$d/journald.conf.d/vps2vpn.conf" 2>/dev/null || true)
  [ "$old" = "$want" ] && return 0
  { mkdir -p "$d/journald.conf.d" && printf '%s\n' "$want" > "$d/journald.conf.d/vps2vpn.conf"; } 2>/dev/null || return 0
  systemctl restart systemd-journald >/dev/null 2>&1 || true      # reads its configuration only when it starts
  return 0
}

unbound_journal() {  # uninstall: journald's own default again
  local d="${SYSTEMD_ETC:-/etc/systemd}"
  if [ -f "$d/journald.conf.d/vps2vpn.conf" ]; then
    rm -f "$d/journald.conf.d/vps2vpn.conf" 2>/dev/null || true
    rmdir "$d/journald.conf.d" 2>/dev/null || true
    systemctl restart systemd-journald >/dev/null 2>&1 || true
  fi
  return 0
}

prepare_system() {
  # Small VPSes (512 MB) run out of memory during upgrades without swap.
  local mem_mb swap_kb free_mb
  mem_mb=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
  swap_kb=$(awk '/SwapTotal/ {print $2}' /proc/meminfo)
  free_mb=$(df -Pm / | awk 'NR==2 {print $4}')
  if [ "$mem_mb" -lt 1000 ] && [ "$swap_kb" -eq 0 ] && [ "$free_mb" -gt 3000 ] && [ ! -e /swapfile ]; then
    say "only ${mem_mb} MB of memory: adding a 1 GB swap file / 内存较小，正在加 1 GB 虚拟内存"
    # fallocate is fast, but swapon rejects preallocated (unwritten) extents on some XFS/Btrfs setups:
    # if that happens, write the file out with dd and try once more.
    if make_swapfile fallocate || make_swapfile dd; then
      grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
    else
      rm -f /swapfile
      say "could not enable swap (continuing without it) / 虚拟内存没开成，不影响继续安装"
    fi
  fi
  # Certificates and TLS need a correct clock.
  command -v timedatectl >/dev/null && timedatectl set-ntp true 2>/dev/null || true
  bound_journal
}

# V2V_PANEL_PORT=<port>: a fresh install's panel (and so every subscription link) listens there. Moving the main
# server keeps the links only if the new one uses the old one's port (docs/move-main-server.md). Upgrades keep theirs.
check_panel_port() {
  case "$1" in
    ''|*[!0-9]*) die "V2V_PANEL_PORT must be a port number / V2V_PANEL_PORT 要填端口号: $1" ;;
  esac
  if [ "${#1}" -gt 5 ] || [ "$1" -lt 1 ] || [ "$1" -gt 65535 ]; then
    die "V2V_PANEL_PORT must be 1-65535 / V2V_PANEL_PORT 要在 1-65535 之间: $1"
  fi
}

restore_previous_app() {   # report success only after the old code is back and the panel is active
  local state failed
  systemctl stop vps2vpn || { warn "rollback could not stop the panel"; return 1; }
  state=$(systemctl show --property=ActiveState --value vps2vpn) || return 1
  case "$state" in inactive|failed) ;; *) warn "rollback could not verify the panel stopped"; return 1 ;; esac
  failed=$(mktemp -d "$LIB/app/vps2vpn.failed.XXXXXX") || return 1
  if [ -e "$LIB/app/vps2vpn" ]; then
    mv "$LIB/app/vps2vpn" "$failed/vps2vpn" || return 1
  fi
  if ! mv "$LIB/app/vps2vpn.old" "$LIB/app/vps2vpn"; then
    # Preserve both code copies. Do not destroy the previous package just to
    # manufacture a live directory after a failed filesystem operation.
    if [ -d "$failed/vps2vpn" ]; then mv "$failed/vps2vpn" "$LIB/app/vps2vpn" || true; fi
    warn "rollback could not restore the previous code"
    return 1
  fi
  systemctl restart vps2vpn || { warn "rollback could not restart the previous panel"; return 1; }
  systemctl is-active --quiet vps2vpn || { warn "rollback panel is not active"; return 1; }
}

PANEL_UP_TRIES=60

panel_up() {  # init json -> 0 once the panel keeps running and answers on its port (a slow VPS: up to a minute)
  # Checked once after a second, a panel that crashes a few seconds later (an upgrade's bug) passed as
  # started, so the upgrade was not rolled back and the panel kept restarting.
  local port i
  port=$(printf '%s' "$1" | "$PY" -c 'import json, sys, urllib.parse
print(urllib.parse.urlsplit(json.load(sys.stdin)["url"]).port or "")' 2>/dev/null) || port=""
  case "$port" in ''|*[!0-9]*) port="" ;; esac
  for ((i = 0; i < PANEL_UP_TRIES; i++)); do
    sleep 1
    systemctl is-active --quiet vps2vpn || return 1
    [ -n "$port" ] || return 0                     # no port to ask (should not happen): running is all we know
    if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null || (exec 3<>"/dev/tcp/::1/$port") 2>/dev/null; then
      sleep 2                                      # and still up a moment later
      systemctl is-active --quiet vps2vpn
      return
    fi
  done
  return 1
}

INSTALL_LOG=/var/log/vps2vpn-install.log
TEE_PID=""

keep_going_if_cut_off() {  # one-click deployers: the install finishes even if the ssh connection drops half way
  # Without this, a dropped connection kills the installer at its next line of output (a broken pipe), often in
  # the middle of the package manager. Everything goes through "tee -p", which keeps writing to the log after
  # the connection is gone; the result line (it holds the admin password) goes straight to the connection only.
  [ "${V2V_AUTO:-}" = 1 ] && [ "$(id -u)" = 0 ] || return 0
  case "$(tee --help </dev/null 2>/dev/null || true)" in *--output-error*) ;; *) return 0 ;; esac
  trap '' HUP
  mkdir -p "$(dirname "$INSTALL_LOG")" 2>/dev/null || true
  [ ! -L "$INSTALL_LOG" ] || return 0
  (umask 077 && : >> "$INSTALL_LOG") 2>/dev/null || return 0
  chmod 600 "$INSTALL_LOG" 2>/dev/null || true
  exec 3>&1 4>&2
  exec > >(tee -p -a "$INSTALL_LOG") 2>&1
  TEE_PID=$!
}

to_connection() {  # back to the ssh connection itself, after everything logged so far went through
  [ -n "$TEE_PID" ] || return 0
  exec 1>&3 2>&4 3>&- 4>&-
  trap '' PIPE                 # the connection may be gone by now: a failed write, not a killed installer
  wait "$TEE_PID" 2>/dev/null || true
  TEE_PID=""
}

join_main() {  # V2V_JOIN (the main server's one-command invitation): finish setup and join it; 0 = result printed
  case "$V2V_JOIN" in
    v2vi1.*) ;;
    *) warn "V2V_JOIN is not a vps2vpn invitation (it starts with v2vi1.); ignored"; return 1 ;;
  esac
  if ! grep -q 'join-main' "$LIB/app/vps2vpn/__main__.py" 2>/dev/null; then
    warn "this vps2vpn release cannot join a main server by itself yet: paste its join code on the main server's Servers page"
    return 1
  fi
  echo
  if (cd / && PYTHONPATH="$LIB/app" "$PY" -m vps2vpn join-main "$V2V_JOIN"); then
    return 0
  fi
  warn "joining the main server did not work (see above); this server itself is installed"
  return 1
}

move_from() {  # V2V_MOVE (the old main server's move ticket): copy everything from it; 0 = result printed
  case "$V2V_MOVE" in
    v2vm1.*) ;;
    *) warn "V2V_MOVE is not a vps2vpn move ticket (it starts with v2vm1.); ignored"; return 1 ;;
  esac
  if ! grep -q 'move-from' "$LIB/app/vps2vpn/__main__.py" 2>/dev/null; then
    warn "this vps2vpn release cannot move by itself yet: download a backup on the old panel and restore it here"
    return 1
  fi
  echo
  if (cd / && PYTHONPATH="$LIB/app" "$PY" -m vps2vpn move-from "$V2V_MOVE"); then
    return 0
  fi
  warn "the move did not finish (see above); this server itself is installed"
  return 1
}

do_install() {
  local port="" activation=""
  if [ -n "${V2V_PANEL_PORT:-}" ]; then check_panel_port "$V2V_PANEL_PORT"; port="--port $V2V_PANEL_PORT"; fi
  keep_going_if_cut_off
  need_root; need_running_systemd; detect_arch; install_packages; prepare_system; stage_app; snapshot_before_upgrade; install_cores; install_app; install_units
  local json setup_done
  local auto=""; [ "${V2V_AUTO:-}" = 1 ] && auto="--auto"
  local inputs_before; inputs_before=$(core_inputs) || inputs_before=""
  if ! json=$(PYTHONPATH="$LIB/app" "$PY" -m vps2vpn init --acme $auto $port --from "$PREV_VERSION" | tail -1) || [ -z "$json" ]; then
    if [ -d "$LIB/app/vps2vpn.old" ]; then          # an upgrade failed during init: put the previous version back
      if restore_previous_app; then
        die "the new version failed to initialize, so the previous version was restored${SNAPSHOT:+ (the database was not changed back; to roll it back as well: sudo bash $SNAPSHOT/restore.sh)}"
      fi
      die "the new version failed to initialize and rollback did not complete; preserved code and snapshots need recovery"
    fi
    die "vps2vpn init failed"
  fi
  # a failing enable / restart must reach the check below (and its rollback), not end the script here (#120).
  # It counts even when the old process is still active afterwards: then the new code is not what runs (#164).
  systemctl enable vps2vpn >/dev/null 2>&1 || activation="systemctl enable vps2vpn failed"
  local started; started=$(date '+%Y-%m-%d %H:%M:%S')   # the log below shows this start only, not older runs
  systemctl restart vps2vpn || activation="${activation:+$activation; }systemctl restart vps2vpn failed"
  setup_done=$(printf '%s' "$json" | "$PY" -c 'import json,sys; print(1 if json.load(sys.stdin).get("setup_done") else 0)' 2>/dev/null || echo 0)
  if [ -n "$activation" ] || ! panel_up "$json"; then
    journalctl -u vps2vpn --since "$started" -n 30 --no-pager || true
    [ -z "$activation" ] || warn "$activation"
    if [ -d "$LIB/app/vps2vpn.old" ]; then          # an upgrade broke the panel: put the previous version back
      if restore_previous_app; then
        die "the new version failed to start, so the previous version was restored${SNAPSHOT:+ (the database was not changed back; to roll it back as well: sudo bash $SNAPSHOT/restore.sh)}"
      fi
      die "the new version failed to start and rollback did not complete; preserved code and snapshots need recovery"
    fi
    die "panel failed to start (the log above says why)
  面板没能启动，原因在上面的日志里。可以再运行一次安装命令试试；想看完整日志就运行  journalctl -u vps2vpn -n 50  看完整日志。"
  fi
  if [ "$setup_done" = 1 ]; then          # never apply new code after a failed activation
    # An upgrade restarts only the cores whose program, unit file or generated config changed (and any core that
    # is down), so the people on the others stay connected. A reinstall of the same version is a repair (the
    # health check's "re-run install.sh"), and an unknown previous version is a guess: both restart all.
    # A new certificate or new kernel tuning (init, or the restarted panel, may write either) reaches the cores
    # only through a restart too; so does a reinstall the panel asked for as a repair (V2V_RESTART_ALL=1).
    local restart_how=(--restart "$RESTART_CORES") inputs_after
    inputs_after=$(core_inputs) || inputs_after=""
    if [ -z "$PREV_VERSION" ] || [ "$PREV_VERSION" = "$NEW_VERSION" ] || [ "${V2V_RESTART_ALL:-}" = 1 ] \
        || [ -z "$inputs_before" ] || [ "$inputs_before" != "$inputs_after" ]; then
      restart_how=(--force)
    fi
    PYTHONPATH="$LIB/app" "$PY" -m vps2vpn apply "${restart_how[@]}" >/dev/null 2>&1 \
      || warn "panel is active, but core configuration apply failed; run vps2vpn doctor"
  fi
  if [ -n "${V2V_MOVE:-}" ] && [ "${V2V_AUTO:-}" != 1 ] && move_from; then
    return 0                       # it printed its own result
  fi
  if [ -n "${V2V_JOIN:-}" ] && [ "${V2V_AUTO:-}" != 1 ] && join_main; then
    return 0                       # it printed its own result: joined, or what is left to open
  fi
  show_result "$json"
  if [ -n "$SNAPSHOT" ]; then
    echo "  ${c_dim}Roll back this upgrade (database, code and cores) / 回滚这次升级:${c_0}  sudo bash $SNAPSHOT/restore.sh" || true
  fi
}

clear_speed_limits() {   # speed limits live in the kernel, not in files: take ours down, leave anyone else's alone
  if [ -d "$LIB/app" ]; then
    pick_python 2>/dev/null || true
    # from /: "python -c" imports from the current folder first, which could hold another vps2vpn checkout
    (cd / && PYTHONPATH="$LIB/app" timeout 60 "$PY" -c 'from vps2vpn import shaper; shaper.clear(log=lambda *a: None)') \
      >/dev/null 2>&1 || true
  fi
  # fallback (no Python, or the default route moved since the limits were set): our HTB root 1a5: on any card,
  # an ingress qdisc that redirects to our ifb device, the ifb device and our nft table. Most of them are not
  # there (no limits were set, a container without tc): every step may fail, and under set -e that must not end
  # the uninstall half way.
  if command -v tc >/dev/null 2>&1 && command -v ip >/dev/null 2>&1; then
    local dev
    for dev in $(ip -o link show 2>/dev/null | awk -F': ' '{print $2}' | cut -d@ -f1 || true); do
      [ "$dev" = v2vifb0 ] && continue
      if (tc qdisc show dev "$dev" 2>/dev/null || true) | grep -q 'htb 1a5:'; then
        tc qdisc del dev "$dev" root 2>/dev/null || true
      fi
      if (tc filter show dev "$dev" parent ffff: 2>/dev/null || true) | grep -q v2vifb0; then
        tc qdisc del dev "$dev" ingress 2>/dev/null || true
      fi
    done
    ip link del v2vifb0 2>/dev/null || true
  fi
  if command -v nft >/dev/null 2>&1; then
    nft delete table inet vps2vpn_shape 2>/dev/null || true
  fi
  return 0
}

clear_firewall_rules() {   # what system.open_firewall added: iptables ACCEPT rules, tagged ufw rules, the firewalld service
  local tool line
  for tool in iptables ip6tables; do
    command -v "$tool" >/dev/null 2>&1 || continue
    while IFS= read -r line; do
      case "$line" in -A\ *) ;; *) continue ;; esac
      # "-A INPUT -p tcp ... --comment vps2vpn -j ACCEPT" -> the same words after -D delete it (ours hold no
      # spaces; some iptables versions print the comment in quotes)
      line=${line//\"/}
      # shellcheck disable=SC2086
      "$tool" -w 5 -D ${line#-A } 2>/dev/null || true
    done < <("$tool" -w 5 -S INPUT 2>/dev/null | grep -E -- '--comment "?vps2vpn"?( |$)' || true)
  done
  # nftables: our tagged accept rules in the owner's own input chains (system._nft_open)
  local fam tbl chn h
  if command -v nft >/dev/null 2>&1; then
    while read -r fam tbl chn h; do
      nft delete rule "$fam" "$tbl" "$chn" handle "$h" 2>/dev/null || true
    done < <(nft -a list ruleset 2>/dev/null | awk '
      $1 == "table" {fam = $2; tbl = $3}
      $1 == "chain" {chn = $2}
      / comment "vps2vpn" # handle [0-9]+$/ {print fam, tbl, chn, $NF}' || true)
  fi
  # ufw: only the rules tagged with our comment (a port the owner allowed is the owner's)
  local spec
  if command -v ufw >/dev/null 2>&1; then
    while IFS= read -r spec; do
      [ -n "$spec" ] && { ufw delete allow "$spec" >/dev/null 2>&1 || true; }
    done < <(ufw show added 2>/dev/null | sed -n "s/^ufw allow \([0-9:]*\/[a-z]*\) comment 'vps2vpn'\$/\1/p" || true)
  fi
  # firewalld: our own service
  if command -v firewall-cmd >/dev/null 2>&1 && firewall-cmd --permanent --info-service=vps2vpn >/dev/null 2>&1; then
    firewall-cmd --permanent --remove-service=vps2vpn >/dev/null 2>&1 || true
    firewall-cmd --permanent --delete-service=vps2vpn >/dev/null 2>&1 || true
    firewall-cmd --reload >/dev/null 2>&1 || true
  fi
  return 0
}

do_uninstall() {
  need_root
  say "removing vps2vpn / 正在卸载 vps2vpn"
  systemctl disable --now vps2vpn vps2vpn-xray vps2vpn-hysteria vps2vpn-tuic vps2vpn-nft vps2vpn-egress 2>/dev/null || true
  clear_speed_limits     # after the panel stopped (it would put them back), before its code is deleted
  clear_firewall_rules   # after the panel stopped (it puts them back at every start)
  rm -f /etc/systemd/system/vps2vpn*.service /usr/local/bin/vps2vpn /etc/sysctl.d/99-vps2vpn.conf \
    /etc/modules-load.d/vps2vpn.conf "$ETC/nft-hop.nft" "$ETC/nft-egress.nft"
  command -v nft >/dev/null && nft delete table inet vps2vpn 2>/dev/null || true
  command -v nft >/dev/null && nft delete table inet vps2vpn_egress 2>/dev/null || true
  unbound_journal
  systemctl daemon-reload
  rm -rf "$LIB"
  if [ "${1:-}" = "--purge" ]; then rm -rf "$ETC" "$VAR" /var/lib/vps2vpn-tuic; userdel vps2vpn 2>/dev/null || true
  else echo "kept settings and users in $ETC and $VAR (use 'uninstall --purge' to delete them)"; fi
  echo "done. Kernel tuning returns to defaults after a reboot."
}

one_at_a_time() {   # a retried or double-clicked deploy must not run two installs over each other
  [ "$(id -u)" = 0 ] || return 0
  command -v flock >/dev/null 2>&1 || return 0
  # braces: a bare "exec 9>f 2>/dev/null" would send the rest of the installer's errors to /dev/null too
  { exec 9>"$LOCK"; } 2>/dev/null || return 0
  if ! flock -n 9; then
    say "another vps2vpn install is running; waiting for it (up to 10 minutes) / 另一个安装正在进行，最多等 10 分钟"
    flock -w 600 9 || die "another vps2vpn install is still running"
  fi
}

# sourced (tests): define the functions only
[ "${BASH_SOURCE[0]:-$0}" = "$0" ] || return 0

case "${1:-install}" in
  install|update|upgrade|uninstall) one_at_a_time ;;
esac
case "${1:-install}" in
  install|update|upgrade) do_install ;;
  info) pick_python || true; PYTHONPATH="$LIB/app" "$PY" -m vps2vpn info ;;
  uninstall) do_uninstall "${2:-}" ;;
  *) echo "usage: bash install.sh [install|info|uninstall [--purge]]"; exit 1 ;;
esac
