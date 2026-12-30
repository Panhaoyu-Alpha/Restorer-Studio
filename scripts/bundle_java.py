"""Stage pinned desktop Java next to an already built portable launcher."""
from pathlib import Path
import argparse,json,ssl,shutil,tempfile,hashlib,urllib.request,tarfile,zipfile
def bundle(platform,root,archive):
    url,digest=json.loads(Path(__file__).with_name("jdks.json").read_text())['jdk-'+platform]
    root.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        if archive is None:
            archive=Path(tmp)/'runtime'
            with urllib.request.urlopen(url,timeout=90) as src,archive.open('wb') as f:shutil.copyfileobj(src,f)
        with archive.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=digest:raise ValueError('Invalid Temurin archive')
        dest=Path(tmp)/'payload'
        if platform=='windows':
            with zipfile.ZipFile(archive) as z:z.extractall(dest)
        else:
            with tarfile.open(archive) as t:t.extractall(dest,filter='data')
            pem=Path(ssl.__file__).with_name('codex-rejected-cas.pem')
            if pem.is_file() and (root/'_internal').is_dir():shutil.copy2(pem,root/'_internal')
        src,=dest.iterdir()
        if (root/'java25').exists():raise ValueError('java25 directory exists')
        src.rename(root/'java25')
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('platform',choices=['linux','windows'])
    p.add_argument('root',type=Path)
    p.add_argument('--archive',type=Path)
    bundle(**vars(p.parse_args()))
