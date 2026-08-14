#!/usr/bin/env python3
"""Frozen ERBB2 bridge harvest: download + bin + segment the 40 selected BriTROC-1 BAMs.

Implements the five documented protocol defects from RUNBOOK section 3:
  D1 chunked Range requests (64 MB); an unranged stream returns non-BGZF garbage
  D2 plaintext length is fileSize - 16 (trailing AES-GCM tag never returns)
  D3 every range terminates with IncompleteRead; use e.partial and advance
  D4 FIFO cleanup in `finally`, assert zero tmp residual per sample
  D5 bad gzip CRC -> retry up to 3x, else record failed_crc and continue

Never prints credentials. Usage: python bridge_harvest.py <shard_index> <n_shards>
"""
from __future__ import annotations

import gzip
import hashlib
import http.client
import json
import os
import re
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np

sys.path.insert(0, '/workspace/britroc_downstream_input/code')
import cbs_segment  # noqa: E402

RB = Path('/workspace/britroc_downstream_input/RUNBOOK_britroc_harvest.md')
MAP = Path('/workspace/bridge_egaf_map.json')
OUT = Path('/mnt/shared-workspace/shared/britroc_downstream/bridge')
TMP = Path('/workspace/bridge_tmp')
DS = 'EGAD00001011049'
CLIENT_ID = 'f20cd2d3-682a-4568-a53e-4262ef54c8f4'
CFG_URL = ('https://raw.githubusercontent.com/EGA-archive/ega-download-client/'
           'master/pyega3/config/default_server_file.json')

BIN = 30_000
MIN_MAPQ = 37
DROP_FLAGS = 0x704
ERBB2 = ('17', 37_844_167, 37_886_679)

_tok = {'value': None, 'exp': 0.0}


def token() -> str:
    if _tok['value'] and time.time() < _tok['exp'] - 300:
        return _tok['value']
    txt = RB.read_text()
    user = re.search(r'^\s*username\s*:\s*(\S+)', txt, re.M).group(1)
    pwd = re.search(r'^\s*password\s*:\s*(\S+)', txt, re.M).group(1)
    cfg = json.loads(urllib.request.urlopen(CFG_URL, timeout=60).read())
    data = urllib.parse.urlencode({
        'grant_type': 'password', 'scope': 'openid', 'client_id': CLIENT_ID,
        'client_secret': cfg['client_secret'], 'username': user, 'password': pwd}).encode()
    req = urllib.request.Request(cfg['url_auth'], data=data,
                                 headers={'Content-Type': 'application/x-www-form-urlencoded'})
    tk = json.loads(urllib.request.urlopen(req, timeout=90).read())
    _tok['value'] = tk['access_token']
    _tok['exp'] = time.time() + int(tk.get('expires_in', 3599))
    return _tok['value']


def download(egaf: str, filesize: int, dest: Path, chunk: int = 64 << 20) -> int:
    """D1/D2/D3: ranged 64 MB pulls to fileSize-16, tolerating IncompleteRead."""
    plain = filesize - 16                                    # D2
    url = f'https://ega.ebi.ac.uk:8443/v2/files/{egaf}?destinationFormat=plain'
    got = 0
    t_start = time.time()
    with dest.open('wb') as fh:
        while got < plain:
            end = min(got + chunk, plain) - 1
            req = urllib.request.Request(url, headers={
                'Authorization': f'Bearer {token()}', 'Range': f'bytes={got}-{end}'})
            for attempt in range(5):
                try:
                    with urllib.request.urlopen(req, timeout=600) as r:
                        buf = r.read()
                    break
                except http.client.IncompleteRead as e:                  # D3
                    buf = e.partial
                    break
                except (urllib.error.HTTPError, urllib.error.URLError,
                        TimeoutError, ConnectionError):
                    if attempt == 4:
                        raise
                    time.sleep(5 * (attempt + 1))
                    req.headers['Authorization'] = f'Bearer {token()}'
            if not buf:
                raise RuntimeError(f'empty range at {got} for {egaf}')
            fh.write(buf)
            got += len(buf)
            el = max(time.time() - t_start, 1e-6)
            print(f'    {got/1e6:8.1f}/{plain/1e6:.1f} MB  {got/el/1e6:.2f} MB/s',
                  flush=True)
    return got


