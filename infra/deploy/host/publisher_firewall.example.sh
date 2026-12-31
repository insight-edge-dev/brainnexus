#!/usr/bin/env bash
# BRAIN NEXUS: the upload program (worker-publisher) may reach Google, and Telegram or Facebook when named, and nothing else. TEMPLATE. Run as root, before a BN_*_PUBLISH_ENABLED=1.
# PROPOSED ADR-0083: Docker cannot limit a container to Google, a firewall must. Google's services share their addresses, so the rule allows port 443 to the
# address ranges that Google publishes for its own services (goog.json without cloud.json) and DNS, and rejects everything else, this server included.
#   bash publisher_firewall.example.sh            installs the rule, a daily refresh of the addresses and the start before Docker at every boot
#   bash publisher_firewall.example.sh telegram facebook     the same, and these platforms too: only those whose BN_TELEGRAM_PUBLISH_ENABLED or
#                                                 BN_FACEBOOK_PUBLISH_ENABLED is 1. Telegram publishes its addresses itself (core.telegram.org/resources/cidr.txt);
#                                                 Meta's are those its network AS32934 announces (stat.ripe.net). Run it again without a name to close it for that platform
#   bash publisher_firewall.example.sh remove     takes all of it away
# Then, once, with the switch on and before the first start of the program:
#   bn up --no-start --no-deps worker-publisher && brain-nexus-publisher-firewall network      and at any time: brain-nexus-publisher-firewall check
# It looks only at the network of the upload program and touches no other. It authorizes nothing: every upload still needs what live_upload.py asks for.
set -Eeuo pipefail; umask 022
[ "$(id -u)" = 0 ] || { echo "run as root"; exit 2; }
T=/usr/local/sbin/brain-nexus-publisher-firewall; D=/var/lib/brain-nexus/publisher-firewall; U=/etc/systemd/system/brain-nexus-publisher-firewall
if [ "${1:-}" = remove ]; then
  systemctl disable -q --now "${U##*/}.timer" "${U##*/}.service" 2>/dev/null || true; [ ! -x "$T" ] || "$T" remove; rm -f "$T" "$U".{service,timer} "$U-refresh.service"; systemctl daemon-reload; echo "removed"; exit 0; fi
for x in "$@"; do case "$x" in telegram|facebook) ;; *) sed -n '5,9p' "$0"; exit 2 ;; esac; done
for x in iptables iptables-restore python3 docker; do command -v $x >/dev/null || { echo "missing: $x"; exit 1; }; done
install -d -m 0755 "$D"; echo "$*" >"$D/wanted"
cat >"$T" <<'X'
#!/usr/bin/env bash
# written by publisher_firewall.example.sh. boot: before Docker | refresh: the addresses anew | network: after the network of the upload program was made | check | remove
set -euo pipefail
D=/var/lib/brain-nexus/publisher-firewall; C=BN-PUBLISHER
ipt() { iptables -w 10 "$@"; }
ranges() { python3 - "$D/ranges" $(cat "$D/wanted" 2>/dev/null) <<'P'
import ipaddress as i, json, sys, urllib.request as u
def get(n): return [i.ip_network(p["ipv4Prefix"]) for p in json.load(u.urlopen("https://www.gstatic.com/ipranges/%s.json" % n, timeout=20))["prefixes"] if "ipv4Prefix" in p]
out = get("goog")                       # all of Google, without what customers of Google Cloud rent
for x in get("cloud"):
    n = []
    for y in out:
        if not y.subnet_of(x): n += y.address_exclude(x) if x.subnet_of(y) else [y]
    out = n
out = sorted(i.collapse_addresses(out))
if not 50 <= len(out) <= 2000 or not any(i.ip_address("142.250.0.1") in x for x in out): sys.exit("the list of Google looks wrong: the old one stays")
def more(name, url, read, least, known):    # any list that looks wrong leaves everything as it was
    got = [x for x in read(u.urlopen(u.Request(url, headers={"User-Agent": "firewall-refresh"}), timeout=20).read().decode()) if ":" not in x]
    new = sorted(i.collapse_addresses(map(i.ip_network, got)))
    if not least <= len(new) <= 500 or any(x.prefixlen < 12 or not x.is_global for x in new) or not any(i.ip_address(known) in x for x in new):
        sys.exit("the list of %s looks wrong: the old one stays" % name)
    return new
for p in sys.argv[2:]:
    out += more("Telegram", "https://core.telegram.org/resources/cidr.txt", str.split, 3, "149.154.167.220") if p == "telegram" else \
        more("Facebook", "https://stat.ripe.net/data/announced-prefixes/data.json?resource=AS32934",
             lambda t: [x["prefix"] for x in json.loads(t)["data"]["prefixes"]], 5, "157.240.1.1")
out = sorted(i.collapse_addresses(out))
open(sys.argv[1] + ".names", "w").write(", ".join(["Google", *(p.capitalize() for p in sys.argv[2:])]) + "\n")
open(sys.argv[1] + ".new", "w").write("\n".join(map(str, out)) + "\n")
P
  mv "$D/ranges.new" "$D/ranges"; mv "$D/ranges.names" "$D/names"; }
