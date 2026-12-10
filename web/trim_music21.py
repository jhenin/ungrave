"""music21's wheel without the data ungrave never reads, for the web app: the corpus of scores, the audio
search's recordings, the language excerpts and the test data (its Python modules all stay, so every import
works). python trim_music21.py music21-X-py3-none-any.whl OUTDIR -> OUTDIR/<same name> (RECORD rewritten)."""
import base64
import hashlib
import pathlib
import sys
import zipfile

DATA_DIRS = ('music21/corpus/', 'music21/audioSearch/', 'music21/languageExcerpts/', 'music21/test/')


def dropped(name):
    return name.startswith(DATA_DIRS) and not name.endswith('.py')


def trim(src, outdir):
    src = pathlib.Path(src)
    dst = pathlib.Path(outdir) / src.name
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as zout:
        record = None
        rows = []
        for info in zin.infolist():
            if info.filename.endswith('.dist-info/RECORD'):
                record = info.filename
                continue
            if dropped(info.filename):
                continue
            data = zin.read(info)
            zout.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=').decode()
            rows.append(f'{info.filename},sha256={digest},{len(data)}')
        rows.append(f'{record},,')
        zout.writestr(record, '\n'.join(rows) + '\n')
    return dst


if __name__ == '__main__':
    out = trim(sys.argv[1], sys.argv[2])
    print(out, out.stat().st_size)
