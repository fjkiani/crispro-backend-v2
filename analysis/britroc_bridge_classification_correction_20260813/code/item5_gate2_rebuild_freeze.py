#!/usr/bin/env python3
"""Item 5 - publish the Gate 2 rebuild freeze BEFORE any comparison output exists.

Every rule that could be tuned after seeing a result is fixed here and hashed. The
resulting hash is re-verified unchanged after the comparison stages run.

The rebuilt analysis is IMPLEMENTATION DIAGNOSIS ONLY. It does not touch the historical
bridge verdict, the five failed holdout gates, or the pooling decision.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

OUT = Path('/mnt/results/addendum_correction/02_gate2_freeze')
SAMPLES = ['IM_108', 'IM_115', 'IM_152', 'IM_154', 'IM_229', 'IM_243',
           'IM_306', 'IM_312', 'IM_381', 'IM_428', 'IM_434', 'IM_92']


def r_versions() -> dict:
    code = (
        'cat(R.version.string, "\\n");'
        'for (p in c("QDNAseq","QDNAseq.hg19","DNAcopy","CGHbase","Rsamtools"))'
        ' cat(p, as.character(packageVersion(p)), "\\n")'
    )
    try:
        out = subprocess.run(['/opt/conda/bin/Rscript', '-e', code],
                             capture_output=True, text=True, timeout=300)
        lines = [l.strip() for l in out.stdout.splitlines() if l.strip()]
    except Exception as e:
        return {'error': str(e)}
    d = {'R': lines[0] if lines else None}
    for l in lines[1:]:
        parts = l.split()
        if len(parts) >= 2:
            d[parts[0]] = parts[1]
    return d


FREEZE = {
    'artifact': 'correction_item5_gate2_rebuild_freeze_v2',
    'directive_item': 5,
    'status': 'FROZEN_BEFORE_ANY_COMPARISON_OUTPUT_EXISTS',
    'supersedes': {
        'artifact': 'correction_item5_gate2_rebuild_freeze_v1',
        'sha256': '442a573e5fe0cd31530cf9cc023cfc9284ddbf19c4683fbf3f521e38e69b5484',
        'bytes': 10464,
        'reason': 'v1 recorded segmentBins undo.splits as "none". That is wrong. In QDNAseq '
                  '1.42.0 the signature default is undo.splits="sdundo" with undo.SD=1, and the '
                  'historical reference run called segmentBins(cns, transformFun="sqrt") with '
                  'no explicit undo.splits, so SD-based split undoing was active in every '
                  'historical reference run. The error originated in the historical gate2_meta '
                  'block, which hand-wrote the defaults instead of reading them from the '
                  'function, and I carried it forward without checking.',
        'materiality': 'sdundo merges adjacent splits whose means differ by less than undo.SD '
                       'standard deviations, so it directly changes reference segment counts and '
                       'therefore T2_3, T2_4 and T2_5. Documenting it as "none" understated how '
                       'different the two segmenters are.',
        'found_before_any_comparison_output_existed': True,
        'v1_retained': 'v1 remains published alongside v2 as superseded provenance',
    },
    'scope': 'IMPLEMENTATION_DIAGNOSIS_ONLY',
    'what_this_cannot_change': [
        'the pooling decision FAIL_POOLING_REFUSED',
        'the five failed prespecified holdout gates',
        'any holdout metric or the frozen per-sample bridge predictions',
        'the historical Gate 2 verdict, which stands as run',
    ],
    'why_a_rebuild_is_needed': [
        'T2_3 was scored per-bin, not per-matched-segment, so it did not test the quantity '
        'its own definition named',
        'the two arms were compared over different chromosome scopes: the custom arm '
        'retained chrX, QDNAseq applyFilters excludes X and Y by default',
        'the reference arm is not bit-reproducible - DNAcopy permutation split draws from the '
        'R RNG and QDNAseq::segmentBins sets no seed - so a deterministic pipeline was being '
        'compared against a stochastic one with no seed pinned',
        'the reference segmentation parameters were mis-documented: the historical record and '
        'freeze v1 both stated undo.splits="none" when the package default sdundo was in force',
    ],
    'K_custom_arm_centering_defect_found_during_the_freeze': {
        'what': 'cbs_segment.normalize_bins divides by nanmedian of the WHOLE supplied count '
                'vector. Its own docstring says "normalize to autosomal median", but '
                'bridge_harvest supplies chromosomes 1-22 AND X, so the centering constant '
                'includes chrX.',
        'consequence': 'chromosome scope does not only add extra bins to the custom arm, it '
                       'shifts every autosomal log2 value by log2(median_with_X / '
                       'median_autosomes_only). The reference arm centres on autosomes only.',
        'action': 'this offset is MEASURED per sample and reported as a named divergence cause. '
                  'The custom arm is NOT re-centred and NOT re-run: the frozen production ERBB2 '
                  'value is the comparator and must stand as produced.',
        'documented_vs_implemented': 'docstring says autosomal median; implementation uses the '
                                     'median of everything supplied. Recorded as a code defect.',
    },

    'A_chromosome_scope': {
        'rule': 'autosomes 1-22 only, both arms, every criterion',
        'reason': 'QDNAseq applyFilters(chromosomes=c("X","Y")) is the package default and '
                  'removes X and Y from the reference arm. The custom arm has no such filter '
                  'and retained X. Scoring the union let a scope difference enter every '
                  'criterion as if it were a numerical disagreement.',
        'custom_arm_action': 'drop chrX bins and any segment on chrX before scoring',
        'reference_arm_action': 'no change; X and Y already absent',
        'disclosed_change_from_the_as_run_gate': True,
        'direction_of_effect_on_the_verdict': 'UNKNOWN_BEFORE_COMPUTATION - reported both ways',
    },
    'B_bin_universe': {
        'grid': 'QDNAseq.hg19 30 kbp fixed bins',
        'bin_size_bp': 30000,
        'shared_universe_rule': 'a bin is scored only if present and finite in BOTH arms after '
                               'that arm own filters; the count entering each criterion is '
                               'published per sample',
        'raw_counts_source': 'ONE cached raw bin-count vector per sample feeds BOTH arms, so no '
                            'BAM is re-read and the counting stage cannot differ by construction',
    },
    'C_reference_arm_chain': {
        'implementation': 'QDNAseq + DNAcopy, the declared reference',
        'ordered_steps': [
            'build QDNAseqReadCounts from the cached custom raw counts',
            'applyFilters(residual=TRUE, blacklist=TRUE, mappability=NA, bases=NA, '
            'chromosomes=c("X","Y"))',
            'estimateCorrection()',
            'correctBins()',
            'normalizeBins()',
            'smoothOutlierBins()',
            'segmentBins(transformFun="sqrt")',
            'normalizeSegmentedBins()',
        ],
        'segmentBins_parameters': {
            'alpha': 1e-10, 'undo.splits': 'sdundo', 'undo.SD': 1,
            'smoothBy': False, 'transformFun': 'sqrt',
            'source_of_these_values': 'read from args(QDNAseq::segmentBins) in the installed '
                                      '1.42.0, not hand-written. The historical run passed only '
                                      'transformFun, so every other value is the package '
                                      'default and sdundo was active.',
            'corrected_in_v2': 'v1 and the historical gate2_meta both said undo.splits="none"'},
        'centering': 'normalizeBins median-centres log2 ratios; normalizeSegmentedBins '
                     'recentres on the segmented values. No additional centering is applied.',
    },
    'D_random_seed_behaviour': {
        'defect_being_closed': 'the reference arm is not bit-reproducible. DNAcopy::segment '
                               'uses a permutation split test that draws from the R RNG, and '
                               'QDNAseq::segmentBins sets no seed. Measured spread across two '
                               'identical runs was 0.0023 log2 on the ERBB2 readout.',
        'rule': 'set.seed(1729, kind="Mersenne-Twister", normal.kind="Inversion") immediately '
                'before segmentBins in every reference run',
        'seed_value': 1729,
        'why_1729': 'it is the seed hard-coded at line 217 of the recovered production '
                    'extractor, so it is fixed by the production code and not chosen because '
                    'it agreed better',
        'replicate_rule': 'reference arm additionally run at seeds 1729, 2, 3, 4, 5 for every '
                          'sample to BOUND the stochastic contribution. The 1729 run is the '
                          'scored run; the replicate spread is published as a separate column '
                          'and is NOT used to select a favourable run.',
        'custom_arm': 'deterministic given seed=1729, already verified to reproduce all 12 '
                      'frozen rows exactly',
    },
    'E_custom_arm_declared_omissions': {
        'note': 'these are the layer non-equivalences declared before this rebuild; they are '
                'the hypotheses the divergence trace tests, not new findings',
        'omissions': ['no GC correction', 'no mappability residual filter', 'no blacklist',
                      'no outlier smoothing',
                      'permutation-thresholded recursive binary split, not DNAcopy CBS'],
        'cbs_segment_constants': {'MIN_BIN_COUNT': 5, 'MIN_SEG_BINS': 5, 'ALPHA': 0.01,
                                  'N_PERM': 200, 'MERGE_LOG2': 0.10},
    },

    'F_criteria': {
        'T2_1_normalization': {
            'quantity': 'per-bin normalized log2 ratio, both arms, shared autosomal bins',
            'pass_rule': 'median absolute delta <= 0.10 AND Spearman >= 0.90',
            'unchanged_from_as_run': True,
        },
        'T2_2_erbb2_target': {
            'quantity': 'relative ERBB2 log2 over chr17:37,844,167-37,886,679 (GRCh37)',
            'primary_convention': 'LENGTH_WEIGHTED mean segment log2 over the interval',
            'primary_convention_reason': 'it is what the recovered production extractor '
                                         'computes at line 161',
            'secondary_convention': 'MIDPOINT_CONTAINING segment log2, midpoint 37,865,423',
            'secondary_status': 'published as a disclosed cross-tab, not scored',
            'pass_rule': 'absolute delta from the frozen production value <= 0.20 log2',
            'aggregation_rule': 'ANY sample exceeding tolerance FAILS this criterion. No '
                                'majority vote across samples is permitted. Count, sign '
                                'reversals and maximum delta are reported as descriptors and '
                                'do not soften the verdict.',
            'change_from_as_run': 'the as-run gate required BOTH conventions to miss before '
                                  'counting a miss. Under a length-weighted-primary rule the '
                                  'miss count can only stay equal or rise, never fall.',
        },
        'T2_3_segment_means': {
            'quantity': 'MATCHED-SEGMENT mean log2 difference',
            'matching_rule': 'RECIPROCAL 50 PERCENT OVERLAP - segments A and B match iff '
                             'overlap >= 0.50 * len(A) AND overlap >= 0.50 * len(B)',
            'greedy_rule': 'candidate pairs sorted by descending overlap; each segment used at '
                           'most once',
            'unpaired_handling': 'unpaired segments on either side are counted and published '
                                'separately; they are NOT dropped and NOT imputed',
            'pass_rule': 'median absolute delta over matched pairs <= 0.10 AND matched segment '
                         'fraction >= 0.50 on both sides',
            'rule_chosen_after_seeing_per_bin_results': True,
            'why_this_rule': 'midpoint anchoring lets one 14 Mb reference segment absorb many '
                             'short custom segments and hide fragmentation. Breakpoint '
                             'anchoring scores only regions whose breakpoints already agree, '
                             'which is circular when breakpoint concordance is itself the '
                             'failing criterion. Reciprocal overlap is the rule least able to '
                             'manufacture agreement.',
            'as_run_values_retained': 'the as-run per-bin T2_3 numbers are republished side by '
                                      'side and the direction of change is stated',
        },
        'T2_4_breakpoints': {
            'quantity': 'internal breakpoint concordance',
            'window_bp': 60000,
            'pass_rule': 'matched fraction >= 0.50 in either direction',
            'unchanged_from_as_run': True,
        },
        'T2_5_fga': {
            'quantity': 'fraction of genome altered',
            'single_definition': 'sum of lengths of segments with |segment log2| > 0.20, '
                                 'divided by the total length of scored autosomal bins in the '
                                 'SAME arm',
            'pass_rule': 'absolute delta <= 0.05',
            'note': 'one definition applied identically to both arms; the as-run gate is '
                    'recomputed under it rather than compared across two definitions',
        },
        'T2_6_raw_counts': {
            'quantity': 'raw counts on shared bins',
            'pass_rule': 'median absolute delta = 0 exactly',
            'expected': 'PASS by construction - both arms consume one cached vector. A failure '
                        'here is a blocker, not a finding.',
        },
    },

    'G_decision_table_binding': {
        'parser_row': 'scored from the retained Gate 1 evidence; any nonzero discrepancy '
                      'outside the frozen E1/E2 exceptions fails',
        'normalization_row': 'T2_1',
        'segmentation_row': 'T2_3 rebuilt, T2_4, T2_5',
        'target_feature_row': 'T2_2, ANY-sample rule',
        'biological_cause_row': 'not scorable at n=12; INDETERMINATE',
        'prohibited': 'no majority vote across samples may override a failed target-feature '
                      'tolerance without external analytical justification',
    },
    'H_stage_trace_specification': {
        'stages_in_order': ['raw_counts', 'qdnaseq_filtering', 'gc_correction',
                            'mappability_correction', 'normalization', 'centering',
                            'outlier_removal', 'cbs_input', 'cbs_output', 'erbb2_extraction'],
        'hash_rule': 'sha256 of the float64 vector rounded to 6 decimal places, in fixed bin '
                     'order, per stage per sample per arm',
        'first_divergence_rule': 'the earliest stage whose median absolute cross-arm delta '
                                 'exceeds 0.01 log2, or whose retained-bin set differs',
        'attribution_categories': ['custom_algorithm_difference', 'missing_qdnaseq_correction',
                                   'chromosome_scope', 'stochastic_segmentation',
                                   'software_version_mismatch', 'feature_extraction_convention'],
        'reporting_rule': 'ALL surviving causes are reported per sample. No single cause is '
                          'forced and no sample is dropped.',
        'ablation_arms': ['reference_no_gc', 'reference_no_mappability_residual',
                         'reference_no_outlier_smoothing'],
        'ablation_purpose': 'isolate how much of the normalization divergence each missing '
                           'QDNAseq correction contributes',
    },
    'I_samples': SAMPLES,
    'J_prohibited_outputs': [
        'any statement that the bridge is rescued',
        'any statement that n=140 is validated',
        'any statement that shallow WGS is definitively incapable of resolving ERBB2',
        'any statement that absolute and relative ERBB2 are interchangeable',
        'any use of Pearson to override a failing rank-based gate',
        'any re-fit, threshold tuning, or reuse of the spent holdout',
    ],
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    FREEZE['generated_utc'] = datetime.now(timezone.utc).isoformat()
    FREEZE['environment'] = {
        'r_stack': r_versions(),
        'note': 'the production record lists pandas 3.0.5; this session has a different pandas. '
                'Neither arm of this rebuild uses pandas for numerics.',
    }
    body = json.dumps(FREEZE, indent=2, sort_keys=True)
    p = OUT / 'item5_gate2_rebuild_freeze.json'
    p.write_text(body)
    h = hashlib.sha256(body.encode()).hexdigest()
    (OUT / 'item5_gate2_rebuild_freeze.sha256').write_text(
        f'{h}  item5_gate2_rebuild_freeze.json\n')

    print('=' * 88)
    print('ITEM 5  GATE 2 REBUILD FREEZE')
    print('=' * 88)
    print(f'status            {FREEZE["status"]}')
    print(f'scope             {FREEZE["scope"]}')
    print(f'chrom scope       {FREEZE["A_chromosome_scope"]["rule"]}')
    print(f'seed rule         set.seed({FREEZE["D_random_seed_behaviour"]["seed_value"]}) '
          f'before segmentBins; replicates at 5 seeds to bound stochasticity')
    print(f'T2_2 primary      {FREEZE["F_criteria"]["T2_2_erbb2_target"]["primary_convention"]}')
    print(f'T2_3 matching     {FREEZE["F_criteria"]["T2_3_segment_means"]["matching_rule"]}')
    print(f'T2_5 FGA          {FREEZE["F_criteria"]["T2_5_fga"]["single_definition"]}')
    print(f'stages            {len(FREEZE["H_stage_trace_specification"]["stages_in_order"])}')
    print(f'ablations         {FREEZE["H_stage_trace_specification"]["ablation_arms"]}')
    print(f'R stack           {FREEZE["environment"]["r_stack"]}')
    print()
    print(f'bytes             {len(body)}')
    print(f'FREEZE SHA256     {h}')
    print(f'written           {p}')


if __name__ == '__main__':
    main()
