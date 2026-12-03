"""Versioned sidecar metadata. GGUF headers only; never map or read tensor data."""
import collections
import datetime
import json
import math
import pathlib
import re
import struct


def quantization(name):
    name = re.sub(r'-\d{5}-of-\d{5}(?=\.gguf$)', '', name, flags=re.I)
    match = re.search(r'(?:^|[.\-_/])((?:UD-|IQ-|Q-)?(?:IQ\d[\w_]*|Q\d[\w_]*|MXFP4|BF16|F16|F32))(?=\.gguf$|$)', name, re.I)
    return match.group(1).upper() if match else 'UNKNOWN'


def read_gguf(path):
    """Bounded GGUF v2/v3 parser; skip large arrays including tokenizer vocabulary."""
    path = pathlib.Path(path)
    size = path.stat().st_size
    with path.open('rb') as stream:
        def take(n):
            if n < 0 or n > 16 * 1024**2 or stream.tell() + n > size:
                raise ValueError('Invalid/truncated GGUF field')
            data = stream.read(n)
            if len(data) != n: raise ValueError('Truncated GGUF')
            return data
        if take(4) != b'GGUF': raise ValueError('Not GGUF')
        endian = '<'
        raw_version = take(4)
        if struct.unpack('<I', raw_version)[0] not in (2, 3): endian = '>'
        version = struct.unpack(endian + 'I', raw_version)[0]
        if version not in (2, 3): raise ValueError('Unsupported GGUF version')
        def number(fmt): return struct.unpack(endian + fmt, take(struct.calcsize(fmt)))[0]
        def string(keep=True):
            length = number('Q')
            if length > size - stream.tell(): raise ValueError('Truncated GGUF string')
            if not keep:
                stream.seek(length, 1); return None
            return take(length).decode('utf-8', errors='replace')
        formats = {0:'B', 1:'b', 2:'H', 3:'h', 4:'I', 5:'i', 6:'f', 7:'?', 10:'Q', 11:'q', 12:'d'}
        def value(kind, keep=True, depth=0):
            if depth > 4: raise ValueError('GGUF array nesting too deep')
            if kind in formats: return number(formats[kind])
            if kind == 8: return string(keep)
            if kind != 9: raise ValueError('Unknown GGUF metadata type')
            subtype, count = number('I'), number('Q')
            if count > 10_000_000: raise ValueError('GGUF array too large')
            if subtype in formats and not keep:
                length = struct.calcsize(formats[subtype]) * count
                if length > size - stream.tell(): raise ValueError('Truncated array')
                stream.seek(length, 1); return {'items': count, 'omitted': True}
            result = []
            for _ in range(count):
                item = value(subtype, keep and count <= 256, depth + 1)
                if keep and count <= 256: result.append(item)
            return result if keep and count <= 256 else {'items':count, 'omitted':True}
        tensors, pairs = number('Q'), number('Q')
        if tensors > 1_000_000 or pairs > 100_000: raise ValueError('GGUF header count too large')
        metadata = {}
        for _ in range(pairs):
            key = string()
            metadata[key] = value(number('I'), not key.startswith(('tokenizer.ggml.tokens', 'tokenizer.ggml.scores', 'tokenizer.ggml.token_type', 'tokenizer.ggml.merges')))
        types = collections.Counter()
        parameters = 0
        for _ in range(tensors):
            string(False)
            dims = number('I')
            if not 1 <= dims <= 4: raise ValueError('Invalid tensor dimensions')
            shape = [number('Q') for _ in range(dims)]
            parameters += math.prod(shape)
            types[str(number('I'))] += 1
            number('Q')  # offset, never follow it
        return {'metadata':metadata, 'tensor_types':dict(types), 'tensor_parameters':parameters, 'tensor_count':tensors, 'header_bytes':stream.tell(), 'size':size}


def shards(path):
    path = pathlib.Path(path)
    match = re.search(r'-(\d{5})-of-(\d{5})\.gguf$', path.name, re.I)
    if not match: return [path]
    count = int(match[2])
    if not 1 <= count <= 1000: raise ValueError('Invalid shard count')
    return [path.with_name(path.name[:match.start()] + f'-{i:05d}-of-{count:05d}.gguf') for i in range(1, count + 1)]


def local_metadata(path):
    paths = shards(path)
    missing = [str(p) for p in paths if not p.is_file()]
    parsed = [read_gguf(p) for p in paths if p.is_file()]
    result = dict(parsed[0]) if parsed else {'metadata':{}}
    result['files'] = [str(p) for p in paths]
    result['missing_shards'] = missing
    result['size'] = sum(p['size'] for p in parsed)
    result['tensor_parameters'] = None if missing else sum(p['tensor_parameters'] for p in parsed)
    types = collections.Counter()
    for p in parsed: types.update(p['tensor_types'])
    result['tensor_types'] = dict(types)
    result['tensor_count'] = sum(p['tensor_count'] for p in parsed)
    return result


