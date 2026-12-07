#!/usr/bin/env bash
# Yerel git pre-commit kancasını kurar (her commit'te güvenlik kontrolü). Yeni bir klonda bir kez çalıştırın.
cd "$(git rev-parse --show-toplevel)" || exit 1
cat > .git/hooks/pre-commit <<'HOOK'
#!/usr/bin/env bash
bash scripts/git_guvenlik_kontrol.sh --staged
HOOK
chmod +x .git/hooks/pre-commit
echo "pre-commit kancası kuruldu."
