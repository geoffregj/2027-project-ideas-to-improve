#!/usr/bin/env bash
# Installs the helper scripts and skills.
# Usage: ./install.sh [SKILLS_FOLDER]
# With no argument it looks for the folder holding your existing "calculator" skill.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"

mkdir -p ~/ollama-tools
cp -r "$HERE/ollama-tools/." ~/ollama-tools/
chmod +x ~/ollama-tools/*.py
echo "Helper scripts installed in ~/ollama-tools"

SK="$1"
if [ -z "$SK" ]; then
  # find skill folders (skill-creator / calculator) anywhere EXCEPT inside this pack
  mapfile -t C < <(find ~ -maxdepth 7 -type f -name SKILL.md \
      \( -path "*/skill-creator/*" -o -path "*/calculator/*" \) \
      -not -path "$HERE/*" -not -path "*/node_modules/*" -not -path "*/.cache/*" \
      -not -path "$HOME/ollama-tools/backup/*" 2>/dev/null \
      | while read -r f; do dirname "$(dirname "$f")"; done | sort -u)
  if [ "${#C[@]}" -eq 1 ]; then
    SK="${C[0]}"
  else
    echo
    echo "Could not pick the skills folder automatically. Found: ${#C[@]} candidate(s)"
    printf '  %s\n' "${C[@]}"
    echo "Run again with the right one, e.g.:  ./install.sh /path/to/skills"
    exit 1
  fi
fi
SK="${SK/#\~/$HOME}"
case "$(cd "$SK" 2>/dev/null && pwd || echo "$SK")/" in
  "$HERE"/*) echo "error: that folder is inside this install pack. Use your real skills folder."; exit 1;;
esac
echo "Skills folder: $SK"
mkdir -p "$SK" ~/ollama-tools/backup
echo "$SK" > ~/ollama-tools/skills_dir.txt

for d in "$HERE"/skills/*/; do
  n="$(basename "$d")"
  if [ -e "$SK/$n" ]; then
    mv "$SK/$n" ~/ollama-tools/backup/"$n"-"$(date +%s)"
    echo "  replaced $n (old copy saved in ~/ollama-tools/backup)"
  else
    echo "  added    $n"
  fi
  cp -r "$d" "$SK/$n"
done

echo
echo "Done. One-time extra for slides:  ~/python/bin/pip install python-pptx"
echo "Optional for PDF merge/split:     sudo apt install ghostscript"
