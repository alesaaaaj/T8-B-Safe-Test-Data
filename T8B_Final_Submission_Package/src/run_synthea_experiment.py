#!/usr/bin/env python3
"""
T8-B experiment runner for the official Synthea CSV sample.
Place the extracted Synthea CSV files (patients.csv, conditions.csv, encounters.csv,
observations.csv, medications.csv, etc.) in ./data/synthea_csv/ and run:
    python src/run_synthea_experiment.py

Only Python standard-library modules are required.
The script does not create a new database: it uses the existing Synthea CSV tables
as the source dataset and loads them into temporary SQLite databases for query tests.
"""
from pathlib import Path
import csv, sqlite3, hashlib, random, json, shutil, datetime, re, sys

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"data"/"synthea_csv"
# Accept both extraction layouts: files directly in synthea_csv/ or inside synthea_csv/csv/.
if not (DATA/"patients.csv").exists() and (DATA/"csv"/"patients.csv").exists():
    DATA=DATA/"csv"
OUT=ROOT/"outputs"
OUT.mkdir(exist_ok=True)
random.seed(2026)

def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))

def write_csv(path, rows, fields):
    with open(path,"w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore")
        w.writeheader(); w.writerows(rows)

def norm(s): return (s or "").strip()
def age_from_birthdate(value, ref_year=2020):
    try: return max(0, ref_year-int(value[:4]))
    except Exception: return None

