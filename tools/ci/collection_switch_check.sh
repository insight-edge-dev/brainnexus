#!/usr/bin/env bash
# Collection and alerts to people (B-16, B-21), tried in one throwaway container without a way out; needs Docker, touches nothing of this machine.
#   bash tools/ci/collection_switch_check.sh
# 1. the rule of infra/deploy/host/egress_firewall.example.sh with real packets  2. what `install.example.sh files` does with the two switches: certificate,
# rule and the command `bn`, on and off, also on a server from before (Docker and systemd are stand-ins here; tools/ci/install_walk.sh has the real ones).
# Inside: "box" stands for the program behind the bridge bnr-staging, "far" for the internet with public and inside addresses, the container for the server.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
if [ "${1:-}" != inside ]; then
  tag=bn-collection-switch-check
  printf 'FROM alpine:3.22@sha256:14358309a308569c32bdc37e2e0e9694be33a9d99e68afb0f5ff33cc1f695dce\nRUN apk add -q --no-cache bash iptables iproute2 python3 openssl git coreutils\n' | docker build -q -t $tag - >/dev/null
  r="$ROOT"; command -v cygpath >/dev/null 2>&1 && r="$(cygpath -m "$ROOT")"
  MSYS_NO_PATHCONV=1 exec docker run --rm --network none --privileged -v "$r:/repo:ro" $tag bash /repo/tools/ci/collection_switch_check.sh inside
fi
fail() { echo "egress firewall: FAILED: $*" >&2; iptables -S >&2; exit 1; }
printf '#!/bin/sh\nexit 0\n' >/usr/local/bin/systemctl; printf '#!/bin/sh\nexit 0\n' >/usr/local/bin/docker; chmod +x /usr/local/bin/{systemctl,docker}; mkdir -p /etc/systemd/system /usr/local/sbin
F=/usr/local/sbin/brain-nexus-egress-firewall; tr -d '\r' </repo/infra/deploy/host/egress_firewall.example.sh >/tmp/install.sh
PUB=93.184.215.14; DNS=9.9.9.9; IN="10.200.0.5 172.20.0.5 192.168.7.5 169.254.169.254 100.64.0.5"
ip netns add box; ip netns add far
ip link add bnr-staging type veth peer name eth0 netns box; ip link add wan type veth peer name eth0 netns far
ip addr add 172.30.0.1/24 dev bnr-staging; ip addr add 8.8.4.1/24 dev wan; ip link set bnr-staging up; ip link set wan up; ip link set lo up
ip netns exec box sh -c 'ip addr add 172.30.0.2/24 dev eth0; ip link set eth0 up; ip link set lo up; ip route add default via 172.30.0.1'
ip netns exec far sh -c 'ip addr add 8.8.4.2/24 dev eth0; ip link set eth0 up; ip link set lo up; ip route add default via 8.8.4.1'
for a in $PUB $DNS $IN; do ip netns exec far ip addr add $a/32 dev lo; ip route add $a/32 via 8.8.4.2; done
echo 1 >/proc/sys/net/ipv4/ip_forward; echo "nameserver $DNS" >/etc/resolv.conf
serve='import socket,threading,sys,time
def f(p):
    s=socket.create_server(("0.0.0.0",p),backlog=64)
    while True: s.accept()[0].close()
[threading.Thread(target=f,args=(int(p),),daemon=True).start() for p in sys.argv[1:]]
time.sleep(600)'
ip netns exec far python3 -c "$serve" 443 80 22 5432 53 & python3 -c "$serve" 443 8443 5432 & sleep 1
to() { ip netns exec box python3 -c 'import socket,sys; socket.create_connection((sys.argv[1],int(sys.argv[2])),2).close()' "$1" "$2" 2>/dev/null; }
yes() { to "$@" || fail "$1:$2 should be reached"; }; no() { ! to "$@" || fail "$1:$2 was reached"; }
# as Docker does it: its own chain is asked first, then everything of a bridge is let through
iptables -N DOCKER-USER; iptables -A FORWARD -j DOCKER-USER; iptables -A FORWARD -j ACCEPT
yes $PUB 80; yes 10.200.0.5 443; yes 172.30.0.1 443   # without the rule everything is open: the test can see it
bash /tmp/install.sh | grep -q 'and nothing else' || fail "did not install"
look() { yes $PUB 443; yes $DNS 53; for p in 80 22 5432 53; do no $PUB $p; done; for a in $IN; do no $a 443; no $a 80; done; for a in 172.30.0.1 8.8.4.1; do for p in 443 8443 5432; do no $a $p; done; done; }
look; bash /tmp/install.sh >/dev/null; [ "$(iptables -S DOCKER-USER | grep -c bnr-+)" = 1 ] || fail "a second installation doubled the rule"; look
# beside the rule of the upload program, whichever came first
iptables -N BN-PUBLISHER; iptables -A BN-PUBLISHER -j REJECT; iptables -I DOCKER-USER 1 -i br-123456789abc -j BN-PUBLISHER; $F check >/dev/null; look
$F remove; no() { :; }; to $PUB 80 || fail "not removed"; no() { ! to "$@" || fail "$1:$2 was reached"; }
$F apply; [ "$(iptables -S DOCKER-USER | sed -n 2p)" = "-A DOCKER-USER -i br-123456789abc -j BN-PUBLISHER" ] || fail "the rule of the upload program is no longer the first"; $F check >/dev/null; look
# what must be noticed
bad() { $F check >/dev/null 2>&1 && fail "not noticed: $1"; true; }
iptables -I DOCKER-USER 1 -j RETURN; bad "a rule that lets everything through first"; iptables -D DOCKER-USER -j RETURN; $F check >/dev/null
iptables -I BN-PUBLIC-WEB 1 -d 10.0.0.0/8 -j RETURN; bad "an opening to an inside address"; $F apply; $F check >/dev/null
iptables -D INPUT -i bnr-+ -j REJECT; bad "the server itself is open"; $F apply; $F check >/dev/null; look
printf '#!/bin/sh\ncase "$1 $2" in "network ls") echo abc ;; *) echo " false" ;; esac\n' >/usr/local/bin/docker; bad "a network with another bridge"
bash /tmp/install.sh remove >/dev/null; [ ! -e $F ] && ! iptables -S | grep -q 'BN-PUBLIC-WEB\|bnr-' || fail "something is left"
echo "egress firewall: public addresses on 443 and the name server are reached; other ports, inside addresses and the server are not; faults of the rule are noticed"
kill $(jobs -p) 2>/dev/null || true

