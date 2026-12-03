#!/bin/bash
# vps2vpn protocol lab network. Everything lives in netns "labc" plus three host interfaces; `down` removes all of it.
#   vlab0 10.200.0.1/30 (host)  <-netem->  vlab1 10.200.0.2/30 (netns)   proxy traffic: mihomo -> lab cores
#   vctl0 10.201.0.1/30 (host)  <------->  vctl1 10.201.0.2/30 (netns)   control: host -> mihomo mixed port, no netem
#   labsink 1.2.3.4/32 (host dummy): HTTP/UDP test targets the lab cores dial (not geoip:private, never leaves the box)
set -euo pipefail
cmd=${1:-}
case "$cmd" in
up)
  ip netns add labc
  ip link add vlab0 type veth peer name vlab1
  ip link add vctl0 type veth peer name vctl1
  ip link set vlab1 netns labc; ip link set vctl1 netns labc
  ip addr add 10.200.0.1/30 dev vlab0; ip link set vlab0 up
  ip addr add 10.201.0.1/30 dev vctl0; ip link set vctl0 up
  ip -n labc addr add 10.200.0.2/30 dev vlab1; ip -n labc link set vlab1 up
  ip -n labc addr add 10.201.0.2/30 dev vctl1; ip -n labc link set vctl1 up
  ip -n labc link set lo up
  ip -n labc route add default via 10.200.0.1 dev vlab1
  ip link add labsink type dummy; ip addr add 1.2.3.4/32 dev labsink; ip link set labsink up
  # lab ports are only reachable from the lab interfaces
  iptables -I INPUT 1 -i vlab0 -j ACCEPT; iptables -I INPUT 1 -i vctl0 -j ACCEPT; iptables -I INPUT 1 -i labsink -j ACCEPT
  ip6tables -L >/dev/null 2>&1 || true
  # vps2vpn's port-hopping rule (table inet vps2vpn) redirects UDP 20000-40000 on local addresses to :443, which
  # would send the lab's 244xx UDP to the production Hysteria. Lab-link traffic skips conntrack, so no NAT applies.
  nft -f - <<'NFT'
table inet vps2vpnlab {
  chain pre { type filter hook prerouting priority raw; policy accept; iifname "vlab0" notrack; }
  chain out { type filter hook output priority raw; policy accept; oifname "vlab0" notrack; }
}
NFT
  echo up ;;
down)
  "$0" police off >/dev/null 2>&1 || true
  ip netns del labc 2>/dev/null || true
  ip link del vlab0 2>/dev/null || true; ip link del vctl0 2>/dev/null || true; ip link del labsink 2>/dev/null || true
  while iptables -D INPUT -i vlab0 -j ACCEPT 2>/dev/null; do :; done
  while iptables -D INPUT -i vctl0 -j ACCEPT 2>/dev/null; do :; done
  while iptables -D INPUT -i labsink -j ACCEPT 2>/dev/null; do :; done
  nft delete table inet vps2vpnlab 2>/dev/null || true
  echo down ;;
netem)  # netem RTT_MS LOSS_PCT_EACH_WAY [MTU] [both|blackhole]   (loss 100 = blackhole)
  # both: either end knows the MTU (a sender gets EMSGSIZE). blackhole: only the client end (vlab1) has the small MTU,
  # so the server sends full-size packets and the link drops the big ones on the way down without telling anyone.
  rtt=$2; loss=$3; mtu=${4:-1500}; mode=${5:-both}; half=$((rtt / 2))
  tc qdisc replace dev vlab0 root netem delay ${half}ms loss ${loss}% limit 200000
  ip netns exec labc tc qdisc replace dev vlab1 root netem delay ${half}ms loss ${loss}% limit 200000
  if [ "$mode" = blackhole ]; then ip link set vlab0 mtu 1500; else ip link set vlab0 mtu "$mtu"; fi
  ip -n labc link set vlab1 mtu "$mtu"
  echo "netem rtt=${rtt}ms loss=${loss}% mtu=$mtu mode=$mode" ;;
police)  # police PKTS_PER_SEC | off   UDP-only policer on the lab link, both ways (an ISP's UDP QoS); TCP untouched
  rate=$2
  while iptables -D INPUT -i vlab0 -p udp -m hashlimit --hashlimit-name labup --hashlimit-above "$(cat /run/vps2vpn-lab-police 2>/dev/null || echo 1)/sec" --hashlimit-burst 50 -j DROP 2>/dev/null; do :; done
  while ip netns exec labc iptables -D INPUT -i vlab1 -p udp -m hashlimit --hashlimit-name labdown --hashlimit-above "$(cat /run/vps2vpn-lab-police 2>/dev/null || echo 1)/sec" --hashlimit-burst 50 -j DROP 2>/dev/null; do :; done
  rm -f /run/vps2vpn-lab-police
  if [ "$rate" != off ]; then
    echo "$rate" > /run/vps2vpn-lab-police
    iptables -I INPUT 1 -i vlab0 -p udp -m hashlimit --hashlimit-name labup --hashlimit-above "$rate/sec" --hashlimit-burst 50 -j DROP
    ip netns exec labc iptables -I INPUT 1 -i vlab1 -p udp -m hashlimit --hashlimit-name labdown --hashlimit-above "$rate/sec" --hashlimit-burst 50 -j DROP
  fi
  echo "police udp=$rate" ;;
*) echo "usage: $0 up|down|netem RTT LOSS [MTU]|police PPS|off"; exit 2 ;;
esac
