#!/usr/bin/env bash
# Run once from inside this folder, after creating the EMPTY repo on GitHub.
set -e
cd "$(dirname "$0")"
git init
git add .
git status --short
read -rp "Publish these files? (y/n) " a
[ "$a" = "y" ] || exit 1
git commit -m "first commit"
git branch -M main
git remote add origin https://github.com/geoffregj/2027-project-ideas-to-improve.git
git push -u origin main
