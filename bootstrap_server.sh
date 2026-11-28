#!/bin/sh
set -eu

cd "$(dirname "$0")"
docker compose version >/dev/null

if [ ! -e .env ]; then
    install -m 600 .env.example .env
fi

install -d -m 755 models
rayon_weights='models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf'
rayon_checksum='3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597'
rayon_url='https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/a06e946bb6b655725eafa393f4a9745d460374c9/Qwen3-4B-Instruct-2507-Q4_K_M.gguf?download=true'

verify_weights() {
    [ -f "$1" ] && printf '%s  %s\n' "$rayon_checksum" "$1" | sha256sum --check --status
}

docker compose config --quiet
if ! verify_weights "$rayon_weights"; then
    if ! verify_weights "$rayon_weights.part"; then
        printf '%s\n' 'Загружаю веса Qwen, около 2,5 ГБ.'
        curl --fail --location --retry 3 --continue-at - "$rayon_url" --output "$rayon_weights.part"
        if ! verify_weights "$rayon_weights.part"; then
            printf '%s\n' "Контрольная сумма не совпала. Проверьте файл $rayon_weights.part перед повтором." >&2
            exit 1
        fi
    fi
    mv "$rayon_weights.part" "$rayon_weights"
    chmod 644 "$rayon_weights"
fi

docker compose up -d --build --wait --wait-timeout 240
docker compose ps
