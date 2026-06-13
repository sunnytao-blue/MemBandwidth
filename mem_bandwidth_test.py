import platform
import subprocess
import time
import sys
import os
from datetime import datetime

if sys.version_info >= (3, 7):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')


def get_system_info():
    info = {}

    info['os'] = platform.system()
    info['os_version'] = platform.version()
    info['os_release'] = platform.release()

    ps_cmd = r'''
$mem = Get-CimInstance -ClassName Win32_PhysicalMemory
$totalGB = [math]::Round(($mem | Measure-Object -Property Capacity -Sum).Sum / 1GB, 2)
$speed = ($mem | Select-Object -First 1).Speed
$type = ($mem | Select-Object -First 1).SMBIOSMemoryType
$count = ($mem | Measure-Object).Count
$dataWidth = ($mem | Select-Object -First 1).DataWidth
$partNumber = ($mem | Select-Object -First 1).PartNumber

Write-Output "TotalGB=$totalGB"
Write-Output "Speed=$speed"
Write-Output "SMBIOSMemoryType=$type"
Write-Output "ModuleCount=$count"
Write-Output "DataWidth=$dataWidth"
Write-Output "PartNumber=$partNumber"

$cpu = Get-CimInstance -ClassName Win32_Processor
Write-Output "CPUName=$($cpu.Name)"
Write-Output "CPUCores=$($cpu.NumberOfCores)"
Write-Output "CPULogical=$($cpu.NumberOfLogicalProcessors)"

$osCaption = (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion' -ErrorAction SilentlyContinue).ProductName
if (-not $osCaption) { $osCaption = (Get-CimInstance -ClassName Win32_OperatingSystem).Caption }
Write-Output "OSCaption=$osCaption"
'''

    result = subprocess.run(
        ['powershell', '-NoProfile', '-Command', ps_cmd],
        capture_output=True, text=True, encoding='utf-8', errors='replace',
    )

    for line in result.stdout.strip().split('\n'):
        line = line.strip()
        if '=' in line:
            key, val = line.split('=', 1)
            info[key.strip()] = val.strip()

    return info


def detect_memory_type(smbios_type, part_number, speed):
    type_map = {
        26: 'DDR4', 27: 'DDR4 ECC', 28: 'LPDDR4',
        29: 'LPDDR4X', 30: 'DDR5', 31: 'LPDDR5', 32: 'LPDDR5X',
    }
    detected = type_map.get(smbios_type, '未知')

    part_upper = part_number.upper().strip() if part_number else ''

    if 'K4U' in part_upper or 'LPDDR4X' in part_upper:
        detected = 'LPDDR4X'
    elif speed and int(speed) < 4800 and detected == 'DDR5':
        detected = 'LPDDR4X（SMBIOS 可能误报为 DDR5）'
    elif speed and int(speed) >= 4800 and 'LPDDR' not in detected:
        detected = 'DDR5'

    return detected


def calc_theoretical_bandwidth(speed_mts, channels):
    return speed_mts * (64 / 8) * channels / 1000


def benchmark_memory():
    size = 512 * 1024 * 1024
    chunk = 64 * 1024

    # --- 写入测试 ---
    data = bytearray(size)
    start = time.perf_counter()
    for i in range(0, size, chunk):
        data[i:i + chunk] = b'\x00' * chunk
    write_time = time.perf_counter() - start
    write_bw = (size / write_time) / 1e9

    # --- 读取测试（使用 bytearray.count，C 级别线性扫描） ---
    start = time.perf_counter()
    count = data.count(0)
    read_time = time.perf_counter() - start
    read_bw = (size / read_time) / 1e9

    # --- 拷贝测试 ---
    dest = bytearray(size)
    start = time.perf_counter()
    for i in range(0, size, chunk):
        dest[i:i + chunk] = data[i:i + chunk]
    copy_time = time.perf_counter() - start
    copy_bw = (size / copy_time) / 1e9
    del count

    return {'write_bw': write_bw, 'read_bw': read_bw, 'copy_bw': copy_bw}


