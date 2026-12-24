"""File-mapped int8 quantized vector store for interpretable style features and <=512-dim embeddings."""
from array import array
import json
import math
import mmap
from pathlib import Path
import struct

MAGIC = b'MRV1'
MAX_DIM = 512
CALIBRATION_LIMIT = 1000
CALIBRATION_PERCENTILE = 99.9
DIM_ORDER = (
    'rhythm', 'structure', 'phrasing', 'melody', 'timbre',
    'contour', 'movement', 'harmony', 'texture', 'motif', 'motion',
)
VECTOR_NOTE = '向量近邻仅用于大库初筛与特征召回，不代表听感优胜'


def _finite_vec(vec):
    if not isinstance(vec, (list, tuple)) or not vec or len(vec) > MAX_DIM:
        raise ValueError(f'向量维度须在 1 至 {MAX_DIM} 之间')
    out = []
    for x in vec:
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
            raise ValueError('向量包含非有限数值')
        out.append(float(x))
    return out


def flatten_features(features, dims=None):
    """Flatten selected interpretable style dimensions in deterministic order."""
    if not isinstance(features, dict):
        raise ValueError('特征须为字典')
    keys = list(dims) if dims is not None else [k for k in DIM_ORDER if k in features]
    if not keys:
        raise ValueError('没有可供索引的风格特征维度')
    vec = []
    schema = []
    for k in keys:
        if k not in features:
            raise ValueError(f'缺少特征维度: {k}')
        part = _finite_vec(features[k])
        vec.extend(part)
        schema.append([k, len(part)])
    if len(vec) > MAX_DIM:
        raise ValueError(f'展平后特征维度超过上限 {MAX_DIM}')
    return vec, schema


def calibrate_scale(vectors, max_samples=CALIBRATION_LIMIT, percentile=CALIBRATION_PERCENTILE):
    """Compute int8 quantization scale from the 99.9th percentile of abs(x) over the first 1000 vectors."""
    if not vectors:
        raise ValueError('至少需要一条向量用于定标')
    vals = []
    for vec in vectors[:max_samples]:
        vals.extend(abs(x) for x in vec)
    if not vals:
        return 1e-6
    vals.sort()
    idx = min(len(vals) - 1, max(0, int(math.floor((percentile / 100.0) * (len(vals) - 1)))))
    return max(float(vals[idx]), 1e-6)


def quantize_int8(vec, scale):
    """Quantize float vector to signed int8 bytes [-127, 127] and return (bytes, l2_norm)."""
    if scale <= 0 or not math.isfinite(scale):
        raise ValueError('量化尺度须为正有限数值')
    inv = 127.0 / scale
    q = array('b', (max(-127, min(127, int(round(x * inv)))) for x in vec))
    norm = math.sqrt(sum(v * v for v in q))
    return q.tobytes(), round(norm, 6)


