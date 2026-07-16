import importlib.util, sys, math, json

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); sys.modules[name]=m; spec.loader.exec_module(m)
    return m

base="/workspace/crispro-backend-v2/api/services/trials/"
tr = load("patient_vector_translator", base+"patient_vector_translator.py")
mm = load("mechanism_matcher", base+"mechanism_matcher.py")
rl = load("elite_registry_loader", base+"elite_registry_loader.py")

# Also load the SIGNED ranker's math for cross-check (bypass package init)
rk = load("mechanism_fit_ranker", "/workspace/crispro-backend-v2/api/services/mechanism_fit_ranker.py")

fails=[]
def check(name,cond):
    print(f"  {'PASS' if cond else 'FAIL'}  {name}");
    if not cond: fails.append(name)

print("=== §2 PATH A math == signed ranker _calculate_weighted_fit ===")
ranker = rk.MechanismFitRanker()
import random; random.seed(0)
for _ in range(6):
    p=[round(random.random(),2) for _ in range(8)]
    t=[round(random.random(),2) for _ in range(8)]
    mine = mm.path_a_fit(p,t)
    theirs = ranker._calculate_weighted_fit(p,t)
    check(f"match ranker fit ({mine:.6f}=={theirs:.6f})", abs(mine-theirs)<1e-9)
# explicit NON-cosine assertion
p=[0.9,0,0,0,0,0,0,0.8]; t=[0.8,0,0,0,0,0,0,0.3]
patha = mm.path_a_fit(p,t)
cosine = sum(a*b for a,b in zip(p,t))/(math.sqrt(sum(a*a for a in p))*math.sqrt(sum(b*b for b in t)))
check(f"PATH A ({patha:.4f}) != cosine ({cosine:.4f})", abs(patha-cosine)>1e-6)

print("\n=== §6 registry loads 144 from local cache ===")
reg = rl.load_registry()
check(f"registry has 144 trials (got {len(reg)})", len(reg)==144)

print("\n=== §3 integration: canonical CRC MSS profile ranks mapk/rss, NOT io ===")
res = tr.translate_profile(mutations=["KRAS G12D","TP53"], biomarkers={"MSI":"MSS","PD_L1":"<1%"})
print(f"  patient vector: {res.vector}")
matches = mm.match_patient_to_trials(res.vector, reg, top_k=3)
for m in matches:
    print(f"    {m.trial_id}  fit={m.fit_score}  primary={m.primary_moa}  axes={m.overlapping_axes}  [{m.disease}]")
check("returns exactly 3 matches", len(matches)==3)
check("top matches driven by mapk or rss (not io)",
      all(("mapk" in m.overlapping_axes or "rss" in m.overlapping_axes) for m in matches))
check("no io-only match at top", not any(m.overlapping_axes==["io"] for m in matches))
check("all fit in [0,1]", all(0<=m.fit_score<=1 for m in matches))
check("all have nonempty rationale", all(m.mechanism_rationale for m in matches))

print("\n=== contrast: MSI-H profile SHOULD rank io ===")
res2 = tr.translate_profile(mutations=["TP53"], biomarkers={"MSI":"MSI-H","PD_L1":"60%"})
print(f"  patient vector: {res2.vector}")
m2 = mm.match_patient_to_trials(res2.vector, reg, top_k=3)
for m in m2:
    print(f"    {m.trial_id}  fit={m.fit_score}  primary={m.primary_moa}  axes={m.overlapping_axes}  [{m.disease}]")
check("MSI-H top match involves io", any("io" in m.overlapping_axes for m in m2))

print(f"\n{'='*45}\nRESULT: {'ALL PASS' if not fails else f'{len(fails)} FAILED: {fails}'}")
sys.exit(1 if fails else 0)
