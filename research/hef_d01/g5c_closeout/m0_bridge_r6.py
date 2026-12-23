"""Experiment applies to current registered company/period pairs only, in-memory."""
def install(con):
    con.execute("""CREATE TABLE r6_enrolled(corp VARCHAR,period VARCHAR,PRIMARY KEY(corp,period));
    CREATE TABLE r6_decision(corp VARCHAR,period VARCHAR,cut VARCHAR,head VARCHAR,head_day VARCHAR,
     status VARCHAR,nkeys INTEGER,approval BOOLEAN NOT NULL CHECK(NOT approval),PRIMARY KEY(corp,period,cut));
    CREATE TABLE r6_cells(corp VARCHAR,period VARCHAR,cut VARCHAR,scope VARCHAR,item VARCHAR,kind VARCHAR,
     currency VARCHAR,unit VARCHAR,value BIGINT NOT NULL,source VARCHAR NOT NULL,rcept VARCHAR NOT NULL,
     source_day VARCHAR NOT NULL,reference VARCHAR NOT NULL,
     PRIMARY KEY(corp,period,cut,scope,item,kind,currency,unit));""")
    con.execute("""CREATE OR REPLACE MACRO value_asof(t) AS TABLE
    WITH matched AS (
      SELECT p.corp AS corp_key,p.period AS period_end,p.scope,p.item AS item_std,p.kind AS value_kind,p.currency,p.unit,
      p.source_day AS available_at,p.value,'OK' AS status,list(f.grade) AS grades,[p.rcept] AS rcepts,[p.source] AS sources,
      min(d.head_day) AS latest_filed,p.cut
      FROM r6_decision d JOIN r6_cells p USING(corp,period,cut)
      JOIN r6_enrolled en ON en.corp=p.corp AND en.period=p.period
      JOIN fact_version f ON f.corp_key=p.corp AND f.corp_code=p.corp AND f.period_end=p.period
       AND f.scope=p.scope AND f.item_std=p.item AND f.value_kind=p.kind AND f.currency=p.currency
       AND f.unit=p.unit AND f.value=p.value AND f.source=p.source AND f.rcept_no=p.rcept
       AND f.source_ref=p.reference AND f.available_at=p.source_day AND f.published_at=p.source_day
       AND f.pit_eligible IS TRUE AND f.currency_basis='xbrl.iso4217.explicit' AND f.use_restriction='G5C_R3_CANDIDATE_ONLY'
      WHERE regexp_full_match(CAST(t AS VARCHAR),'[0-9]{4}-[0-9]{2}-[0-9]{2}') AND try_cast(t AS DATE) IS NOT NULL
       AND try_cast(d.head_day AS DATE) IS NOT NULL AND try_cast(p.source_day AS DATE) IS NOT NULL
       AND d.cut=CAST(t AS VARCHAR) AND NOT d.approval AND d.status='RESEARCH_VALUE' AND d.head_day<d.cut AND p.source_day<d.cut
       AND EXISTS (SELECT 1 FROM filing h WHERE h.corp_code=d.corp AND h.period_end=d.period
                   AND h.rcept_no=d.head AND h.filed_date=d.head_day AND h.publication_verified)
       AND EXISTS (SELECT 1 FROM filing h WHERE h.corp_code=p.corp AND h.period_end=p.period
                   AND h.rcept_no=p.rcept AND h.filed_date=p.source_day AND h.publication_verified)
      GROUP BY ALL HAVING count(*)=1
    ), ok AS (
       SELECT x.corp_key,x.period_end FROM matched x JOIN r6_decision d ON d.corp=x.corp_key AND d.period=x.period_end AND d.cut=x.cut
       GROUP BY x.corp_key,x.period_end HAVING count(*)=max(d.nkeys) AND max(d.nkeys)>0
    )
    SELECT f.* FROM r3_legacy_asof(t) f
     WHERE NOT EXISTS (SELECT 1 FROM r6_enrolled g WHERE g.corp=f.corp_key AND g.period=f.period_end)
      AND NOT EXISTS (SELECT 1 FROM r6_decision g WHERE g.corp=f.corp_key AND g.period=f.period_end AND g.cut=CAST(t AS VARCHAR))
      AND NOT EXISTS (SELECT 1 FROM r6_cells g WHERE g.corp=f.corp_key AND g.period=f.period_end AND g.cut=CAST(t AS VARCHAR))
      AND coalesce(regexp_full_match(CAST(t AS VARCHAR),'[0-9]{4}-[0-9]{2}-[0-9]{2}') AND try_cast(t AS DATE) IS NOT NULL,FALSE)
    UNION ALL
    SELECT x.* EXCLUDE(cut) FROM matched x JOIN ok USING(corp_key,period_end)""")
