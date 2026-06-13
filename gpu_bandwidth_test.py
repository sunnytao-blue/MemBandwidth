import platform
import subprocess
import sys
import os
import warnings
from datetime import datetime

if sys.version_info >= (3, 7):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

_cur_cuda = os.environ.get('CUDA_PATH', '')
if not _cur_cuda or not os.path.isdir(_cur_cuda):
    for candidate in [
        r'C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v11.8',
        r'C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v12.0',
        r'C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v12.1',
        r'C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v12.2',
        r'C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v12.3',
        r'C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v12.4',
        r'C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v12.5',
        r'C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v12.6',
    ]:
        if os.path.isdir(candidate) and os.path.isfile(os.path.join(candidate, 'bin', 'nvrtc64_112_0.dll')):
            _cur_cuda = candidate
            break
    if _cur_cuda:
        os.environ.setdefault('CUDA_PATH', _cur_cuda)

warnings.filterwarnings('ignore', category=UserWarning, module='cupy._environment')

import cupy as cp
import numpy as np
from cupy.cuda import runtime


def get_gpu_info_nvsmi():
    info = {}

    ps_cmd = r'''
$gpu = Get-CimInstance -ClassName Win32_VideoController
Write-Output "GPUName=$($gpu.Name)"
Write-Output "DriverVersion=$($gpu.DriverVersion)"
Write-Output "AdapterRAM=$($gpu.AdapterRAM)"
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

    result2 = subprocess.run(
        ['nvidia-smi', '--query-gpu=name,memory.total,clocks.max.memory,power.limit',
         '--format=csv,noheader,nounits'],
        capture_output=True, text=True, encoding='utf-8', errors='replace',
    )
    parts = result2.stdout.strip().split(', ')
    if len(parts) >= 4:
        info['nvsmi_name'] = parts[0].strip()
        mem_str = parts[1].strip().replace(' MiB', '')
        try:
            info['vram_mib'] = int(mem_str)
        except ValueError:
            info['vram_mib'] = 0
        try:
            info['mem_clock_max'] = int(parts[2].strip())
        except ValueError:
            info['mem_clock_max'] = 0
        try:
            info['power_limit'] = float(parts[3].strip())
        except ValueError:
            info['power_limit'] = 0

    result3 = subprocess.run(
        ['nvidia-smi', '--query-gpu=pcie.link.gen.current,pcie.link.width.current',
         '--format=csv,noheader,nounits'],
        capture_output=True, text=True, encoding='utf-8', errors='replace',
    )
    pcie_parts = result3.stdout.strip().split(', ')
    if len(pcie_parts) >= 2:
        info['pcie_gen'] = pcie_parts[0].strip()
        info['pcie_width'] = pcie_parts[1].strip()

    return info


def get_gpu_info_cupy(device_id=0):
    dev = cp.cuda.Device(device_id)
    runtime_props = cp.cuda.runtime.getDeviceProperties(device_id)

    cuda_name = runtime_props['name']
    if isinstance(cuda_name, bytes):
        cuda_name = cuda_name.decode('utf-8', errors='replace')
    info = {
        'device_id': device_id,
        'cuda_name': cuda_name,
        'compute_capability': f"{runtime_props['major']}.{runtime_props['minor']}",
        'vram_bytes': runtime_props['totalGlobalMem'],
        'memory_clock_khz': runtime_props.get('memoryClockRate', 0),
        'mem_bus_width': runtime_props.get('memoryBusWidth', 0),
        'sm_count': runtime_props.get('multiProcessorCount', 0),
        'warp_size': runtime_props.get('warpSize', 0),
        'L2_cache': runtime_props.get('l2CacheSize', 0),
        'max_threads_per_block': runtime_props.get('maxThreadsPerBlock', 0),
    }

    cu_version = cp.cuda.runtime.runtimeGetVersion()
    info['cuda_runtime'] = f"{cu_version // 1000}.{(cu_version % 1000) // 10}"

    return info


def calc_theoretical_bandwidth(mem_clock_mhz, bus_width_bits, mem_type='GDDR6'):
    if mem_type.upper().startswith('GDDR'):
        eff_rate = mem_clock_mhz * 2
    elif mem_type.upper().startswith('HBM'):
        eff_rate = mem_clock_mhz * 2
    else:
        eff_rate = mem_clock_mhz
    bw = eff_rate * (bus_width_bits / 8) / 1000
    return bw, eff_rate


def benchmark_gpu_bandwidth(size_mb=512, warmup_iters=3, bench_iters=10):
    size = size_mb * 1024 * 1024

    print(f"  缓冲区大小: {size_mb} MB")
    print(f"  预热 {warmup_iters} 次，正式测试 {bench_iters} 次")
    print("  测试运行中，请稍候...")
    print()

    h_buf = np.zeros(size, dtype=np.uint8)
    d_buf = cp.empty(size, dtype=cp.uint8)

    h_buf_pinned = cp.cuda.alloc_pinned_memory(size)
    h_ptr = h_buf_pinned.ptr
    h_np = np.frombuffer(h_buf_pinned, dtype=np.uint8, count=size)
    h_np[:] = 0

    for _ in range(warmup_iters):
        runtime.memcpy(d_buf.data.ptr, h_ptr, size, runtime.memcpyHostToDevice)
    cp.cuda.Stream.null.synchronize()

    start_ev = cp.cuda.Event()
    end_ev = cp.cuda.Event()

    times_h2d = []
    for _ in range(bench_iters):
        start_ev.record()
        runtime.memcpy(d_buf.data.ptr, h_ptr, size, runtime.memcpyHostToDevice)
        end_ev.record()
        end_ev.synchronize()
        t = cp.cuda.get_elapsed_time(start_ev, end_ev) / 1000.0
        times_h2d.append(t)

    for _ in range(warmup_iters):
        runtime.memcpy(h_ptr, d_buf.data.ptr, size, runtime.memcpyDeviceToHost)
    cp.cuda.Stream.null.synchronize()

    times_d2h = []
    for _ in range(bench_iters):
        start_ev.record()
        runtime.memcpy(h_ptr, d_buf.data.ptr, size, runtime.memcpyDeviceToHost)
        end_ev.record()
        end_ev.synchronize()
        t = cp.cuda.get_elapsed_time(start_ev, end_ev) / 1000.0
        times_d2h.append(t)

    d_buf2 = cp.empty(size, dtype=cp.uint8)

    for _ in range(warmup_iters):
        runtime.memcpy(d_buf2.data.ptr, d_buf.data.ptr, size, runtime.memcpyDeviceToDevice)
    cp.cuda.Stream.null.synchronize()

    times_d2d = []
    for _ in range(bench_iters):
        start_ev.record()
        runtime.memcpy(d_buf2.data.ptr, d_buf.data.ptr, size, runtime.memcpyDeviceToDevice)
        end_ev.record()
        end_ev.synchronize()
        t = cp.cuda.get_elapsed_time(start_ev, end_ev) / 1000.0
        times_d2d.append(t)

    def best_bandwidth(times_sec):
        best_t = min(times_sec)
        if best_t <= 0:
            return 0.0
        return (size / best_t) / 1e9

    return {
        'h2d_bw': best_bandwidth(times_h2d),
        'd2h_bw': best_bandwidth(times_d2h),
        'd2d_bw': best_bandwidth(times_d2d),
    }


def main():
    sep = "=" * 66
    sub_sep = "-" * 46

    print(sep)
    print("          GPU 显存带宽测试报告")
    print(sep)
    print(f"  测试时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print()

    nvsmi_info = get_gpu_info_nvsmi()

    try:
        cupy_info = get_gpu_info_cupy()
    except Exception as e:
        print(f"  [错误] CuPy 无法初始化 GPU: {e}")
        sys.exit(1)

    print("一、GPU 信息")
    print(sub_sep)
    gpu_name = nvsmi_info.get('nvsmi_name', cupy_info['cuda_name'])
    print(f"  GPU 型号:         {gpu_name}")
    print(f"  CUDA Runtime:     {cupy_info['cuda_runtime']}")
    print(f"  计算能力:         {cupy_info['compute_capability']}")
    print(f"  驱动程序:         {nvsmi_info.get('DriverVersion', 'N/A')}")
    print(f"  SM 数量:          {cupy_info['sm_count']}")
    print(f"  Warp 大小:        {cupy_info['warp_size']}")
    print(f"  L2 缓存:          {cupy_info['L2_cache'] // 1024} KB")
    print(f"  最大功耗限制:     {nvsmi_info.get('power_limit', 'N/A')} W")

    pcie_gen = nvsmi_info.get('pcie_gen', 'N/A')
    pcie_width = nvsmi_info.get('pcie_width', 'N/A')
    pcie_map = {'1': 'Gen1 (2.5 GT/s)', '2': 'Gen2 (5 GT/s)', '3': 'Gen3 (8 GT/s)',
                '4': 'Gen4 (16 GT/s)', '5': 'Gen5 (32 GT/s)'}
    pcie_str = pcie_map.get(pcie_gen, f'Gen{pcie_gen}')
    print(f"  PCIe 链路:        {pcie_str} × {pcie_width}")
    print()

    vram_bytes = cupy_info['vram_bytes']
    vram_gb = vram_bytes / (1024**3)
    print("二、显存信息")
    print(sub_sep)
    print(f"  总显存:           {vram_gb:.2f} GB ({vram_bytes:,} bytes)")
    print(f"  nvidia-smi 显示:  {nvsmi_info.get('vram_mib', 'N/A')} MiB")
    print(f"  显存类型:         GDDR6")
    print(f"  显存时钟:         {cupy_info['memory_clock_khz'] // 1000} MHz")
    print(f"  显存位宽:         {cupy_info['mem_bus_width']} bit")
    print()

    mem_bus_width = cupy_info['mem_bus_width']
    mem_clock_mhz = cupy_info['memory_clock_khz'] // 1000

    bw_theory, eff_rate = calc_theoretical_bandwidth(
        mem_clock_mhz, mem_bus_width, 'GDDR6'
    )

    print("三、理论显存带宽")
    print(sub_sep)
    print(f"  有效数据速率:     {eff_rate:,} MT/s")
    print(f"  计算公式:         {eff_rate:,} MT/s × ({mem_bus_width} / 8) / 1000")
    print(f"  理论峰值带宽:     {bw_theory:.2f} GB/s")
    print()

    print("四、实际带宽测试（CuPy 基准测试）")
    print(sub_sep)
    bw_actual = benchmark_gpu_bandwidth(size_mb=512)

    print(f"  Host → Device（写入）:      {bw_actual['h2d_bw']:.2f} GB/s")
    print(f"  Device → Host（读取）:      {bw_actual['d2h_bw']:.2f} GB/s")
    print(f"  Device → Device（显存拷贝）: {bw_actual['d2d_bw']:.2f} GB/s")
    print()

    print("五、理论 vs 实际 对比")
    print(sub_sep)

    d2d_ratio = bw_actual['d2d_bw'] / bw_theory * 100
    print(f"  理论峰值带宽:        {bw_theory:.2f} GB/s")
    print(f"  实际 D2D 显存拷贝:   {bw_actual['d2d_bw']:.2f} GB/s")
    print(f"  显存带宽利用率:      {d2d_ratio:.1f}%")
    print()

    if d2d_ratio < 50:
        print("  [注意] D2D 显存拷贝利用率偏低，可能原因：")
        print("    - 显存实际运行频率低于 Max Clock")
        print("    - GPU 当前处于低功耗 P-State（如 P8）")
        print("    - CuPy 软件栈有额外开销")
        print()
        print("  建议：")
        print("    1. 使用 CUDA Samples/bandwidthTest 进行精确测试")
        print("    2. 运行 GPU 负载后再测试（如运行 CUDA kernel 提高频率）")
    elif d2d_ratio < 80:
        print("  [正常] D2D 显存拷贝带宽在安全范围内")
        print("  建议：运行高负载任务提升 GPU 频率后再测可达到更高值")
    else:
        print("  [优秀] 显存带宽利用率很高")

    print()
    print(f"  H2D（{bw_actual['h2d_bw']:.2f} GB/s）和 D2H（{bw_actual['d2h_bw']:.2f} GB/s）")
    print(f"  受限于 PCIe {pcie_str} × {pcie_width} 带宽，")
    print(f"  与显存内部带宽无关。")
    print(f"  已使用 Pinned Memory 优化，若仍有瓶颈请检查 PCIe 链路。")
    print()
    print(sep)


if __name__ == '__main__':
    main()
