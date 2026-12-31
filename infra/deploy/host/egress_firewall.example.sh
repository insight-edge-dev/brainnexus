#!/usr/bin/env bash
# BRAIN NEXUS: the two networks with a way out to the open web reach public addresses on port 443 and nothing else. TEMPLATE. Run as root.
# B-16, B-21 (Mission 48, PROPOSED). bnr-*: the worker that reads approved websites (compose.research.yml). bng-*: the core worker, for alerts to a
# person and checks of approved links (compose.guardian-egress.yml). Which sites are allowed is decided in the application; this holds when a website
# answers with an inside address, sends the reader on to one, or a program has a fault: no private address, no other container, not this server.
#   bash egress_firewall.example.sh            installs the rule, and its start before Docker at every boot. install.example.sh does this by itself
#   bash egress_firewall.example.sh remove     takes all of it away
# At any time: brain-nexus-egress-firewall check. The upload program has a rule of its own (publisher_firewall.example.sh); neither touches the other.
# The bridges have fixed names, so the rule is in force before the network exists and stays when Docker makes the network anew.
set -Eeuo pipefail; umask 022
[ "$(id -u)" = 0 ] || { echo "run as root"; exit 2; }
T=/usr/local/sbin/brain-nexus-egress-firewall; U=/etc/systemd/system/brain-nexus-egress-firewall
if [ "${1:-}" = remove ]; then
  systemctl disable -q --now "${U##*/}.timer" "${U##*/}.service" 2>/dev/null || true; [ ! -x "$T" ] || "$T" remove; rm -f "$T" "$U".{service,timer} "$U-refresh.service"; systemctl daemon-reload; echo "removed"; exit 0; fi
[ $# -eq 0 ] || { sed -n '6,8p' "$0"; exit 2; }
for x in iptables iptables-restore docker; do command -v $x >/dev/null || { echo "missing: $x"; exit 1; }; done
cat >"$T" <<'X'
#!/usr/bin/env bash
# written by egress_firewall.example.sh. apply: at boot before Docker, and again when the name servers may have changed | check | remove
set -euo pipefail
C=BN-PUBLIC-WEB; NETS="bnr-+ bng-+"
# every block of IANA's list of special addresses that is not the public internet, with multicast and the reserved rest
INSIDE="0.0.0.0/8 10.0.0.0/8 100.64.0.0/10 127.0.0.0/8 169.254.0.0/16 172.16.0.0/12 192.0.0.0/24 192.0.2.0/24 192.88.99.0/24 192.168.0.0/16 198.18.0.0/15 198.51.100.0/24 203.0.113.0/24 224.0.0.0/4 240.0.0.0/4"
ipt() { iptables -w 10 "$@"; }
rules() { local r p f=/run/systemd/resolve/resolv.conf; [ -r "$f" ] || f=/etc/resolv.conf
  echo "*filter"; echo ":$C - [0:0]"; echo "-A $C -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN"
  for r in $(sed -n 's/^nameserver \([0-9.]*\)$/\1/p' "$f" 2>/dev/null | grep -v '^127\.' | sort -u); do for p in udp tcp; do echo "-A $C -d $r -p $p --dport 53 -j RETURN"; done; done
  for r in $INSIDE; do echo "-A $C -d $r -j REJECT"; done
  echo "-A $C -p tcp --dport 443 -j RETURN"; echo "-A $C -j REJECT"; echo COMMIT; }
apply() { local n at; rules | iptables-restore -w 10 --noflush
  ipt -N DOCKER-USER 2>/dev/null || true
  for n in $NETS; do
    # behind the rule of the upload program, which has to be the first; in front of everything else
    at=1; [[ "$(ipt -S DOCKER-USER | sed -n 2p)" == *" -j BN-PUBLISHER" ]] && at=2
    ipt -C DOCKER-USER -i "$n" -j $C 2>/dev/null || ipt -I DOCKER-USER $at -i "$n" -j $C
    ipt -C INPUT -i "$n" -j REJECT 2>/dev/null || ipt -I INPUT 1 -i "$n" -j REJECT; done; }
no() { echo "the rule is NOT in force: $*"; exit 1; }
# in front of ours only: a refusal, or a rule for another network
first() { ipt -S DOCKER-USER | awk -v me="-A DOCKER-USER -i $1 -j $C" -v net="${1%+}" '$1 != "-A" {next} $0 == me {ok=1; exit} /-j (REJECT|DROP)/ {next} $3 == "-i" && index($4, net) != 1 {next} {exit} END {exit !ok}'; }
check() { local n b
  [ "$(ipt -S $C 2>/dev/null | tail -1)" = "-A $C -j REJECT --reject-with icmp-port-unreachable" ] || no "its list is not there"
  [ "$(ipt -S $C | grep -c -- '-j RETURN$')" -le 20 ] && [ "$(ipt -S $C | grep -- '-j RETURN$' | grep -vcE -- '--ctstate|--dport (53|443) ')" = 0 ] || no "its list allows more than it should"
  for n in $NETS; do first "$n" || no "another rule comes before it for $n"; ipt -C INPUT -i "$n" -j REJECT 2>/dev/null || no "this server is open to $n"; done
  # DOCKER-USER counts only once Docker asks it; before Docker's first start there is no container either
  ! ipt -S FORWARD | grep -q -- '-j DOCKER' || ipt -S FORWARD | grep -q -- '-j DOCKER-USER' || no "Docker does not ask it"
  for n in research-egress guardian-egress; do for id in $(docker network ls -q --filter "label=com.docker.compose.network=$n" 2>/dev/null); do
    b="$(docker network inspect -f '{{index .Options "com.docker.network.bridge.name"}} {{.EnableIPv6}}' "$id")"; [[ "$b" =~ ^bn[rg]-(staging|production)\ false$ ]] || no "the network $n has another bridge ($b)"; done; done
  echo "research and alerts reach public addresses (443) and nothing else"; }
case "${1:-}" in
  apply) apply ;;
  check) check ;;
  remove) for n in $NETS; do ipt -D DOCKER-USER -i "$n" -j $C 2>/dev/null || true; ipt -D INPUT -i "$n" -j REJECT 2>/dev/null || true; done; ipt -F $C 2>/dev/null || true; ipt -X $C 2>/dev/null || true ;;
  *) sed -n 2p "$0"; exit 2 ;;
esac
X
chmod 0755 "$T"
cat >"$U.service" <<X
[Unit]
Description=Brain Nexus: way out of research and alerts, before Docker starts them
Before=docker.service
After=local-fs.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$T apply
[Install]
WantedBy=multi-user.target docker.service
X
cat >"$U-refresh.service" <<X
[Unit]
Description=Brain Nexus: name servers for research and alerts
After=network-online.target docker.service
[Service]
Type=oneshot
ExecStart=$T apply
X
cat >"$U.timer" <<X
[Unit]
Description=Brain Nexus: name servers for research and alerts, after the start and daily
[Timer]
OnBootSec=2min
OnCalendar=*-*-* 03:50:00 UTC
Persistent=true
Unit=${U##*/}-refresh.service
[Install]
WantedBy=timers.target
X
"$T" apply; systemctl daemon-reload; systemctl enable -q "${U##*/}.service"; systemctl restart "${U##*/}.service"; systemctl enable -q --now "${U##*/}.timer"
"$T" check
