# MemBandwidth — 内存 / 显存带宽测试工具

## 概述

本仓库包含两个带宽测试脚本及一个集成入口，均面向 **Windows x86_64** 平台：

| 脚本 | 测试目标 | 依赖 |
|------|----------|------|
| `mem_bandwidth_test.py` | 系统内存（RAM） | 纯 Python 标准库 |
| `gpu_bandwidth_test.py` | GPU 显存（VRAM） | CuPy + NVIDIA GPU |
| `main.py` | 集成入口 | 调用上述二者 |

三者共享相似的设计思路：通过 WMI / nvidia-smi / CUDA API 采集硬件信息，执行实际带宽基准测试，对比理论峰值与实测值并给出诊断建议。

---

## 安装

```powershell
# 1. 克隆或下载本项目后，进入目录
cd MemBandwidth

# 2. 安装依赖（仅 GPU 测试需要，CPU 内存测试无需任何第三方包）
pip install -r requirements.txt

# 如果 CUDA 版本不是 12.x，请安装对应版本：
#   CUDA 11.x → pip install cupy-cuda11x
#   CUDA 10.2 → pip install cupy-cuda102
```

## 快速开始

```powershell
# 测试系统内存（无需安装任何依赖）
python mem_bandwidth_test.py

# 测试 GPU 显存（需先安装 CuPy）
python gpu_bandwidth_test.py

# 使用集成入口（自动保存报告到 reports/ 目录）
python main.py              # 同时测试 CPU + GPU
python main.py --cpu        # 仅测试主机内存
python main.py --gpu        # 仅测试 GPU 显存
```

---

## mem_bandwidth_test.py — 系统内存带宽测试

### 功能特性

- **系统信息采集** — 自动获取操作系统版本、CPU 型号与核心数
- **内存信息识别** — 读取 SMBIOS 内存类型、速率、容量、位宽、模块数量，推导通道数，智能识别 DDR4/DDR5/LPDDR4X/LPDDR5 等类型
- **理论带宽计算** — 基于 `速率(MT/s) × (通道数 × 64 / 8) / 1000` 计算理论峰值
- **实际带宽测试** — 使用 Python `bytearray` 进行 512 MB 缓冲区的写入、读取（C 级线性扫描）、逐块拷贝三项测试
- **对比分析** — 将实测带宽与理论值对比，给出利用率百分比和性能评估及改进建议

### 测试原理

| 测试项 | 实现方式 |
|--------|----------|
| 写入 | 以 64 KB 分块写入 `bytearray` |
| 读取 | 利用 `bytearray.count()` C 级线性扫描 |
| 拷贝 | 以 64 KB 分块执行 `dest[i] = src[i]` |

缓冲区大小：**512 MB**，使用 `time.perf_counter()` 计时。

### 内存类型识别逻辑

1. 优先查询 SMBIOSMemoryType（26→DDR4, 30→DDR5, 31→LPDDR5 ...）
2. 根据 PartNumber 字符串修正（如含 `K4U` 判为 LPDDR4X）
3. 结合速率做辅助判断（DDR5 通常 ≥ 4800 MT/s，低于此值可能为 SMBIOS 误报）

---

## gpu_bandwidth_test.py — GPU 显存带宽测试

### 功能特性

- **GPU 信息采集** — 通过 nvidia-smi + CuPy 获取型号、CUDA 版本、SM 数量、PCIe 链路信息
- **显存信息识别** — 读取 VRAM 总量、显存时钟频率、位宽，自动计算理论带宽
- **实际带宽测试** — 使用 CuPy 低层 CUDA Runtime API 直接调用 `cudaMemcpy`，测试三项：
  - **Host → Device**（写入）：CPU 内存 → GPU 显存
  - **Device → Host**（读取）：GPU 显存 → CPU 内存
  - **Device → Device**（显存拷贝）：GPU 显存内部拷贝
- **Pinned Memory 优化** — H2D/D2H 使用页锁定内存以获得最佳 PCIe 传输性能
- **对比分析** — 区分 PCIe 带宽与显存带宽，准确评估 D2D 显存利用率

### 测试原理

通过 `cupy.cuda.runtime.memcpy` 直接调用 CUDA `cudaMemcpy`，**避免 JIT 编译**，使用 `cudaEvent` 进行 GPU 侧精确计时。

| 测试项 | CUDA API | 受限于 |
|--------|----------|--------|
| H2D（写入） | `cudaMemcpyHostToDevice` | PCIe 带宽 |
| D2H（读取） | `cudaMemcpyDeviceToHost` | PCIe 带宽 |
| D2D（拷贝） | `cudaMemcpyDeviceToDevice` | 显存带宽 |

缓冲区大小：**512 MB**，使用 Pinned Memory，预热 3 次后取 10 次测试中的最优值。

---

## main.py — 集成测试入口

- 通过 `subprocess` 调用上述两个脚本，无需修改原有程序
- 支持 `--cpu` / `--gpu` 参数选择性测试
- 测试报告自动保存至 `reports/YYYYMMDD_HHMMSS.md`
- 自动过滤原始输出中的装饰性分隔线，报告更简洁

---

## 输出示例

```
# GPU 显存带宽测试报告
测试时间: 2026-06-13 17:18:39

一、GPU 信息
----------------------------------------------
  GPU 型号:         NVIDIA CMP 40HX
  CUDA Runtime:     12.9
  计算能力:         7.5
  SM 数量:          34
  PCIe 链路:        Gen1 (2.5 GT/s) × 4

二、显存信息
----------------------------------------------
  总显存:           8.00 GB (8,589,672,448 bytes)
  显存类型:         GDDR6
  显存时钟:         7001 MHz
  显存位宽:         256 bit

三、理论显存带宽
----------------------------------------------
  有效数据速率:     14,002 MT/s
  理论峰值带宽:     448.06 GB/s

四、实际带宽测试（CuPy 基准测试）
----------------------------------------------
  Host → Device（写入）:       0.66 GB/s
  Device → Host（读取）:       0.85 GB/s
  Device → Device（显存拷贝）:  195.38 GB/s

五、理论 vs 实际 对比
----------------------------------------------
  理论峰值带宽:        448.06 GB/s
  实际 D2D 显存拷贝:   195.38 GB/s
  显存带宽利用率:      43.6%
```

> **注意**：Python 解释器存在额外开销，实测带宽通常低于硬件理论峰值。精确测试请使用 CUDA Samples/bandwidthTest、AIDA64 或 Intel MLC 等 C 原生工具。

---

## 依赖

| 脚本 | Python 版本 | 第三方包 |
|------|-------------|----------|
| `mem_bandwidth_test.py` | ≥ 3.6 | 无（仅标准库） |
| `gpu_bandwidth_test.py` | ≥ 3.6 | CuPy（见 `requirements.txt`） |
| `main.py` | ≥ 3.6 | 无（调用上述脚本） |

- Windows 操作系统（依赖 PowerShell WMI/CIM 及 nvidia-smi 查询硬件）
- GPU 测试需 NVIDIA GPU 及相应驱动程序
- 使用 `pip install -r requirements.txt` 一键安装依赖

---

## 版本历史

- **v0.1** — 初始版本，实现 CPU 内存和 GPU 显存带宽测试

---

版本：0.1  
发布时间：2026-06-13  
作者：Sunnytao
