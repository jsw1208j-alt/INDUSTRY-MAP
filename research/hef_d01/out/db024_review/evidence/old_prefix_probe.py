import sys, os, json, argparse, tempfile
code = sys.argv[1]
sys.path.insert(0, code)
os.chdir(code)
import test_store, prefix_invariance as P
T = test_store.TestStore
T.setUpClass()
l2, m1, g3, g4, fv, hold = T.args
ns = argparse.Namespace(l2=l2, m1=m1, g3=g3, g4=g4, fv=fv, hold=hold, guards=os.path.join(T.d, "guards_s.duckdb"), krx=None, link_ledger=None)
r = P.run(code, T.store, tempfile.mkdtemp(), ["2019-06-01"], ns)
print(json.dumps({t: {"diff": v["diff_rows"], "q": {q: (x.get("only_full"), x.get("only_truncated")) for q, x in v["queries"].items()}} for t, v in r["asof"].items()}))
T.tearDownClass()
