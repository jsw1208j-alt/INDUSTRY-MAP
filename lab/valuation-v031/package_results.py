"""Build auditable stage downloads from one checked-out snapshot. Run after replay.mjs."""
import csv
import hashlib
import json
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

base = Path(__file__).resolve().parent
repo = base.parents[1]
run = Path(sys.argv[1]).resolve()
dest = Path(sys.argv[2]).resolve()
pdf = Path(sys.argv[3]).resolve()
dest.mkdir(parents=True, exist_ok=True)

def j(name):
    return json.loads((run / (name + '.json')).read_text())
def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
def archive(path, files):
    with ZipFile(path, 'w', ZIP_DEFLATED) as z:
        for name, source in files:
            z.write(source, name)
    with ZipFile(path) as z:
        if z.testzip() is not None:
            raise ValueError('Corrupt archive ' + str(path))
def files(folder, *names):
    return [(name, folder / name) for name in names]
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    with (tmp / 'data-file-sha256.csv').open('w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['path', 'bytes', 'sha256'])
        for p in sorted((repo / 'data').rglob('*')):
            if p.is_file():
                content = p.read_bytes()
                w.writerow([p.relative_to(repo).as_posix(), len(content), hashlib.sha256(content).hexdigest()])
    write(tmp / 'migration.json', {'baseline':'HANDARI valuation v0.3 executable and saved 30-test log',
       'recovery':'https://chatgpt.com/library?file_id=libfile_dcf46a74beb4819180e4ae2d45f98763&account_id=personal',
       'scope':'Legacy archive kept separately. Original interrupted batch files unavailable.',
       'new_version':'0.3.1', 'new_tests_executed':j('tests')['passed'], 'legacy_checks':'30 tests passed during resumption. Both original TES outputs exactly matched the archived JSON.'})
    write(tmp / 'defects.json', [
       {'issue':'amendment table old value stored','treatment':'select named after column and match main body','testedRows':2,'rawRepositoryModified':False},
       {'issue':'duplicate effective contract balance','treatment':'ordered receipt and predecessor chain; duplicate/future/conflicting receipts tested'},
       {'issue':'purchase denominator and repeated construction share','treatment':'explicit exposure basis, cap and evidence'},
       {'issue':'discounting and capital reinvestment','treatment':'separate stage WACCs, no RONIC floor; explicit funding and runoff guards'},
       {'issue':'unknown baseline, costs, working capital or share count','treatment':'return null/HOLD'},
       {'issue':'sector-wide generalization and intrinsic-value forecast accuracy','status':'open: no frozen event-specific outcome panel'},
       {'issue':'vintage restatements and overlap','status':'open: quarter filing dates are not a complete historical vintage ledger'},
       {'issue':'general HTML normalization and identity review','status':'open: only normalized amendment tables validated, manual upstream identity and source review necessary'}
    ])
    stages=[
      ('01-baseline',[('migration.json',tmp/'migration.json'),('legacy_verify.py',base/'legacy_verify.py'),('legacy-results.txt',base/'legacy-results.txt')]),
      ('02-data',files(run,'inventory.json','structure.json')+files(tmp,'data-file-sha256.csv')+files(base,'inputs.json')),
      ('03-design',files(base,'model.mjs','demo.mjs','value.mjs','README.md','DESIGN_AUDIT.html')),
      ('04-math',files(run,'tests.json')+files(base,'tests.mjs','model.mjs','audit.mjs')),
      ('05-cases',files(run,'real.json','amended.json','dated.json','inputs.json','simulation.json','margins.json','prices.json','fullMarginPanel.json')),
      ('06-defects',files(run,'tests.json','amended.json','dated.json','structure.json')+files(tmp,'defects.json')),
      ('07-report',[('HANDARI_Valuation_v031_KO.pdf',pdf),('DESIGN_AUDIT.html',base/'DESIGN_AUDIT.html'),('README.md',base/'README.md')])]
    delivery=[]
    for name, entries in stages:
        z=tmp/(name+'.zip')
        archive(z,entries)
        delivery.append(('stages/'+z.name,z))
    for name in ['model.mjs','demo.mjs','audit.mjs','tests.mjs','value.mjs','replay.mjs',
                 'legacy_verify.py','legacy-results.txt','inputs.json','README.md','DESIGN_AUDIT.html','package_results.py']:
        delivery.append(('lab/valuation-v031/'+name,base/name))
    for p in sorted(run.glob('*.json')):
        delivery.append(('results/'+p.name,p))
    delivery += [('HANDARI_Valuation_v031_KO.pdf',pdf),('data-file-sha256.csv',tmp/'data-file-sha256.csv')]
    checks=tmp/'SHA256SUMS.txt'
    checks.write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+name+'\n' for name,p in delivery))
    archive(dest/'HANDARI_Valuation_v031.zip',delivery+[('SHA256SUMS.txt',checks)])

