"""Read-only Stage-2 archive cross-check and deterministic verifier controls."""
from dataclasses import replace
from hashlib import sha256,file_digest
from io import BytesIO
from pathlib import Path
import json,sys,tarfile
from zipfile import ZipFile
from exact_unit import *

p=Path(sys.argv[1]); records=json.loads((p/'prior_cases.json').read_text())
seen={}; archive_hashes={}; verified=[]
for k in ('celltrion','hl','missing'):
    for r in records[k]:
        if r['status']!='FACTS_REPLAYED_RESEARCH':
            continue
        if r['receipt'] not in seen:
            fn=p/'bundles'/r['source_asset']
            if fn not in archive_hashes:
                with fn.open('rb') as f: archive_hashes[fn]=file_digest(f,'sha256').hexdigest()
            assert archive_hashes[fn]==r['source_asset_sha256']
            with tarfile.open(fn) as tf:
                source=tf.extractfile(r['source_zip_path']).read()
            assert sha256(source).hexdigest()==r['sha256']
            with ZipFile(BytesIO(source)) as z:
                seen[r['receipt']]=z.read(r['instance_name'])
            for f in r['observations']:
                if f['fact'] not in ('REVENUE','OPERATING_PROFIT') or not supports(f['concept_qname']):
                    continue
                pin=FactPin(r['instance_sha256'],r['corp_code'],f['period_start'],f['period_end'],f['scope'],f['concept_qname'],f['context_id'],f['unit_id'],f['decimals'],f['value_won'])
                vr=verify_monetary_fact(seen[r['receipt']],pin)
                verified.append([r['receipt'],f['fact'],f['scope'],str(vr.decimal_amount)])
assert len(verified)==24 and len(seen)==6
sample=b'''<xbrl xmlns="http://www.xbrl.org/2003/instance"
  xmlns:ifrs="http://xbrl.ifrs.org/taxonomy/2019-03-27/ifrs-full"
  xmlns:iso="http://www.xbrl.org/2003/iso4217"
  xmlns:dim="http://xbrl.org/2006/xbrldi"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <context id="c"><entity><identifier scheme="http://dart.fss.or.kr/ifrs/CIK">00413046</identifier></entity>
  <period><startDate>2019-01-01</startDate><endDate>2019-12-31</endDate></period>
  <scenario><dim:explicitMember dimension="ifrs:ConsolidatedAndSeparateFinancialStatementsAxis">ifrs:ConsolidatedMember</dim:explicitMember></scenario>
  </context>
  <unit id="u"><measure>iso:KRW</measure></unit>
  <ifrs:Revenue contextRef="c" unitRef="u" decimals="-3">1000</ifrs:Revenue>
</xbrl>'''
pin=FactPin('', '00413046','2019-01-01','2019-12-31','CONSOLIDATED','{http://xbrl.ifrs.org/taxonomy/2019-03-27/ifrs-full}Revenue','c','u','-3',1000)
cases=[]
def check(label, fixture, expect, p=pin, repin=True):
    try:
        result=verify_monetary_fact(fixture,replace(p,instance_sha256=sha256(fixture).hexdigest()) if repin else p)
        got='PASS' if result.decimal_amount==p.amount_won else 'WRONG_VALUE'
    except EvidenceRejected as e:
        got=e.code
    assert expect==got,(label,expect,got)
    cases.append({"test":label,"expected":expect,"observed":got})

def edit(a,b):return sample.replace(a,b)
check("base_exact_KRW_precision_minus3_not_scaled",sample,'PASS')
check("in_scope_namespace_alias_is_same_currency",edit(b'<measure>iso:KRW</measure>',b'<measure xmlns:isoWon="http://www.xbrl.org/2003/iso4217">isoWon:KRW</measure>'),'PASS')
check("legitimate_elsewhere_shadow_not_scope_of_intended_measure",edit(b'</xbrl>',b'<unit xmlns:iso="urn:not-iso" id="irrelevant"><measure>iso:KRW</measure></unit></xbrl>'),'PASS')
check("scoped_shadow_at_target_measure",edit(b'<measure>',b'<measure xmlns:iso="urn:not-iso">'),'UNIT_NOT_EXACT_ISO_KRW')
check("scoped_shadow_at_target_unit",edit(b'<unit id="u">',b'<unit id="u" xmlns:iso="urn:not-iso">'),'UNIT_NOT_EXACT_ISO_KRW')
check("prefix_only_in_sibling",edit(b'xmlns:iso="http://www.xbrl.org/2003/iso4217"',b'').replace(b'</xbrl>', b'<unit id="t"><measure xmlns:iso="http://www.xbrl.org/2003/iso4217">iso:KRW</measure></unit></xbrl>'),'UNBOUND_QNAME')
check("fake_ISO_URI_at_root",edit(b'http://www.xbrl.org/2003/iso4217',b'http://www.xbrl.org/2003/iso4217/'),'UNIT_NOT_EXACT_ISO_KRW')
for value in (b'USD',b'KOR',b'krw',b'WON',b'MILLIONKRW'):
    check("wrong_currency_"+value.decode(),edit(b'iso:KRW',b'iso:'+value),'UNIT_NOT_EXACT_ISO_KRW')
