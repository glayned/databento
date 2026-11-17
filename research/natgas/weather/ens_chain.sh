#!/bin/bash
# Этапы загрузки ENS с перезапуском этапа, если 10 мин нет прогресса (лог и файлы ens не обновляются).
cd ~/research/weather
LOG=~/data/weather/logs/ens_chain.out
WD=~/data/weather/logs/ens_watchdog.log
STALL=600
stage() {
  while true; do
    echo "$(date -u +%FT%T) start: $*" >> "$WD"
    setsid python3 download_archives.py "$@" &
    pid=$!
    while kill -0 $pid 2>/dev/null; do
      sleep 60
      last=$(stat -c %Y "$LOG" $(ls -t ~/data/weather/ens/*.npz | head -1) | sort -n | tail -1)
      if (( $(date +%s) - last > STALL )); then
        echo "$(date -u +%FT%T) stall >${STALL}s, restart: $*" >> "$WD"
        kill -TERM -- -$pid; sleep 15; kill -KILL -- -$pid 2>/dev/null
        wait $pid 2>/dev/null
        continue 2
      fi
    done
    wait $pid; echo "$(date -u +%FT%T) exit $?: $*" >> "$WD"
    return
  done
}
stage ens --workers 16 --start 2025-10-31 --end 2026-03-31
stage ens --workers 16 --start 2026-10-31 --end 2026-11-15
stage ens --workers 4 --start 2025-02-01 --end 2025-02-09
stage ens --workers 16
