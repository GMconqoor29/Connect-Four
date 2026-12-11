"""Run the bundled render_docx.py with WSL LibreOffice/Poppler backends on Windows.

Authoring, OOXML processing and rendering orchestration use the bundled Python.
Only the external LibreOffice and Poppler binaries are delegated to Ubuntu.
"""
from pathlib import Path
import importlib.util
import subprocess

ROOT=Path(__file__).resolve().parents[1]
SKILL=Path('C:/Users/Admin/.codex/plugins/cache/openai-primary-runtime/documents/26.1123.11515/skills/documents/render_docx.py')
spec=importlib.util.spec_from_file_location('bundled_docx_renderer',SKILL)
renderer=importlib.util.module_from_spec(spec)
spec.loader.exec_module(renderer)

def linux(path):
    value=Path(path).resolve().as_posix()
    if len(value)<3 or value[1:3]!=':/':raise ValueError('Expected absolute Windows drive path')
    return '/mnt/'+value[0].lower()+value[2:]

def convert_to_pdf(doc_path,user_profile,convert_tmp_dir,stem,verbose=False):
    cmd=['wsl','-d','Ubuntu','--','soffice',f'-env:UserInstallation=file://{linux(user_profile)}',
         '--headless','--convert-to','pdf','--outdir',linux(convert_tmp_dir),linux(doc_path)]
    r=subprocess.run(cmd,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    if r.returncode:raise RuntimeError(r.stdout)
    return str(Path(convert_tmp_dir)/(stem+'.pdf')),r.stdout

def convert_from_path(pdf_path,dpi,fmt,thread_count,output_folder,paths_only,output_file):
    prefix=Path(output_folder)/output_file
    subprocess.run(['wsl','-d','Ubuntu','--','pdftoppm','-r',str(dpi),'-png',linux(pdf_path),linux(prefix)],check=True)
    return [str(p) for p in Path(output_folder).glob(output_file+'-*.png')]

renderer.convert_to_pdf=convert_to_pdf
renderer.convert_from_path=convert_from_path
for source,out in [(ROOT/'docs/report2/Phase2_B_Report.docx',ROOT/'build/report2/render_part_b'),
                   (ROOT/'docs/reports/Group11.docx',ROOT/'build/report2/render_group11')]:
    pages=renderer.rasterize(str(source),str(out),120,False,False)
    print(source.name,len(pages),'pages',flush=True)
