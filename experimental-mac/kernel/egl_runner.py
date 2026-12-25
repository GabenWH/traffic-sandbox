"""EGL 4.3 port of the nine specialized passes. No host motion decisions."""
from pathlib import Path
from time import perf_counter_ns
from functools import lru_cache
import re
import numpy as np

SOURCE = Path(__file__).with_name('tick.inc')
PASSES = (0, 1, 2, 3, 7, 8, 9, 10, 11)


@lru_cache(None)
def context():
    import moderngl
    gl = moderngl.create_standalone_context(require=430, backend='egl')
    if 'llvmpipe' not in gl.info['GL_RENDERER'].lower():
        raise RuntimeError('Run with LIBGL_ALWAYS_SOFTWARE=1 and Mesa llvmpipe')
    return gl


@lru_cache(None)
def programs(source, diagnostic):
    gl = context()
    header = '#version 430\n#define ctz findLSB\n'
    for i, name in enumerate('topo cars scratch work stats events'.split()):
        header += f'layout(std430,binding={i}) buffer B{i} {{ int {name}[]; }};\n'
    header += 'uniform int p[9];\n'
    for i, name in enumerate('sections fleet routeBase adjBase offersBase activeBase activeCount watchSource watchTarget'.split()):
        header += f'#define {name} p[{i}]\n'
    source = re.sub(r'\bpass\b', 'stageID', source)
    if diagnostic:
        # Open demand, externally scheduled arrivals. Disable the closed-fleet
        # refill after movement, retaining all nine dispatches and the clock.
        source = source.replace('#define LIMIT 4194304', '#define LIMIT 65536')
        source = source.replace('stats[26]=0;', 'stats[3]=0; stats[26]=0;')
    result = []
    for stage in PASSES:
        size = 1 if stage == 11 else 128
        entry = f'layout(local_size_x={size}) in;\nvoid main(){{invocation({stage},int(gl_GlobalInvocationID.x),stats[19]);}}'
        result.append(gl.compute_shader(header + source + '\n' + entry))
    return result


class Dispatch:
    def __init__(self, params, arrays, *, source=None, diagnostic=False):
        self.gl = context()
        self.programs = programs(source or SOURCE.read_text(), diagnostic)
        self.buffers = [self.gl.buffer(a) for a in arrays]
        for binding, b in enumerate(self.buffers):
            b.bind_to_storage_buffer(binding)
        for shader in self.programs:
            if 'p' in shader:
                shader['p'].value = tuple(map(int, params[:shader['p'].array_length]))
        n, active = map(int, (params[1], params[6]))
        self.groups = [(max(active, 256, (n+30)//31)+127)//128] + [(n+127)//128]*7 + [1]

    def step(self):
        for program, count in zip(self.programs, self.groups):
            program.run(count)
            self.gl.memory_barrier(self.gl.SHADER_STORAGE_BARRIER_BIT | self.gl.BUFFER_UPDATE_BARRIER_BIT)

    def close(self):
        for buf in self.buffers:
            buf.release()


def run_software(params, arrays, count):
    driver = Dispatch(params, arrays)
    times = np.zeros((count, 2), dtype='i8')
    try:
        for t in range(count):
            start = perf_counter_ns()
            driver.step()
            submitted = perf_counter_ns()
            driver.gl.finish()
            times[t] = submitted-start, perf_counter_ns()-submitted
        for binding in (1, 4, 5):
            driver.buffers[binding].read_into(arrays[binding])
        return driver.gl.info['GL_RENDERER'], times
    finally:
        driver.close()
