import subprocess
import sys
import os
from datetime import datetime


try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass


def strip_sep(text):
    lines = text.splitlines()
    cleaned = []
    for line in lines:
        s = line.strip()
        if s.startswith('==='):
            continue
        if s.startswith('测试时间'):
            line = line.strip()
        if s in ('内存带宽测试报告', 'GPU 显存带宽测试报告'):
            line = '# ' + s
        cleaned.append(line)
    return '\n'.join(cleaned)


def run_test(script_name):
    result = subprocess.run(
        [sys.executable, script_name],
        capture_output=True, text=True, encoding='utf-8', errors='replace',
    )
    return strip_sep(result.stdout)


def main():
    import argparse

    parser = argparse.ArgumentParser(description='内存/显存带宽测试')
    parser.add_argument('--cpu', action='store_true', help='仅测试主机内存')
    parser.add_argument('--gpu', action='store_true', help='仅测试 GPU 显存')
    args = parser.parse_args()

    test_cpu = args.cpu or not (args.cpu or args.gpu)
    test_gpu = args.gpu or not (args.cpu or args.gpu)

    report = []

    if test_cpu:
        print("正在测试主机内存...")
        output = run_test('mem_bandwidth_test.py')
        report.append(output)
        print(output)

    if test_gpu:
        if test_cpu:
            print()
        print("正在测试 GPU 显存...")
        output = run_test('gpu_bandwidth_test.py')
        report.append(output)
        print(output)

    os.makedirs('reports', exist_ok=True)
    filename = f"reports/{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
    with open(filename, 'w', encoding='utf-8') as f:
        f.write(''.join(report))
    print(f"\n报告已保存: {filename}")


if __name__ == '__main__':
    main()
