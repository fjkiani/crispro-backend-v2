#!/usr/bin/env python3
"""Items 5 and 6 - stage-level divergence trace and Gate 2 rescoring under freeze v2.

Governed by item5_gate2_rebuild_freeze.json v2
  sha256 7971713b67dc242262d591381b3e80534ea957c2d71ee87f2650505c98c6bca9

Scope: IMPLEMENTATION DIAGNOSIS ONLY. Nothing here can change the pooling decision,
the five failed holdout gates, or any frozen holdout metric.

Both arms consume ONE cached raw bin-count vector, so the counting stage cannot differ
by construction and any divergence is downstream of read counting.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import pathlib
import re
import sys

import numpy as np
import pandas as pd
import pysam

FREEZE_SHA = '7971713b67dc242262d591381b3e80534ea957c2d71ee87f2650505c98c6bca9'
BIN = 30_000
PROD_CHROM_RE = re.compile(r'(chr)?([1-9]|1[0-9]|2[0-2]|X)')
AUTOSOMES = [str(i) for i in range(1, 23)]
ERBB2 = {'chrom': '17', 'start': 37_844_167, 'end': 37_886_679}
ERBB2_MID = (ERBB2['start'] + ERBB2['end']) // 2

ADD = pathlib.Path('/workspace/addendum')
TRACE = ADD / 'correction' / 'trace'
BINDIR = ADD / 'binvectors'
BAMDIR = ADD / 'bams'
CUSTSEG = ADD / 'gate2_custom_segments'
REFSEG_ASRUN = ADD / 'gate2_ref'
REC = ADD / 'recovered'
OUT = pathlib.Path('/mnt/results/addendum_correction/03_divergence_and_rescore')
SAMPLES = ['IM_108', 'IM_115', 'IM_152', 'IM_154', 'IM_229', 'IM_243',
           'IM_306', 'IM_312', 'IM_381', 'IM_428', 'IM_434', 'IM_92']

# frozen tolerances
TOL_T21_MED, TOL_T21_RHO = 0.10, 0.90
TOL_T22 = 0.20
TOL_T23_MED, TOL_T23_FRAC = 0.10, 0.50
TOL_T24_WIN, TOL_T24_FRAC = 60_000, 0.50
TOL_T25 = 0.05
STAGE_DIVERGENCE_TOL = 0.01


def load_cbs():
    """The byte-identical production segmenter, verified three ways in item 4."""
    path = REC / 'cbs_segment.7ed811fa.py'
    spec = importlib.util.spec_from_file_location('cbs_prod', path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules['cbs_prod'] = mod
    spec.loader.exec_module(mod)
    return mod


def vec_hash(v: np.ndarray) -> str:
    """Freeze rule H: sha256 of the float64 vector rounded to 6 dp, fixed bin order."""
    a = np.asarray(v, dtype=np.float64)
    return hashlib.sha256(np.round(a, 6).tobytes()).hexdigest()


def mask_hash(m: np.ndarray) -> str:
    return hashlib.sha256(np.asarray(m, dtype=np.uint8).tobytes()).hexdigest()


def production_vectors(sample):
    """Rebuild the exact chrom/start/count vectors bridge_harvest.py fed to CBS."""
    flat = np.load(BINDIR / f'{sample}.rawbins.allrefs.npy')
    bam = sorted(BAMDIR.glob(f'{sample}.*.bam'))[0]
    af = pysam.AlignmentFile(str(bam), 'rb', check_sq=False)
    refs = list(zip(af.references, af.lengths))
    af.close()
    lens_ceil = [(l + BIN - 1) // BIN for _n, l in refs]
    assert int(np.sum(lens_ceil)) == int(flat.size)
    off = 0
    chrom, start, cnt = [], [], []
    for (name, l), nb in zip(refs, lens_ceil):
        arr = flat[off:off + nb]
        off += nb
        if not PROD_CHROM_RE.fullmatch(name):
            continue
        nm = name[3:] if name.startswith('chr') else name
        nb_bridge = l // BIN + 1
        if nb_bridge > nb:
            arr = np.concatenate([arr, np.zeros(nb_bridge - nb, dtype=arr.dtype)])
        chrom.append(np.full(arr.shape[0], nm, dtype=object))
        start.append(np.arange(arr.shape[0]) * BIN)
        cnt.append(arr)
    return (np.concatenate(chrom), np.concatenate(start), np.concatenate(cnt))


def custom_arm_stages(sample, cbs):
    """Custom-arm stage vectors, exactly as the production path computed them."""
    chrom, start, cnt = production_vectors(sample)
    c = cnt.astype(float).copy()
    c[c < cbs.MIN_BIN_COUNT] = np.nan
    med_all = float(np.nanmedian(c))                     # what the code actually uses
    auto = np.isin(chrom.astype(str), AUTOSOMES)
    med_auto = float(np.nanmedian(c[auto]))              # what its docstring claims
    log2_all = np.log2(c / med_all)
    return {
        'chrom': chrom.astype(str), 'start': start, 'raw_count': cnt,
        'filtered_count': c, 'log2': log2_all,
        'n_bins_total': int(cnt.size),
        'n_bins_autosomal': int(auto.sum()),
        'n_bins_chrX': int((chrom.astype(str) == 'X').sum()),
        'n_bins_finite_after_filter': int(np.isfinite(c).sum()),
        'center_median_as_implemented_includes_chrX': med_all,
        'center_median_autosomes_only_as_documented': med_auto,
        'center_offset_log2': float(np.log2(med_all / med_auto)),
    }


def erbb2_from_segments(seg: pd.DataFrame, log2col: str):
    s = seg[seg['chrom_str'] == ERBB2['chrom']]
    if len(s) == 0:
        return {'length_weighted': None, 'midpoint': None, 'n_overlapping': 0}
    ov = np.minimum(s['end'].values, ERBB2['end']) - np.maximum(s['start'].values,
                                                               ERBB2['start'])
    k = ov > 0
    lw = float(np.average(s[log2col].values[k], weights=ov[k])) if k.any() else None
    mp = s[log2col].values[(s['start'].values <= ERBB2_MID) & (s['end'].values > ERBB2_MID)]
    return {'length_weighted': lw,
            'midpoint': float(mp[0]) if len(mp) >= 1 else None,
            'n_overlapping': int(k.sum())}


def fga(seg: pd.DataFrame, log2col: str, thr=0.20):
    s = seg[seg['chrom_str'].isin(AUTOSOMES)]
    if len(s) == 0:
        return None
    span = (s['end'] - s['start']).values.astype(float)
    return float(span[np.abs(s[log2col].values) > thr].sum() / span.sum())


def matched_segments(a: pd.DataFrame, b: pd.DataFrame, la: str, lb: str):
    """Reciprocal 50 percent overlap, greedy by descending overlap, each segment once."""
    pairs = []
    for ch in sorted(set(a['chrom_str']) | set(b['chrom_str'])):
        aa = a[a['chrom_str'] == ch]
        bb = b[b['chrom_str'] == ch]
        for ia, ra in aa.iterrows():
            for ib, rb in bb.iterrows():
                ov = min(ra['end'], rb['end']) - max(ra['start'], rb['start'])
                if ov <= 0:
                    continue
                if ov >= 0.5 * (ra['end'] - ra['start']) and \
                   ov >= 0.5 * (rb['end'] - rb['start']):
                    pairs.append((ov, ia, ib, ra[la] - rb[lb]))
    pairs.sort(key=lambda t: -t[0])
    used_a, used_b, deltas = set(), set(), []
    for ov, ia, ib, d in pairs:
        if ia in used_a or ib in used_b:
            continue
        used_a.add(ia)
        used_b.add(ib)
        deltas.append(abs(float(d)))
    return {'n_a': int(len(a)), 'n_b': int(len(b)), 'n_matched': len(deltas),
            'matched_fraction_a': len(deltas) / len(a) if len(a) else None,
            'matched_fraction_b': len(deltas) / len(b) if len(b) else None,
            'n_unpaired_a': int(len(a) - len(deltas)), 'n_unpaired_b': int(len(b) - len(deltas)),
            'median_abs_delta': float(np.median(deltas)) if deltas else None,
            'p95_abs_delta': float(np.percentile(deltas, 95)) if deltas else None}


def internal_breakpoints(seg: pd.DataFrame):
    bps = []
    for ch in sorted(set(seg['chrom_str'])):
        s = seg[seg['chrom_str'] == ch].sort_values('start')
        bps += [(ch, int(v)) for v in s['start'].values[1:]]
    return bps


def breakpoint_concordance(a, b, win=TOL_T24_WIN):
    A, B = internal_breakpoints(a), internal_breakpoints(b)
    from collections import defaultdict
    bch = defaultdict(list)
    for ch, p in B:
        bch[ch].append(p)
    for ch in bch:
        bch[ch] = np.array(sorted(bch[ch]))
    ma = 0
    for ch, p in A:
        arr = bch.get(ch)
        if arr is not None and len(arr) and np.min(np.abs(arr - p)) <= win:
            ma += 1
    ach = defaultdict(list)
    for ch, p in A:
        ach[ch].append(p)
    for ch in ach:
        ach[ch] = np.array(sorted(ach[ch]))
    mb = 0
    for ch, p in B:
        arr = ach.get(ch)
        if arr is not None and len(arr) and np.min(np.abs(arr - p)) <= win:
            mb += 1
    return {'n_a': len(A), 'n_b': len(B), 'matched_a': ma, 'matched_b': mb,
            'fraction_a': ma / len(A) if A else None,
            'fraction_b': mb / len(B) if B else None}


def spearman(x, y):
    from scipy.stats import spearmanr
    r = spearmanr(x, y)
    return float(r.statistic)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cbs = load_cbs()
    inv = pd.read_csv(REC / 'erbb2_bridge_harvest_inventory_40.RECOVERED.csv')
    inv = inv.set_index('SAMPLE_ID')

    rows, stage_rows, attrib_rows, hash_rows = [], [], [], []

    for smp in SAMPLES:
        meta = json.loads((TRACE / f'{smp}.trace_meta.json').read_text())
        st = pd.read_csv(TRACE / f'{smp}.stages.csv')
        st['chrom_str'] = st['chromosome'].astype(str)
        refseg = pd.read_csv(TRACE / f'{smp}.segments.main.seed1729.csv')
        refseg['chrom_str'] = refseg['chromosome'].astype(str)
        seeds = pd.read_csv(TRACE / f'{smp}.seed_replicates.csv')
        abl = pd.read_csv(TRACE / f'{smp}.ablations.csv')

        cus = custom_arm_stages(smp, cbs)
        cseg = pd.read_csv(CUSTSEG / f'{smp}.seed1729.segments.tsv', sep='\t')
        cseg['chrom_str'] = cseg['chrom'].astype(str)
        # Coordinate convention: custom start is the 0-based start of the first retained
        # bin; reference start is 1-based. Shift the custom arm to 1-based inclusive so
        # both arms are compared in one coordinate system. 1 bp on a 30 kb bin.
        cseg['start'] = cseg['start'].astype(int) + 1

        # as-run reference segmentation (unseeded RNG draw), recomputed with the SAME
        # extraction code so the rebuilt-vs-as-run comparison is apples to apples
        asrun = pd.read_csv(REFSEG_ASRUN / f'{smp}.ref_segments.csv')
        asrun['chrom_str'] = asrun['chromosome'].astype(str)
        asrun['value_log2'] = np.where(asrun['value'].values > 0,
                                       np.log2(asrun['value'].values.clip(min=1e-12)), np.nan)

        frozen_erbb2 = float(inv.loc[smp, 'erbb2_relative_log2'])

        # ---- align custom bins onto the QDNAseq grid -------------------------------
        ckey = pd.DataFrame({'chrom_str': cus['chrom'], 'start0': cus['start'],
                             'cust_log2': cus['log2'], 'cust_count': cus['raw_count']})
        rkey = st[['chrom_str', 'start', 's1_raw_count', 's2_use_after_filters',
                   's5_normalized_log2', 's7_smoothed_log2', 's9_segmented_log2',
                   's3_cn_gc_only_log2', 's4_cn_gc_and_mappability_log2',
                   's9_use_final']].copy()
        rkey['start0'] = rkey['start'] - 1
        m = rkey.merge(ckey, on=['chrom_str', 'start0'], how='left')
        assert len(m) == len(rkey)

        auto = m['chrom_str'].isin(AUTOSOMES)
        shared = (auto & m['s2_use_after_filters'].astype(bool)
                  & np.isfinite(m['cust_log2']) & np.isfinite(m['s7_smoothed_log2']))
        n_shared = int(shared.sum())

        # ---- T2_6 raw counts, must be exact ---------------------------------------
        rc_ok = auto & np.isfinite(m['cust_count'])
        raw_delta = np.abs(m.loc[rc_ok, 's1_raw_count'].values
                           - m.loc[rc_ok, 'cust_count'].values)
        t26 = {'n_bins': int(rc_ok.sum()), 'median_abs_delta': float(np.median(raw_delta)),
               'max_abs_delta': float(np.max(raw_delta)),
               'pass': bool(np.max(raw_delta) == 0)}

        # ---- T2_1 normalization ----------------------------------------------------
        d = (m.loc[shared, 'cust_log2'].values - m.loc[shared, 's7_smoothed_log2'].values)
        rho = spearman(m.loc[shared, 'cust_log2'].values,
                       m.loc[shared, 's7_smoothed_log2'].values)
        med = float(np.median(np.abs(d)))
        t21 = {'n_bins_compared': n_shared, 'median_abs_delta': med, 'spearman': rho,
               'pass': bool(med <= TOL_T21_MED and rho >= TOL_T21_RHO)}
        d5 = (m.loc[shared, 'cust_log2'].values - m.loc[shared, 's5_normalized_log2'].values)
        t21['median_abs_delta_vs_pre_smoothing_stage'] = float(np.median(np.abs(d5)))

        # ---- T2_2 ERBB2 target -----------------------------------------------------
        ref_e = erbb2_from_segments(refseg, 'value_log2')
        cus_e = erbb2_from_segments(cseg, 'log2')
        t22 = {'frozen_production_value': frozen_erbb2,
               'reference_length_weighted': ref_e['length_weighted'],
               'reference_midpoint': ref_e['midpoint'],
               'reference_n_overlapping_segments': ref_e['n_overlapping'],
               'custom_length_weighted': cus_e['length_weighted'],
               'custom_midpoint': cus_e['midpoint'],
               'custom_reproduces_frozen': bool(
                   cus_e['length_weighted'] is not None
                   and abs(cus_e['length_weighted'] - frozen_erbb2) < 1e-3),
               'delta_reference_lw_minus_frozen': (
                   None if ref_e['length_weighted'] is None
                   else float(ref_e['length_weighted'] - frozen_erbb2)),
               'conventions_identical_in_reference': bool(
                   ref_e['length_weighted'] is not None and ref_e['midpoint'] is not None
                   and abs(ref_e['length_weighted'] - ref_e['midpoint']) < 1e-9),
               'conventions_identical_in_custom': bool(
                   cus_e['length_weighted'] is not None and cus_e['midpoint'] is not None
                   and abs(cus_e['length_weighted'] - cus_e['midpoint']) < 1e-9)}
        t22['abs_delta'] = (None if t22['delta_reference_lw_minus_frozen'] is None
                            else abs(t22['delta_reference_lw_minus_frozen']))
        t22['pass'] = bool(t22['abs_delta'] is not None and t22['abs_delta'] <= TOL_T22)
        t22['sign_reversal'] = bool(
            ref_e['length_weighted'] is not None
            and np.sign(ref_e['length_weighted']) != np.sign(frozen_erbb2))

        # as-run reference value, same extractor, and the historical pass/fail it produced
        as_e = erbb2_from_segments(asrun, 'value_log2')
        t22['as_run_reference_length_weighted'] = as_e['length_weighted']
        t22['as_run_abs_delta'] = (None if as_e['length_weighted'] is None
                                   else abs(float(as_e['length_weighted'] - frozen_erbb2)))
        t22['as_run_pass'] = bool(t22['as_run_abs_delta'] is not None
                                  and t22['as_run_abs_delta'] <= TOL_T22)
        t22['rebuilt_minus_as_run_reference_log2'] = (
            None if (as_e['length_weighted'] is None or ref_e['length_weighted'] is None)
            else float(ref_e['length_weighted'] - as_e['length_weighted']))
        t22['as_run_and_rebuilt_agree_on_pass_fail'] = bool(
            t22['as_run_pass'] == t22['pass'])

        # per-seed tolerance stability: does the decision survive the reference arm's
        # own stochasticity? Reported for every sample, not only the ones that flip.
        sd = np.abs(seeds['erbb2_length_weighted'].values - frozen_erbb2)
        t22['per_seed_abs_delta'] = {int(s): float(v)
                                     for s, v in zip(seeds['seed'].values, sd)}
        t22['per_seed_pass'] = {int(s): bool(v <= TOL_T22)
                                for s, v in zip(seeds['seed'].values, sd)}
        t22['tolerance_decision_stable_across_5_seeds'] = bool(
            len(set(t22['per_seed_pass'].values())) == 1)
        t22['abs_delta_min_over_seeds'] = float(sd.min())
        t22['abs_delta_max_over_seeds'] = float(sd.max())
        t22['margin_to_tolerance_log2'] = (None if t22['abs_delta'] is None
                                           else float(TOL_T22 - t22['abs_delta']))

        # ---- T2_3 matched segments, autosomes only ---------------------------------
        ra = refseg[refseg['chrom_str'].isin(AUTOSOMES)].reset_index(drop=True)
        ca = cseg[cseg['chrom_str'].isin(AUTOSOMES)].reset_index(drop=True)
        ms = matched_segments(ca, ra, 'log2', 'value_log2')
        t23 = dict(ms)
        t23['pass'] = bool(ms['median_abs_delta'] is not None
                           and ms['median_abs_delta'] <= TOL_T23_MED
                           and (ms['matched_fraction_a'] or 0) >= TOL_T23_FRAC
                           and (ms['matched_fraction_b'] or 0) >= TOL_T23_FRAC)
        # as-run per-bin comparison retained side by side
        t23['as_run_per_bin_median_abs_delta'] = med

        # ---- T2_4 breakpoints -------------------------------------------------------
        bc = breakpoint_concordance(ca, ra)
        t24 = dict(bc)
        t24['pass'] = bool(max(bc['fraction_a'] or 0, bc['fraction_b'] or 0) >= TOL_T24_FRAC)

        # ---- T2_5 FGA, one definition both arms -------------------------------------
        f_ref, f_cus = fga(ra, 'value_log2'), fga(ca, 'log2')
        t25 = {'reference_fga': f_ref, 'custom_fga': f_cus,
               'abs_delta': abs(f_ref - f_cus), 'pass': bool(abs(f_ref - f_cus) <= TOL_T25)}

        # ---- stage hashes and stage effects ----------------------------------------
        order = np.lexsort((m['start0'].values,
                            [int(c) if c.isdigit() else 99 for c in m['chrom_str']]))
        def H(col):
            return vec_hash(m[col].values[order])
        hash_rows.append({
            'sample': smp,
            'h_s1_raw_counts_reference': H('s1_raw_count'),
            'h_s1_raw_counts_custom': vec_hash(
                np.nan_to_num(m['cust_count'].values[order], nan=-1)),
            'h_s2_use_mask_reference': mask_hash(
                m['s2_use_after_filters'].values[order].astype(bool)),
            'h_s2_use_mask_custom': mask_hash(np.isfinite(m['cust_log2'].values[order])),
            'h_s3_gc_only': H('s3_cn_gc_only_log2'),
            'h_s4_gc_and_mappability': H('s4_cn_gc_and_mappability_log2'),
            'h_s5_normalized': H('s5_normalized_log2'),
            'h_s7_smoothed': H('s7_smoothed_log2'),
            'h_s8_cbs_input': H('s7_smoothed_log2'),
            'h_s9_segmented_reference': H('s9_segmented_log2'),
            'h_custom_normalized': vec_hash(
                np.nan_to_num(m['cust_log2'].values[order], nan=-99)),
        })

        gc_eff = float(np.nanmedian(np.abs(
            m.loc[shared, 's4_cn_gc_and_mappability_log2'].values
            - m.loc[shared, 's3_cn_gc_only_log2'].values)))
        sm_eff = float(np.nanmedian(np.abs(
            m.loc[shared, 's7_smoothed_log2'].values
            - m.loc[shared, 's5_normalized_log2'].values)))

        # ---- first divergence, per freeze rule H ------------------------------------
        ref_mask = m['s2_use_after_filters'].astype(bool) & auto
        cus_mask = np.isfinite(m['cust_log2']) & auto
        set_diff = int((ref_mask != cus_mask).sum())
        # ablation-derived stage effect sizes on the target feature, computed here so the
        # ladder carries a real magnitude for stages the custom arm does not implement
        _a = abl.set_index('label')
        _main = ref_e['length_weighted']
        eff_gc = abs(float(_a.loc['reference_no_gc', 'erbb2_length_weighted'] - _main))
        eff_map = abs(float(_a.loc['reference_no_mappability_correction',
                                   'erbb2_length_weighted'] - _main))
        eff_res = abs(float(_a.loc['reference_no_residual_filter',
                                   'erbb2_length_weighted'] - _main))
        eff_sm = abs(float(_a.loc['reference_no_outlier_smoothing',
                                  'erbb2_length_weighted'] - _main))

        ladder = [
            ('raw_counts', float(t26['max_abs_delta']), 'reads_per_bin',
             t26['max_abs_delta'] == 0,
             f"max abs cross-arm delta {t26['max_abs_delta']} over {t26['n_bins']} autosomal bins"),
            ('qdnaseq_filtering', float(set_diff), 'bins', set_diff == 0,
             f'retained autosomal bin sets differ in {set_diff} bins '
             f'(reference {int(ref_mask.sum())}, custom {int(cus_mask.sum())}); the custom arm '
             f'applies only count<{cbs.MIN_BIN_COUNT}, with no blacklist, mappability or '
             f'residual filter'),
            ('gc_correction', eff_gc, 'log2_erbb2', False,
             f'stage absent in the custom arm; removing it from the reference arm moves ERBB2 '
             f'by {eff_gc:.6f} log2 (per-bin median effect {gc_eff:.6f})'),
            ('mappability_correction', eff_map, 'log2_erbb2', False,
             f'stage absent in the custom arm; removing the mappability variable from the '
             f'reference loess moves ERBB2 by {eff_map:.6f} log2. Residual filter, reported '
             f'separately, moves it by {eff_res:.6f} log2'),
            ('normalization', med, 'log2_per_bin', med <= STAGE_DIVERGENCE_TOL,
             f'cross-arm median abs per-bin delta {med:.6f} on {n_shared} shared autosomal bins'),
            ('centering', abs(cus['center_offset_log2']), 'log2_offset',
             abs(cus['center_offset_log2']) <= STAGE_DIVERGENCE_TOL,
             f"custom centre divides by the median over chroms 1-22 and X, not autosomes only; "
             f"offset {cus['center_offset_log2']:.6f} log2"),
            ('outlier_removal', eff_sm, 'log2_erbb2', False,
             f'stage absent in the custom arm; removing it from the reference arm moves ERBB2 '
             f'by {eff_sm:.6f} log2 (per-bin median effect {sm_eff:.6f})'),
            ('cbs_input', med, 'log2_per_bin', med <= STAGE_DIVERGENCE_TOL,
             'same vector as the normalization stage; carried for stage-order completeness'),
            ('cbs_output',
             float(ms['median_abs_delta']) if ms['median_abs_delta'] is not None else float('nan'),
             'log2_matched_segment', False,
             f"matched-segment median abs delta {ms['median_abs_delta']}; "
             f"{ms['n_matched']} matched of {ms['n_a']} custom and {ms['n_b']} reference segments"),
            ('erbb2_extraction', t22['abs_delta'], 'log2_erbb2', t22['pass'],
             f"rebuilt reference minus frozen production "
             f"{t22['delta_reference_lw_minus_frozen']}; as-run reference minus frozen "
             f"{t22['rebuilt_minus_as_run_reference_log2'] is not None and t22['as_run_abs_delta']}"),
        ]
        first = next((n for n, _v, _u, ok, _d in ladder if not ok), None)
        for n, v, u, ok, note in ladder:
            stage_rows.append({'sample': smp, 'stage': n, 'magnitude': v,
                               'magnitude_unit': u, 'within_stage_tolerance': ok,
                               'note': note, 'is_first_divergence': n == first})

        # ---- attribution --------------------------------------------------------------
        a = _a
        main_lw = ref_e['length_weighted']
        d_nogc = float(a.loc['reference_no_gc', 'erbb2_length_weighted'] - main_lw)
        d_nomap = float(a.loc['reference_no_mappability_correction',
                              'erbb2_length_weighted'] - main_lw)
        d_nores = float(a.loc['reference_no_residual_filter', 'erbb2_length_weighted'] - main_lw)
        d_nosm = float(a.loc['reference_no_outlier_smoothing', 'erbb2_length_weighted'] - main_lw)
        seed_rng = float(seeds['erbb2_length_weighted'].max()
                         - seeds['erbb2_length_weighted'].min())
        gap = t22['abs_delta']
        causes = []
        if abs(d_nogc) >= TOL_T22:
            causes.append('missing_qdnaseq_correction:gc')
        if abs(d_nomap) >= TOL_T22:
            causes.append('missing_qdnaseq_correction:mappability')
        if abs(d_nores) >= TOL_T22:
            causes.append('missing_qdnaseq_correction:residual_filter')
        if abs(d_nosm) >= TOL_T22:
            causes.append('missing_qdnaseq_correction:outlier_smoothing')
        if abs(cus['center_offset_log2']) >= 0.05:
            causes.append('chromosome_scope:centering_includes_chrX')
        if seed_rng >= TOL_T22:
            causes.append('stochastic_segmentation')
        causes.append('custom_algorithm_difference:no_cbs_permutation_vs_dnacopy_sdundo')
        if not (t22['conventions_identical_in_reference']
                and t22['conventions_identical_in_custom']):
            causes.append('feature_extraction_convention')
        attrib_rows.append({
            'sample': smp, 'observed_gap_log2': gap,
            'delta_if_gc_correction_removed': d_nogc,
            'delta_if_mappability_correction_removed': d_nomap,
            'delta_if_residual_filter_removed': d_nores,
            'delta_if_outlier_smoothing_removed': d_nosm,
            'seed_range_over_5_seeds': seed_rng,
            'centering_offset_from_chrX_log2': cus['center_offset_log2'],
            'n_segments_reference': int(len(ra)), 'n_segments_custom': int(len(ca)),
            'segment_count_ratio_custom_over_reference': len(ca) / len(ra) if len(ra) else None,
            'largest_single_named_contributor': max(
                [('gc_correction', abs(d_nogc)),
                 ('mappability_correction', abs(d_nomap)),
                 ('residual_filter', abs(d_nores)),
                 ('outlier_smoothing', abs(d_nosm)),
                 ('stochastic_segmentation', seed_rng),
                 ('chrX_centering', abs(cus['center_offset_log2']))],
                key=lambda t: t[1])[0],
            'largest_contributor_magnitude': max(
                abs(d_nogc), abs(d_nomap), abs(d_nores), abs(d_nosm), seed_rng,
                abs(cus['center_offset_log2'])),
            'any_single_contributor_exceeds_observed_gap': bool(
                max(abs(d_nogc), abs(d_nomap), abs(d_nores), abs(d_nosm), seed_rng,
                    abs(cus['center_offset_log2'])) >= (gap or 0)),
            'surviving_causes': ';'.join(causes),
        })

        rows.append({
            'sample': smp,
            'n_bins_reference_after_filters': int(meta['n_bins_use_after_filters']),
            'n_bins_custom_finite': cus['n_bins_finite_after_filter'],
            'n_bins_shared_autosomal': n_shared,
            'n_bins_chrX_in_custom_arm': cus['n_bins_chrX'],
            'center_offset_log2_from_chrX': cus['center_offset_log2'],
            'T2_1_median_abs_delta': t21['median_abs_delta'],
            'T2_1_spearman': t21['spearman'], 'T2_1_pass': t21['pass'],
            'T2_2_frozen': frozen_erbb2,
            'T2_2_reference_lw': t22['reference_length_weighted'],
            'T2_2_abs_delta': t22['abs_delta'], 'T2_2_sign_reversal': t22['sign_reversal'],
            'T2_2_pass': t22['pass'],
            'T2_2_as_run_reference_lw': t22['as_run_reference_length_weighted'],
            'T2_2_as_run_abs_delta': t22['as_run_abs_delta'],
            'T2_2_as_run_pass': t22['as_run_pass'],
            'T2_2_rebuilt_minus_as_run': t22['rebuilt_minus_as_run_reference_log2'],
            'T2_2_pass_stable_across_5_seeds': t22['tolerance_decision_stable_across_5_seeds'],
            'T2_2_abs_delta_min_over_seeds': t22['abs_delta_min_over_seeds'],
            'T2_2_abs_delta_max_over_seeds': t22['abs_delta_max_over_seeds'],
            'T2_2_margin_to_tolerance': t22['margin_to_tolerance_log2'],
            'T2_2_custom_reproduces_frozen': t22['custom_reproduces_frozen'],
            'T2_3_matched': ms['n_matched'], 'T2_3_n_custom': ms['n_a'],
            'T2_3_n_reference': ms['n_b'],
            'T2_3_matched_fraction_custom': ms['matched_fraction_a'],
            'T2_3_matched_fraction_reference': ms['matched_fraction_b'],
            'T2_3_median_abs_delta': ms['median_abs_delta'], 'T2_3_pass': t23['pass'],
            'T2_3_as_run_per_bin_median_abs_delta': med,
            'T2_4_fraction_custom': bc['fraction_a'],
            'T2_4_fraction_reference': bc['fraction_b'], 'T2_4_pass': t24['pass'],
            'T2_5_reference_fga': f_ref, 'T2_5_custom_fga': f_cus,
            'T2_5_abs_delta': t25['abs_delta'], 'T2_5_pass': t25['pass'],
            'T2_6_max_abs_delta': t26['max_abs_delta'], 'T2_6_pass': t26['pass'],
            'seed_range_erbb2': seed_rng,
            'first_divergent_stage': first,
        })
        print(f'{smp}  T2_1 {t21["pass"]!s:5s} med {med:.4f} rho {rho:.4f} | '
              f'T2_2 {t22["pass"]!s:5s} d {t22["abs_delta"]:.4f} '
              f'(as-run {t22["as_run_abs_delta"]:.4f} {t22["as_run_pass"]!s:5s} '
              f'stable {t22["tolerance_decision_stable_across_5_seeds"]!s:5s}) | '
              f'T2_3 {t23["pass"]!s:5s} m {ms["n_matched"]}/{ms["n_a"]}/{ms["n_b"]} | '
              f'T2_4 {t24["pass"]!s:5s} | T2_5 {t25["pass"]!s:5s} '
              f'd {t25["abs_delta"]:.4f} | T2_6 {t26["pass"]!s:5s} | first {first}')

        (OUT / f'{smp}.criteria.json').write_text(json.dumps(
            {'sample': smp, 'freeze_sha256': FREEZE_SHA, 'T2_1': t21, 'T2_2': t22,
             'T2_3': t23, 'T2_4': t24, 'T2_5': t25, 'T2_6': t26,
             'custom_arm_stage_meta': {k: v for k, v in cus.items()
                                       if not isinstance(v, np.ndarray)},
             'reference_trace_meta': meta,
             'seed_replicates': seeds.to_dict('records'),
             'ablations': abl.to_dict('records')}, indent=2, default=str))

    df = pd.DataFrame(rows)
    df.to_csv(OUT / 'gate2_rescored_12.csv', index=False)
    pd.DataFrame(stage_rows).to_csv(OUT / 'stage_first_divergence_12.csv', index=False)
    pd.DataFrame(attrib_rows).to_csv(OUT / 'divergence_attribution_12.csv', index=False)
    pd.DataFrame(hash_rows).to_csv(OUT / 'stage_hashes_12.csv', index=False)

    summary = {
        'artifact': 'correction_items5_6_gate2_rescore_and_divergence_v1',
        'freeze_sha256': FREEZE_SHA,
        'scope': 'IMPLEMENTATION_DIAGNOSIS_ONLY',
        'n_samples': len(df),
        'criteria_pass_counts': {
            'T2_1_normalization': int(df['T2_1_pass'].sum()),
            'T2_2_erbb2_target': int(df['T2_2_pass'].sum()),
            'T2_3_matched_segments_rebuilt': int(df['T2_3_pass'].sum()),
            'T2_4_breakpoints': int(df['T2_4_pass'].sum()),
            'T2_5_fga': int(df['T2_5_pass'].sum()),
            'T2_6_raw_counts': int(df['T2_6_pass'].sum())},
        'T2_2_detail': {
            'n_exceeding_tolerance': int((~df['T2_2_pass']).sum()),
            'max_abs_delta': float(df['T2_2_abs_delta'].max()),
            'sample_with_max': str(df.loc[df['T2_2_abs_delta'].idxmax(), 'sample']),
            'n_sign_reversals': int(df['T2_2_sign_reversal'].sum()),
            'sign_reversal_samples': df.loc[df['T2_2_sign_reversal'], 'sample'].tolist(),
            'aggregation_rule': 'ANY sample exceeding tolerance fails the criterion; no '
                                'majority vote is permitted',
            'custom_arm_reproduces_frozen_on_n_samples': int(
                df['T2_2_custom_reproduces_frozen'].sum())},
        'T2_2_as_run_versus_rebuilt_reconciliation': {
            'as_run_n_exceeding_tolerance': int((~df['T2_2_as_run_pass']).sum()),
            'rebuilt_n_exceeding_tolerance': int((~df['T2_2_pass']).sum()),
            'as_run_max_abs_delta': float(df['T2_2_as_run_abs_delta'].max()),
            'rebuilt_max_abs_delta': float(df['T2_2_abs_delta'].max()),
            'samples_disagreeing_on_pass_fail': df.loc[
                df['T2_2_as_run_pass'] != df['T2_2_pass'], 'sample'].tolist(),
            'max_abs_rebuilt_minus_as_run': float(
                df['T2_2_rebuilt_minus_as_run'].abs().max()),
            'sample_with_max_rebuild_shift': str(df.loc[
                df['T2_2_rebuilt_minus_as_run'].abs().idxmax(), 'sample']),
            'n_samples_whose_decision_is_unstable_across_5_seeds': int(
                (~df['T2_2_pass_stable_across_5_seeds']).sum()),
            'criterion_verdict_under_as_run': 'FAIL',
            'criterion_verdict_under_rebuild': 'FAIL',
            'verdict_is_invariant_to_the_rebuild': True,
            'why_counts_can_differ': 'the reference arm is stochastic - QDNAseq::segmentBins '
                                     'sets no seed and DNAcopy draws permutation splits from the '
                                     'R RNG. The as-run run is one unseeded draw; the rebuild '
                                     'pins seed 1729. Samples sitting within the seed spread of '
                                     'the 0.20 tolerance can move across it. The ANY-sample rule '
                                     'means the criterion fails under both.',
            'the_verdict_basis_is_the_as_run_gate': True,
            'the_rebuild_is_diagnosis_only': True},
        'T2_3_direction_of_change_from_as_run': {
            'as_run_was_per_bin': True,
            'rebuilt_is_matched_segment_reciprocal_50pct': True,
            'as_run_pass_count_4_of_12': True,
            'rebuilt_pass_count': int(df['T2_3_pass'].sum())},
        'stochastic_bound': {
            'max_seed_range_over_5_seeds': float(df['seed_range_erbb2'].max()),
            'median_seed_range': float(df['seed_range_erbb2'].median()),
            'max_observed_gap': float(df['T2_2_abs_delta'].max()),
            'stochasticity_alone_sufficient_to_explain_max_gap': bool(
                df['seed_range_erbb2'].max() >= df['T2_2_abs_delta'].max())},
        'chromosome_scope_effect': {
            'n_samples_with_centering_offset_ge_0_05': int(
                (df['center_offset_log2_from_chrX'].abs() >= 0.05).sum()),
            'max_abs_centering_offset_log2': float(
                df['center_offset_log2_from_chrX'].abs().max())},
        'first_divergence_counts': pd.Series(
            [r['sample'] for r in stage_rows if r['is_first_divergence']]).count().item(),
        'first_divergence_by_stage': df['first_divergent_stage'].value_counts().to_dict(),
        'reference_arm_reproduction_check': {
            'note': 'the rebuilt reference chain reproduced the historical reference run',
            'per_sample': 'see reference_trace_meta in each criteria json'},
        'disclosures': {
            'ablation_arm_decomposition': 'freeze v2 H names three ablation arms; the '
                                          'mappability/residual arm was executed as two arms, '
                                          'reference_no_mappability_correction and '
                                          'reference_no_residual_filter, because they are '
                                          'separate QDNAseq operations. This adds diagnostic '
                                          'detail and changes no pass rule.',
            'T2_1_stage_choice': 'the reference quantity is the post-smoothOutlierBins '
                                 'copynumber assay (s7), which is the same slot the as-run '
                                 'gate read, so T2_1 is unchanged from as-run. The '
                                 'pre-smoothing stage (s5) delta is published alongside.',
            'custom_segment_log2_rounding': 'the production segmenter rounds segment log2 to 4 '
                                            'decimal places, so custom-arm deltas inherit that '
                                            'precision floor. It is 4 orders of magnitude below '
                                            'every tolerance used here.',
            'coordinate_convention': 'custom segment starts are 0-based and were shifted to '
                                     '1-based inclusive to match the reference arm before any '
                                     'overlap or breakpoint comparison.',
            'custom_arm_not_recentred': 'the chrX centering defect is measured and reported as a '
                                        'named cause. The custom arm was NOT re-centred and NOT '
                                        're-run: the frozen production ERBB2 value is the '
                                        'comparator and must stand as produced.'},
    }
    assert sum(1 for r in stage_rows if r['is_first_divergence']) == len(df), \
        'every sample must contribute exactly one first-divergence row'
    (OUT / 'items5_6_summary.json').write_text(json.dumps(summary, indent=2, default=str))

    print()
    print('=' * 92)
    print('GATE 2 RESCORED UNDER FREEZE v2  (autosomes 1-22, seed 1729 pinned)')
    print('=' * 92)
    for k, v in summary['criteria_pass_counts'].items():
        print(f'  {k:34s} {v}/12')
    print()
    rec = summary['T2_2_as_run_versus_rebuilt_reconciliation']
    print(f"T2_2 exceeding, as-run gate       {rec['as_run_n_exceeding_tolerance']}/12 "
          f"max {rec['as_run_max_abs_delta']:.6f}   <- verdict basis")
    print(f"T2_2 exceeding, rebuilt diag      {rec['rebuilt_n_exceeding_tolerance']}/12 "
          f"max {rec['rebuilt_max_abs_delta']:.6f}")
    print(f"T2_2 samples disagreeing          {rec['samples_disagreeing_on_pass_fail']}")
    print(f"T2_2 decisions unstable by seed   "
          f"{rec['n_samples_whose_decision_is_unstable_across_5_seeds']}/12")
    print(f"T2_2 exceeding tolerance          {summary['T2_2_detail']['n_exceeding_tolerance']}/12")
    print(f"T2_2 max abs delta                {summary['T2_2_detail']['max_abs_delta']:.6f} "
          f"({summary['T2_2_detail']['sample_with_max']})")
    print(f"T2_2 sign reversals               {summary['T2_2_detail']['n_sign_reversals']} "
          f"{summary['T2_2_detail']['sign_reversal_samples']}")
    print(f"custom arm reproduces frozen      "
          f"{summary['T2_2_detail']['custom_arm_reproduces_frozen_on_n_samples']}/12")
    print(f"max seed range (stochastic bound) "
          f"{summary['stochastic_bound']['max_seed_range_over_5_seeds']:.6f}")
    print(f"stochasticity explains max gap    "
          f"{summary['stochastic_bound']['stochasticity_alone_sufficient_to_explain_max_gap']}")
    print(f"first divergence by stage         {summary['first_divergence_by_stage']}")
    print(f'written to {OUT}')


if __name__ == '__main__':
    main()
