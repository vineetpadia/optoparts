"""Produce resumable per-page OCR and layout text for the 13 scanned OptoSigma PDFs."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import subprocess as sp

root = Path(__file__).resolve().parents[1]
cache = root / '.cache'
local = cache / 'ocr/usr'
env = dict(os.environ, OMP_THREAD_LIMIT='1')
if (local / 'bin/tesseract').exists():
    env.update(PATH=f"{local}/bin:{env['PATH']}", LD_LIBRARY_PATH=str(local / 'lib/x86_64-linux-gnu'),
               TESSDATA_PREFIX=str(local / 'share/tesseract-ocr/5/tessdata'))


def page(job):
    pdf, i, out = job
    if not out.exists():
        image = sp.check_output(['pdftoppm', '-singlefile', '-f', str(i), '-l', str(i), '-gray', '-r', '220', pdf])
        result = sp.run(['tesseract', 'stdin', 'stdout', '-l', 'eng', '--psm', '6', '--dpi', '220',
                         '-c', 'preserve_interword_spaces=1'], env=env, input=image, capture_output=True, check=True)
        out.write_bytes(result.stdout)
    return out


if __name__ == '__main__':
    with ThreadPoolExecutor(int(os.getenv('OCR_JOBS', '8'))) as pool:
        for pdf in sorted((cache/'catalogs/optosigma').glob('*.pdf')):
            if pdf.name.startswith('Manual_'):
                continue
            count = int(re.search(rb'Pages:\s+(\d+)', sp.check_output(['pdfinfo', pdf]))[1])
            dest = cache/'ocr/pages'/pdf.stem
            dest.mkdir(exist_ok=True, parents=True)
            jobs = [(pdf, i, dest/f'{i:03}.txt') for i in range(1, count+1)]
            pages = [p.read_text() for p in pool.map(page, jobs)]
            pdf.with_suffix('.ocr.txt').write_text('\f'.join(pages))
            print(pdf.name, count, 'pages;', sum(not t.strip() for t in pages), 'empty', flush=True)
