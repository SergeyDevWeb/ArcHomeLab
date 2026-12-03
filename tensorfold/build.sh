#!/bin/sh
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
recipe=7bc61914fc4038d9d0e42d20d3ecfe37af19c4c5
revision=e47dc7ae8e06c9cdefb846e01cf4671bad6cb3db
image=arclab-tensorfold:inkling-xe2-b60-7bc6191-r1

git init -q "$work/recipe"
git -C "$work/recipe" fetch -q --depth 1 https://github.com/MarcAldrich/Inkling-2-Mini-Intel-Arc-Pro-B70 "$recipe"
git -C "$work/recipe" checkout -q --detach FETCH_HEAD
git clone -q --depth 1 --branch b70-inkling2-mini-20261121 https://github.com/SergiioB/TensorFold.git "$work/tf"
test "$(git -C "$work/tf" rev-parse HEAD)" = "$revision"
cd "$work/tf"
git -c user.name=ArcHomeLab -c user.email=builder@local am "$work"/recipe/tensorfold/patches/*.patch
python3 "$root/adapt.py"
git diff --binary >"$work/recipe/tensorfold/arclab.patch"

cd "$work/recipe/tensorfold"
cp ../LICENSE .
cp "$root/requirements.lock" .
zig_wheel=ziglang-0.17.0-py3-none-manylinux_2_12_x86_64.manylinux2010_x86_64.musllinux_1_1_x86_64.whl
if [ -n "${ARCLAB_ZIG_WHEEL:-}" ]; then
    cp "$ARCLAB_ZIG_WHEEL" "$work/$zig_wheel"
else
    curl -fsSL --max-time 120 \
        "https://files.pythonhosted.org/packages/fe/6f/e1c380fe61db36cb464d5d4d18c557338812500986885373e2550d4ebf6b/$zig_wheel" \
        -o "$work/$zig_wheel"
fi
printf '%s  %s\n' 97079827064a7492cce5541ceb438ae8003ce1e54e399676da2d62fb7a5dc08b "$work/$zig_wheel" | sha256sum -c -
python3 -m zipfile -e "$work/$zig_wheel" "$work/compiler"
mv "$work/compiler/ziglang" zig
chmod +x zig/zig

mkdir meta
for file in tokenizer.json chat_template.jinja; do
    curl -fsSL --max-time 60 "https://huggingface.co/thinkingmachines/Inkling-2-Mini/resolve/ed40e7da625f594fc9c4990f5f66be24873c22d7/$file" -o "meta/$file" ||
        curl -fsSL --max-time 60 "https://huggingface.co/omegabaer/Inkling-2-Mini/resolve/main/$file" -o "meta/$file"
done
sha256sum -c <<'HASHES'
7f332727f9a3f093dd452a39cc978e6757627e5dad1b0673aa4e75174f236dd6  meta/tokenizer.json
53a9035f3255945704b5857657cfb00c1165090c0641c4f782a0cbf268cc16dc  meta/chat_template.jinja
HASHES

python3 - "$revision" <<'PY'
from pathlib import Path
import sys
p = Path('Containerfile')
s = p.read_text()
ubuntu = 'ubuntu:26.04@sha256:2431ef40ba297198424288808116592542a461063c4abe97e2bbe048582b8d49'
s = s.replace('FROM ubuntu:26.04 ', f'FROM {ubuntu} ')
start = s.index('# Install Zig')
end = s.index('# Clone pinned upstream', start)
s = s[:start] + 'COPY zig/ /opt/zig/\nCOPY meta/ /app/meta/\n\n' + s[end:]
s = s.replace('/app/tf\n\nFROM deps', '/app/tf && test "$(git -C /app/tf rev-parse HEAD)" = ' + sys.argv[1] + '\n\nFROM deps')
s = s.replace('FROM ' + ubuntu + ' AS runtime', 'FROM ' + ubuntu + ' AS runtime\n'
    'COPY LICENSE /usr/share/licenses/b70-recipe/LICENSE\n'
    'COPY --from=deps /app/tf/LICENSE /app/tf/NOTICE /app/tf/THIRD_PARTY_NOTICES.md /usr/share/licenses/tensorfold/\n'
    'COPY --from=deps /app/tf/LICENSES/ /usr/share/licenses/tensorfold/LICENSES/')
s = s.replace('COPY patches/ /tmp/patches/', 'COPY patches/ /tmp/patches/\nCOPY arclab.patch /tmp/arclab.patch')
needle = next(line for line in s.splitlines() if ' am /tmp/patches/' in line)
s = s.replace(needle, needle + '\n    git apply /tmp/arclab.patch && ' + chr(92))
pip = 'RUN python3 -m venv /opt/venv'
s = s.replace(pip, 'COPY requirements.lock /app/requirements.lock\n' + pip)
s = s.replace('transformers tokenizers jinja2 pillow numpy', '-r /app/requirements.lock')
p.write_text(s)
PY
timeout 900 docker build --memory 8g --memory-swap 8g \
    --label "org.opencontainers.image.revision=$revision" --label "arclab.tensorfold.recipe=$recipe" \
    -t "$image" -f Containerfile .