def hf_metadata(repo, info, filename):
    card = info.get('cardData') or {}
    file = next((f for f in info.get('siblings', []) if f['rfilename'] == filename), {})
    return {'repository':repo, 'quantizer':repo.split('/')[0], 'base_model':card.get('base_model'),
            'license':card.get('license'), 'created':info.get('createdAt'), 'updated':info.get('lastModified'),
            'downloads':info.get('downloads'), 'likes':info.get('likes'), 'tags':info.get('tags', []),
            'url':'https://huggingface.co/' + repo, 'revision':info.get('sha'), 'filename':filename,
            'size':file.get('size', file.get('lfs', {}).get('size')), 'sha256':file.get('lfs', {}).get('sha256')}


def cache_path(manager, model): return manager.DATA / 'metadata-v2' / (model['id'] + '.json')


def migrate(manager, model):
    """Additive migration: legacy catalog and launch files remain byte-for-byte intact."""
    path = cache_path(manager, model)
    if path.exists():
        result = json.loads(path.read_text())
        if result.get('schema') != 2: raise ValueError('Unsupported metadata schema')
        return result
    result = {'schema':2, 'source':{}, 'artifact':{'repository':model['repo'], 'revision':model.get('revision'), 'filename':model['file'], 'quantization':quantization(model['file'])},
              'local':{}, 'launch':{}, 'benchmarks':[], 'history':[], 'capabilities':{}, 'legacy':dict(model)}
    old = manager.read(manager.DATA / (model['id'] + '.metadata.json'))
    result['artifact'].update({k:old[k] for k in ('size','sha256','url') if k in old})
    manager.save(path, result)
    return result


def refresh(manager, model, remote=False, force=False):
    with manager.locked('metadata-' + model['id']):
        return _refresh(manager, model, remote, force)


def _refresh(manager, model, remote=False, force=False):
    data = migrate(manager, model)
    p = manager.local(model)
    if p:
        files = shards(p)
        fingerprint = [[str(f), f.stat().st_size, f.stat().st_mtime_ns] for f in files if f.exists()]
        if force or data['local'].get('fingerprint') != fingerprint:
            data['local'] = {**local_metadata(p), 'fingerprint':fingerprint}
    else: data['local'] = {}
    if remote:
        from arclab.hf_catalog import fetch
        try:
            info = fetch(model['repo'], model.get('revision', 'main'))
            data['artifact'].update(hf_metadata(model['repo'], info, model['file']))
            data['source']['base_model'] = data['artifact'].get('base_model')
            data.pop('remote_error', None)
        except Exception as exc: data['remote_error'] = str(exc)
    md = data.get('local', {}).get('metadata', {})
    data['source']['gguf'] = {k: v for k, v in md.items() if k.startswith('general.')}
    active = manager.read(manager.DATA / 'active.json')
    if active.get('id') == model['id']:
        data['launch'] = {k: v for k, v in active.items() if k != 'id'}
    data['benchmarks'] = [str(p) for p in sorted((manager.DATA / 'benchmarks').glob('*.json')) if manager.read(p).get('model') == model['id']]
    data['updated'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    manager.save(cache_path(manager, model), data)
    return data


def family(model, data):
    md = data.get('local', {}).get('metadata', {})
    return md.get('general.basename') or model['name']


def facts(model, data):
    local = data.get('local', {})
    md = local.get('metadata', {})
    arch = md.get('general.architecture')
    def key(suffix): return md.get(str(arch) + '.' + suffix)
    experts = key('expert_count')
    return {'family':family(model, data), 'architecture':arch,
            'type':'MoE' if experts else ('Dense' if arch else None),
            'parameters':md.get('general.parameter_count') or local.get('tensor_parameters'),
            'active_parameters':md.get('general.active_parameter_count'),
            'layers':key('block_count'), 'embedding':key('embedding_length'),
            'heads':key('attention.head_count'), 'kv_heads':key('attention.head_count_kv'),
            'max_context':key('context_length'), 'experts':experts, 'active_experts':key('expert_used_count'),
            'original_author':md.get('general.organization') or md.get('general.author'),
            'quantizer':model['repo'].split('/')[0], 'quantization':quantization(model['file']),
            'size':local.get('size') or data.get('artifact', {}).get('size')}
