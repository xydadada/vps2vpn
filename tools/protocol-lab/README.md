# vps2vpn protocol lab — instructions for the session on the user's PC

Goal: measure server #210 #211 #222 and client #203 #205 #224 on the TEST server only (its address, user and
SSH key path are in the user's CLAUDE.md — never print, copy or move the key). Production services on it stay untouched:
the lab runs its own copies of the cores on 10.200.0.1:244xx inside a private netns setup.

`mihomo-linux-*.xz` (unpack with `xz -d`) = the client's pinned core (core/Clash.Meta 5b453f8 + tool/patches), built CGO_ENABLED=0. Check SHA256SUMS.

## Steps
1. `ssh` in; `sudo vps2vpn backup` first (project rule). `uname -m` -> pick amd64/arm64 binary.
2. `scp` this folder to the server, `sudo mkdir -p /opt/vps2vpn-lab` and move files there; rename the right binary to
   `/opt/vps2vpn-lab/mihomo`, `chmod +x`. Needs `python3`, `iproute2` (tc/netem: `sudo modprobe sch_netem`; if missing,
   `sudo apt-get install -y linux-modules-extra-$(uname -r)` or `iproute2`), `iptables`.
3. Create a dedicated test account named `lab-proto` with NO speed limit / quota (panel or vps2vpn's own python modules;
   look at /usr/local/lib/vps2vpn or wherever the package is, `vps2vpn/db.py`). Make sure `sudo vps2vpn apply`
   ran so /etc/vps2vpn/{xray,hysteria,tuic}.json contain it, and that Reality, Hysteria2 and TUIC are all enabled
   (if TUIC is off, e224 will skip it — just note that).
4. Write `/opt/vps2vpn-lab/proxies.json`: `{"vless": {...}, "hysteria2": {...}, "tuic": {...}}` = the three proxy
   entries of lab-proto's Clash/mihomo subscription as JSON dicts, unchanged (run.py swaps server/port itself).
   The file holds credentials: root-only (chmod 600), never paste it into chat or GitHub.
5. `sudo /opt/vps2vpn-lab/net.sh up`, then start targets: `sudo nohup python3 /opt/vps2vpn-lab/targets.py >/opt/vps2vpn-lab/logs-targets.txt 2>&1 &`
6. `cd /opt/vps2vpn-lab && sudo python3 run.py check` — must print a successful request + nonzero download for
   vless, hysteria2 and tuic. If it fails, fix the lab (firewall: if vps2vpn uses native nftables, add an accept for
   iifname vlab0/vctl0 in its input chain for the lab only; logs are in /opt/vps2vpn-lab/logs). Small fixes to
   run.py/net.sh are fine — say what you changed.
7. Full run in the background (~5–6 h): `sudo nohup python3 run.py all > all.log 2>&1 &` (use `--quick` only if the
   full run cannot work). Note the start time and PID.
8. Report back: the `check` output, server specs (`nproc`, `free -m`, kernel, instance plan if known), any fixes made,
   and the start time. Then end the session; another session collects results later with
   `sudo python3 run.py summarize` and `cat results/summary.md`.

## Cleanup (only after results are collected)
`sudo pkill -f /opt/vps2vpn-lab/; sudo /opt/vps2vpn-lab/net.sh down`, delete the lab-proto account, keep results.

## 2026-12-03 additions (client #224 by direction, #173 transport choice)
- `targets.py` also answers UDP on :19998 (only the first 12 bytes back) and :19997 (the size named in bytes 12..16 back).
- `net.sh netem RTT LOSS MTU [both|blackhole]`: blackhole = only the client end has the small MTU, so big packets from
  the server are dropped on the way down without any signal. `net.sh police PPS|off`: UDP-only policer both ways.
- `run.py e224d` (~10 min) and `run.py e173` (~45 min, `--quick` ~15 min); `run.py new` runs both and summarizes.
  e224d uses `tcpdump` (IP headers of lab traffic only) when it is installed; nothing leaves the box.

## 2026-12-08 (#478)
- A QUIC connection keeps the BBR state of the path it was opened on. Throughput experiments (e205, e427, e428) now
  restart their Hysteria 2 / TUIC clients after each netem change (`requic`), so every profile is measured on a
  connection opened at that round trip. Before this, a connection opened at ~0 ms and moved to 250 ms ran at
  1-15 Mbit/s for ~50 s, which is what #478 saw; it does not happen on a real line (opened at its own round trip).
