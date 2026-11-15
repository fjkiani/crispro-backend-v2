"""Research-only v12. Keep the required JSON artifact beside this module."""
import hashlib
import json
from math import exp, isfinite, isclose
from pathlib import Path
CLINICAL_USE = False
MODEL_SHA256 = "5f0a08ac501215582b446ff373978f5e4619cb638eac80a725ad99d86c9dc9c2"
GENES = ("VDR","RXRA","EPHA2","SRC","FERMT2","PTK2","YES1","WWTR1","ABCB1","SLFN11","PARP1","RICTOR")
ALIASES = {"ceralasertib":"azd6738","adavosertib":"mk-1775","abt737":"abt-737"}
DEFAULT_HEAD = "v12_sparse_all28_logistic_q75"

def _number(x):
    if isinstance(x, bool) or not isinstance(x, (int,float)) or not isfinite(x):
        raise ValueError("Finite numeric values required")
    return float(x)

def _drugs(values, m):
    if isinstance(values,str):
        raise ValueError("Pass a list or a recognized menu name")
    names = list(values)
    if not names or any(not isinstance(d,str) for d in names):
        raise ValueError("Nonempty drug list required")
    names = [ALIASES.get(d.strip().lower(),d.strip().lower()) for d in names]
    if any(d not in m["drugs"] for d in names) or len(set(names)) != len(names):
        raise ValueError("Unknown or duplicate drugs")
    return names

def validate_model(m):
    if m.get("schema") != "pillar-e-v12-1" or m.get("clinical_use") is not False:
        raise ValueError("Invalid research artifact")
    if len(m["drugs"]) != 28 or len(set(m["drugs"])) != 28 or set(m["drug_features"]) != set(m["drugs"]):
        raise ValueError("Invalid drug dimensions")
    for ds in list(m["menus"].values())+list(m["training_menus"].values()):
        _drugs(ds,m)
    expected = {f"v12_{r}_{t}_{h}" for r in ("sparse","unified") for t in ("all28","core4","core8")
                for h in ("logistic_positive","ridge_positive","logistic_q75")}
    if set(m["models"]) != expected or set(m["transforms"]) != {"all28","core4","core8"}:
        raise ValueError("Invalid model set")
    for t in m["transforms"].values():
        for k,n in [("expression_center",12),("expression_scale",12),("driver_center",6),("driver_scale",6),
                    ("pure_impute",2),("pure_center",2),("pure_scale",2)]:
            if len(t[k]) != n:
                raise ValueError("Invalid transform dimensions")
            for x in t[k]:
                _number(x)
            if k.endswith("scale") and any(x <= 0 for x in t[k]):
                raise ValueError("Invalid scale")
        if len(t["driver_constant"]) != 6 or any(type(x) is not bool for x in t["driver_constant"]):
            raise ValueError("Invalid constant-driver flags")
        for k in ("S_center","S_scale","E3_impute_training_menu_median"):
            _number(t[k])
        for k in ("slope","intercept","center","scale"):
            _number(t["proxy"][k])
        if t["S_scale"] <= 0 or t["proxy"]["scale"] <= 0 or not 0 <= t["E3_impute_training_menu_median"] <= 1:
            raise ValueError("Invalid proxy or E3")
    for key,h in m["models"].items():
        n = 11 if h["representation"] == "sparse" else 6
        if len(h["beta"]) != n+1 or len(h["platt"]) != 2 or h["menu"] not in m["training_menus"]:
            raise ValueError("Invalid coefficient dimensions")
        for x in h["beta"]+h["platt"]:
            _number(x)
        if h["beta"][n-2] < 0 or h["beta"][n] < 0 or h["platt"][0] < 0:
            raise ValueError("Invalid direction constraints")
    for f in m["drug_features"].values():
        if len(f) != 11 or any(x not in (0,1) for x in f[:6]+f[10:]) or sum(f[:6]) > 1:
            raise ValueError("Invalid class or substrate masks")
        for x in f:
            if x is not None:
                _number(x)
        if f[8] is not None and not 0 <= f[8] <= 1:
            raise ValueError("Invalid E3 fraction")
    obs = m["observed"]
    if len(obs) != 45 or len({r["PatientID"] for r in obs}) != 45 or sum(r["Door2"] for r in obs) != 11:
        raise ValueError("Invalid observed population")
    for r in obs:
        if set(r["responses"]) != set(m["drugs"]) or set(r["references"]) != set(m["drugs"]):
            raise ValueError("Invalid observed menu")
        for d in m["drugs"]:
            if r["responses"][d] is not None:
                _number(r["responses"][d])
            a = r["references"][d]
            if not a or a != sorted(a):
                raise ValueError("Invalid reference")
            for x in a:
                _number(x)
    return m

