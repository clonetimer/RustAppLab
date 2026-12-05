#!/usr/bin/env python3
"""Build a native reference kit and test the exact extracted candidate artifacts.

This is maintainer tooling, not a new course or a claim of human acceptance.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
import urllib.parse
import zipfile
from release_check import ROOT, source_id
from workbench_process import running_workbench

APPS = ('filequest','loglens','localhub','safesync','labquest','unitlab','quizdeck',
        'textscope','ledgerlite','badgeforge','batchmeter','termgarden','storedesk',
        'minikv','netfetch','servicedesk','asyncboard')
EXAMPLES = {'termgarden-workbench':'workbench','termgarden-ownership-lab':'ownership_lab'}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def runtime_files(target: Path, suffix: str) -> dict[str, Path]:
    files = {f'bin/{name}{suffix}': target/(name+suffix) for name in APPS}
    files.update({f'bin/{alias}{suffix}':target/'examples'/(name+suffix) for alias,name in EXAMPLES.items()})
    files.update({f'bin/{name}{suffix}':target/(name+suffix) for name in ('netfetch-c1','servicedesk-c2')})
    for path in files.values():
        if not path.is_file() or path.is_symlink() or path.stat().st_size == 0:
            raise ValueError(f'missing or invalid native build: {path}')
    return files


def pack_runtime(destination: Path, files: dict[str, Path], info: dict, notices: dict[str, bytes]) -> None:
    content = {name:path.read_bytes() for name,path in files.items()}
    launcher = 'START_WORKBENCH_WINDOWS.cmd' if info['system'] == 'Windows' else 'START_WORKBENCH.sh'
    content[launcher] = (ROOT/launcher).read_bytes()
    if info['system'] == 'Windows':
        # Native filename-selected entry point; no extra runtime.
        native = content.get('bin/labquest.exe')
        if not native:
            raise ValueError('missing or empty native Windows LabQuest executable')
        content['RustAppLab.exe'] = native
    content['LICENSE']=(ROOT/'LICENSE').read_bytes()
    content['BUILD_INFO.json']=(json.dumps(info,ensure_ascii=False,indent=2)+'\n').encode()
    content.update(notices)
    cmd='.\\bin\\' if info['system']=='Windows' else './bin/'
    exe='.exe' if info['system']=='Windows' else ''
    intro=f'''# Rust AppLab {info['version']} · 本机参考运行包

本包是 {info['system']} {info['machine']} 的实际构建，不是源码包或安装器。程序在 bin/。
参考程序可直接运行，LabQuest编译和检查学员源码仍需要安装Rust/Cargo和系统工具链。
Windows结果来自CI runner，不代表你的Win10/11已经验收。Linux需兼容的glibc及系统库，具体构建环境见BUILD_INFO.json；StoreDesk另需系统SQLite。
查阅完整平台源码、独立作品与进阶课程，请另取同版本source.zip并打开START_HERE.html；B4/C1/C2依赖准备按各课讲义进行。

## 在浏览器学习 FirstCard、12 个 Studio 项目和 D1–D6 专项

Windows 双击根目录 RustAppLab.exe，Linux 在解压目录运行 ./START_WORKBENCH.sh。请保持启动窗口打开，保存代码后按 Ctrl+C 退出。\nWindows 也保留 START_WORKBENCH_WINDOWS.cmd 兼容入口。
若浏览器未自动打开，把终端中 http://127.0.0.1 地址复制到浏览器。可直接打开已有项目，在工作台读任务、编辑、保存并检查。
“查知识 · 找实验”关联 Rust Book、本地讲义与编译错误对照实验；7 个 Book 专项入口可创建个人副本、编辑并运行真实测试。
如 Linux 解压后没有执行权限，运行 chmod +x START_WORKBENCH.sh bin/*。正式检查与运行学员程序需要 Rust 和 Cargo。

## 先体验

```text
{cmd}unitlab{exe} convert 25 c f
{cmd}netfetch-c1{exe} demo my-first-download
{cmd}servicedesk-c2{exe} init tickets.db
{cmd}servicedesk-c2{exe} serve tickets.db --port 3000
```

预期温度输出77.00 f；C1生成新下载目录；C2页面为http://127.0.0.1:3000/。
C2重新启动只执行serve，不重复init。已有目录/文件不会被覆盖。
Windows在PowerShell运行，不直接双击后把窗口关闭误认为失败。Linux如解压工具未保留权限，先执行chmod +x bin/*。
这是本机回环教学服务，不提供公网/TLS或账号认证。Ctrl+C请求优雅关闭，没有强制截止时间。

候选版不是Stable。首次使用、源码学习和真人记录见同版本source.zip的README_START_HERE.md及course/USER_TRIAL.md。
THIRD_PARTY保留构建所用锁定依赖的清单与授权文本；完整依赖源码随同一Release中的C1/C2离线源码包提供。
'''
    content['START_RUNTIME.md']=intro.encode()
    content['FILES_SHA256SUMS.txt']=''.join(f'{hashlib.sha256(data).hexdigest()}  {name}\n' for name,data in sorted(content.items())).encode()
    with zipfile.ZipFile(destination,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for name,data in sorted(content.items()):
            entry=zipfile.ZipInfo(name,date_time=(2026,11,4,0,0,0));entry.create_system=3
            entry.external_attr=(0o100755 if name.startswith('bin/') or name.endswith('.sh') else 0o100644)<<16
            entry.compress_type=zipfile.ZIP_DEFLATED;z.writestr(entry,data)
    with zipfile.ZipFile(destination) as z:
        if z.testzip() is not None: raise ValueError('runtime ZIP CRC failed')


def verify_runtime_workbench(fresh: Path, learner: Path, logfile: Path, env: dict) -> None:
    """Run the packaged launcher in the relocated archive with no repository cwd."""
    if os.name == 'nt':
        # Exercise the actual double-click entry point without Cargo on PATH or repo cwd.
        cmd = [str(fresh/'RustAppLab.exe')]
        cwd = fresh.parent
        launch_env = dict(env, PATH='')
    else:
        launcher = fresh/'START_WORKBENCH.sh'
        launcher.chmod(0o755)  # ZipFile.extractall does not restore POSIX modes.
        cmd = [str(launcher), '--port', '0', '--workspace', '.']
        cwd = fresh
        launch_env = env
    with running_workbench(cmd, cwd, logfile, launch_env) as base:
        if os.name == 'nt' and '工具链尚未准备' not in logfile.read_text(encoding='utf-8', errors='replace'):
            raise ValueError('native EXE did not report missing Rust/Cargo on PATH')
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def fetch(route, fields=None):
            body = None if fields is None else urllib.parse.urlencode(fields).encode('ascii')
            req = urllib.request.Request(base+route, data=body, headers={
                'Origin': base, 'X-RustAppLab': 'workbench',
                'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8'})
            with opener.open(req, timeout=10) as response:
                return response.read()

        catalog = json.loads(fetch('/api/catalog'))
        expected = {'firstcard', 'unitlab', 'quizdeck', 'textscope', 'ledgerlite',
                    'badgeforge', 'termgarden', 'batchmeter', 'minikv', 'netfetch',
                    'servicedesk', 'storedesk', 'asyncboard', 'book-d1', 'book-d2',
                    'book-d3', 'book-d4', 'book-d5', 'book-d6', 'book-foundations',
                    'modern-d8', 'modern-d9a', 'modern-d9b', 'modern-d10a',
                    'modern-d11a', 'modern-e4', 'modern-e5', 'modern-d10b', 'modern-d11b', 'modern-e1a', 'modern-e1b', 'modern-e2', 'modern-e3'}
        actual = [course['id'] for course in catalog['courses']]
        if len(actual) != len(expected) or set(actual) != expected or actual[0] != 'firstcard':
            raise ValueError(f'relocated runtime course catalog differs: missing={sorted(expected-set(actual))}, extra={sorted(set(actual)-expected)}, order/count={actual}')
        for route, marker in (('/', b'source-editor'), ('/assets/app.js', b'/api/'),
                              ('/assets/knowledge.js', b'knowledgeMatches'),
                              ('/assets/experiments.js', b'/api/experiment'),
                              ('/assets/app.css', b'{'), ('/api/lesson?id=unitlab', b'UnitLab')):
            if marker not in fetch(route):
                raise ValueError('relocated runtime lacks embedded content: '+route)
        opened = json.loads(fetch('/api/open', {'id':'firstcard','path':str(learner)}))
        if not Path(opened['project']['path']).samefile(learner):
            raise ValueError('runtime did not open the extracted learner project')
        source = json.loads(fetch('/api/file?id=firstcard&path=src%2Fmain.rs'))
        if source['content'] != (learner/'src/main.rs').read_text(encoding='utf-8'):
            raise ValueError('relocated workbench did not read the learner source')
        # Creation of a modern TODO copy requires no new toolchain; execution
        # is separately verified with Rust 1.100.0 by the specialist workflow.
        modern = json.loads(fetch('/api/create', {'id':'modern-e5'}))
        project = modern['project']
        path = Path(project['path'])
        if not path.resolve().is_relative_to(fresh.resolve()):
            raise ValueError('modern learner escaped relocated runtime workspace')
        if project['history'] is not None or set(project['files']) != {'src/lib.rs', 'LEARNING_LOG.md'}:
            raise ValueError('modern learner has unexpected editable inputs/history')
        template = ROOT/'projects/modern-e5-science/learner/src/lib.rs'
        if (path/'src/lib.rs').read_bytes() != template.read_bytes():
            raise ValueError('relocated runtime did not create the original TODO source')
        if (path/'tests/contracts.rs').read_bytes() != (template.parents[1]/'tests/contracts.rs').read_bytes():
            raise ValueError('relocated runtime lost fixed modern tests')


def verify_runtime_learning_actions(fresh: Path, logfile: Path, env: dict) -> None:
    """Replay the actual user path from the extracted root EXE, with Cargo available.

    The separate empty-PATH launch test does not exercise learner compilation.
    This test must invoke the same HTTP save/action/job endpoints used by the
    visible buttons. The executable self-spawn must reach the real CLI checker.
    """
    exe = fresh/'RustAppLab.exe'
    server_log = logfile.with_name('workbench-native-learning-server.txt')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with logfile.open('w', encoding='utf-8') as evidence:
        with running_workbench([str(exe), '--port', '0'], fresh.parent, server_log, env) as base:
            def fetch(route, fields=None):
                body = None if fields is None else urllib.parse.urlencode(fields).encode('ascii')
                req = urllib.request.Request(base+route, data=body, headers={
                    'Origin': base, 'X-RustAppLab': 'workbench',
                    'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8'})
                with opener.open(req, timeout=10) as response:
                    return json.load(response)

            def file(course, rel):
                return fetch('/api/file?'+urllib.parse.urlencode({'id':course, 'path':rel}))

            def save(course, rel, content, project):
                old = file(course, rel)
                fetch('/api/save', {'id':course, 'path':rel, 'content':content,
                                    'revision':old['revision'], 'project_path':project})
                if file(course, rel)['content'] != content:
                    raise ValueError('native EXE did not save learner source: '+rel)

            def create(course):
                project = fetch('/api/create', {'id':course})['project']['path']
                if not Path(project).resolve().is_relative_to(fresh.resolve()):
                    raise ValueError('native EXE used the wrong learning workspace')
                return project

            def action(course, kind, step, project, expected, marker, args=''):
                started = fetch('/api/action', {'id':course, 'action':kind, 'step':str(step),
                                                'args':args, 'project_path':project})
                deadline = time.monotonic()+180
                while time.monotonic() < deadline:
                    job = fetch('/api/job?id='+str(started['id']))
                    if job['status'] != 'running':
                        evidence.write(json.dumps(job, ensure_ascii=False)+'\n')
                        evidence.flush()
                        if ((job['course_id'], job['action'], job['step'], job['status']) !=
                                (course, kind, step, expected) or job['stale'] or
                                not isinstance(job['exit_code'], int) or
                                (job['exit_code'] == 0) != (expected == 'succeeded') or
                                marker not in job['output'] or
                                '未知工作台选项' in job['output']):
                            raise ValueError('native EXE learning action failed: '+str(job))
                        if kind == 'check' and ('RustAppLab.exe' not in job['output'] or
                                                '"learn", "check"' not in job['output']):
                            raise ValueError('check did not exercise the packaged EXE self-spawn')
                        return job
                    time.sleep(.15)
                raise TimeoutError(f'native EXE action did not complete: {course} {kind} {step}')

            first = create('firstcard')
            action('firstcard', 'check', 1, first, 'failed', '期待：')
            original = file('firstcard', 'src/main.rs')['content']
            fixed = original.replace('println!("等待完成第一张任务卡");',
                                     'println!("今日任务卡 | {name} | {task}");')
            if fixed == original:
                raise ValueError('FirstCard starter contract changed')
            save('firstcard', 'src/main.rs', fixed, first)
            action('firstcard', 'check', 1, first, 'succeeded', '四项都通过了')
            action('firstcard', 'run', 1, first, 'succeeded',
                   '今日任务卡 | 林 果 | 整理桌面', '林 果\n整理桌面')

            for course in ('unitlab', 'quizdeck'):
                project = create(course)
                action(course, 'check', 1, project, 'failed', '[FAIL] 第 1 步')
                reference = (ROOT/'apps'/course/'src/lib.rs').read_text(encoding='utf-8')
                for step in (1, 2, 3):
                    pattern = re.compile(
                        rf'(?ms)(^    // LESSON {step} BEGIN\n).*?(^    // LESSON {step} END$)')
                    current = file(course, 'src/lib.rs')['content']
                    fragment = pattern.search(reference)
                    if fragment is None or f'TODO({step})' not in current:
                        raise ValueError(f'{course} step {step} starter contract changed')
                    repaired, count = pattern.subn(lambda _: fragment.group(0), current)
                    if count != 1 or repaired == current:
                        raise ValueError(f'{course} step {step} did not repair exactly one fragment')
                    if any(f'TODO({later})' not in repaired for later in range(step+1, 4)):
                        raise ValueError('native EXE regression skipped a later learner step')
                    save(course, 'src/lib.rs', repaired, project)
                    action(course, 'check', step, project, 'succeeded', f'[PASS] 第 {step} 步')
                if course == 'unitlab':
                    action(course, 'run', 3, project, 'succeeded',
                           '-10.00 c = 14.00 f', 'convert\n-10\nc\nf')
                    action(course, 'run', 3, project, 'failed',
                           '温度和长度不能互相换算', 'convert\n25\nc\nm')
                else:
                    save(course, 'samples/deck.tsv', '构建工具\tcargo\n2+3\t5\n学习主题\tRust\n', project)
                    save(course, 'samples/answers.txt', 'Cargo\n4\nRust\n', project)
                    result = action(course, 'run', 3, project, 'succeeded', 'score=2/3',
                                    'check\nsamples/deck.tsv\nsamples/answers.txt')
                    if '复习：2+3' not in result['output']:
                        raise ValueError('native EXE QuizDeck missed the wrong-answer report')
                    save(course, 'samples/answers.txt', 'Cargo\n4\n', project)
                    action(course, 'run', 3, project, 'failed', '答案数量必须等于题目数量',
                           'check\nsamples/deck.tsv\nsamples/answers.txt')
            print('windows-native-exe-learning-actions PASS: seven steps, three real starter failures, personal/invalid inputs', flush=True)


def main() -> int:
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    logs=out/'logs';logs.mkdir();identity=source_id();version=(ROOT/'VERSION').read_text().strip()
    system=platform.system();machine=platform.machine().lower()
    if system not in ('Windows','Linux') or machine not in ('x86_64','amd64'):
        raise SystemExit('only actual Windows/Linux x86_64 builds are supported')
    suffix='.exe' if system=='Windows' else '';label='windows-x64-msvc' if system=='Windows' else 'linux-x86_64'
    target=ROOT/'target';env=dict(os.environ,CARGO_TARGET_DIR=str(target),CARGO_TERM_COLOR='never',PYTHONUTF8='1')
    env.pop('CARGO_BUILD_TARGET',None)
    steps=[]
    report={'schema':1,'version':version,'source_id':identity,'system':system,'platform':platform.platform(),'status':'RUNNING','steps':steps}

    def run(name: str, command: list, *, cwd: Path=ROOT, expected: int=0, timeout: int=900, custom_env: dict|None=None) -> str:
        path=logs/(name+'.txt')
        result=subprocess.run(list(map(str,command)),cwd=cwd,env=custom_env or env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=timeout)
        path.write_bytes(result.stdout)
        ok=result.returncode==expected
        steps.append({'step':name,'exit_code':result.returncode,'expected_exit_code':expected,'passed':ok,'log':'logs/'+path.name,'sha256':digest(path)})
        text=result.stdout.decode('utf-8',errors='replace')
        if not ok: raise RuntimeError(f'{name}: expected exit {expected}, got {result.returncode}\n{text[-8000:]}')
        print(name,'PASS',flush=True);return text

    try:
        compiler=run('compiler',['rustc','-Vv'])
        run('root-build',['cargo','build','--locked','--offline','--release','--workspace','--all-targets'])
        notices={}
        for course in ('c1','c2'):
            manifest=f'projects/advanced-{course}/reference/Cargo.toml'
            run(course+'-fetch',['cargo','+1.85.0','fetch','--locked','--manifest-path',manifest])
            run(course+'-build',['cargo','+1.85.0','build','--locked','--offline','--release','--manifest-path',manifest])
            metadata=json.loads(run(course+'-licenses',['cargo','+1.85.0','metadata','--locked','--offline','--format-version','1','--manifest-path',manifest]))
            notices[f'THIRD_PARTY/{course}-Cargo.lock']=(ROOT/manifest).with_name('Cargo.lock').read_bytes()
            for package in metadata['packages']:
                if not package.get('source'): continue
                base=Path(package['manifest_path']).parent;prefix=f"THIRD_PARTY/{package['name']}-{package['version']}/"
                notices[prefix+'Cargo.toml']=Path(package['manifest_path']).read_bytes()
                for path in base.iterdir():
                    if path.is_file() and path.name.upper().startswith(('LICENSE','COPYING','NOTICE','UNLICENSE','README')):
                        notices[prefix+path.name]=path.read_bytes()
                custom=package.get('license_file')
                if custom:
                    path=(base/custom).resolve()
                    if path.is_file() and base.resolve() in path.parents: notices[prefix+path.name]=path.read_bytes()
        run('source-package',[sys.executable,'scripts/package.py'])
        run('source-inventory',['git','diff','--exit-code','--','SOURCE_MANIFEST.sha256'])
        source=ROOT.parent/f'RustAppLab-{version}-source.zip';shutil.copy2(source,out/source.name)
        run('fresh-source',[sys.executable,'scripts/fresh_archive_check.py','--source-zip',source,'--output',out/'fresh-archive.json'])
        run('learner-kit',[sys.executable,'scripts/package_learner_kit.py'])
        kit=ROOT.parent/f'RustAppLab-{version}-learner-kit.zip';shutil.copy2(kit,out/kit.name)
        archive=out/f'RustAppLab-{version}-{label}-runtime.zip'
        info={'version':version,'source_id':identity,'commit':os.environ.get('GITHUB_SHA'),'system':system,'machine':machine,'platform':platform.platform(),'libc':platform.libc_ver(),'compiler':compiler,'course_compiler':'Rust 1.85.0','kind':'reference programs; learner assessment needs compiler'}
        pack_runtime(archive,runtime_files(target/'release',suffix),info,notices)
        with tempfile.TemporaryDirectory(prefix='applab-rc-handoff-') as temp:
            fresh=Path(temp)/'中文 runtime';fresh.mkdir()
            with zipfile.ZipFile(archive) as z:
                launcher = 'START_WORKBENCH_WINDOWS.cmd' if system=='Windows' else 'START_WORKBENCH.sh'
                if launcher not in z.namelist() or (system=='Linux' and not (z.getinfo(launcher).external_attr >> 16) & 0o111):
                    raise ValueError('runtime ZIP launcher missing or not executable')
                if system=='Windows' and ('RustAppLab.exe' not in z.namelist() or z.read('RustAppLab.exe') != z.read('bin/labquest.exe')):
                    raise ValueError('runtime native EXE missing or differs from verified LabQuest build')
                z.extractall(fresh)
                for line in z.read('FILES_SHA256SUMS.txt').decode().splitlines():
                    sha,name=line.split('  ',1)
                    if digest(fresh/name)!=sha: raise ValueError('runtime checksum mismatch: '+name)
            for path in (fresh/'bin').iterdir(): path.chmod(0o755)
            binary=lambda name:fresh/'bin'/(name+suffix)
            lab=binary('labquest');learner=fresh/'我的 学员'
            student_env=dict(env,CARGO_TARGET_DIR=str(Path(temp)/'student-target'))
            run('reference-conversion',[binary('unitlab'),'convert','25','c','f'],cwd=fresh)
            run('firstcard-create',[lab,'beginner','start',learner],cwd=fresh)
            server_log = logs/'workbench-runtime.txt'
            verify_runtime_workbench(fresh, learner, server_log, student_env)
            steps.append({'step':'workbench-relocated-launcher','passed':True,
                          'log':'logs/'+server_log.name,'sha256':digest(server_log)})
            if system=='Windows':
                steps.append({'step':'windows-native-exe','passed':True,
                              'log':'logs/'+server_log.name,'sha256':digest(server_log)})
                version_output=run('windows-native-exe-version',[fresh/'RustAppLab.exe','--version'],cwd=fresh.parent,custom_env=student_env)
                if version not in version_output: raise ValueError('native EXE CLI version mismatch')
                actions_log=logs/'workbench-native-learning-actions.txt'
                verify_runtime_learning_actions(fresh, actions_log, student_env)
                steps.append({'step':'windows-native-exe-learning-actions','passed':True,
                              'log':'logs/'+actions_log.name,'sha256':digest(actions_log)})
            original=(learner/'src/main.rs').read_bytes()
            run('firstcard-no-overwrite',[lab,'beginner','start',learner],cwd=fresh,expected=2)
            if original!=(learner/'src/main.rs').read_bytes(): raise ValueError('existing learner overwritten')
            run('firstcard-red',[lab,'beginner','check',learner],cwd=fresh,custom_env=student_env,expected=2)
            text=original.decode('utf-8');marker='等待完成第一张任务卡'
            if marker not in text: raise ValueError('starter contract changed')
            (learner/'src/main.rs').write_text(text.replace(marker,'今日任务卡 | {name} | {task}'),encoding='utf-8',newline='\n')
            run('firstcard-green',[lab,'beginner','check',learner],cwd=fresh,custom_env=student_env)
            output=run('firstcard-personal-output',['cargo','run','--offline','--manifest-path',learner/'Cargo.toml','--','小林','完成试用'],cwd=fresh,custom_env=student_env)
            if '小林' not in output or '完成试用' not in output: raise ValueError('personal output missing')
            before={str(p.relative_to(learner)):digest(p) for p in learner.rglob('*') if p.is_file()}
            run('firstcard-readonly-next',[lab,'learn','next',learner],cwd=fresh,custom_env=student_env)
            after={str(p.relative_to(learner)):digest(p) for p in learner.rglob('*') if p.is_file()}
            if before!=after: raise ValueError('navigation changed learner files')
            run('c1-real-demo',[binary('netfetch-c1'),'demo',fresh/'downloads'],cwd=fresh)
            db=fresh/'tickets.db';run('c2-init',[binary('servicedesk-c2'),'init',db],cwd=fresh)
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
            for cycle in range(2):
                logfile=logs/f'c2-runtime-server-{cycle}.txt'
                with logfile.open('wb') as stream:
                    process=subprocess.Popen([str(binary('servicedesk-c2')),'serve',str(db),'--port','0'],cwd=fresh,env=env,stdout=stream,stderr=subprocess.STDOUT)
                    try:
                        deadline=time.monotonic()+20;base=None
                        while time.monotonic()<deadline:
                            if process.poll() is not None: raise ValueError('C2 server stopped before readiness')
                            for line in logfile.read_text(encoding='utf-8',errors='replace').splitlines():
                                if line.startswith('LISTENING '):base=line.split(' ',1)[1].rstrip('/')
                            if base:break
                            time.sleep(.1)
                        if base is None:raise TimeoutError('C2 listen address missing')
                        def request(path: str, payload=None):
                            data=None if payload is None else json.dumps(payload).encode()
                            req=urllib.request.Request(base+path,data=data,headers={'X-RustAppLab-Client':'1','Content-Type':'application/json'})
                            with opener.open(req,timeout=10) as response:return json.load(response)
                        if request('/health')['ok'] is not True:raise ValueError('C2 unhealthy')
                        if cycle==0:
                            item=request('/api/tickets',{'title':'候选版实测'});request(f"/api/tickets/{item['id']}/close",{})
                        tickets=request('/api/tickets')
                        if tickets['count']!=1 or tickets['tickets'][0]['done'] is not True:raise ValueError('C2 persisted state missing')
                    finally:
                        if process.poll() is None:
                            process.send_signal(signal.SIGINT) if system=='Linux' else process.terminate()
                        try:process.wait(timeout=10)
                        except subprocess.TimeoutExpired:process.kill();process.wait();raise
                if system=='Linux' and process.returncode!=0:raise ValueError('C2 SIGINT shutdown failed')
                steps.append({'step':f'c2-runtime-restart-{cycle}','passed':True,'log':'logs/'+logfile.name,'sha256':digest(logfile),'stop_method':'SIGINT' if system=='Linux' else 'terminate after committed HTTP response'})
        report['artifacts']=[{'name':p.name,'sha256':digest(p),'bytes':p.stat().st_size} for p in sorted(out.glob('*.zip'))]
        report['source_id_after']=source_id();report['status']='PASS' if report['source_id_after']==identity else 'FAIL'
    except Exception as error:
        report['status']='FAIL';report['error']=f'{type(error).__name__}: {error}';report['source_id_after']=source_id();print(report['error'],flush=True)
    (out/'candidate.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return 0 if report['status']=='PASS' else 1

if __name__=='__main__':raise SystemExit(main())