def bam_bin_counts(path: Path):
    """Pure-Python BGZF/BAM -> 30 kb bin counts. Buffered; no per-record file reads."""
    with gzip.open(path, 'rb') as f:
        if f.read(4) != b'BAM\x01':
            raise ValueError('not a BAM')
        f.read(struct.unpack('<i', f.read(4))[0])            # header text
        n_ref = struct.unpack('<i', f.read(4))[0]
        refs = []
        for _ in range(n_ref):
            ln = struct.unpack('<i', f.read(4))[0]
            name = f.read(ln)[:-1].decode()
            refs.append((name, struct.unpack('<i', f.read(4))[0]))
        counts = [np.zeros(l // BIN + 1, dtype=np.int32) for _, l in refs]

        buf = bytearray()
        unpack = struct.Struct('<iiBBHHH').unpack_from
        kept = total = 0
        truncated_tail = False
        eof = False
        while True:
            try:
                block = f.read(8 << 20)
            except EOFError:
                # D2: the trailing 16 bytes (AES-GCM tag) are never served, so the
                # final BGZF EOF member is short. Benign -- the last full member has
                # already been decompressed. A real mid-file corruption surfaces as
                # BadGzipFile('CRC check failed'), which we deliberately do NOT catch.
                block = b''
                truncated_tail = True
            if block:
                buf += block
            else:
                eof = True
            if eof and len(buf) < 4:
                break
            pos = 0
            n = len(buf)
            while pos + 4 <= n:
                bs = struct.unpack_from('<i', buf, pos)[0]
                if pos + 4 + bs > n:
                    break
                refID, p, _lrn, mapq, _bin, _nc, flag = unpack(buf, pos + 4)
                total += 1
                if refID >= 0 and mapq >= MIN_MAPQ and not (flag & DROP_FLAGS):
                    arr = counts[refID]
                    i = p // BIN
                    if 0 <= i < arr.shape[0]:
                        arr[i] += 1
                        kept += 1
                pos += 4 + bs
            del buf[:pos]
            if eof:
                break
    return refs, counts, kept, total, truncated_tail


def erbb2_relative_log2(rows):
    """Length-weighted mean segment log2 over the ERBB2 GRCh37 interval."""
    chrom, lo, hi = ERBB2
    num = den = 0.0
    for r in rows:
        if str(r['chrom']) != chrom:
            continue
        s, e = int(r['start']), int(r['end'])
        ov = min(e, hi) - max(s, lo)
        if ov > 0:
            num += float(r['log2']) * ov
            den += ov
    return (num / den) if den else None


def process(sample: str, egaf: str, filesize: int, md5: str | None) -> dict:
    TMP.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    dest = TMP / f'{sample}.bam'
    rec = {'sample_id': sample, 'egaf': egaf, 'filesize': filesize}
    try:
        for attempt in range(3):                                          # D5
            t0 = time.time()
            got = download(egaf, filesize, dest)
            rec['downloaded_bytes'] = got
            rec['download_seconds'] = round(time.time() - t0, 1)
            if md5:
                h = hashlib.md5()
                with dest.open('rb') as fh:
                    for b in iter(lambda: fh.read(1 << 22), b''):
                        h.update(b)
                rec['md5_expected'] = md5
                rec['md5_observed'] = h.hexdigest()
                rec['md5_match'] = (h.hexdigest() == md5)
            try:
                refs, counts, kept, total, trunc = bam_bin_counts(dest)
                rec['crc_retries'] = attempt
                rec['truncated_tail_tolerated'] = bool(trunc)
                break
            except (gzip.BadGzipFile, EOFError, OSError) as e:
                rec['last_gzip_error'] = f'{type(e).__name__}: {e}'
                if attempt == 2:
                    rec['status'] = 'failed_crc'
                    return rec
                time.sleep(10)

        chrom, start, cnt = [], [], []
        for (name, _ln), arr in zip(refs, counts):
            if not re.fullmatch(r'(chr)?([1-9]|1[0-9]|2[0-2]|X)', name):
                continue
            nm = name[3:] if name.startswith('chr') else name
            idx = np.arange(arr.shape[0])
            chrom.append(np.full(arr.shape[0], nm, dtype=object))
            start.append(idx * BIN)
            cnt.append(arr)
        chrom = np.concatenate(chrom); start = np.concatenate(start); cnt = np.concatenate(cnt)

        rows = cbs_segment.segment_sample(chrom, start, cnt, seed=1729)
        feats = cbs_segment.sample_features(rows)
        rec.update({'reads_kept': int(kept), 'reads_total': int(total),
                    'n_segments_relative': len(rows), **{f'rel_{k}': v for k, v in feats.items()},
                    'erbb2_relative_log2': erbb2_relative_log2(rows), 'status': 'ok'})

        with (OUT / f'{sample}.segments.tsv').open('w') as fh:
            fh.write('chrom\tstart\tend\tn_bins\tlog2\n')
            for r in rows:
                fh.write(f"{r['chrom']}\t{r['start']}\t{r['end']}\t{r.get('n_bins','')}\t{r['log2']}\n")
        (OUT / f'{sample}.json').write_text(json.dumps(rec, indent=2, default=str))
        return rec
    finally:                                                              # D4
        if dest.exists():
            dest.unlink()
        residual = sum(p.stat().st_size for p in TMP.glob('*') if p.is_file())
        print(f'  [{sample}] tmp residual = {residual} B', flush=True)
        assert residual == 0, f'FIFO leak: {residual} B left in {TMP}'


def main():
    shard, nsh = int(sys.argv[1]), int(sys.argv[2])
    m = json.loads(MAP.read_text())
    size = {r['egaf']: r['filesize'] for r in m['all_files']}
    try:
        pub = json.loads(urllib.request.urlopen(
            f'https://metadata.ega-archive.org/datasets/{DS}/files?limit=5000&offset=0',
            timeout=180).read())
        md5 = {r['accession_id']: r.get('unencrypted_checksum') for r in pub}
    except Exception:
        md5 = {}

    items = sorted((s, e[0]) for s, e in m['selected_resolved'].items())
    only = os.environ.get('BRIDGE_ONLY', '').strip()
    if only:
        want = set(only.split(','))
        mine = [x for x in items if x[0] in want]
    else:
        mine = [x for i, x in enumerate(items) if i % nsh == shard]
    print(f'shard {shard}/{nsh}: {len(mine)} samples, '
          f'{sum(size[e] for _, e in mine)/1e9:.2f} GB', flush=True)

    done = []
    for i, (s, e) in enumerate(mine, 1):
        if (OUT / f'{s}.json').exists():
            print(f'[{i}/{len(mine)}] {s} already done, skipping', flush=True)
            continue
        print(f'[{i}/{len(mine)}] {s} ({size[e]/1e9:.2f} GB)', flush=True)
        try:
            r = process(s, e, size[e], md5.get(e))
            print(f'  -> {r.get("status")} erbb2={r.get("erbb2_relative_log2")} '
                  f'segs={r.get("n_segments_relative")} md5={r.get("md5_match")}', flush=True)
            done.append(r)
        except Exception as ex:
            print(f'  -> ERROR {type(ex).__name__}: {ex}', flush=True)
    print(f'shard {shard} complete: {len(done)} processed', flush=True)


if __name__ == '__main__':
    main()
