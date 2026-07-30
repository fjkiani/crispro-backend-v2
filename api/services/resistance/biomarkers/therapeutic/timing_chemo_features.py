"""
Timing & Chemosensitivity Features Engine
Implementation of the logic described in TIMING_CHEMOSENSITIVITY_MASTER.md.

Calculates:
- PFI (Platinum-Free Interval): Time from last platinum to next regimen start.
- PTPI (Platinum-to-PARPi Interval): Time from last platinum to PARPi start.
- TFI (Treatment-Free Interval): Time from previous regimen end to current start.
- PFS (Progression-Free Survival) per regimen.
- OS (Overall Survival) per regimen.
- KELIM (Kinetic ELIMination) metrics (via helper).

Author: System Agent (Restoration Mission)
Date: 2026-01-31
"""

import math
from datetime import datetime, timedelta
# Import the KELIM calculator (we'll create this next)
# try/except allows this to run even if the peer module isn't written yet during incremental build
try:
    from .ca125_kelim_ovarian import compute_kelim_from_measurements
except ImportError:
    compute_kelim_from_measurements = None

def build_timing_chemo_features(
    regimen_table,
    survival_table,
    clinical_table,
    ca125_features_table=None,
    ca125_measurements_table=None,
    config=None
):
    """
    Compute timing and chemosensitivity features for a list of regimens.
    
    Args:
        regimen_table (list[dict]): List of regimen records.
        survival_table (list[dict]): List of survival records.
        clinical_table (list[dict]): List of clinical records.
        ca125_features_table (list[dict], optional): Pre-computed CA-125 features.
        ca125_measurements_table (list[dict], optional): Raw CA-125 measurements.
        config (dict, optional): Configuration overrides.
        
    Returns:
        list[dict]: Enhanced regimen records with timing features.
    """
    
    # 1. Index Data
    survival_map = {r['patient_id']: r for r in survival_table}
    clinical_map = {r['patient_id']: r for r in clinical_table}
    
    # KELIM features map (precomputed)
    kelim_features_map = {}
    if ca125_features_table:
        for r in ca125_features_table:
            key = (r['patient_id'], r.get('regimen_id')) # Tuple key
            kelim_features_map[key] = r
            
    # CA-125 measurements map (for computing fresh)
    measurements_map = {}
    if ca125_measurements_table:
        for m in ca125_measurements_table:
            pid = m['patient_id']
            if pid not in measurements_map:
                measurements_map[pid] = []
            measurements_map[pid].append(m)

    # Group regimens by patient
    patient_regimens = {}
    for reg in regimen_table:
        pid = reg['patient_id']
        if pid not in patient_regimens:
            patient_regimens[pid] = []
        patient_regimens[pid].append(reg)
        
    results = []
    
    # 2. Process Each Patient
    for pid, regimens in patient_regimens.items():
        # Sort by start date (safe sort handling None)
        regimens.sort(key=lambda x: x.get('regimen_start_date') or datetime.min)
        
        # Track history
        last_platinum_end_date = None
        last_regimen_end_date = None
        
        survival_info = survival_map.get(pid, {})
        death_date = _parse_date(survival_info.get('death_date'))
        last_followup = _parse_date(survival_info.get('last_followup_date'))
        
        # Calculate event dates
        os_event_date = death_date
        os_censor_date = last_followup
        
        for idx, reg in enumerate(regimens):
            reg_id = reg.get('regimen_id', f"{pid}_R{idx+1}")
            start_date = _parse_date(reg.get('regimen_start_date'))
            end_date = _parse_date(reg.get('regimen_end_date'))
            reg_type = str(reg.get('regimen_type', '')).lower()
            
            # --- Initialize Feature Record ---
            feat = {
                'patient_id': pid,
                'regimen_id': reg_id,
                'regimen_type': reg.get('regimen_type'),
                'line_of_therapy': reg.get('line_of_therapy', idx + 1),
                'setting': reg.get('setting'),
                
                # Timing Features
                'PFI_days': None,
                'PFI_category': None,
                'PTPI_days': None,
                'TFI_days': None,
                
                # Outcomes
                'PFS_from_regimen_days': None,
                'PFS_event': 0, # 0=Censored, 1=Event
                'OS_from_regimen_days': None,
                'OS_event': 0,
                
                # Flags
                'has_prior_platinum': last_platinum_end_date is not None,
                'has_progression_date': False,
                'has_death_or_followup': (death_date is not None) or (last_followup is not None),
                'has_ca125_data': False
            }
            
            # --- 1. Calculate TFI (Treatment-Free Interval) ---
            if start_date and last_regimen_end_date:
                delta = (start_date - last_regimen_end_date).days
                if delta >= 0:
                    feat['TFI_days'] = delta

            # --- 2. Calculate PFI (Platinum-Free Interval) ---
            # PFI_days = Preceding PFI (Input to this line)
            if start_date and last_platinum_end_date:
                pfi_days = (start_date - last_platinum_end_date).days
                if pfi_days >= 0:
                    feat['PFI_days'] = pfi_days
                    
                    # Compute Category
                    if pfi_days < 30 * 6: # < 6 months
                        feat['PFI_category'] = 'platinum_resistant'
                    elif pfi_days < 30 * 12: # 6-12 months
                        feat['PFI_category'] = 'partially_platinum_sensitive'
                    else:
                        feat['PFI_category'] = 'platinum_sensitive'
            
            # --- 2b. Calculate Outcome PFI (for Validation) ---
            # Time from THIS regimen's platinum end to progression
            # Only if this is platinum and we have progression
            if 'platinum' in reg_type or 'carboplatin' in reg_type or 'cisplatin' in reg_type:
                 # Current platinum end
                 current_plat_end = _parse_date(reg.get('last_platinum_dose_date')) or end_date
                 current_prog = _parse_date(reg.get('progression_date'))
                 
                 if current_plat_end and current_prog:
                     outcome_pfi = (current_prog - current_plat_end).days
                     if outcome_pfi >= 0:
                         feat['PFI_outcome_days'] = outcome_pfi
            
            # --- 3. Calculate PTPI (Platinum-to-PARPi Interval) ---
            # Only relevant if this is a PARP inhibitor regimen
            is_parp = 'parp' in reg_type or 'olaparip' in reg_type or 'niraparib' in reg_type or 'rucaparib' in reg_type
            if is_parp and start_date and last_platinum_end_date:
                ptpi_days = (start_date - last_platinum_end_date).days
                if ptpi_days >= 0:
                    feat['PTPI_days'] = ptpi_days

            # --- 4. Calculate PFS (Progression Free Survival) ---
            # Time from START of this regimen to Progression OR Death
            progression_date = _parse_date(reg.get('progression_date'))
            if progression_date:
                feat['has_progression_date'] = True
            
            # Determine PFS Event Date (earliest of progression or death)
            pfs_event_date = None
            if progression_date and death_date:
                pfs_event_date = min(progression_date, death_date)
            elif progression_date:
                pfs_event_date = progression_date
            elif death_date:
                pfs_event_date = death_date
                
            if start_date:
                if pfs_event_date:
                    # We have an event
                    pfs_days = (pfs_event_date - start_date).days
                    if pfs_days >= 0:
                        feat['PFS_from_regimen_days'] = pfs_days
                        feat['PFS_event'] = 1
                elif last_followup:
                    # Censored
                    pfs_days = (last_followup - start_date).days
                    if pfs_days >= 0:
                        feat['PFS_from_regimen_days'] = pfs_days
                        feat['PFS_event'] = 0

            # --- 5. Calculate OS (Overall Survival) ---
            if start_date:
                if death_date:
                    os_days = (death_date - start_date).days
                    if os_days >= 0:
                        feat['OS_from_regimen_days'] = os_days
                        feat['OS_event'] = 1
                elif last_followup:
                    os_days = (last_followup - start_date).days
                    if os_days >= 0:
                        feat['OS_from_regimen_days'] = os_days
                        feat['OS_event'] = 0

            # --- 6. KELIM / CA-125 Features ---
            # Priority A: Precomputed Features
            precomputed = kelim_features_map.get((pid, reg_id))
            if not precomputed:
                precomputed = kelim_features_map.get((pid, None)) # Try finding patient-level generalized
                
            if precomputed:
                feat.update(precomputed)
                feat['has_ca125_data'] = True
            
            # Priority B: Compute from Raw Measurements (Shim)
            # Only if we have the calculator available
            elif measurements_map.get(pid) and compute_kelim_from_measurements and start_date:
                 patient_measurements = measurements_map[pid]
                 # Filter measurements for this regimen (e.g. -30 days to +100 days from start)
                 regimen_measurements = []
                 for m in patient_measurements:
                     m_date = _parse_date(m.get('measurement_date'))
                     if not m_date: continue
                     
                     days_from_start = (m_date - start_date).days
                     # Typical KELIM window: baseline (-30 to 0) + early treatment (0 to 100)
                     if -30 <= days_from_start <= 100:
                         regimen_measurements.append({
                             'days_from_start': days_from_start,
                             'value': m.get('ca125_value')
                         })
                 
                 if regimen_measurements:
                     kelim_res = compute_kelim_from_measurements(regimen_measurements)
                     if kelim_res:
                         feat.update(kelim_res)
                         feat['has_ca125_data'] = True

            # --- Update History for Next Loop ---
            if 'platinum' in reg_type or 'carboplatin' in reg_type or 'cisplatin' in reg_type or 'oxaliplatin' in reg_type:
                # Update last platinum date
                # Use provided last_platinum_dose_date if available, else regimen usage
                provided_last_plat_date = _parse_date(reg.get('last_platinum_dose_date'))
                if provided_last_plat_date:
                    last_platinum_end_date = provided_last_plat_date
                elif end_date:
                    last_platinum_end_date = end_date
                elif start_date:
                     # Fallback: if no end date, assume single dose date? Or +21 days?
                     # Better to leave it alone if we don't know end
                     pass 
            
            if end_date:
                last_regimen_end_date = end_date
                
            results.append(feat)
            
    return results

def _parse_date(d):
    """Helper to parse dates flexibly."""
    if not d:
        return None
    if isinstance(d, datetime):
        return d
    if isinstance(d, str):
        try:
             # Fast ISO parse
             return datetime.fromisoformat(d.replace('Z', '+00:00'))
        except ValueError:
            pass
    return pd.to_datetime(d) if 'pandas' in globals() else None

if __name__ == '__main__':
    # Simple self-test if run directly
    print("Core Timing Engine Module Loaded.")