def main():
    sep = "=" * 66
    sub_sep = "-" * 46

    print(sep)
    print("          内存带宽测试报告")
    print(sep)
    print(f"  测试时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print()

    info = get_system_info()

    # ---------- 系统信息 ----------
    os_caption = info.get('OSCaption', 'N/A')
    os_caption = os_caption.encode('ascii', errors='replace').decode('ascii')
    print("一、系统信息")
    print(sub_sep)
    print(f"  操作系统:         {os_caption}")
    print(f"  OS 版本:          {info.get('os_release', 'N/A')} (Build {info.get('os_version', 'N/A')})")
    print(f"  CPU:              {info.get('CPUName', 'N/A')}")
    print(f"  核心数:           {info.get('CPUCores', 'N/A')} 物理 / {info.get('CPULogical', 'N/A')} 逻辑")
    print()

    # ---------- 内存信息 ----------
    speed = int(info.get('Speed', 0))
    module_count = int(info.get('ModuleCount', 0))
    data_width = int(info.get('DataWidth', 16))
    total_bus_bits = data_width * module_count
    channels = total_bus_bits // 64
    smbios_type = int(info.get('SMBIOSMemoryType', 0))
    part_number = info.get('PartNumber', '')
    total_gb = info.get('TotalGB', '0')

    mem_type = detect_memory_type(smbios_type, part_number, speed)

    print("二、内存信息")
    print(sub_sep)
    print(f"  型号:             {part_number}")
    print(f"  SMBIOS 类型:      {smbios_type}")
    print(f"  识别内存类型:     {mem_type}")
    print(f"  运行速率:         {speed} MT/s")
    print(f"  总容量:           {total_gb} GB")
    print(f"  模块数:           {module_count}")
    print(f"  单模块位宽:       {data_width} bit")
    print(f"  总位宽:           {data_width} × {module_count} = {total_bus_bits} bit")
    print(f"  通道数:           {channels} × 64-bit")
    print()

    # ---------- 理论带宽 ----------
    bw_theory = calc_theoretical_bandwidth(speed, channels)

    print("三、理论内存带宽")
    print(sub_sep)
    print(f"  计算公式:   带宽 = {speed} MT/s × ({channels} × 64 / 8) / 1000")
    print(f"  理论带宽:   {bw_theory:.2f} GB/s")
    print()

    # ---------- 实际测试 ----------
    print("四、实际带宽测试（Python 基准测试）")
    print(sub_sep)
    print("  缓冲区大小: 512 MB")
    print("  测试运行中，请稍候...")

    bw_actual = benchmark_memory()

    print()
    print(f"  写入带宽:   {bw_actual['write_bw']:.2f} GB/s")
    print(f"  读取带宽:   {bw_actual['read_bw']:.2f} GB/s")
    print(f"  拷贝带宽:   {bw_actual['copy_bw']:.2f} GB/s")
    print()

    # ---------- 对比分析 ----------
    best_actual = max(bw_actual['write_bw'], bw_actual['read_bw'], bw_actual['copy_bw'])
    labels = ['写', '读', '拷贝']
    best_label = labels[
        [bw_actual['write_bw'], bw_actual['read_bw'], bw_actual['copy_bw']].index(best_actual)
    ]
    ratio = best_actual / bw_theory * 100

    print("五、理论 vs 实际 对比")
    print(sub_sep)
    print(f"  理论峰值带宽:  {bw_theory:.2f} GB/s")
    print(f"  实际实测带宽:  {best_actual:.2f} GB/s（{best_label}）")
    print(f"  利用率:        {ratio:.1f}%")
    print()

    if ratio < 40:
        print("  [注意] 利用率偏低，可能原因：")
        print("    - Python 解释器开销较大，达不到硬件峰值")
        print("    - 内存实际运行频率低于标称频率")
        print("    - BIOS 中 XMP/EXPO 未开启")
        print()
        print("  建议：")
        print("    1. 使用 AIDA64 / Intel MLC 等 C 语言工具精确测试")
        print("    2. 进入 BIOS 检查内存频率和 XMP/EXPO 设置")
        print("    3. 检查内存插槽是否已正确启用双通道")
    elif ratio < 65:
        print("  [正常] Python 基准测试有语言开销，此结果在预期范围内")
        print("  建议用 AIDA64 / Intel MLC 等 C 原生工具获得更精确的结果")
    else:
        print("  [优秀] 利用率很高")

    print()
    print(sep)


if __name__ == '__main__':
    main()
