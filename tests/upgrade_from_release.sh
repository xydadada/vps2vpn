#!/bin/bash
# Upgrade a server that runs the previous published release, on a disposable machine, and check what the
# owner would notice: accounts, usage, sign-in and subscription links kept, panel and cores running.
#   sudo bash tests/upgrade_from_release.sh              previous release -> this checkout (install.sh)
#   sudo bash tests/upgrade_from_release.sh --published  previous release -> this version as published, through
#                                                        `vps2vpn upgrade` (checksum, signature, own unit)
# "Previous" is the newest published release that is not this checkout's version. Prints no secrets.
set -euo pipefail
MODE="${1:-checkout}"
[ "$(id -u)" = 0 ] || { echo "run as root"; exit 2; }
[ ! -e /var/lib/vps2vpn/vps2vpn.db ] || { echo "vps2vpn is already on this machine: use a disposable one"; exit 2; }
HERE=$(cd "$(dirname "$0")/.." && pwd)
REPO=xydadada/vps2vpn
APP=/usr/local/lib/vps2vpn/app
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
pass=0; fail=0
ok()  { echo "PASS $*"; pass=$((pass + 1)); }
bad() { echo "FAIL $*"; fail=$((fail + 1)); }
chk() { local name="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$name"; else bad "$name"; fi; }
mask() { sed -E -e 's#(https?://)[^ ]*#\1***#g' -e 's/[0-9]{1,3}(\.[0-9]{1,3}){3}/x.x.x.x/g'; }
get() { curl -fsSL --retry 5 --retry-all-errors --max-time 120 "$@"; }
py() { (cd / && PYTHONPATH="$APP" python3 -c "$@"); }
version() { sed -n "s/^VERSION = ['\"]\([^'\"]*\)['\"].*/\1/p" "$1/vps2vpn/__init__.py" | head -1; }

cd /     # `python -m vps2vpn` looks in the current directory first: from the checkout, "vps2vpn" would run its code

NEW=$(version "$HERE")
get ${GH_TOKEN:+-H "Authorization: Bearer $GH_TOKEN"} "https://api.github.com/repos/$REPO/releases?per_page=20" > "$T/releases.json"
OLD_TAG=$(python3 -I - "$T/releases.json" "$NEW" <<'PY'
import json, re, sys
tags = [r['tag_name'] for r in json.load(open(sys.argv[1])) if not r['draft'] and not r['prerelease']]
tags = [t for t in tags if re.fullmatch(r'v\d+\.\d+\.\d+', t) and t != 'v' + sys.argv[2]]
print(max(tags, key=lambda t: [int(n) for n in t[1:].split('.')]))
PY
)
echo "== install $OLD_TAG, then upgrade to $NEW ($MODE)"
name="vps2vpn-$OLD_TAG.tar.gz"
for f in "$name" "$name.sha256"; do get -o "$T/$f" "https://github.com/$REPO/releases/download/$OLD_TAG/$f"; done
(cd "$T" && sha256sum -c "$name.sha256")
mkdir "$T/old" && tar --no-same-owner -xzf "$T/$name" -C "$T/old" --strip-components=1
tar -czf "$T/old.tgz" -C "$T/old" vps2vpn
V2V_SRC="$T/old.tgz" bash "$T/old/install.sh" install > "$T/old.log" 2>&1 \
  || { mask < "$T/old.log" | tail -n 40; echo "FAIL $OLD_TAG installs"; exit 1; }
[ "v$(version "$APP")" = "$OLD_TAG" ] || { echo "FAIL $OLD_TAG is what runs"; exit 1; }
ok "$OLD_TAG installs"

# Data an owner has: accounts with a quota, a reset day, an expiry, usage, a top-up, one switched off, an invite
py 'import time
from vps2vpn import db
from vps2vpn.__main__ import quick_setup
quick_setup()
db.set_settings(sub_flags=False)   # the flag in entry names is looked up minutes later: not the upgrade
now = int(time.time())
a = db.add_user("upgrade-a", quota_gb=100, expire_at=now + 90 * 86400, reset_day=1, extra_gb=5)
b = db.add_user("upgrade-b", quota_gb=0)
c = db.add_user("upgrade-c", quota_gb=20, enabled=0, disabled_reason="manual")
db.add_traffic_many([(a, 3 << 30, 7 << 30), (b, 1 << 20, 2 << 20)])
db.add_invite(code="upgrade-test-code", kind="admin", inviter=0, quota_gb=10, max_uses=3, valid_until=now + 86400)'
vps2vpn apply --force >/dev/null
sleep 5

