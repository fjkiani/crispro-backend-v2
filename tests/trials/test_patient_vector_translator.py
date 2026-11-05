import importlib.util, sys
# import the module directly by file path, bypassing the package __init__.py
spec = importlib.util.spec_from_file_location(
    "patient_vector_translator",
    "/workspace/crispro-backend-v2/api/services/trials/patient_vector_translator.py")
m = importlib.util.module_from_spec(spec)
sys.modules["patient_vector_translator"] = m
spec.loader.exec_module(m)
translate_profile, AXES = m.translate_profile, m.AXES

def approx(a,b,tol=1e-9): return abs(a-b)<=tol
fails=[]
def check(name,cond):
    print(f"  {'PASS' if cond else 'FAIL'}  {name}")
    if not cond: fails.append(name)

print("=== Translation unit tests (plan acceptance §1) ===")
r=translate_profile(mutations=["KRAS G12D"])
check("KRAS G12D -> mapk>=0.9", r.vector["mapk"]>=0.9)
check("KRAS G12D -> others 0", all(r.vector[a]==0 for a in AXES if a!="mapk"))
check("KRAS G12D -> parsed KRAS", r.parsed_genes==["KRAS"])
check("TP53 -> rss>0", translate_profile(mutations=["TP53"]).vector["rss"]>0)
check("MSI-H -> io>=0.9", translate_profile(biomarkers={"MSI":"MSI-H"}).vector["io"]>=0.9)
check("MSS -> io=0", translate_profile(biomarkers={"MSI":"MSS"}).vector["io"]==0.0)
check("PD-L1 <1% -> io=0", translate_profile(biomarkers={"PD_L1":"<1%"}).vector["io"]==0.0)
check("PD-L1 50% -> io>=0.8", translate_profile(biomarkers={"PD_L1":"50%"}).vector["io"]>=0.8)
check("PD-L1 20% -> io~0.4", approx(translate_profile(biomarkers={"PD_L1":"20%"}).vector["io"],0.4))
check("BRCA1 -> ddr>=0.9", translate_profile(mutations=["BRCA1"]).vector["ddr"]>=0.9)
check("PIK3CA -> pi3k>0", translate_profile(mutations=["PIK3CA H1047R"]).vector["pi3k"]>0)
check("HER2 amplified -> her2>=0.9", translate_profile(biomarkers={"HER2":"amplified"}).vector["her2"]>=0.9)
r=translate_profile(mutations=["FOOBAR1 X99Y"])
check("unknown gene -> all zero", r.is_zero)
check("unknown gene -> unmapped tracked", "FOOBAR1 X99Y" in r.unmapped_tokens)
check("empty -> is_zero", translate_profile().is_zero)
check("MSS+PDL1<1% -> is_zero", translate_profile(biomarkers={"MSI":"MSS","PD_L1":"<1%"}).is_zero)
r=translate_profile(mutations=["KRAS G12D","TP53"], biomarkers={"MSI":"MSS","PD_L1":"<1%"})
print(f"\n  CANONICAL vector: {r.vector}")
check("canonical mapk high", r.vector["mapk"]>=0.9)
check("canonical rss>0", r.vector["rss"]>0)
check("canonical io==0", r.vector["io"]==0.0)
check("canonical not zero", not r.is_zero)
print(f"\n{'='*45}\nRESULT: {'ALL PASS' if not fails else f'{len(fails)} FAILED: {fails}'}")
sys.exit(1 if fails else 0)