def bucket_age(age):
    if age is None: return "unknown"
    lo=(age//5)*5
    return f"{lo}-{lo+4}"

def clone(rows): return [dict(r) for r in rows]

def transformations(rows, fields):
    out={}
    direct=[c for c in ["SSN","DRIVERS","PASSPORT","FIRST","LAST","MAIDEN","PREFIX","SUFFIX","ADDRESS"] if c in fields]
    # Masking: remove direct identifiers, keep row IDs and quasi-identifiers.
    m=clone(rows)
    for i,r in enumerate(m,1):
        for c in direct:
            r[c]="MASKED"
    out["masking"]=m

    # Pseudonymisation: stable keyed hashes for direct identifiers; ID remains unchanged
    # so foreign-key relationships to encounters/conditions remain intact.
    p=clone(rows)
    for r in p:
        for c in direct:
            if norm(r.get(c)):
                r[c]="P_"+hashlib.sha256(("T8B-demo-secret|"+norm(r[c])).encode()).hexdigest()[:16]
    out["pseudonymisation"]=p

    # Generalisation: replace exact birth date with year, reduce ZIP to prefix,
    # and coarsen city/address. Names are masked as direct identifiers.
    g=clone(rows)
    for r in g:
        if "BIRTHDATE" in fields and norm(r.get("BIRTHDATE")):
            r["BIRTHDATE"]=r["BIRTHDATE"][:4]+"-01-01"
        if "ZIP" in fields and norm(r.get("ZIP")):
            z=norm(r["ZIP"])
            r["ZIP"]=z[:2]+"**" if len(z)>=2 else "**"
        for c in ["CITY","COUNTY","ADDRESS","FIRST","LAST","MAIDEN","SSN","DRIVERS","PASSPORT"]:
            if c in fields and norm(r.get(c)): r[c]="GENERALIZED"
    out["generalisation"]=g

    # Synthetic replacement: preserve ID and table-linkage key, replace direct identifiers
    # and demographic quasi-identifiers with newly sampled synthetic values from observed domains.
    s=clone(rows)
    domains={}
    for c in fields:
        vals=[norm(r.get(c)) for r in rows if norm(r.get(c))]
        if vals: domains[c]=list(dict.fromkeys(vals))
    for i,r in enumerate(s):
        for c in direct:
            if c in fields:
                r[c]=f"SYNTH_{i+1:06d}" if c not in ("ADDRESS",) else "Synthetic address"
        for c in ["GENDER","RACE","ETHNICITY","MARITAL","CITY","STATE","COUNTY","ZIP"]:
            if c in fields and domains.get(c):
                r[c]=random.choice(domains[c])
        if "BIRTHDATE" in fields:
            # Preserve a valid date-like format while replacing the exact date.
            year=age_year(r.get("BIRTHDATE"))
            if year: r["BIRTHDATE"]=f"{year}-01-01"
    out["synthetic_replacement"]=s
    return out

def age_year(birth):
    try: return int(birth[:4])
    except Exception: return None

def qi_key(r, fields):
    age=age_from_birthdate(r.get("BIRTHDATE"))
    ageband=bucket_age(age)
    gender=norm(r.get("GENDER"))
    z=norm(r.get("ZIP"))
    zprefix=z[:2] if z else "unknown"
    return (ageband,gender,zprefix)

def privacy_metrics(rows, fields):
    counts={}
    for r in rows:
        k=qi_key(r,fields); counts[k]=counts.get(k,0)+1
    sizes=[counts[qi_key(r,fields)] for r in rows]
    return {
      "k_min":min(sizes) if sizes else 0,
      "unique_records_percent":round(100*sum(x==1 for x in sizes)/len(sizes),2) if sizes else 0,
      "records_in_k_ge_2_groups_percent":round(100*sum(x>=2 for x in sizes)/len(sizes),2) if sizes else 0
    }

def sql_literal_table(con, name, rows, fields):
    cols=", ".join('"'+c.replace('"','""')+'" TEXT' for c in fields)
    con.execute(f'CREATE TABLE "{name}" ({cols})')
    if rows:
        marks=",".join(["?"]*len(fields))
        colnames=",".join('"'+c.replace('"','""')+'"' for c in fields)
        con.executemany(f'INSERT INTO "{name}" ({colnames}) VALUES ({marks})',
          [[r.get(c,"") for c in fields] for r in rows])

def query_workload(con, fields, table_names):
    # 20 fixed, schema-adaptive analytical queries. Each query is run consistently
    # against original and transformed patient tables.
    f=set(fields); qs=[]
    def add(label, sql): qs.append((label,sql))
    add("Q01_patient_count",'SELECT COUNT(*) FROM patients')
    for i,c in enumerate(["GENDER","RACE","ETHNICITY","MARITAL","CITY","STATE","COUNTY"],2):
        if c in f:
            add(f"Q{i:02d}_{c.lower()}_distinct",f'SELECT COUNT(DISTINCT "{c}") FROM patients')
        else: add(f"Q{i:02d}_{c.lower()}_distinct",'SELECT COUNT(*) FROM patients')
    if "BIRTHDATE" in f:
        add("Q09_birth_year_groups",'SELECT COUNT(DISTINCT substr("BIRTHDATE",1,4)) FROM patients')
    else: add("Q09_birth_year_groups",'SELECT COUNT(*) FROM patients')
    if "ZIP" in f: add("Q10_zip_distinct",'SELECT COUNT(DISTINCT "ZIP") FROM patients')
    else: add("Q10_zip_distinct",'SELECT COUNT(*) FROM patients')
    for i,c in enumerate(["SSN","DRIVERS","PASSPORT","FIRST","LAST","ADDRESS"],11):
        if c in f:
            add(f"Q{i:02d}_{c.lower()}_nonempty",f'SELECT COUNT(*) FROM patients WHERE "{c}" IS NOT NULL AND "{c}" != ""')
        else: add(f"Q{i:02d}_{c.lower()}_nonempty",'SELECT COUNT(*) FROM patients')
    add("Q17_patient_id_distinct",'SELECT COUNT(DISTINCT "ID") FROM patients')
    add("Q18_patient_id_nonempty",'SELECT COUNT(*) FROM patients WHERE "ID" IS NOT NULL AND "ID" != ""')
    add("Q19_gender_count_f", 'SELECT COUNT(*) FROM patients WHERE "GENDER" = "F"' if "GENDER" in f else 'SELECT COUNT(*) FROM patients')
    add("Q20_gender_count_m", 'SELECT COUNT(*) FROM patients WHERE "GENDER" = "M"' if "GENDER" in f else 'SELECT COUNT(*) FROM patients')
    out={}
    for label,sql in qs[:20]:
        try:
            v=con.execute(sql).fetchone()[0]
            out[label]=float(v or 0)
        except Exception:
            out[label]=0.0
    return out, qs[:20]

def application_checks(rows, fields, original_count):
    checks={}
    checks["patient_row_count_preserved"]=len(rows)==original_count
    if "ID" in fields:
        ids=[r.get("ID","") for r in rows]
        checks["patient_ids_unique"]=len(ids)==len(set(ids))
        checks["patient_ids_nonempty"]=all(ids)
    if "GENDER" in fields:
        checks["gender_values_nonempty"]=all(norm(r.get("GENDER")) for r in rows)
    if "BIRTHDATE" in fields:
        checks["birthdate_format_preserved"]=all(not norm(r.get("BIRTHDATE")) or bool(re.match(r"^\d{4}-\d{2}-\d{2}$",r["BIRTHDATE"])) for r in rows)
    return {"passed":sum(checks.values()),"total":len(checks),
            "pass_rate_percent":round(100*sum(checks.values())/len(checks),2) if checks else 0,
            "checks":checks}

def main():
    patient_file=DATA/"patients.csv"
    if not patient_file.exists():
        print("ERROR: patients.csv not found.")
        print(f"Download the official Synthea CSV sample and extract all CSVs into: {DATA}")
        sys.exit(2)
    original=read_csv(patient_file)
    if not original: raise SystemExit("patients.csv is empty")
    fields=list(original[0].keys())
    copies=transformations(original,fields)
    copies["original"]=original
    # Load original related tables as available; preserve them as supporting relational tables.
    related={}
    for name in ["encounters","conditions","observations","medications","procedures","allergies","careplans","immunizations"]:
        p=DATA/f"{name}.csv"
        if p.exists(): related[name]=read_csv(p)
    base_con=sqlite3.connect(":memory:")
    sql_literal_table(base_con,"patients",original,fields)
    for name,rows in related.items():
        if rows: sql_literal_table(base_con,name,rows,list(rows[0].keys()))
    base_queries,query_defs=query_workload(base_con,fields,related.keys())
    report={"dataset":"Synthea CSV sample","patient_rows":len(original),"related_tables":list(related.keys()),
            "quasi_identifiers":["5-year age band derived from BIRTHDATE","GENDER","first two characters of ZIP"],
            "techniques":{},"query_count":len(query_defs),"queries":[q[0] for q in query_defs]}
    for name,rows in copies.items():
        c=sqlite3.connect(":memory:")
        sql_literal_table(c,"patients",rows,fields)
        for tn,tr in related.items():
            if tr: sql_literal_table(c,tn,tr,list(tr[0].keys()))
        vals,_=query_workload(c,fields,related.keys())
        errs=[]
        for key in base_queries:
            b=base_queries[key]; v=vals[key]
            errs.append(0 if b==0 and v==0 else (1 if b==0 else abs(v-b)/abs(b)))
        report["techniques"][name]={
          **privacy_metrics(rows,fields),
          "mean_relative_query_error_percent":round(100*sum(errs)/len(errs),2),
          "application_tests":application_checks(rows,fields,len(original)),
          "query_results":vals
        }
        if name!="original":
            write_csv(OUT/f"patients_{name}.csv",rows,fields)
        c.close()
    (OUT/"results.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    # Export a query-result comparison table.
    with open(OUT/"query_comparison.csv","w",newline="",encoding="utf-8") as f:
        w=csv.writer(f); w.writerow(["query"]+list(report["techniques"].keys()))
        for q in report["queries"]:
            w.writerow([q]+[report["techniques"][t]["query_results"].get(q,"") for t in report["techniques"]])
    print(json.dumps(report,indent=2))
if __name__=="__main__": main()