def write_index(path, vectors, entries, partition='lead', dims_schema=None):
    """Write a compact MRV1 binary int8 vector index file."""
    if not vectors or len(vectors) != len(entries):
        raise ValueError('向量与元数据条数须非空且一致')
    clean = [_finite_vec(v) for v in vectors]
    dim = len(clean[0])
    if any(len(v) != dim for v in clean):
        raise ValueError('索引内所有向量维度必须一致')

    scale = calibrate_scale(clean)
    payload = bytearray()
    stored_entries = []
    for vec, meta in zip(clean, entries):
        qbytes, norm = quantize_int8(vec, scale)
        payload.extend(qbytes)
        item = dict(meta)
        item['norm'] = norm
        stored_entries.append(item)

    header = dict(
        version=1,
        partition=str(partition),
        dim=dim,
        scale=round(scale, 8),
        calibration_samples=min(len(clean), CALIBRATION_LIMIT),
        percentile=CALIBRATION_PERCENTILE,
        dims_schema=dims_schema,
        count=len(clean),
        entries=stored_entries,
    )
    hbytes = json.dumps(header, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')
    dest = Path(path)
    if dest.exists():
        raise FileExistsError(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open('wb') as f:
        f.write(MAGIC)
        f.write(struct.pack('>I', len(hbytes)))
        f.write(hbytes)
        f.write(payload)
    return dict(
        path=str(dest),
        partition=header['partition'],
        count=header['count'],
        dim=dim,
        scale=header['scale'],
        dims_schema=dims_schema,
        bytes=dest.stat().st_size,
        note=VECTOR_NOTE,
    )


def _read_header(mm):
    if len(mm) < 8 or mm[:4] != MAGIC:
        raise ValueError('无效的 MRV1 向量索引文件')
    hlen = struct.unpack('>I', mm[4:8])[0]
    if 8 + hlen > len(mm):
        raise ValueError('向量索引文件头损坏')
    header = json.loads(bytes(mm[8:8 + hlen]).decode('utf-8'))
    offset = 8 + hlen
    expected = header['count'] * header['dim']
    if offset + expected != len(mm):
        raise ValueError('向量索引载荷长度不匹配')
    return header, offset


def search_store(path, query_vec, top_k=5, exclude_work=None, exclude_fingerprint=None, artist=None):
    """Memory-mapped read-only int8 cosine search over an MRV1 index file."""
    top_k = int(top_k)
    if top_k < 1:
        raise ValueError('top_k 须 >= 1')
    q_clean = _finite_vec(query_vec)
    index_path = Path(path).resolve(strict=True)
    with index_path.open('rb') as f:
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            header, offset = _read_header(mm)
            dim = header['dim']
            if len(q_clean) != dim:
                raise ValueError(f'查询向量维度 {len(q_clean)} 与索引维度 {dim} 不匹配')
            qbytes, qnorm = quantize_int8(q_clean, header['scale'])
            if qnorm <= 0:
                raise ValueError('查询向量量化后为零向量')
            qarr = array('b')
            qarr.frombytes(qbytes)
            row_fmt = f'{dim}b'
            hits = []
            for i, meta in enumerate(header['entries']):
                if exclude_work and meta.get('work') == exclude_work:
                    continue
                if exclude_fingerprint and meta.get('fingerprint') == exclude_fingerprint:
                    continue
                if artist and meta.get('artist') != artist:
                    continue
                vnorm = meta.get('norm', 0.0)
                if vnorm <= 0:
                    continue
                row = struct.unpack_from(row_fmt, mm, offset + i * dim)
                dot = sum(a * b for a, b in zip(qarr, row))
                cos = max(-1.0, min(1.0, dot / (qnorm * vnorm)))
                hits.append(dict(
                    id=meta.get('id'),
                    work=meta.get('work'),
                    artist=meta.get('artist'),
                    role=meta.get('role'),
                    cosine=round(cos, 4),
                ))
    hits.sort(key=lambda h: (-h['cosine'], str(h.get('id') or '')))
    return dict(
        partition=header['partition'],
        dim=dim,
        scale=header['scale'],
        indexed=header['count'],
        hits=hits[:top_k],
        note=VECTOR_NOTE,
    )


def build_from_archive(request, out_path):
    """Build an MRV1 index from either explicit vectors or archived SQLite style records."""
    if not isinstance(request, dict):
        raise ValueError('style-index 请求须为 JSON 对象')
    partition = request.get('partition') or request.get('role', 'lead')
    if 'vectors' in request:
        vectors = request['vectors']
        entries = request.get('entries') or [dict(id=str(i)) for i in range(len(vectors))]
        return write_index(out_path, vectors, entries, partition=partition, dims_schema=None)

    from style import dossier
    records = dossier(request)
    if not records:
        raise ValueError('没有可索引的风格档案记录')
    if request.get('dims'):
        dims = list(request['dims'])
    else:
        common = set.intersection(*(set(rec['features']) for rec in records))
        dims = [k for k in DIM_ORDER if k in common]
        if not dims:
            raise ValueError('所选档案缺少共同特征维度，请显式指定 dims 或按 role 分区')

    vectors = []
    entries = []
    schema = None
    for rec in records:
        vec, sc = flatten_features(rec['features'], dims=dims)
        if schema is None:
            schema = sc
        vectors.append(vec)
        entries.append(dict(
            id=rec.get('id'),
            work=rec.get('work'),
            artist=rec.get('artist'),
            role=rec.get('role'),
            fingerprint=rec.get('fingerprint'),
        ))
    return write_index(out_path, vectors, entries, partition=partition, dims_schema=schema)


def query_index(request):
    """Query an MRV1 index using either an explicit float vector or a score/MIDI/audio feature request."""
    if not isinstance(request, dict) or not request.get('index'):
        raise ValueError('style-search 请求必须提供 index 路径')
    index_path = Path(request['index']).resolve(strict=True)
    exclude_fp = request.get('exclude_fingerprint')
    if 'vector' in request:
        qvec = request['vector']
    else:
        with index_path.open('rb') as f:
            with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
                header, _ = _read_header(mm)
        schema = header.get('dims_schema')
        if not schema:
            raise ValueError('该索引为自定义向量索引，请直接传 vector')
        from style import features
        desc = features(request)
        qvec, _ = flatten_features(desc['features'], dims=[name for name, _ in schema])
        exclude_fp = exclude_fp or desc['fingerprint']
    return search_store(
        index_path,
        qvec,
        top_k=request.get('top_k', 5),
        exclude_work=request.get('exclude_work'),
        exclude_fingerprint=exclude_fp,
        artist=request.get('artist'),
    )
