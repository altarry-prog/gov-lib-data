"""잠깐 쓰는 시험(병합하지 않음): 수도권 생활이동 한 달치의 칸과 부천이 든 줄 수만 본다(줄은 적지 않는다)."""
import collections, csv, io, re, tempfile, time, urllib.parse, urllib.request, zipfile
UA = {"User-Agent": "Mozilla/5.0 (gov-lib-data)"}
PAGE = "https://data.seoul.go.kr/dataList/OA-22298/F/1/datasetView.do"
b = urllib.request.urlopen(urllib.request.Request(PAGE, headers=UA), timeout=60).read().decode("utf-8", "replace")
i = b.find("function downloadFile")
print(re.sub(r"\s+", " ", b[i:i + 1500]))
f = b.find('id="frmFile"'); print(re.sub(r"\s+", " ", b[f - 200:f + 900]) if f > 0 else re.findall(r"<form[^>]*>", b))
print(sorted(set(re.findall(r"[\w/.:-]*(?:nio_download|bigfile|[dD]ownload\.do)[\w/.?=&-]*", b)))[:20])
for base in ("https://datafile.seoul.go.kr/bigfile/iot/inf/nio_download.do?&useCache=false",):
    for body in ({"infId": "OA-22298", "seq": "202611", "infSeq": "1"}, {"infId": "OA-22298", "seq": "202611", "infSeq": "3"}):
        try:
            t0 = time.time()
            r = urllib.request.urlopen(urllib.request.Request(base, data=urllib.parse.urlencode(body).encode(), headers={**UA, "Referer": PAGE}), timeout=300)
            p = tempfile.NamedTemporaryFile(delete=False)
            n = 0
            while (c := r.read(1 << 20)):
                p.write(c); n += len(c)
            p.close()
            print(body, r.status, r.headers.get("Content-Type"), n, f"{time.time() - t0:.0f}초")
            if zipfile.is_zipfile(p.name):
                z = zipfile.ZipFile(p.name)
                print(len(z.infolist()), [(x.filename, x.file_size) for x in z.infolist()[:4]], sum(x.file_size for x in z.infolist()))
                x = z.infolist()[0]
                with z.open(x) as g:
                    head = g.read(2000)
                enc = "utf-8-sig" if b"\xef\xbb\xbf" == head[:3] else "utf-8"
                try:
                    head.decode(enc, "strict")
                except UnicodeDecodeError as e:
                    enc = enc if e.start > 1990 else "cp949"
                with z.open(x) as g:
                    rd = csv.reader(io.TextIOWrapper(g, enc, errors="replace"))
                    cols = next(rd); print(cols)
                    kinds = [collections.Counter() for _ in cols]; k = 0
                    pre = [collections.Counter() for _ in cols]
                    first = []
                    for row in rd:
                        k += 1
                        if k <= 2: first.append(row)
                        for j, v in enumerate(row[:len(cols)]):
                            pre[j][v[:4]] += 1
                            if len(kinds[j]) < 60: kinds[j][v] += 1
                print("줄", k, first)
                for c, q, pp in zip(cols, kinds, pre): print(c, len(q), list(q)[:14], pp.most_common(12))
                break
            print(open(p.name, "rb").read(300))
        except Exception as e:
            print(body, type(e).__name__, str(e)[:200])
