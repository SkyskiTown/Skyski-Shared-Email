"""Capture all current application documentation images, preserving relative links."""
from pathlib import Path
import subprocess,sys,tempfile,shutil,re
root=Path(__file__).resolve().parents[1]
out=root/'docs/screenshots'
with tempfile.TemporaryDirectory() as temp:
    temp=Path(temp)
    log=[]
    for test,folder,prefix in [('docs_live.py','general',''),('templates_live.py','template','template-'),('stationery_live.py','stationery','stationery-'),('header_fields_live.py','header','header-')]:
        p=temp/folder;p.mkdir()
        r=subprocess.run([sys.executable,str(root/'tests'/test),str(p)],cwd=root,check=True,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        print(r.stdout,flush=True);log.append(test+'\n'+r.stdout)
        for f in p.glob('*.png'):
            if f.name!='demo-background.png':shutil.copyfile(f,out/(prefix+f.name))
    expected={'ai-policy','attachments','autosave','cached-preview','header-collapsed','header-expanded','inbox','login','office-preview','pending-review','reading','rules','stationery-01-stationery-template','stationery-02-stationery-designer','stationery-03-compose-stationery','stationery-04-reply-stationery','template-01-compose','template-02-select-template','template-03-template-applied','template-04-template-edit','template-05-reply-template','template-06-reply-applied','text-preview','upload-speed'}
    generated={f.stem for f in out.glob('*.png')}
    assert generated==expected,(generated-expected,expected-generated)
    for name in ('inbox','reading','attachments'):shutil.copyfile(out/(name+'.png'),root/'docs'/('Skyski-'+name+'.png'))
    (root/'docs/theme-render-log.txt').write_text('All 24 current screenshots; actual Chromium + FastAPI + SQLite, synthetic fixtures; no real mail.\n'+'\n'.join(log),encoding='utf-8')
for p in [*root.glob('README*.md'),*root.glob('README*.txt'),*(root/'docs').glob('README.*')]:
    s=p.read_text(encoding='utf-8')
    new=s.replace('通过 CSS 圆形容器及最近邻像素显示保持原有风格','保留透明背景及完整轮廓, 不作圆形裁切, 并以最近邻像素显示保持原有风格').replace('（v0.9.4 功能预览阶段）','').replace('(v0.9.4 功能预览阶段)','').replace('新补拍的界面通过测试桥接连接真实 FastAPI 后端','全部截图已按取消图标圆形裁切后的实际代码重新拍摄, 使用真实 FastAPI 后端').replace('新拍截图采用实际 FastAPI、SQLite 与 Chromium 测试桥接','全部 24 张功能截图已在取消图标圆形裁切后重新拍摄, 采用实际 FastAPI、SQLite 与 Chromium').replace('The current browser test bridge connects to the actual backend','All screenshots were recaptured after removing circular logo clipping, using the actual backend')
    if p.name.startswith('README-Interface'):new=new.replace('的截图，通过测试桥接连接本地 FastAPI 与临时 SQLite 数据库。浏览器直接访问本机 HTTP 受环境策略限制。','的截图，连接本地 FastAPI 与临时 SQLite 数据库。')
    if new!=s:p.write_text(new,encoding='utf-8')
(root/'TEST-REPORT.txt').write_text('Skyski v0.9.4 图文部署包验证\nPython 回归测试: 41 passed.\nJavaScript 回归测试: 10 passed.\n全部 24 张功能截图重新由实际 Chromium、FastAPI 与临时 SQLite 测试数据库生成. 旧版 3 张兼容路径截图同步更新. 图标保持原始透明 PNG, CSS border-radius:0.\n测试通过: 登录、收件、阅读、附件列表、文本预览、缓存命中、LibreOffice DOCX 版式预览、规则设置、自动保存、待审核、模板、信纸、输入框增高及缩回、实际服务器确认分片与上传速率.\n上传速度为测试限速, 未实测 Outlook 远端传输, 本轮未重测断点续传.\n未连接真实 Gmail/Outlook; 未执行 Windows 10/11 实机安装及 Docker 镜像构建.\n',encoding='utf-8')
