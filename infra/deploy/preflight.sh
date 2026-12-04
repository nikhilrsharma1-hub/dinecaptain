#!/usr/bin/env bash
# Read-only look at a server before DineCaptain is installed on it. Changes nothing.
#   bash infra/deploy/preflight.sh [APP_HOST]
# Prints what it finds and ends with a list of anything that needs attention first.
set -uo pipefail
host="${1:-}"
issues=()
ok()   { printf '  ok    %s\n' "$*"; }
warn() { printf '  CHECK %s\n' "$*"; issues+=("$*"); }
have() { command -v "$1" >/dev/null 2>&1; }

echo "== System"
. /etc/os-release 2>/dev/null && ok "$PRETTY_NAME, kernel $(uname -r), $(uname -m)"
cpus=$(nproc); mem=$(awk '/MemTotal/ {printf "%d", $2/1024}' /proc/meminfo); free=$(awk '/MemAvailable/ {printf "%d", $2/1024}' /proc/meminfo)
ok "$cpus CPUs, ${mem} MB memory (${free} MB available now), load $(cut -d' ' -f1-3 /proc/loadavg)"
[ "$free" -ge 3000 ] || warn "less than 3 GB of memory is available; DineCaptain is sized for about 3.5 GB without cameras"
disk=$(df -Pm / | awk 'NR==2 {print $4}')
ok "$((disk / 1024)) GB free on /"
[ "$disk" -ge 20000 ] || warn "less than 20 GB free disk on /"
if have timedatectl; then timedatectl show -p NTPSynchronized --value 2>/dev/null | grep -q yes && ok "clock is synchronised" || warn "clock is not synchronised (NTP); bills and escalation timers depend on it"; fi

echo "== Docker"
if have docker; then
  ok "$(docker --version)"
  docker compose version >/dev/null 2>&1 && ok "$(docker compose version | head -1)" || warn "the docker compose plugin is missing"
  docker info >/dev/null 2>&1 || warn "this user cannot talk to Docker (add to the docker group or use sudo)"
  n=$(docker ps -q 2>/dev/null | wc -l)
  ok "$n containers already running here"
  [ "$n" -eq 0 ] || docker ps --format '        {{.Names}}  {{.Image}}  {{.Ports}}' 2>/dev/null
else
  warn "Docker is not installed"
fi

echo "== Ports 80 and 443 (needed for HTTPS)"
for p in 80 443; do
  who=$( (ss -ltnpH "sport = :$p" 2>/dev/null || true) | awk '{print $NF}' | head -1)
  if [ -n "$who" ]; then warn "port $p is already in use by ${who}. DineCaptain must sit behind that service, or it must move (see docs/DEPLOY.md)"; else ok "port $p is free"; fi
done
if have ufw; then ufw status 2>/dev/null | head -1 | sed 's/^/  ok    firewall: /'; fi

echo "== Addresses"
ip=$(curl -fsS --max-time 5 https://api.ipify.org 2>/dev/null || true)
[ -n "$ip" ] && ok "public address $ip" || warn "could not find this server's public address"
if [ -n "$host" ]; then
  r=$(getent ahostsv4 "$host" | awk '{print $1}' | sort -u | tr '\n' ' ')
  if [ -z "$r" ]; then warn "$host does not resolve yet; add a DNS A record to $ip"
  elif [ -n "$ip" ] && ! echo "$r" | grep -qw "$ip"; then warn "$host resolves to $r, not this server ($ip)"
  else ok "$host resolves to this server"; fi
fi

echo "== Tools for backups"
for t in age gpg rclone; do have "$t" && ok "$t is installed" || warn "$t is not installed (apt install $t)"; done

echo
if [ "${#issues[@]}" -eq 0 ]; then echo "Preflight: nothing blocking."; else echo "Preflight: ${#issues[@]} thing(s) to sort out first:"; printf '  - %s\n' "${issues[@]}"; exit 1; fi
