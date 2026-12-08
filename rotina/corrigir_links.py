"""Corrige planilhas editadas à mão com insert_rows/delete_rows: o openpyxl não
move os hiperlinks junto com as linhas. Religa os links de cada linha pelo
nº de controle PNCP e valida o arquivo.
Uso: python3 rotina/corrigir_links.py arquivo.xlsx [...]"""
import collections, re, sys, zipfile
from openpyxl.worksheet.hyperlink import Hyperlink
import openpyxl

RE_CTL = re.compile(r"(\d{14})-\d-0*(\d+)/(\d{4})")
RE_URL = re.compile(r"pncp\.gov\.br/app/editais/(\d{14})/(\d{4})/(\d+)")


def chave_ctl(v):
    m = RE_CTL.search(str(v or ""))
    return m and (m[1], m[3], m[2])


def chave_url(u):
    m = RE_URL.search(u or "")
    return m and (m[1], m[2], m[3])


def religar(ws):
    h = [c.value for c in ws[1]]
    ic = next((i for i, x in enumerate(h) if x and "controle" in str(x).lower()), None)
    # links por linha, agrupados pela chave do link do PNCP
    por_chave, cols = {}, set()
    for row in ws.iter_rows(min_row=2):
        links = {c.column: c.hyperlink.target for c in row if c.hyperlink is not None and c.hyperlink.target}
        cols |= set(links)
        k = next((chave_url(u) for u in links.values() if chave_url(u)), None)
        if k:
            por_chave.setdefault(k, links)
    if ic is not None:
        for row in ws.iter_rows(min_row=2):
            k = chave_ctl(row[ic].value)
            if not k:
                continue
            links = por_chave.get(k)
            if links is None:
                links = {c: u for c, u in
                         {col: row[col - 1].hyperlink and row[col - 1].hyperlink.target for col in cols}.items() if u}
            for col in cols:
                c = row[col - 1]
                c.hyperlink = None
                if col in links:
                    c.hyperlink = Hyperlink(ref=c.coordinate, target=links[col])
    for row in ws.iter_rows():
        for c in row:
            if c.hyperlink is not None:
                c.hyperlink.ref = c.coordinate


def problemas(fn):
    z, erros = zipfile.ZipFile(fn), []
    for n in z.namelist():
        if not re.match(r"xl/worksheets/sheet\d+\.xml$", n):
            continue
        s = z.read(n).decode()
        cells = set(re.findall(r'<c r="([A-Z]+\d+)"', s))
        hl = re.findall(r'<hyperlink [^>]*ref="([A-Z]+\d+)"', s)
        dup = [k for k, v in collections.Counter(hl).items() if v > 1]
        fora = [x for x in hl if x not in cells]
        if dup or fora:
            erros.append(f"{n}: links duplicados {dup[:5]} sem célula {fora[:5]}")
    wb = openpyxl.load_workbook(fn)
    for ws in wb.worksheets:
        h = [c.value for c in ws[1]]
        ic = next((i for i, x in enumerate(h) if x and "controle" in str(x).lower()), None)
        if ic is None:
            continue
        for row in ws.iter_rows(min_row=2):
            k = chave_ctl(row[ic].value)
            for c in row:
                kk = c.hyperlink is not None and chave_url(c.hyperlink.target)
                if k and kk and kk != k:
                    erros.append(f"{ws.title} linha {c.row}: link de outro edital")
    return erros


def corrigir(fn):
    wb = openpyxl.load_workbook(fn)
    for ws in wb.worksheets:
        religar(ws)
    wb.save(fn)
    return problemas(fn)


if __name__ == "__main__":
    ruim = False
    for fn in sys.argv[1:]:
        e = corrigir(fn)
        print(("ERRO " if e else "ok   ") + fn, *e[:5])
        ruim |= bool(e)
    sys.exit(1 if ruim else 0)
