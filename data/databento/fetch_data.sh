#!/usr/bin/env bash
set -euo pipefail

TAG="${1:-data-2026-11-16}"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
RAW_DIR="$SCRIPT_DIR/raw"

if ! command -v gh >/dev/null 2>&1; then
  printf 'Требуется GitHub CLI (gh).\n' >&2
  exit 1
fi

mkdir -p "$RAW_DIR"
gh release download "$TAG" --repo glayned/databento --dir "$RAW_DIR" --pattern SHA256SUMS.txt --clobber

CHECKSUMS="$RAW_DIR/SHA256SUMS.txt"
if [[ ! -f "$CHECKSUMS" ]]; then
  printf 'В релизе %s отсутствует SHA256SUMS.txt.\n' "$TAG" >&2
  exit 1
fi

download_patterns=()
while read -r checksum relpath; do
  [[ -n "${checksum:-}" && -n "${relpath:-}" ]] || continue
  case "$relpath" in
    databento/*|gdrive_databento/*|moex_algopack/*|options/*|bot_backfill/*|user_materials/*|research_cache/*|moex_iss/*) ;;
    *)
      printf 'Недопустимый путь в SHA256SUMS.txt: %s\n' "$relpath" >&2
      exit 1
      ;;
  esac
  if [[ "$relpath" == *".."* ]]; then
    printf 'Недопустимый путь в SHA256SUMS.txt: %s\n' "$relpath" >&2
    exit 1
  fi
  basename="${relpath##*/}"
  if [[ ! -f "$RAW_DIR/$relpath" && ! -f "$RAW_DIR/$basename" ]]; then
    download_patterns+=(--pattern "$basename")
  fi
done < "$CHECKSUMS"

if ((${#download_patterns[@]})); then
  gh release download "$TAG" --repo glayned/databento --dir "$RAW_DIR" --skip-existing "${download_patterns[@]}"
fi

while read -r checksum relpath; do
  [[ -n "${checksum:-}" && -n "${relpath:-}" ]] || continue
  case "$relpath" in
    databento/*|gdrive_databento/*|moex_algopack/*|options/*|bot_backfill/*|user_materials/*|research_cache/*|moex_iss/*) ;;
    *)
      printf 'Недопустимый путь в SHA256SUMS.txt: %s\n' "$relpath" >&2
      exit 1
      ;;
  esac
  if [[ "$relpath" == *".."* ]]; then
    printf 'Недопустимый путь в SHA256SUMS.txt: %s\n' "$relpath" >&2
    exit 1
  fi

  downloaded="$RAW_DIR/${relpath##*/}"
  destination="$RAW_DIR/$relpath"
  mkdir -p "$(dirname -- "$destination")"
  if [[ -f "$downloaded" ]]; then
    if [[ -e "$destination" ]]; then
      if ! cmp -s -- "$downloaded" "$destination"; then
        printf 'Файл уже существует с другим содержимым: %s\n' "$destination" >&2
        exit 1
      fi
      rm -- "$downloaded"
    else
      mv -- "$downloaded" "$destination"
    fi
  elif [[ ! -f "$destination" ]]; then
    printf 'В релизе отсутствует файл %s.\n' "$relpath" >&2
    exit 1
  fi
done < "$CHECKSUMS"

(
  cd "$RAW_DIR"
  sha256sum -c SHA256SUMS.txt
)
