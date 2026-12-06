#!/usr/bin/env bash
# Make the server release key, once: an Ed25519 key whose private half signs each release's source tarball in
# the release workflow, and whose public half is built into the panel (vps2vpn/upgrade.py PUBLIC_KEY). The
# panel's upgrade installs nothing that this key did not sign.
#
#   bash tools/new_release_key.sh [key file]      (needs OpenSSL 3 and, to store the secret, gh signed in)
#
# 1. writes the private key to the key file (default: vps2vpn-server-release-key.pem, readable only by you);
# 2. stores it as the repository secret SERVER_RELEASE_SIGNING_KEY (with gh, if it is installed and signed in;
#    otherwise paste the file's contents at GitHub > Settings > Secrets and variables > Actions);
# 3. prints the public key to put in vps2vpn/upgrade.py.
#
# Keep the key file somewhere safe and offline, or delete it once the secret is stored. Never commit it.
# A new key later means servers running a version with the old public key cannot upgrade from the panel to a
# release signed with the new one (they need the install command once), so do not replace it lightly.
set -euo pipefail
REPO=xydadada/vps2vpn
OUT=${1:-vps2vpn-server-release-key.pem}
[ -e "$OUT" ] && { echo "$OUT already exists: not overwriting a key" >&2; exit 1; }
openssl version | grep -q '^OpenSSL [3-9]' || { echo "OpenSSL 3 or newer is needed (Ed25519 signing)" >&2; exit 1; }
(umask 077 && openssl genpkey -algorithm ed25519 -out "$OUT")
pub=$(openssl pkey -in "$OUT" -pubout -outform DER | tail -c 32 | od -An -tx1 | tr -d ' \n')
[ ${#pub} -eq 64 ] || { echo "could not read the public key from $OUT" >&2; exit 1; }
if command -v gh >/dev/null 2>&1 && gh secret set SERVER_RELEASE_SIGNING_KEY --repo "$REPO" < "$OUT"; then
  echo "stored as the secret SERVER_RELEASE_SIGNING_KEY of $REPO"
else
  echo "gh could not store it: paste the contents of $OUT as the Actions secret SERVER_RELEASE_SIGNING_KEY of $REPO"
fi
echo
echo "public key (vps2vpn/upgrade.py PUBLIC_KEY):"
echo "$pub"
