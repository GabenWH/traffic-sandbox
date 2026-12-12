"""Build the Metal compute program from the shared road tick and dispatch it."""
from pathlib import Path
import re
import struct
import subprocess
import tempfile

import numpy as np

HERE = Path(__file__).resolve().parent
PARAMETERS = "sections fleet routeBase adjBase offersBase activeBase activeCount watchSource watchTarget".split()
BUFFERS = "topo cars scratch work stats events".split()


def shader_source(baseline=False):
    folder = HERE.parent / "reference" if baseline else HERE
    tick = (folder / "tick.inc").read_text()
    functions = re.findall(r"^(?:int|void|bool) (\w+)\(", tick, re.M)
    call = re.compile(r"\b(" + "|".join(functions) + r")\(")
    tick = call.sub(lambda m: m[1] + "(ctx, ", tick)
    tick = re.sub(r"^(int|void|bool) (\w+)\(ctx, ", r"\1 \2(thread Context& ctx, ", tick, flags=re.M)
    for i, name in enumerate(PARAMETERS):
        tick = re.sub(r"\b" + name + r"\b", f"ctx.params[{i}]", tick)
    for name in BUFFERS:
        tick = re.sub(r"\b" + name + r"\b", "ctx." + name, tick)
    header = """#include <metal_stdlib>
using namespace metal;
struct Context {
    device const int* topo;
    device int* cars;
    device int* scratch;
    device int* work;
    device int* stats;
    device int* events;
    constant int* params;
};
#define AS_ATOMIC(value) reinterpret_cast<device atomic_int*>(&(value))
#define atomicAdd(value, n) atomic_fetch_add_explicit(AS_ATOMIC(value), n, memory_order_relaxed)
#define atomicMin(value, n) atomic_fetch_min_explicit(AS_ATOMIC(value), n, memory_order_relaxed)
#define atomicOr(value, n) atomic_fetch_or_explicit(AS_ATOMIC(value), n, memory_order_relaxed)
#define atomicExchange(value, n) atomic_exchange_explicit(AS_ATOMIC(value), n, memory_order_relaxed)
"""
    arguments = ["device const int* topo [[buffer(0)]]"] + [
        f"device int* {name} [[buffer({i})]]" for i, name in enumerate(BUFFERS[1:], 1)
    ]
    arguments += ["constant int* params [[buffer(6)]]", "uint id [[thread_position_in_grid]]"]
    entry = "kernel void road_tick(" + ", ".join(arguments) + """) {
    Context ctx = {topo, cars, scratch, work, stats, events, params};
    invocation(ctx, params[9], int(id), stats[19]);
}
"""
    # Specialize the pass at compile time so simple passes don't carry
    # the register pressure of the entire tick.
    return header + tick + "\n" + "".join(
        entry.replace("road_tick(", f"road_tick_{i}(").replace("params[9]", str(i))
        for i in range(12))


def run_metal_executable(params, arrays, count, baseline=False, viewer=None):
    """Launch Metal in a native process and read the completed tick buffers."""
    with tempfile.TemporaryDirectory(prefix="nyc-metal-") as directory:
        path = Path(directory)
        source = path / "road.metal"
        source.write_text(shader_source(baseline))
        with (path / "inputs").open("wb") as stream:
            params.tofile(stream)
            stream.write(struct.pack("=6Q", *(array.nbytes for array in arrays)))
            for array in arrays:
                array.tofile(stream)
        command = [str(HERE / "metal_host"), str(source), str(path / "inputs"),
                   str(path / "outputs"), str(count)]
        if viewer is None:
            subprocess.run(command + ["baseline" if baseline else "optimized"],
                           check=True, timeout=max(180, count * .3))
        else:
            with subprocess.Popen(command + ["stream"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE) as process:
                try:
                    viewer.render(process, count)
                    if process.wait(timeout=60):
                        raise RuntimeError("The Metal simulation stopped during rendering")
                finally:
                    if process.poll() is None:
                        process.kill()
        with (path / "outputs").open("rb") as stream:
            name = bytearray()
            while (byte := stream.read(1)) not in (b"", b"\0"):
                name.extend(byte)
            if not name or not byte:
                raise RuntimeError("Missing renderer name from Metal benchmark")
            times = np.fromfile(stream, dtype=np.float64, count=count * 2).reshape(count, 2)
            for i in (1, 4, 5):
                values = np.fromfile(stream, dtype=arrays[i].dtype, count=arrays[i].size)
                arrays[i].ravel()[:] = values
    return "Metal / " + name.decode(), np.rint(times * 1e9).astype(np.int64)