printf '#!/bin/sh\necho "$@" >>/tmp/docker.log\n' >/usr/local/bin/docker
mkdir -p /srv /var/lib /var/log /root/setup; cp -r /repo/infra /srv/; mkdir -p /srv/apps; find /srv -type f -name '*.sh' -exec sed -i 's/\r$//' {} +   # not a Git folder: the release has no number here
W=/root/setup; F=$W/server.env; S=/srv/infra/deploy/host/install.example.sh; E=/etc/brain-nexus
sed -e 's/^BN_PUBLIC_HOST=$/&console.bn.test/' -e 's/^BN_AUTH_HOST=$/&auth.bn.test/' -e 's/^BN_ACME_EMAIL=$/&nobody@bn.test/' -e 's/REPLACE_BUCKET/b/' \
  -e 's/^BN_BACKUP_APPROVED_BY=$/&CI/' -e 's/^BN_BACKUP_APPROVED_ON=$/&2026-12-31/' -e 's/^BN_BACKUP_REGION=$/&x/' -e 's/^BN_BACKUP_AGE_PUBLIC_KEY=$/&age1test/' \
  -e '/^BN_RESEARCH_COLLECTION=/d' -e '/^BN_ALERT_/d' /repo/infra/deploy/server.env.example | tr -d '\r' >$F   # the form of a server from before
form() { sed -i "/^$1=/d" $F; echo "$1=$2" >>$F; }; files() { bash $S files $F >/tmp/out 2>&1 || { cat /tmp/out; fail "files"; }; }
has() { grep -q -- "$1" /usr/local/sbin/bn; }
files; ! has research && ! has guardian-egress && [ ! -e $F.x ] && [ ! -e /usr/local/sbin/brain-nexus-egress-firewall ] || fail "something is on without a line in the form"
rm -r $E/temporal-tls/worker-research; mv $E/internal-ca/ca.key /root/ca.key; sum() { cat $E/deploy.env /usr/local/sbin/bn | sha256sum; }; was="$(sum)"
files; [ "$was" = "$(sum)" ] || fail "an update without a change of the form changed something"
form BN_RESEARCH_COLLECTION 1; ! bash $S files $F >/tmp/out 2>&1 && grep -q 'Nothing was changed' /tmp/out && [ "$was" = "$(sum)" ] || { cat /tmp/out; fail "without the authority"; }
openssl req -x509 -newkey rsa:2048 -nodes -subj /CN=other -keyout $E/internal-ca/ca.key -out /tmp/other.crt 2>/dev/null
! bash $S files $F >/tmp/out 2>&1 && grep -q 'does not belong to ca.crt' /tmp/out && [ ! -e $E/temporal-tls/worker-research ] || { cat /tmp/out; fail "with another authority"; }
mv /root/ca.key $E/internal-ca/ca.key; core="$(sha256sum <$E/temporal-tls/worker-core/client.crt)"; files
has 'compose.research.yml --profile research' && ! has guardian-egress && grep -qx BN_RESEARCH_COLLECTION=1 $E/deploy.env || fail "not on"
openssl verify -CAfile $E/temporal-tls/server/ca.crt $E/temporal-tls/worker-research/client.crt >/dev/null && [ "$(openssl x509 -in $E/temporal-tls/worker-research/client.crt -noout -subject | tr -d ' ')" = subject=CN=worker-research ] \
  && [ "$(stat -c '%u %a' $E/temporal-tls/worker-research/client.key)" = "10001 400" ] && [ "$core" = "$(sha256sum <$E/temporal-tls/worker-core/client.crt)" ] || fail "the certificate of the new worker"
[ -x /usr/local/sbin/brain-nexus-egress-firewall ] && iptables -S BN-PUBLIC-WEB >/dev/null || fail "no rule"
form BN_ALERT_DELIVERY_ENABLED 1; ! bash $S files $F >/tmp/out 2>&1 && grep -q 'needs BN_ALERT_SENDER' /tmp/out || fail "alerts without a receiver"
form BN_ALERT_SENDER 12345:x; form BN_ALERT_CHAT -100; form BN_RESEARCH_COLLECTION 0; files
has guardian-egress && ! has research && grep -q "^BN_ALERT_CHAT=-100" $E/secrets/guardian.env && grep -q worker-research /tmp/docker.log && [ -x /usr/local/sbin/brain-nexus-egress-firewall ] || fail "alerts on, collection off"
form BN_ALERT_DELIVERY_ENABLED 0; files; ! has guardian-egress && [ ! -e /usr/local/sbin/brain-nexus-egress-firewall ] && ! iptables -S | grep -q 'BN-PUBLIC-WEB\|bnr-' || fail "not off"
echo "switches: a form from before changes nothing; one value turns collection or alerts on and off again; without the authority nothing is changed"