def load_model(path=None):
    p = Path(path) if path is not None else Path(__file__).with_name("pillar_e_v12_model.json")
    raw = p.read_bytes()
    if hashlib.sha256(raw).hexdigest() != MODEL_SHA256:
        raise ValueError("Artifact SHA-256 mismatch")
    return validate_model(json.loads(raw))

def _sigmoid(x):
    return 1/(1+exp(-x)) if x >= 0 else exp(x)/(1+exp(x))

def predict(molecular, drugs=None, head=DEFAULT_HEAD, model=None):
    """Frozen H/S, optional consistent buffer, supplied-scale expression; no test Chronos."""
    m = load_model() if model is None else validate_model(model)
    if head not in m["models"]:
        raise ValueError("Unknown head")
    required = set(("H_clean","S_sen")+GENES)
    if set(molecular) not in (required,required|{"buffer"}):
        raise ValueError("Supply H_clean, S_sen and all 12 expression genes")
    u = {k:_number(x) for k,x in molecular.items()}
    H,S = u["H_clean"],u["S_sen"]
    B = S-H
    if "buffer" in u and not isclose(B,u["buffer"],rel_tol=1e-10,abs_tol=1e-10):
        raise ValueError("Inconsistent buffer")
    h = m["models"][head]; t = m["transforms"][h["menu"]]
    names = m["training_menus"][h["menu"]] if drugs is None else (m["menus"][drugs] if isinstance(drugs,str) and drugs in m["menus"] else drugs)
    names = _drugs(names,m)
    if not set(names) <= set(m["training_menus"][h["menu"]]):
        raise ValueError("Requested drugs outside this head's training menu")
    z = {g:(u[g]-t["expression_center"][i])/t["expression_scale"][i] for i,g in enumerate(GENES)}
    p = t["proxy"]; proxy = (p["intercept"]+p["slope"]*z["RICTOR"]-p["center"])/p["scale"]
    raw = [S+B,H-B+z["EPHA2"]+z["SRC"]+z["FERMT2"]+z["PTK2"]+.5*(z["YES1"]+z["WWTR1"]),
           H-.5*B+z["VDR"]+z["RXRA"],S-proxy,S,-H+z["SLFN11"]+z["PARP1"]]
    drivers = [0. if t["driver_constant"][i] else (a-t["driver_center"][i])/t["driver_scale"][i] for i,a in enumerate(raw)]
    sz = 0. if t["S_constant"] else (S-t["S_center"])/t["S_scale"]
    output = []
    for d in names:
        f = m["drug_features"][d]; e1,coupling,e3,state = f[6:10]
        gated = [a*b for a,b in zip(drivers,f[:6])]
        unified = sum(gated) if sum(f[:6]) else sz*(0 if e1 is None or e1 == 0 else (1 if e1 > 0 else -1))
        pure = [None if e1 is None or coupling is None else e1*coupling,state]
        pure = [((t["pure_impute"][i] if a is None else a)-t["pure_center"][i])/t["pure_scale"][i] for i,a in enumerate(pure)]
        x = (gated if h["representation"] == "sparse" else [unified])+[
             sz*(0 if e1 is None else e1),pure[0],t["E3_impute_training_menu_median"] if e3 is None else e3,pure[1],-z["ABCB1"]*f[10]]
        score = h["beta"][0]+sum(a*b for a,b in zip(x,h["beta"][1:]))
        if not all(isfinite(a) for a in x+[score]):
            raise ValueError("Nonfinite transformed input")
        output.append({"drug":d,"score":score,"probability":_sigmoid(h["platt"][0]*score+h["platt"][1]),"probability_target":h["probability_target"]})
    return sorted(output,key=lambda r:(-r["score"],m["drugs"].index(r["drug"])))

def _quantile(a,q):
    t = (len(a)-1)*q; i = int(t)
    return a[i]+(t-i)*(a[min(i+1,len(a)-1)]-a[i])

def observed_coverage(drugs, threshold=.5, endpoint="training_drug_reference", population="door2", model=None):
    """Descriptive observed OR coverage; not efficacy or combination prediction."""
    q = _number(threshold)
    if not 0 <= q <= 1 or endpoint not in ("training_drug_reference","within_donor"):
        raise ValueError("Invalid threshold or endpoint")
    if population not in ("all45","door2"):
        raise ValueError("Unknown population")
    m = load_model() if model is None else validate_model(model)
    names = _drugs(drugs,m); counts = dict(active=0,inactive=0,unknown=0)
    for r in m["observed"]:
        if population == "door2" and not r["Door2"]:
            continue
        measured = sorted(r["responses"][d] for d in names if r["responses"][d] is not None)
        states = [None if r["responses"][d] is None else r["responses"][d] > _quantile(
                  r["references"][d] if endpoint == "training_drug_reference" else measured,q) for d in names]
        key = "active" if any(s is True for s in states) else ("unknown" if any(s is None for s in states) else "inactive")
        counts[key] += 1
    return counts
