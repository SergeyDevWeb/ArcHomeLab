"""Repeat the archived three-marker fixture against a local TensorFold server."""
import argparse
import json
from pathlib import Path
import re
from urllib.request import Request, urlopen

from transformers import PreTrainedTokenizerFast


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('context', type=int, choices=(32768, 65536, 131072))
    parser.add_argument('--max-tokens', type=int, default=192)
    args = parser.parse_args()
    tokenizer = PreTrainedTokenizerFast(tokenizer_file='/app/meta/tokenizer.json')
    template = Path('/app/meta/chat_template.jinja').read_text()
    target = int(args.context * 0.95)
    markers = tuple(str(base + args.context // 1024) for base in (731, 284, 596))
    filler = ' The local inventory lists tools, storage bins, and ordinary replacement parts.'
    tokens_per_unit = len(tokenizer.encode(filler * 100, add_special_tokens=False)) / 100
    units = int(target / tokens_per_unit / 2)
    while True:
        prompt = (
            f'Archive record A has verification code {markers[0]}.\n' + filler * units
            + f'\nArchive record B has verification code {markers[1]}.\n' + filler * units
            + f'\nArchive record C has verification code {markers[2]}.'
            ' Return only the verification codes for A, B and C in that order.'
        )
        messages = [{'role': 'user', 'content': prompt}]
        rendered = tokenizer.apply_chat_template(
            messages, chat_template=template, add_generation_prompt=True,
            tokenize=False, reasoning_effort='none',
        )
        count = len(tokenizer.encode(rendered, add_special_tokens=False))
        if count <= target:
            break
        units -= max(1, int((count - target) / (2 * tokens_per_unit)) + 1)
    body = json.dumps({
        'messages': messages, 'temperature': 0, 'max_tokens': args.max_tokens,
        'reasoning_effort': 'none',
    }).encode()
    request = Request('http://127.0.0.1:8080/v1/chat/completions', data=body,
                      headers={'Content-Type': 'application/json'})
    with urlopen(request, timeout=390) as response:
        result = json.load(response)
    choice = result['choices'][0]
    found = re.findall(r'\b\d+\b', choice['message'].get('content') or '')
    usage = result['usage']
    success = (found == list(markers) and usage['prompt_tokens'] >= target * 0.97
               and choice['finish_reason'] == 'stop')
    print(json.dumps({'context_tokens': args.context, 'target': target,
                      'usage': usage, 'timings': result['timings'], 'success': success}))
    return 0 if success else 4


if __name__ == '__main__':
    raise SystemExit(main())
