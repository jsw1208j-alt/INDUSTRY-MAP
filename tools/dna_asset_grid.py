"""Bounded structural reconstruction of asset table headers.
Only header spans may cover numeric columns. Data amounts must have their own
cells. The ledger replays raw span descriptors, not a guessed flattened table.
"""
def expand(spec):
    if not isinstance(spec,list) or not 3<=len(spec)<=200:
        return None
    cells={}
    for i,row in enumerate(spec):
        if not isinstance(row,list) or len(row)>80: return None
        j=0
        for c in row:
            if not isinstance(c,list) or len(c)!=3 or not isinstance(c[0],str): return None
            text,rs,cs=c
            if type(rs) is not int or type(cs) is not int or not 1<=rs<=200 or not 1<=cs<=80: return None
            while (i,j) in cells: j+=1
            if i+rs>len(spec) or j+cs>80: return None
            for a in range(i,i+rs):
                for b in range(j,j+cs):
                    if (a,b) in cells: return None
                    cells[a,b]=(text,i,j,rs,cs)
            j+=cs
    if not cells:return None
    width=max(j for i,j in cells)+1
    if any((i,j) not in cells for i in range(len(spec)) for j in range(width)): return None
    return [[cells[i,j] for j in range(width)] for i in range(len(spec))]


def normalize(spec,kind,period,scale,mode):
    # Imported lazily: both sides use the same semantic and arithmetic checks.
    from tools.dna_asset_coverage import norm,asset_class,movement,parse_matrix
    grid=expand(spec)
    if grid is None:return None
    options=[]
    # Permit a leading group-label column only when it is a known rollforward
    # parent and its data cells contain no amounts. Keep original span evidence.
    parents={"유형자산의변동에대한조정","사용권자산의변동에대한조정","투자부동산의변동에대한조정"}
    measure={"장부금액합계","순장부금액","순장부가액","순장부금액합계","순장부가액합계"}
    accum={"감가상각누계액","감가상각누계액합계"}
    for n in range(1,min(5,len(grid)-2)+1):
        header,data=grid[:n],grid[n:]
        if any(c[1]<n for row in data for c in row): continue
        # A parent heading row has no amount; do not remove any numeric row.
        # A two-label-column layout can retain a repeated parent rowspan.
        if len(grid[0])>=4 and all(not norm(row[0][0]) for row in header) and all(not norm(row[1][0]) for row in header):
            if all(norm(row[0][0]) in parents|{""} for row in data):
                start=2
            else:
                start=1
        else:
            start=1
        if start==2:
            data=[row for row in data if not (norm(row[0][0]) in parents and all(not norm(c[0]) for c in row[1:]))]
        if not data:continue
        if any(c[3]!=1 or c[4]!=1 for row in data for c in row[start:]): continue
        if any(row[start-1][3]!=1 or row[start-1][4]!=1 for row in data):continue
        def path(j):
            out=[]
            for row in header:
                s=norm(row[j][0])
                if s and (not out or out[-1]!=s):out.append(s)
            return out
        # Column-oriented class matrices. Each class must have exactly one
        # selected measure (explicit net subtotal or explicit depreciation
        # accumulation). Never add gross carrying amount and accumulated amount.
        for target in ("net","accum"):
            if mode not in (None,target):continue
            sel=[]; classes=[]; bad=False
            for j in range(start,len(grid[0])):
                names=path(j)
                cs=[x for x in names if asset_class(x,kind) is not None]
                if not cs:continue
                c=cs[-1]; leaf=names[-1]
                if len(set(cs))>1 and not (asset_class(c,kind)=="total" and all(asset_class(x,kind)=="total" for x in cs)):
                    bad=True;break
                selected=leaf in (measure if target=="net" else accum)
                if target=="net" and asset_class(c,kind)=="total" and leaf==c: selected=True
                if n==1 and leaf==c and mode in (None,target):selected=True
                if not selected:continue
                if c in classes:bad=True;break
                classes.append(c);sel.append(j)
            if bad or not sel or asset_class(classes[-1],kind)!="total":continue
            # Every named class in a hierarchical header must have a selected
            # amount column; excluding one class by skipping a measure is unsafe.
            observed={x for j in range(start,len(grid[0])) for x in path(j) if asset_class(x,kind) not in (None,"total")}
            if observed!=set(classes[:-1]):continue
            rows=[["구분",*classes]]+[[row[start-1][0],*[row[j][0] for j in sel]] for row in data]
            parsed=parse_matrix(rows,kind,period,scale,target)
            if parsed:options.append((rows,target,parsed))
        # Row-oriented grouped header: all movement leaves must be explicit.
        leaves=[path(j)[-1] if path(j) else "" for j in range(start,len(grid[0]))]
        if all(movement(x) is not None for x in leaves):
            rows=[["구분",*leaves]]+[[c[0] for c in row[start-1:]] for row in data]
            parsed=parse_matrix(rows,kind,period,scale,mode)
            if parsed:options.append((rows,mode,parsed))
    # Ambiguous competing semantic readings are held, not picked by closeness.
    unique=[]
    for x in options:
        if x[2] not in [y[2] for y in unique]:unique.append(x)
    if len(unique)!=1:return None
    rows,target,parsed=unique[0]
    return {"rows":rows,"mode":target,**parsed}
