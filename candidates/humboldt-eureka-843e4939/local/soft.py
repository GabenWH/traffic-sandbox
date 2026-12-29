import os,sys,platform,resource,shutil,time
from pathlib import Path
assert __debug__ and os.geteuid()!=0 and platform.system()=='Linux'
assert os.environ['LIBGL_ALWAYS_SOFTWARE']=='1' and os.environ['GALLIUM_DRIVER']=='llvmpipe' and os.environ['LP_NUM_THREADS']=='2'
assert not any(os.getenv(k)for k in ['MESA_GL_VERSION_OVERRIDE','MESA_GLSL_VERSION_OVERRIDE','MESA_LOADER_DRIVER_OVERRIDE'])
assert shutil.disk_usage('.').free>4*1024**3
resource.setrlimit(resource.RLIMIT_CPU,(300,310))
resource.setrlimit(resource.RLIMIT_AS,(5*1024**3,5*1024**3))
import moderngl,numpy as np
gl=moderngl.create_standalone_context(require=430,backend='egl')
info=gl.info;print(info['GL_VENDOR'],info['GL_RENDERER'],info['GL_VERSION'],flush=True)
assert gl.version_code>=430 and 'llvmpipe' in info['GL_RENDERER'].lower() and 'Mesa' in info['GL_VERSION']
assert info['GL_MAX_SHADER_STORAGE_BLOCK_SIZE']>=64000000 and gl.error=='GL_NO_ERROR'