state() {  # -> one line per thing an upgrade must keep; secrets only as hashes
  py 'import base64, hashlib, ssl, urllib.parse, urllib.request
from vps2vpn import db
h = lambda t: hashlib.sha256(str(t).encode()).hexdigest()[:16]
s = db.settings()
for k in ("admin_user", "admin_hash", "panel_port", "panel_path", "reality_port", "hy2_port", "tuic_port",
          "reality_private_key", "reality_public_key", "setup_done"):
    print("setting", k, h(s[k]))
ctx = ssl._create_unverified_context()   # this machine itself, self-signed
for u in db.users():
    print("user", u["name"], h([u[k] for k in ("uuid", "hy2_pass", "sub_token", "expire_at", "reset_day")]),
          u["quota_gb"], u["extra_gb"], u["enabled"], u["disabled_reason"], u["used_up"] + u["used_down"] >> 20, "MB",
          [(t["day"], t["up"] >> 20, t["down"] >> 20) for t in db.user_traffic(u["id"])])
    if not u["enabled"]:
        continue
    url = "https://127.0.0.1:%d/s/%s?format=links" % (s["panel_port"], u["sub_token"])
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "upgrade-test"}), timeout=20, context=ctx) as r:
        links = base64.b64decode(r.read()).decode().split()
    for link in sorted(links):      # part by part, so a difference says what changed
        l = urllib.parse.urlsplit(link)
        print("link", u["name"], l.scheme, "address", h(l.netloc), "name", h(l.fragment),
              *("%s=%s" % (k, h(v)) for k, v in sorted(urllib.parse.parse_qsl(l.query, True))))
    assert links, "no share links"
print("invites", [(i["code"], i["status"], i["uses"], i["max_uses"], i["quota_gb"]) for i in db.invites()])'
}
state > "$T/before.txt"
echo "accounts and links on $OLD_TAG:"; grep -E '^(user|link)' "$T/before.txt"
UNITS="vps2vpn vps2vpn-xray vps2vpn-hysteria vps2vpn-tuic"
for u in $UNITS; do chk "$u running on $OLD_TAG" systemctl is-active --quiet "$u"; done

if [ "$MODE" = --published ]; then
  started=''
  echo '{"upgrade": {}}' > "$T/status.json"
  for i in 1 2 3 4; do    # GitHub's API is asked without a token, from an address shared with other runners
    if vps2vpn upgrade > "$T/up.txt" 2>&1; then
      if grep -q 'follow it with' "$T/up.txt"; then started=1; break; fi
    fi
    tail -n 2 "$T/up.txt" | mask; sleep $((i * 15))
  done
  [ -n "$started" ] && ok "vps2vpn upgrade starts (checksum and signature accepted)" || bad "vps2vpn upgrade starts"
  for _ in $(seq 60); do
    [ -n "$started" ] || break
    sleep 5
    vps2vpn upgrade --status > "$T/status.json" 2>/dev/null || continue
    python3 -I -c 'import json, sys
last = json.load(open(sys.argv[1]))["upgrade"].get("last") or {}
sys.exit(0 if last.get("to") == sys.argv[2] else 1)' "$T/status.json" "$NEW" && break
  done
  if python3 -I -c 'import json, sys
last = json.load(open(sys.argv[1]))["upgrade"].get("last") or {}
print("last upgrade:", {k: last.get(k) for k in ("from", "to", "ok", "error", "rolled_back")})
sys.exit(0 if last.get("ok") is True and last.get("to") == sys.argv[2] else 1)' "$T/status.json" "$NEW"
  then ok "the panel reports the upgrade as done"
  else bad "the panel reports the upgrade as done"; tail -n 30 /var/lib/vps2vpn/upgrade.log 2>/dev/null | mask || true; fi
else
  tar -czf "$T/new.tgz" -C "$HERE" --exclude=__pycache__ vps2vpn
  if V2V_SRC="$T/new.tgz" bash "$HERE/install.sh" install > "$T/new.log" 2>&1; then ok "install.sh upgrades"
  else bad "install.sh upgrades"; mask < "$T/new.log" | tail -n 40; fi
  sleep 5
fi

[ "$(version "$APP")" = "$NEW" ] && ok "$NEW is what runs" || bad "$NEW is what runs ($(version "$APP"))"
for u in $UNITS; do chk "$u running on $NEW" systemctl is-active --quiet "$u"; done
state > "$T/after.txt" || bad "accounts and subscriptions readable"
if diff "$T/before.txt" "$T/after.txt"; then ok "accounts, usage, sign-in, links and invites unchanged"
else bad "accounts, usage, sign-in, links and invites unchanged"; fi
if vps2vpn doctor > "$T/doctor.txt" 2>&1; then ok "doctor reports no problems"
else bad "doctor reports no problems"; mask < "$T/doctor.txt"; fi
if journalctl -u vps2vpn --since '-10 min' --no-pager | grep -A15 Traceback | mask | tail -n 40 | grep .; then
  bad "no traceback in the panel's log"
else ok "no traceback in the panel's log"; fi

echo
echo "$OLD_TAG -> $NEW ($MODE): $pass passed, $fail failed"
[ "$fail" = 0 ]
