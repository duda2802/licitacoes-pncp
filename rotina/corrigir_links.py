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


def _origens(fn):
    """linkSistemaOrigem por chave, do download do dia (dados/<data>/contratacoes.json)."""
    import json, pathlib
    m = re.search(r"(\d{4}-\d{2}-\d{2})", pathlib.Path(fn).name)
    arq = pathlib.Path(__file__).resolve().parent.parent / "dados" / (m[1] if m else "") / "contratacoes.json"
    out = {}
    if m and arq.exists():
        for c in json.load(open(arq)):
            k = chave_ctl(c.get("numeroControlePNCP"))
            if k:
                out[k] = c.get("linkSistemaOrigem") or ""
    return out


def _origem_api(k):
    import json, urllib.request
    u = f"https://pncp.gov.br/api/consulta/v1/orgaos/{k[0]}/compras/{k[1]}/{k[2]}"
    for _ in range(3):
        try:
            return json.load(urllib.request.urlopen(u, timeout=60)).get("linkSistemaOrigem") or ""
        except Exception:
            pass
    return ""


def religar(ws, origens):
    """Refaz todos os links da aba a partir do nº de controle PNCP."""
    h = [str(c.value or "") for c in ws[1]]
    ic = next((i for i, x in enumerate(h) if "controle" in x.lower()), None)
    if ic is None:
        for row in ws.iter_rows():
            for c in row:
                if c.hyperlink is not None:
                    c.hyperlink.ref = c.coordinate
        return
    ie = h.index("Edital PNCP") if "Edital PNCP" in h else None
    io = h.index("Sistema de origem") if "Sistema de origem" in h else None
    urls = lambda c: isinstance(c.value, str) and c.value.startswith(("http", "www."))
    # linhas-lixo: sem dado nenhum além de URLs soltas
    lixo = [row[0].row for row in ws.iter_rows(min_row=2)
            if not any(c.value not in (None, "") and not urls(c) for c in row)
            and any(urls(c) for c in row)]
    for r in reversed(lixo):
        ws.delete_rows(r)
    for row in ws.iter_rows():
        for c in row:
            c.hyperlink = None
    ws._hyperlinks = []
    fonte_link = None
    for row in ws.iter_rows(min_row=2):
        k = chave_ctl(row[ic].value)
        if not k:  # linha de nota: limpa URLs soltas
            for c in row:
                if urls(c):
                    c.value = None
            continue
        if ie is not None:
            c = row[ie]
            c.value = "abrir"
            c.hyperlink = Hyperlink(ref=c.coordinate, target=f"https://pncp.gov.br/app/editais/{k[0]}/{k[1]}/{k[2]}")
        if io is not None:
            o = origens[k] if k in origens else _origem_api(k)
            c = row[io]
            if o:
                o = o if o.startswith("http") else "https://" + o
                c.value = "abrir"
                c.hyperlink = Hyperlink(ref=c.coordinate, target=o)
            else:
                c.value = None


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
    st = z.read("xl/styles.xml").decode()
    bloco = lambda t: re.search(r"<%s\b.*?</%s>" % (t, t), st, re.S)[0]
    nfont = len(re.findall(r"<font\b", bloco("fonts")))
    nfill = len(re.findall(r"<fill\b", bloco("fills")))
    for i, xf in enumerate(re.findall(r"<xf [^>]*>", bloco("cellXfs"))):
        f, fl = re.search(r'fontId="(\d+)"', xf), re.search(r'fillId="(\d+)"', xf)
        if f and int(f[1]) >= nfont or fl and int(fl[1]) >= nfill:
            erros.append(f"estilo {i} aponta para fonte/preenchimento inexistente")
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
    # entradas da tabela de estilos que apontam para fonte/preenchimento inexistente
    for st in wb._cell_styles:
        if st.fontId >= len(wb._fonts):
            st.fontId = 0
        if st.fillId >= len(wb._fills):
            st.fillId = 0
    origens = _origens(fn)
    for ws in wb.worksheets:
        religar(ws, origens)
    wb.save(fn)
    return problemas(fn)


if __name__ == "__main__":
    ruim = False
    for fn in sys.argv[1:]:
        e = corrigir(fn)
        print(("ERRO " if e else "ok   ") + fn, *e[:5])
        ruim |= bool(e)
    sys.exit(1 if ruim else 0)