rules() { local r f=/run/systemd/resolve/resolv.conf; [ -r "$f" ] || f=/etc/resolv.conf
  echo "*filter"; echo ":$C - [0:0]"; echo "-A $C -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN"
  for r in $(sed -n 's/^nameserver \([0-9.]*\)$/\1/p' "$f" | grep -v '^127\.' | sort -u); do for p in udp tcp; do echo "-A $C -d $r -p $p --dport 53 -j RETURN"; done; done
  sed "s|.*|-A $C -d & -p tcp --dport 443 -j RETURN|" "$D/ranges"; echo "-A $C -j REJECT"; echo COMMIT; }
apply() { [ -s "$D/ranges" ] || { echo "no list of addresses"; exit 1; }; rules | iptables-restore -w 10 --noflush
  local b; [ -s "$D/bridge" ] || return 0; b="$(cat "$D/bridge")"
  ipt -N DOCKER-USER 2>/dev/null || true
  ipt -C DOCKER-USER -i "$b" -j $C 2>/dev/null || ipt -I DOCKER-USER 1 -i "$b" -j $C
  ipt -C INPUT -i "$b" -j REJECT 2>/dev/null || ipt -I INPUT 1 -i "$b" -j REJECT; }   # nothing on this server itself either
unhook() { local b; [ ! -s "$D/bridge" ] || { b="$(cat "$D/bridge")"; ipt -D DOCKER-USER -i "$b" -j $C 2>/dev/null || true; ipt -D INPUT -i "$b" -j REJECT 2>/dev/null || true; }; }
case "${1:-}" in
  boot) apply ;;
  refresh) ranges || [ -s "$D/ranges" ]; apply ;;
  network) id="$(docker network ls -q --no-trunc --filter label=com.docker.compose.network=publisher-egress)"; [ "$(wc -w <<<"$id")" = 1 ] || { echo "the network of the upload program is not there exactly once"; exit 1; }
    n="br-${id:0:12}"; ip link show "$n" >/dev/null; [ "$(cat "$D/bridge" 2>/dev/null)" = "$n" ] || unhook; echo "$n" >"$D/bridge"; apply; "$0" check ;;
  check) b="$(cat "$D/bridge" 2>/dev/null)" || { echo "waits for the network of the upload program"; exit 1; }
    [ "$(ipt -S DOCKER-USER | sed -n 2p)" = "-A DOCKER-USER -i $b -j $C" ] && ipt -C INPUT -i "$b" -j REJECT && [ "$(ipt -S $C | tail -1)" = "-A $C -j REJECT --reject-with icmp-port-unreachable" ] && ipt -S FORWARD | grep -q -- '-j DOCKER-USER' \
      && echo "the upload program reaches $(cat "$D/names" 2>/dev/null || echo Google) (443, $(wc -l <"$D/ranges") ranges) and nothing else" || { echo "the rule is NOT in force"; exit 1; } ;;
  remove) unhook; ipt -F $C 2>/dev/null || true; ipt -X $C 2>/dev/null || true; rm -rf "$D" ;;
  *) sed -n 2p "$0"; exit 2 ;;
esac
X
chmod 0755 "$T"
cat >"$U.service" <<X
[Unit]
Description=Brain Nexus: way out of the upload program, before Docker starts it
Before=docker.service
After=local-fs.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$T boot
[Install]
WantedBy=multi-user.target docker.service
X
cat >"$U-refresh.service" <<X
[Unit]
Description=Brain Nexus: published addresses for the upload program
After=network-online.target docker.service
[Service]
Type=oneshot
ExecStart=$T refresh
X
cat >"$U.timer" <<X
[Unit]
Description=Brain Nexus: published addresses for the upload program, daily
[Timer]
OnBootSec=5min
OnCalendar=*-*-* 03:40:00 UTC
RandomizedDelaySec=20min
Persistent=true
Unit=${U##*/}-refresh.service
[Install]
WantedBy=timers.target
X
"$T" refresh; systemctl daemon-reload; systemctl enable -q --now "${U##*/}.service" "${U##*/}.timer"
echo "installed: $(wc -l <"$D/ranges") address ranges of $(cat "$D/names" 2>/dev/null || echo Google). It takes hold as soon as the upload program gets its network (brain-nexus-publisher-firewall network)"
