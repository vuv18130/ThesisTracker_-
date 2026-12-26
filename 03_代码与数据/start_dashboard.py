"""Local Windows launcher, also usable from a Python virtual environment."""
import argparse
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import webbrowser

import config as C
from records import save


def dependencies_ready():
    try:
        from packaging.requirements import Requirement
        lines = (C.ROOT / 'requirements.txt').read_text('utf8').splitlines()
        for line in lines:
            if line.strip() and not line.lstrip().startswith('#'):
                required = Requirement(line)
                if version(required.name) not in required.specifier:
                    return False
    except (ModuleNotFoundError, PackageNotFoundError):
        return False
    return True


def seed_history(root, target):
    archive = root / '02_实验结果与图表' / 'runs'
    for name in ('pro-static', 'pro-stateless', 'pro-full'):
        source = archive / name
        destination = target / name
        if destination.exists() or not (source / 'meta.json').exists():
            continue
        files = sorted(source.glob('*/result.json'))
        if {path.parent.name for path in files} != set(C.UNIVERSE):
            print(f'{name} 归档不完整，跳过恢复。')
            continue
        meta = json.loads((source / 'meta.json').read_text('utf8'))
        meta['codes'] = [path.parent.name for path in files]
        for path in files:
            folder = destination / path.parent.name
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, folder / 'result.json')
        save(destination / 'meta.json', meta)
        print(f'已从只读归档恢复 {name}。')


def existing_port():
    import psutil
    for process in psutil.process_iter(['name']):
        if not (process.info['name'] or '').lower().startswith('python'):
            continue
        try:
            if Path(process.cwd()) != C.ROOT:
                continue
            args = process.cmdline()
            if args[1:4] != ['-m', 'streamlit', 'run'] or len(args) < 5 or Path(args[4]).name != 'app.py':
                continue
            connections = process.net_connections if hasattr(process, 'net_connections') else process.connections
            for address in connections(kind='tcp'):
                if address.status == psutil.CONN_LISTEN and address.laddr.ip == '127.0.0.1':
                    return address.laddr.port
        except (psutil.Error, OSError):
            continue
    return None


def available_port():
    for candidate in range(8503, 8600):
        with socket.socket() as sock:
            try:
                sock.bind(('127.0.0.1', candidate))
                return candidate
            except OSError:
                continue
    raise SystemExit('没有空闲的本地端口，请稍后再试。')


def serve(auto_sync=False):
    port = existing_port()
    if port:
        url = f'http://127.0.0.1:{port}/'
        print('工作台已运行：', url)
        webbrowser.open(url)
        return
    print('正在打开工作台。请保留此窗口，按 Ctrl+C 停止服务。', flush=True)
    subprocess.run([sys.executable, '-m', 'streamlit', 'run', 'app.py',
                    '--server.address=127.0.0.1', '--server.headless=false', f'--server.port={available_port()}',
                    '--browser.serverAddress=127.0.0.1', '--browser.gatherUsageStats=false'] + (['--', '--auto-sync'] if auto_sync else []),
                   cwd=C.ROOT, check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true', help='检查依赖与回放数据，不启动浏览器或模型')
    parser.add_argument('--auto-sync', action='store_true', help='启动后自动从公开数据源同步（不调用模型）')
    args = parser.parse_args()
    if not dependencies_ready():
        if args.check or sys.prefix == sys.base_prefix:
            raise SystemExit('请先在虚拟环境安装 requirements.txt 中的依赖。')
        print('首次运行或依赖有更新，正在安装…', flush=True)
        subprocess.run([sys.executable, '-m', 'pip', 'install', '-r', str(C.ROOT / 'requirements.txt')], check=True)
    seed_history(C.ROOT.parent, C.RUNS)
    if not (C.RUNS / 'sim-adaptive').exists() and (C.RUNS / 'pro-stateless/meta.json').exists():
        from adaptive import build
        build()
    if args.check:
        from evaluate import load_run
        for name in ('pro-static', 'pro-stateless', 'pro-full', 'sim-adaptive'):
            stocks = load_run(name)
            if set(stocks) != set(C.UNIVERSE):
                raise SystemExit(f'{name}: 演示样本不完整')
            print(f'{name}: {len(stocks)} 家 / {sum(len(stock["history"]) for stock in stocks.values())} 条记录')
        print('自检通过。本地运行端口：', existing_port() or '尚未启动')
        return
    serve(auto_sync=args.auto_sync)


if __name__ == '__main__':
    main()