check("bare_measure_KRW",edit(b'iso:KRW',b'KRW'),'UNSUPPORTED_LEXICAL_QNAME')
check("measure_expression",edit(b'iso:KRW',b'iso:KRW/iso:KRW'),'UNSUPPORTED_LEXICAL_QNAME')
check("multiple_measure_instead_of_single",edit(b'</measure></unit>',b'</measure><measure>iso:KRW</measure></unit>'),'UNIT_NOT_SINGLE_MEASURE')
check("common_divisor_not_currency",edit(b'<measure>iso:KRW</measure>',b'<divide><unitNumerator><measure>iso:KRW</measure></unitNumerator><unitDenominator><measure>iso:KRW</measure></unitDenominator></divide>'),'UNIT_NOT_SINGLE_MEASURE')
check("measure_scale_attribute",edit(b'<measure>',b'<measure scale="3">'),'UNIT_NOT_SINGLE_MEASURE')
check("impostor_measure_element",edit(b'<measure>',b'<measure xmlns="urn:foo">'),'UNIT_NOT_SINGLE_MEASURE')
check("duplicate_unit_ids",edit(b'</unit>',b'</unit><unit id="u"><measure>iso:KRW</measure></unit>'),'UNIT_MISSING_OR_DUPLICATE')
check("unitRef_id_not_equivalent_to_same_currency",edit(b'</unit>',b'</unit><unit id="v"><measure>iso:KRW</measure></unit>').replace(b'unitRef="u"',b'unitRef="v"'),'UNIT_REFERENCE_MISMATCH')
check("account_alias_is_not_same_concept",edit(b'ifrs:Revenue',b'ifrs:RevenueFromContractsWithCustomers'),'FACT_MISSING_OR_DUPLICATE')
check("source_bytes_changed_while_pin_same",sample+b'\n','INSTANCE_HASH_MISMATCH',replace(pin,instance_sha256=sha256(sample).hexdigest()),False)
check("value_mismatch",sample,'VALUE_MISMATCH',replace(pin,amount_won=1000000))
check("decimals_mismatch",sample,'DECIMALS_MISMATCH',replace(pin,decimals='0'))
check("non_XML_xbrl_period_syntax",edit(b'2019-01-01',b'2019-01-01T00:00:00'),'PERIOD_MISMATCH')
check("comparative_vs_current_pin",sample,'PERIOD_MISMATCH',replace(pin,start='2018-01-01',end='2018-12-31'))
check("corporation_mismatch",sample,'ENTITY_MISMATCH',replace(pin,entity='00413045'))
check("consolidated_vs_separate",sample,'SCOPE_MISMATCH',replace(pin,scope='SEPARATE'))
check("taxonomy_shadow_at_scope_dimension",edit(b'<dim:explicitMember ',b'<dim:explicitMember xmlns:ifrs="urn:other" '),'SCOPE_MISMATCH')
check("typed_member",edit(b'dim:explicitMember',b'dim:typedMember'),'SCOPE_OUT_OF_SCOPE')
check("concept_namespace_invalid_pin",sample,'ACCOUNT_OUT_OF_SCOPE',replace(pin,concept='{urn:other}Revenue'))
check("fact_duplicate_same_amount_still_ambiguous",edit(b'</xbrl>',b'<ifrs:Revenue contextRef="c" unitRef="u" decimals="-3">1000</ifrs:Revenue></xbrl>'),'FACT_MISSING_OR_DUPLICATE')
check("nil_true",edit(b'decimals="-3"',b'decimals="-3" xsi:nil="true"'),'NIL_OR_UNSUPPORTED_FACT')
check("nil_false_out_of_bounded_domain",edit(b'decimals="-3"',b'decimals="-3" xsi:nil="false"'),'NIL_OR_UNSUPPORTED_FACT')
check("iXBRL_scale_is_not_a_plain_XBRL_attribute",edit(b'decimals="-3"',b'decimals="-3" scale="3"'),'NIL_OR_UNSUPPORTED_FACT')
check("precision_only_not_decimals",edit(b'decimals="-3"',b'precision="3"'),'NIL_OR_UNSUPPORTED_FACT')
check("fractional_won_not_rounded",edit(b'>1000</',b'>1000.5</'),'FRACTIONAL_WON_OUT_OF_SCOPE')
check("mathematically_integral_decimal_won",edit(b'>1000</',b'>1000.00</'),'PASS')
check("exact_negative_integral_won",edit(b'>1000</',b'>-1000.000</'),'PASS',replace(pin,amount_won=-1000))
check("signed_int64_min",edit(b'>1000</',b'>-9223372036854775808</'),'PASS',replace(pin,amount_won=MIN_I64))
check("signed_int64_max",edit(b'>1000</',b'>9223372036854775807</'),'PASS',replace(pin,amount_won=MAX_I64))
check("signed_int64_overflow",edit(b'>1000</',b'>9223372036854775808</'),'INT64_OVERFLOW')
for v in (b'1e3',b'1,000',b'NaN',b'Infinity','１000'.encode()):
    check("unsupported_lexical_"+v.decode(),edit(b'>1000</',b'>'+v+b'</'),'NONCANONICAL_NUMERIC_SYNTAX')
report={'approval':False,'policy':POLICY,'parsed_real_distinct_receipts':len(seen),'real_facts':verified,'controls':cases,'real_fact_pass':len(verified),'control_pass':len(cases),'notes':'Positive and negative controls with mutated XML receive new instance hashes only to test lexical/semantic checks. Production trust requires checking manifest-pinned source and provenance upstream. No full XBRL validation, effective date or legal rights implied.'}
print(json.dumps(report,ensure_ascii=False,indent=2))
